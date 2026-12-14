"""Online artwork search sends only search text and offers only validated images."""

import json
import time
from collections.abc import Callable
from io import BytesIO
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QSignalSpy
from tests.iOpenPod.app.test_library_write_controller import wait_for
from tests.iOpenPod.GUI.application_shell_test_support import APPLICATION

from iOpenPod.app import artwork_search
from iOpenPod.app.artwork_search import (
    MAX_IMAGE_BYTES,
    ArtworkSearchCancelledError,
    ArtworkSearchController,
    ArtworkSearchError,
    ArtworkSearchResult,
    ArtworkSearchSource,
    MusicBrainzRateLimit,
    artwork_search_text,
    cover_art_archive_urls,
    inspect_artwork_bytes,
    itunes_artwork_urls,
    itunes_search_url,
    musicbrainz_search_url,
    parse_itunes_albums,
    parse_musicbrainz_releases,
    search_artwork,
)
from iPodDB.library import Track

_MBID = "b84ee12a-09ef-421b-82de-0441a926375b"
_GROUP = "b1392450-e666-3926-a536-22c65f834433"
_ART100 = (
    "https://is1-ssl.mzstatic.com/image/thumb/Music125/v4/aa/bb/cc/"
    "aabbcc/source/100x100bb.jpg"
)
# Shapes follow the iTunes Search API and MusicBrainz ws/2 JSON documentation.
_ITUNES = {
    "resultCount": 2,
    "results": [
        {
            "wrapperType": "collection",
            "collectionType": "Album",
            "artistName": "Radiohead",
            "collectionName": "OK Computer",
            "artworkUrl60": _ART100.replace("100x100", "60x60"),
            "artworkUrl100": _ART100,
            "trackCount": 12,
        },
        {"wrapperType": "collection", "collectionName": "No art"},
    ],
}
_MUSICBRAINZ = {
    "created": "2026-12-14T00:00:00.000Z",
    "count": 3,
    "offset": 0,
    "releases": [
        {
            "id": _MBID,
            "score": 100,
            "title": "OK Computer",
            "artist-credit": [
                {"name": "Radiohead", "joinphrase": " & "},
                {"name": "Guest", "artist": {"name": "Guest"}},
            ],
            "release-group": {"id": _GROUP, "primary-type": "Album"},
        },
        {
            "id": "00000000-0000-0000-0000-000000000001",
            "title": "OK Computer (reissue)",
            "release-group": {"id": _GROUP},
        },
        {"id": "../../evil", "title": "Not an MBID"},
    ],
}


def _image(edge: int = 40, kind: str = "JPEG") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (edge, edge // 2), (200, 10, 10)).save(buffer, kind)
    return buffer.getvalue()


class _Transport:
    def __init__(self, routes: dict[str, bytes | Exception]) -> None:
        self.routes = routes
        self.requests: list[str] = []
        self.limits: dict[str, int] = {}

    def __call__(
        self, url: str, limit: int, accept: str, checkpoint: Callable[[], None]
    ) -> bytes:
        del accept, checkpoint
        self.requests.append(url)
        self.limits[url] = limit
        for prefix, response in self.routes.items():
            if url.startswith(prefix):
                if isinstance(response, Exception):
                    raise response
                return response
        raise ArtworkSearchError("404")


def _routes(
    overrides: dict[str, bytes | Exception] | None = None,
) -> dict[str, bytes | Exception]:
    routes: dict[str, bytes | Exception] = {
        "https://itunes.apple.com/search": json.dumps(_ITUNES).encode(),
        "https://musicbrainz.org/ws/2/release/": json.dumps(_MUSICBRAINZ).encode(),
        _ART100.replace("100x100", "1200x1200"): _image(),
        f"https://coverartarchive.org/release/{_MBID}/front-500": _image(30, "PNG"),
    }
    routes.update(overrides or {})
    return routes


def _search(
    transport: _Transport,
) -> tuple[list[ArtworkSearchResult], tuple[ArtworkSearchSource, ...]]:
    found: list[ArtworkSearchResult] = []
    failed = search_artwork(
        "  OK   Computer ",
        found=found.append,
        cancelled=Event(),
        fetch=transport,
        rate_limit=MusicBrainzRateLimit(0),
    )
    return found, failed


def test_query_uses_shared_album_and_album_artist_or_artist() -> None:
    one = Track(1, "A", "Artist", "Album", 1, album_artist="Band")
    two = Track(2, "B", "Other", "Album", 1, album_artist="Band")
    assert artwork_search_text((one, two)) == "Album Band"
    assert artwork_search_text((Track(1, "A", "Artist", " Album ", 1),)) == (
        "Album Artist"
    )
    mixed = Track(3, "C", "Someone", "Album", 1)
    assert artwork_search_text((one, mixed)) == "Album"
    assert artwork_search_text((one, Track(4, "D", "Band", "Other", 1))) == ""
    assert artwork_search_text((Track(5, "E", "Artist", "", 1),)) == ""


def test_search_urls_carry_only_the_search_text() -> None:
    itunes = urlsplit(itunes_search_url("AC/DC: Back"))
    assert (itunes.scheme, itunes.hostname) == ("https", "itunes.apple.com")
    assert parse_qs(itunes.query) == {
        "term": ["AC/DC: Back"],
        "media": ["music"],
        "entity": ["album"],
        "limit": ["8"],
    }


@pytest.mark.parametrize(
    "text",
    ("Back in Black AC/DC", 'Live: "Unplugged" Nirvana', "R&B? (Deluxe) [2001] -x"),
)
def test_musicbrainz_query_is_plain_dismax_text(text: str) -> None:
    # The default Lucene parser matched "Back in Black AC/DC" against release
    # titles only and returned albums named "AC/DC"; DisMax searches title and
    # artist and needs no escaping, so the text is sent exactly as typed.
    musicbrainz = urlsplit(musicbrainz_search_url(text))
    assert (musicbrainz.scheme, musicbrainz.hostname) == ("https", "musicbrainz.org")
    assert parse_qs(musicbrainz.query) == {
        "query": [text],
        "dismax": ["true"],
        "fmt": ["json"],
        "limit": ["25"],
    }


def test_itunes_artwork_urls_upscale_largest_first_and_keep_original() -> None:
    assert itunes_artwork_urls(_ART100) == (
        _ART100.replace("100x100bb", "1200x1200bb"),
        _ART100.replace("100x100bb", "600x600bb"),
        _ART100,
    )
    plain = "https://is2-ssl.mzstatic.com/image/cover.jpg"
    assert itunes_artwork_urls(plain) == (plain,)
    for foreign in (
        "https://10.0.0.1/thumb/100x100bb.jpg",
        "https://evil.example/thumb/100x100bb.jpg",
        "https://mzstatic.com.evil.example/thumb/100x100bb.jpg",
        "https://localhost/thumb/100x100bb.jpg",
    ):
        assert itunes_artwork_urls(foreign) == ()
    assert itunes_artwork_urls(_ART100.replace("https", "http")) == ()
    assert itunes_artwork_urls("") == ()


def test_cover_art_archive_urls_require_an_mbid() -> None:
    assert cover_art_archive_urls(_MBID) == tuple(
        f"https://coverartarchive.org/release/{_MBID}/front-{edge}"
        for edge in (1200, 500, 250)
    )
    assert cover_art_archive_urls("../../evil") == ()
    assert cover_art_archive_urls(_MBID + "/../../x") == ()
    assert cover_art_archive_urls(_MBID.upper() + "x") == ()


def test_itunes_parser_reads_documented_album_rows() -> None:
    (candidate,) = parse_itunes_albums(json.dumps(_ITUNES).encode())
    assert candidate.source is ArtworkSearchSource.ITUNES
    assert (candidate.title, candidate.artist) == ("OK Computer", "Radiohead")
    assert candidate.image_urls[-1] == _ART100


def test_musicbrainz_parser_joins_credits_and_keeps_one_release_per_group() -> None:
    (candidate,) = parse_musicbrainz_releases(json.dumps(_MUSICBRAINZ).encode())
    assert candidate.source is ArtworkSearchSource.MUSICBRAINZ
    assert (candidate.title, candidate.artist) == ("OK Computer", "Radiohead & Guest")
    assert candidate.image_urls == cover_art_archive_urls(_MBID)


@pytest.mark.parametrize(
    "payload",
    (b"not json", b"\xff\xfe", b"[]", b'{"results": {}}', b'{"releases": null}'),
)
def test_parsers_reject_malformed_responses(payload: bytes) -> None:
    for parse in (parse_itunes_albums, parse_musicbrainz_releases):
        if payload == b'{"results": {}}' and parse is parse_musicbrainz_releases:
            continue
        with pytest.raises(ArtworkSearchError):
            parse(payload)


def test_inspection_accepts_complete_jpeg_and_png_with_bounded_thumbnail() -> None:
    width, height, thumbnail = inspect_artwork_bytes(_image(600))
    assert (width, height) == (600, 300)
    assert (thumbnail.width, thumbnail.height) == (264, 132)
    assert inspect_artwork_bytes(_image(8, "PNG"))[:2] == (8, 4)


@pytest.mark.parametrize(
    "payload",
    (
        b"",
        b"<html>not an image</html>",
        _image(8, "GIF"),
        _image(8, "BMP"),
        _image(400)[:600],
        _image() + b"\0" * MAX_IMAGE_BYTES,
    ),
    ids=("empty", "html", "gif", "bmp", "truncated", "oversize"),
)
def test_inspection_rejects_unusable_bytes(payload: bytes) -> None:
    with pytest.raises(ArtworkSearchError):
        inspect_artwork_bytes(payload)


def test_inspection_rejects_unsafe_dimensions() -> None:
    buffer = BytesIO()
    Image.new("1", (8193, 1)).save(buffer, "PNG")
    with pytest.raises(ArtworkSearchError, match="dimensions"):
        inspect_artwork_bytes(buffer.getvalue())


def test_search_streams_both_sources_and_falls_back_to_smaller_images() -> None:
    transport = _Transport(_routes())
    found, failed = _search(transport)

    assert failed == ()
    assert [(result.source, result.width) for result in found] == [
        (ArtworkSearchSource.ITUNES, 40),
        (ArtworkSearchSource.MUSICBRAINZ, 30),
    ]
    assert found[1].source_name == "MusicBrainz: OK Computer"
    assert transport.requests[0].startswith("https://itunes.apple.com/search?")
    assert "term=OK+Computer" in transport.requests[0]
    assert transport.requests[1] == _ART100.replace("100x100", "1200x1200")
    assert transport.requests[2].startswith("https://musicbrainz.org/ws/2/release/?")
    assert transport.requests[3].endswith("/front-1200")
    assert transport.requests[4].endswith("/front-500")
    assert all(
        urlsplit(url).hostname
        in {
            "itunes.apple.com",
            "is1-ssl.mzstatic.com",
            "musicbrainz.org",
            "coverartarchive.org",
        }
        for url in transport.requests
    )


def test_one_failed_catalog_is_reported_and_bad_images_are_skipped() -> None:
    transport = _Transport(
        _routes(
            {
                "https://musicbrainz.org/ws/2/release/": ArtworkSearchError("503"),
                _ART100.replace("100x100", "1200x1200"): b"<html>",
            }
        )
    )
    found, failed = _search(transport)
    assert failed == (ArtworkSearchSource.MUSICBRAINZ,)
    assert found == []
    assert _ART100 in transport.requests


def test_blank_search_sends_nothing() -> None:
    transport = _Transport(_routes())
    assert _search_text(transport, " \t ") == ()
    assert transport.requests == []


def _search_text(transport: _Transport, text: str) -> tuple[ArtworkSearchSource, ...]:
    return search_artwork(
        text,
        found=lambda _result: None,
        cancelled=Event(),
        fetch=transport,
        rate_limit=MusicBrainzRateLimit(0),
    )


def test_cancellation_stops_before_further_requests() -> None:
    cancelled = Event()
    transport = _Transport(_routes())

    def found(_result: ArtworkSearchResult) -> None:
        cancelled.set()

    with pytest.raises(ArtworkSearchCancelledError):
        search_artwork(
            "OK Computer",
            found=found,
            cancelled=cancelled,
            fetch=transport,
            rate_limit=MusicBrainzRateLimit(0),
        )
    assert not any("musicbrainz" in url for url in transport.requests)


def test_musicbrainz_rate_limit_spaces_requests_and_honors_cancellation() -> None:
    now = [100.0]
    waits: list[float] = []

    class _Recorder(Event):
        def wait(self, timeout: float | None = None) -> bool:
            assert timeout is not None
            waits.append(timeout)
            now[0] += timeout
            return False

    limit = MusicBrainzRateLimit(1.0, clock=lambda: now[0])
    limit.wait(_Recorder())
    now[0] += 0.25
    limit.wait(_Recorder())
    assert waits == [pytest.approx(0.75)]

    stopped = Event()
    stopped.set()
    with pytest.raises(ArtworkSearchCancelledError):
        limit.wait(stopped)


def test_http_fetch_uses_shared_client_with_generic_user_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    def request(url: str, **options: object) -> tuple[bytes, str]:
        calls.append({"url": url, **options})
        return b"body", url

    monkeypatch.setattr(artwork_search, "request_podcast_bytes", request)
    assert artwork_search.http_fetch(
        "https://musicbrainz.org/x", 5, "a", lambda: None
    ) == (b"body")
    assert calls[0]["user_agent"] == artwork_search.USER_AGENT
    assert calls[0]["limit"] == 5
    assert "iOpenPod" in artwork_search.USER_AGENT
    assert "@" not in artwork_search.USER_AGENT

    from iOpenPod.app.podcasts.errors import PodcastFeedError

    def failing(url: str, **options: object) -> tuple[bytes, str]:
        raise PodcastFeedError("The podcast response could not be read.")

    monkeypatch.setattr(artwork_search, "request_podcast_bytes", failing)
    with pytest.raises(ArtworkSearchError):
        artwork_search.http_fetch("https://musicbrainz.org/x", 5, "a", lambda: None)


def test_controller_reports_results_off_thread_and_discards_cancelled_work() -> None:
    controller = ArtworkSearchController(
        fetch=_Transport(_routes()), rate_limit=MusicBrainzRateLimit(0)
    )
    results = QSignalSpy(controller.resultFound)
    finished = QSignalSpy(controller.finished)
    try:
        controller.start("OK Computer")
        assert controller.busy
        wait_for(lambda: not controller.busy)
        assert results.count() == 2
        assert finished.count() == 1
        assert finished.at(0)[0] == ()

    finally:
        controller.shutdown()


def test_cancelled_search_reports_nothing_and_never_blocks_the_caller() -> None:
    release = Event()
    transport = _Transport(_routes())

    def blocked(
        url: str, limit: int, accept: str, checkpoint: Callable[[], None]
    ) -> bytes:
        release.wait(5)
        return transport(url, limit, accept, checkpoint)

    controller = ArtworkSearchController(
        fetch=blocked, rate_limit=MusicBrainzRateLimit(0)
    )
    results = QSignalSpy(controller.resultFound)
    finished = QSignalSpy(controller.finished)
    try:
        controller.start("OK Computer")
        controller.cancel()
        assert not controller.busy
        release.set()
        QThreadPool.globalInstance().waitForDone()
        APPLICATION.processEvents()
        assert results.count() == 0
        assert finished.count() == 0
        assert not any("musicbrainz" in url for url in transport.requests)

        stale = controller._token - 1
        controller._found(stale, object())
        controller._completed(stale, ())
        assert results.count() == 0
        assert finished.count() == 0
    finally:
        controller.shutdown()


def test_every_musicbrainz_request_passes_the_rate_gate() -> None:
    order: list[str] = []
    transport = _Transport(_routes())

    class _Gate(MusicBrainzRateLimit):
        def wait(self, cancelled: Event) -> None:
            order.append(f"gate after {len(transport.requests)}")

    search_artwork(
        "OK Computer",
        found=lambda _result: None,
        cancelled=Event(),
        fetch=transport,
        rate_limit=_Gate(),
    )
    assert order == ["gate after 2"]
    assert transport.requests[2].startswith("https://musicbrainz.org/")


@pytest.mark.parametrize(
    ("url", "allowed"),
    (
        ("https://itunes.apple.com/search?term=x", True),
        ("https://is1-ssl.mzstatic.com/image/a.jpg", True),
        ("https://musicbrainz.org/ws/2/release/", True),
        ("https://coverartarchive.org/release/x/front-500", True),
        ("https://archive.org/download/x/y.jpg", True),
        ("https://ia800.us.archive.org/x/y.jpg", True),
        ("http://coverartarchive.org/release/x/front-500", False),
        ("https://10.0.0.1/a.jpg", False),
        ("https://localhost/a.jpg", False),
        ("https://evil.example/a.jpg", False),
        ("https://notarchive.org/a.jpg", False),
        ("https://mzstatic.com.evil.example/a.jpg", False),
        ("https://apple.com/a.jpg", False),
        ("", False),
    ),
)
def test_artwork_hosts_are_allow_listed(url: str, *, allowed: bool) -> None:
    assert artwork_search.artwork_url_allowed(url) is allowed


def test_http_fetch_applies_the_allow_list_to_request_redirects_and_final_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []
    final = ["https://ia800.us.archive.org/a.jpg"]

    def request(url: str, **options: object) -> tuple[bytes, str]:
        calls.append(options)
        return b"body", final[0]

    monkeypatch.setattr(artwork_search, "request_podcast_bytes", request)

    def check() -> None:
        pass

    url = f"https://coverartarchive.org/release/{_MBID}/front-500"
    assert artwork_search.http_fetch(url, 5, "a", check) == b"body"
    assert calls[0]["allow_url"] is artwork_search.artwork_url_allowed
    assert calls[0]["checkpoint"] is check

    with pytest.raises(ArtworkSearchError, match="allowed host"):
        artwork_search.http_fetch("https://10.0.0.1/a.jpg", 5, "a", check)
    assert len(calls) == 1

    final[0] = "https://evil.example/a.jpg"
    with pytest.raises(ArtworkSearchError, match="allowed host"):
        artwork_search.http_fetch(url, 5, "a", check)


def test_redirect_to_a_host_outside_the_allow_list_is_refused() -> None:
    from http.client import HTTPMessage
    from urllib.request import Request

    from iOpenPod.app.podcasts.errors import PodcastFeedError
    from iOpenPod.app.podcasts.http_client import _PodcastRedirects

    redirects = _PodcastRedirects("", "", artwork_search.artwork_url_allowed)
    request = Request("https://coverartarchive.org/release/x/front-500")
    with pytest.raises(PodcastFeedError, match="unsupported host"):
        redirects.redirect_request(
            request, BytesIO(), 307, "", HTTPMessage(), "https://evil.example/a.jpg"
        )
    allowed = redirects.redirect_request(
        request,
        BytesIO(),
        307,
        "",
        HTTPMessage(),
        "https://archive.org/download/x/y.jpg",
    )
    assert allowed is not None
    assert allowed.full_url == "https://archive.org/download/x/y.jpg"


def test_catalog_responses_use_the_small_json_cap() -> None:
    transport = _Transport(_routes())
    _search(transport)
    json_limits = {
        transport.limits[url]
        for url in transport.requests
        if "/search?" in url or "/ws/2/" in url
    }
    image_limits = {
        transport.limits[url]
        for url in transport.requests
        if "/search?" not in url and "/ws/2/" not in url
    }
    assert json_limits == {2 * 1024 * 1024}
    assert image_limits == {MAX_IMAGE_BYTES}


def test_musicbrainz_parser_offers_at_most_eight_release_groups() -> None:
    rows = [
        {
            "id": f"{index:08d}-0000-0000-0000-000000000000",
            "title": f"Release {index}",
            "release-group": {"id": f"group-{index}"},
        }
        for index in range(25)
    ]
    candidates = parse_musicbrainz_releases(json.dumps({"releases": rows}).encode())
    assert [candidate.title for candidate in candidates] == [
        f"Release {index}" for index in range(8)
    ]


def test_closing_during_a_blocked_request_returns_at_once() -> None:
    release = Event()
    entered = Event()

    def stuck(
        url: str, limit: int, accept: str, checkpoint: Callable[[], None]
    ) -> bytes:
        # Ignores the checkpoint, like a socket blocked in DNS or connect.
        entered.set()
        release.wait(10)
        raise ArtworkSearchError("timed out")

    controller = ArtworkSearchController(
        fetch=stuck, rate_limit=MusicBrainzRateLimit(0)
    )
    finished = QSignalSpy(controller.finished)
    try:
        controller.start("OK Computer")
        assert entered.wait(5)
        started = time.monotonic()
        controller.shutdown()
        assert time.monotonic() - started < 0.1
        assert not controller.busy
    finally:
        release.set()
    QThreadPool.globalInstance().waitForDone()
    APPLICATION.processEvents()
    assert finished.count() == 0
