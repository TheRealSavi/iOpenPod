"""Explicit online search for Track artwork in public album catalogs.

Only the user's search text leaves the Host. Each result is downloaded, bounded,
and fully decoded off the GUI thread before it is offered, and the chosen bytes
then follow the ordinary Host artwork import, crop, and apply path (ADR-0313).
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from io import BytesIO
from threading import Event, Lock
from typing import TYPE_CHECKING
from urllib.parse import quote, urlencode, urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot

from iOpenPod.app.media.image_pixels import rgb_image
from iOpenPod.app.podcasts.errors import PodcastFeedError
from iOpenPod.app.podcasts.feed_client import request_podcast_bytes
from iPodDB.library import ArtworkPixels

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from iPodDB.library import Track

logger = logging.getLogger(__name__)

USER_AGENT = "iOpenPod/2 Artwork Search ( https://github.com/TheRealSavi/iOpenPod )"
RESULT_LIMIT = 8
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_SEARCH_RESPONSE_LIMIT = 2 * 1024 * 1024
_TIMEOUT_SECONDS = 20
_MAX_DIMENSION = 8192
_MAX_PIXEL_AREA = 32 * 1024 * 1024
_THUMBNAIL_EDGE = 264
_ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
_MUSICBRAINZ_SEARCH_URL = "https://musicbrainz.org/ws/2/release/"
_COVER_ART_ARCHIVE_URL = "https://coverartarchive.org/release/"
_ITUNES_EDGES = (1200, 600)
_COVER_ART_ARCHIVE_EDGES = (1200, 500, 250)
_ITUNES_SIZE = re.compile(r"/\d+x\d+bb\.(jpg|png)$")
_MBID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
_MUSICBRAINZ_ROWS = 25
_EXACT_HOSTS = frozenset(
    {"itunes.apple.com", "musicbrainz.org", "coverartarchive.org", "archive.org"}
)
_HOST_SUFFIXES = (".mzstatic.com", ".archive.org")
_JSON = "application/json"
_IMAGES = "image/jpeg, image/png"


class ArtworkSearchSource(StrEnum):
    """Public catalogs consulted in this order; values are product names."""

    ITUNES = "iTunes"
    MUSICBRAINZ = "MusicBrainz"


class ArtworkSearchError(ValueError):
    """One catalog response or downloaded image cannot be used."""


class ArtworkSearchCancelledError(Exception):
    """The user stopped the search; deliberately not an OSError."""


type ArtworkFetch = Callable[[str, int, str, Callable[[], None]], bytes]
"""(url, byte limit, Accept header, checkpoint) -> body; raises ArtworkSearchError."""


@dataclass(frozen=True, slots=True)
class ArtworkCandidate:
    """One catalog entry and its image URLs, largest first."""

    source: ArtworkSearchSource
    title: str
    artist: str
    image_urls: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ArtworkSearchResult:
    """A validated JPEG or PNG offered to the user."""

    source: ArtworkSearchSource
    title: str
    artist: str
    width: int
    height: int
    payload: bytes
    thumbnail: ArtworkPixels

    @property
    def source_name(self) -> str:
        return f"{self.source.value}: {self.title}" if self.title else self.source.value


def artwork_search_text(tracks: Iterable[Track]) -> str:
    """Prefill Album plus Album Artist (or Artist) when the selection shares them."""

    albums: set[str] = set()
    artists: set[str] = set()
    for track in tracks:
        albums.add(track.album.strip())
        artists.add((track.album_artist or track.artist).strip())
    album = next(iter(albums)) if len(albums) == 1 else ""
    if not album:
        return ""
    artist = next(iter(artists)) if len(artists) == 1 else ""
    return f"{album} {artist}".strip()


def itunes_search_url(text: str, limit: int = RESULT_LIMIT) -> str:
    query = urlencode(
        {"term": text, "media": "music", "entity": "album", "limit": limit}
    )
    return f"{_ITUNES_SEARCH_URL}?{query}"


def musicbrainz_search_url(text: str, limit: int = _MUSICBRAINZ_ROWS) -> str:
    """DisMax matches free text across title and artist and ignores Lucene syntax.

    The default parser matches unfielded words against release titles only, so
    "Back in Black AC/DC" found albums titled "AC/DC". More rows than shown leave
    enough distinct release groups after deduplication.
    """

    query = urlencode({"query": text, "dismax": "true", "fmt": "json", "limit": limit})
    return f"{_MUSICBRAINZ_SEARCH_URL}?{query}"


def artwork_url_allowed(url: str) -> bool:
    """Only HTTPS URLs of the two catalogs and their image hosts may be fetched."""

    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (
        host in _EXACT_HOSTS or host.endswith(_HOST_SUFFIXES)
    )


def itunes_artwork_urls(url100: str) -> tuple[str, ...]:
    """Ask Apple's image service for larger renditions, keeping the original last."""

    parts = urlsplit(url100)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".mzstatic.com"):
        return ()
    if not _ITUNES_SIZE.search(url100):
        return (url100,)
    return (
        *(_ITUNES_SIZE.sub(rf"/{edge}x{edge}bb.\1", url100) for edge in _ITUNES_EDGES),
        url100,
    )


def cover_art_archive_urls(release_id: str) -> tuple[str, ...]:
    if not _MBID.match(release_id):
        return ()
    base = f"{_COVER_ART_ARCHIVE_URL}{quote(release_id)}/front"
    return tuple(f"{base}-{edge}" for edge in _COVER_ART_ARCHIVE_EDGES)


def parse_itunes_albums(payload: bytes) -> tuple[ArtworkCandidate, ...]:
    candidates: list[ArtworkCandidate] = []
    for row in _rows(payload, "results"):
        urls = itunes_artwork_urls(_text(row.get("artworkUrl100")))
        if urls:
            candidates.append(
                ArtworkCandidate(
                    ArtworkSearchSource.ITUNES,
                    _text(row.get("collectionName")),
                    _text(row.get("artistName")),
                    urls,
                )
            )
    return tuple(candidates)


def parse_musicbrainz_releases(payload: bytes) -> tuple[ArtworkCandidate, ...]:
    """Keep one release per release group; their covers are usually identical."""

    candidates: list[ArtworkCandidate] = []
    groups: set[str] = set()
    for row in _rows(payload, "releases"):
        urls = cover_art_archive_urls(_text(row.get("id")))
        group = _mapping(row.get("release-group")).get("id")
        if not urls or (isinstance(group, str) and group in groups):
            continue
        if isinstance(group, str):
            groups.add(group)
        credits = row.get("artist-credit")
        artist = "".join(
            _text(_mapping(credit).get("name"))
            + _raw(_mapping(credit).get("joinphrase"))
            for credit in (credits if isinstance(credits, list) else ())
        ).strip()
        candidates.append(
            ArtworkCandidate(
                ArtworkSearchSource.MUSICBRAINZ,
                _text(row.get("title")),
                artist,
                urls,
            )
        )
    return tuple(candidates[:RESULT_LIMIT])


def inspect_artwork_bytes(payload: bytes) -> tuple[int, int, ArtworkPixels]:
    """Return oriented size and a thumbnail only for a complete, bounded JPEG/PNG."""

    if not payload or len(payload) > MAX_IMAGE_BYTES:
        raise ArtworkSearchError("The artwork download has an unsafe size.")
    try:
        with Image.open(BytesIO(payload), formats=("JPEG", "PNG")) as opened:
            _validate_dimensions(*opened.size)
            oriented = rgb_image(ImageOps.exif_transpose(opened))
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise ArtworkSearchError("The download is not a JPEG or PNG image.") from error
    width, height = oriented.size
    oriented.thumbnail((_THUMBNAIL_EDGE, _THUMBNAIL_EDGE), Image.Resampling.LANCZOS)
    return (
        width,
        height,
        ArtworkPixels(oriented.width, oriented.height, oriented.tobytes()),
    )


class MusicBrainzRateLimit:
    """MusicBrainz allows one request per second per client."""

    def __init__(
        self,
        interval: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._interval = interval
        self._clock = clock
        self._lock = Lock()
        self._next = 0.0

    def wait(self, cancelled: Event) -> None:
        # ponytail: one process-wide gate; per-host limits if more MB calls appear.
        with self._lock:
            delay = self._next - self._clock()
            if delay > 0 and cancelled.wait(delay):
                raise ArtworkSearchCancelledError
            self._next = self._clock() + self._interval


MUSICBRAINZ_RATE_LIMIT = MusicBrainzRateLimit()


def http_fetch(
    url: str, limit: int, accept: str, checkpoint: Callable[[], None]
) -> bytes:
    """Use the shared bounded, deadline-limited HTTPS client of Podcast feeds.

    The host allow-list applies to the request, every redirect, and the final URL.
    """

    if not artwork_url_allowed(url):
        raise ArtworkSearchError("The artwork URL is not on an allowed host.")
    try:
        payload, final_url = request_podcast_bytes(
            url,
            limit=limit,
            timeout_seconds=_TIMEOUT_SECONDS,
            accept=accept,
            checkpoint=checkpoint,
            user_agent=USER_AGENT,
            allow_url=artwork_url_allowed,
        )
    except PodcastFeedError as error:
        raise ArtworkSearchError(str(error)) from None
    if not artwork_url_allowed(final_url):
        raise ArtworkSearchError("The artwork URL is not on an allowed host.")
    return payload


def search_artwork(
    text: str,
    *,
    found: Callable[[ArtworkSearchResult], None],
    cancelled: Event,
    fetch: ArtworkFetch = http_fetch,
    rate_limit: MusicBrainzRateLimit = MUSICBRAINZ_RATE_LIMIT,
) -> tuple[ArtworkSearchSource, ...]:
    """Report each usable result as it arrives; return catalogs that failed."""

    def checkpoint() -> None:
        if cancelled.is_set():
            raise ArtworkSearchCancelledError

    text = " ".join(text.split())
    if not text:
        return ()
    failed: list[ArtworkSearchSource] = []
    for source in ArtworkSearchSource:
        checkpoint()
        try:
            if source is ArtworkSearchSource.ITUNES:
                url = itunes_search_url(text)
                parse = parse_itunes_albums
            else:
                rate_limit.wait(cancelled)
                url = musicbrainz_search_url(text)
                parse = parse_musicbrainz_releases
            candidates = parse(fetch(url, _SEARCH_RESPONSE_LIMIT, _JSON, checkpoint))
        except ArtworkSearchError:
            failed.append(source)
            continue
        for candidate in candidates:
            result = _download(candidate, fetch, checkpoint)
            if result is not None:
                found(result)
    return tuple(failed)


def _download(
    candidate: ArtworkCandidate,
    fetch: ArtworkFetch,
    checkpoint: Callable[[], None],
) -> ArtworkSearchResult | None:
    for url in candidate.image_urls:
        checkpoint()
        try:
            payload = fetch(url, MAX_IMAGE_BYTES, _IMAGES, checkpoint)
            width, height, thumbnail = inspect_artwork_bytes(payload)
        except ArtworkSearchError:
            continue
        return ArtworkSearchResult(
            candidate.source,
            candidate.title,
            candidate.artist,
            width,
            height,
            payload,
            thumbnail,
        )
    return None


def _validate_dimensions(width: int, height: int) -> None:
    if not (
        0 < width <= _MAX_DIMENSION
        and 0 < height <= _MAX_DIMENSION
        and width * height <= _MAX_PIXEL_AREA
    ):
        raise ArtworkSearchError("The artwork download has unsafe dimensions.")


def _rows(payload: bytes, key: str) -> tuple[Mapping[str, object], ...]:
    try:
        document: object = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ArtworkSearchError("The catalog returned an unreadable response.") from (
            error
        )
    rows = _mapping(document).get(key)
    if not isinstance(rows, list):
        raise ArtworkSearchError("The catalog response is malformed.")
    return tuple(_mapping(row) for row in rows)


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _text(value: object) -> str:
    return _raw(value).strip()


def _raw(value: object) -> str:
    return value if isinstance(value, str) else ""


class _Signals(QObject):
    found = Signal(int, object)
    completed = Signal(int, object)


class _SearchWork(QRunnable):
    def __init__(
        self,
        token: int,
        text: str,
        fetch: ArtworkFetch,
        rate_limit: MusicBrainzRateLimit,
    ) -> None:
        super().__init__()
        self.token = token
        self.text = text
        self.fetch = fetch
        self.rate_limit = rate_limit
        self.cancelled = Event()
        self.signals = _Signals()
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            self._run()
        finally:
            _IN_FLIGHT.discard(self)

    def _run(self) -> None:
        failed: tuple[ArtworkSearchSource, ...] = ()
        try:
            failed = search_artwork(
                self.text,
                found=lambda result: self.signals.found.emit(self.token, result),
                cancelled=self.cancelled,
                fetch=self.fetch,
                rate_limit=self.rate_limit,
            )
        except ArtworkSearchCancelledError:
            pass
        except Exception:
            logger.exception("Artwork search failed")
            failed = tuple(ArtworkSearchSource)
        self.signals.completed.emit(self.token, failed)


_IN_FLIGHT: set[_SearchWork] = set()


class ArtworkSearchController(QObject):
    """Run one cancellable artwork search at a time off the GUI thread."""

    busyChanged = Signal(bool)
    resultFound = Signal(object)
    finished = Signal(object)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        fetch: ArtworkFetch = http_fetch,
        rate_limit: MusicBrainzRateLimit = MUSICBRAINZ_RATE_LIMIT,
    ) -> None:
        super().__init__(parent)
        self._fetch = fetch
        self._rate_limit = rate_limit
        self._jobs: dict[int, _SearchWork] = {}
        self._token = 0
        self._closed = False
        self.busy = False

    def start(self, text: str) -> None:
        if self._closed:
            return
        self.cancel()
        self._token += 1
        job = _SearchWork(self._token, text, self._fetch, self._rate_limit)
        job.signals.found.connect(self._found, Qt.ConnectionType.QueuedConnection)
        job.signals.completed.connect(
            self._completed, Qt.ConnectionType.QueuedConnection
        )
        self._jobs[self._token] = job
        self.busy = True
        self.busyChanged.emit(True)
        _IN_FLIGHT.add(job)
        QThreadPool.globalInstance().start(job)

    def cancel(self) -> None:
        self._token += 1
        for job in self._jobs.values():
            job.cancelled.set()
        if self.busy:
            self.busy = False
            self.busyChanged.emit(False)

    @Slot(int, object)
    def _found(self, token: int, result: object) -> None:
        if not self._closed and token == self._token:
            self.resultFound.emit(result)

    @Slot(int, object)
    def _completed(self, token: int, failed: object) -> None:
        self._jobs.pop(token, None)
        if self._closed or token != self._token:
            return
        self.busy = False
        self.busyChanged.emit(False)
        self.finished.emit(failed)

    def shutdown(self) -> None:
        """Cancel without waiting; a blocked socket must not freeze the GUI.

        A cancelled job may finish its current request later. It runs on the
        shared pool, keeps itself alive in ``_IN_FLIGHT``, and its late signals
        are dropped by the closed flag and token, or by Qt when this controller
        is already deleted.
        """

        if self._closed:
            return
        self._closed = True
        self.cancel()
        self._jobs.clear()


__all__ = [
    "MAX_IMAGE_BYTES",
    "MUSICBRAINZ_RATE_LIMIT",
    "ArtworkCandidate",
    "ArtworkFetch",
    "ArtworkSearchCancelledError",
    "ArtworkSearchController",
    "ArtworkSearchError",
    "ArtworkSearchResult",
    "ArtworkSearchSource",
    "MusicBrainzRateLimit",
    "artwork_search_text",
    "artwork_url_allowed",
    "cover_art_archive_urls",
    "http_fetch",
    "inspect_artwork_bytes",
    "itunes_artwork_urls",
    "itunes_search_url",
    "musicbrainz_search_url",
    "parse_itunes_albums",
    "parse_musicbrainz_releases",
    "search_artwork",
]
