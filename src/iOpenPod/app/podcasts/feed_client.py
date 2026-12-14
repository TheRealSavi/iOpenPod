"""Bounded HTTP clients for podcast feeds and directory discovery."""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import time
from collections import Counter
from dataclasses import dataclass, replace
from http.client import HTTPException
from typing import TYPE_CHECKING, Protocol, cast
from urllib.parse import urlencode
from urllib.request import Request
from xml.etree import ElementTree

import feedparser  # type: ignore[import-untyped]
from PIL import Image, ImageOps, UnidentifiedImageError
from whenever import Instant

from iOpenPod.app.media.image_pixels import rgb_image
from iOpenPod.app.podcasts.artwork_image import open_podcast_image
from iOpenPod.app.podcasts.errors import PodcastFeedError
from iOpenPod.app.podcasts.feed_extensions import (
    EpisodeExtensions,
    description_links,
    episode_extensions,
    publisher_url,
)
from iOpenPod.app.podcasts.http_client import open_podcast_request
from iOpenPod.app.podcasts.identity import (
    episode_identity,
    guid_episode_identity,
    normalize_feed_url,
)
from iOpenPod.app.podcasts.models import (
    PodcastArtworkImage,
    PodcastArtworkRequest,
    PodcastEpisode,
    PodcastEpisodeType,
    PodcastSearchResult,
    PodcastShowType,
    PodcastSubscription,
    SubscriptionSource,
)
from iPodDB.library import ContentAdvisory

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from iOpenPod.app.podcasts.credentials import PodcastAccess, PodcastCredentials

_USER_AGENT = "iOpenPod/2 Podcast Browser"
_FEED_LIMIT = 16 * 1024 * 1024
_SEARCH_LIMIT = 2 * 1024 * 1024
_ARTWORK_LIMIT = 32 * 1024 * 1024
_ARTWORK_PIXEL_LIMIT = 40_000_000
_ARTWORK_TARGET_LIMIT = 1200
_TIMEOUT_SECONDS = 20
_REQUEST_DEADLINE_SECONDS = 60
_READ_CHUNK_BYTES = 64 * 1024
_DIRECTORY_URL = "https://itunes.apple.com/search"
_MEDIA_EXTENSIONS = (
    ".aac",
    ".aiff",
    ".flac",
    ".m4a",
    ".m4v",
    ".mp3",
    ".mp4",
    ".ogg",
    ".opus",
    ".wav",
    ".webm",
)


class PodcastFeedClient(Protocol):
    def fetch(
        self, feed_url: str, *, credentials: PodcastCredentials | None = None
    ) -> PodcastSubscription: ...


class PodcastDirectoryClient(Protocol):
    def search(self, query: str) -> tuple[PodcastSearchResult, ...]: ...


class PodcastArtworkLoader(Protocol):
    def load_artwork(
        self, request: PodcastArtworkRequest
    ) -> PodcastArtworkImage | None: ...


class _FeedparserApi(Protocol):
    def parse(
        self,
        url_file_stream_or_string: object,
        *,
        response_headers: Mapping[str, str],
    ) -> object: ...


_FEEDPARSER = cast("_FeedparserApi", feedparser)


@dataclass(frozen=True, slots=True)
class FeedparserPodcastClient:
    """Fetch and normalize varied RSS/Atom feeds behind one typed interface."""

    timeout_seconds: int = _TIMEOUT_SECONDS
    access: PodcastAccess | None = None

    def fetch(
        self, feed_url: str, *, credentials: PodcastCredentials | None = None
    ) -> PodcastSubscription:
        normalized = normalize_feed_url(feed_url)
        if not normalized:
            raise PodcastFeedError("Enter a valid HTTP or HTTPS podcast feed URL")
        payload, final_url = request_podcast_bytes(
            normalized,
            limit=_FEED_LIMIT,
            timeout_seconds=self.timeout_seconds,
            accept="application/rss+xml, application/atom+xml, application/xml, text/xml",
            feed_url=normalized,
            access=self.access,
            credentials=credentials,
        )
        parsed = _mapping(
            _FEEDPARSER.parse(
                io.BytesIO(payload),
                response_headers={"content-location": final_url},
            )
        )
        entries = _sequence(parsed.get("entries", ()))
        if parsed.get("bozo") and not entries:
            raise PodcastFeedError("The podcast feed could not be parsed.")
        feed = _mapping(parsed.get("feed", {}))
        title = _text(feed.get("title")) or "Unknown Podcast"
        author = _text(feed.get("author")) or _text(feed.get("itunes_author"))
        feed_advisory, episode_advisories = _explicit_metadata(payload)
        extensions = episode_extensions(payload, final_url)
        episodes = tuple(
            episode
            for raw in entries
            if (
                episode := _episode(
                    _mapping(raw),
                    advisory=_first_advisory(
                        feed_advisory, _content_advisory(feed.get("itunes_explicit"))
                    ),
                    explicit_metadata=episode_advisories,
                    extensions=extensions,
                    base_url=final_url,
                )
            )
            is not None
        )
        if not episodes:
            raise PodcastFeedError(
                "The feed does not contain playable podcast episodes"
            )
        from iOpenPod.app.podcasts.identity import subscription_identity

        return PodcastSubscription(
            subscription_identity(normalized, title, author),
            normalized,
            title,
            SubscriptionSource.USER,
            author=author,
            description=_plain_text(
                _text(feed.get("subtitle")) or _text(feed.get("summary"))
            ),
            artwork_url=publisher_url(_artwork_url(feed), final_url),
            category=_category(feed),
            categories=_categories(feed),
            copyright=_plain_text(_text(feed.get("rights"))),
            website_url=_website_url(feed, final_url),
            show_type=_show_type(_text(feed.get("itunes_type"))),
            language=_text(feed.get("language")),
            last_refreshed=Instant.now().timestamp(),
            episodes=tuple(
                sorted(
                    _disambiguate_enclosures(episodes),
                    key=lambda item: (-item.published_at, item.episode_id),
                )
            ),
        )


def _disambiguate_enclosures(
    episodes: tuple[PodcastEpisode, ...],
) -> tuple[PodcastEpisode, ...]:
    enclosure_counts = Counter(episode.episode_id for episode in episodes)
    if len(enclosure_counts) == len(episodes):
        return episodes

    guid_counts = Counter(episode.guid for episode in episodes if episode.guid)
    resolved: list[PodcastEpisode] = []
    for episode in episodes:
        if enclosure_counts[episode.episode_id] > 1:
            if guid_counts[episode.guid] != 1:
                # A genuinely ambiguous refresh cannot authorize retention changes.
                raise PodcastFeedError(
                    "The podcast feed repeats Episode IDs: multiple entries share "
                    "the same media URL."
                )
            episode = replace(episode, episode_id=guid_episode_identity(episode.guid))
        resolved.append(episode)
    return tuple(resolved)


@dataclass(frozen=True, slots=True)
class ApplePodcastDirectoryClient:
    """Read text and feed links without retaining Apple's promotional artwork."""

    country: str = "US"
    result_limit: int = 25
    timeout_seconds: int = _TIMEOUT_SECONDS

    def search(self, query: str) -> tuple[PodcastSearchResult, ...]:
        term = query.strip()
        if not term:
            return ()
        parameters = urlencode(
            {
                "term": term,
                "media": "podcast",
                "entity": "podcast",
                "country": self.country.upper(),
                "limit": max(1, min(50, self.result_limit)),
            }
        )
        payload, _ = request_podcast_bytes(
            f"{_DIRECTORY_URL}?{parameters}",
            limit=_SEARCH_LIMIT,
            timeout_seconds=self.timeout_seconds,
            accept="application/json",
        )
        try:
            document: object = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise PodcastFeedError(
                "The podcast directory returned an unreadable response"
            ) from error
        root = _mapping(document)
        rows = _required_sequence(
            root.get("results", ()),
            "The podcast directory response is malformed",
        )
        results: list[PodcastSearchResult] = []
        for value in rows:
            row = _mapping(value)
            feed_url = normalize_feed_url(_text(row.get("feedUrl")))
            title = _text(row.get("collectionName"))
            if not feed_url or not title:
                continue
            count = row.get("trackCount", 0)
            results.append(
                PodcastSearchResult(
                    title,
                    _text(row.get("artistName")),
                    feed_url,
                    category=_text(row.get("primaryGenreName")),
                    episode_count=(
                        count
                        if isinstance(count, int)
                        and not isinstance(count, bool)
                        and count >= 0
                        else 0
                    ),
                )
            )
        return tuple(results)


@dataclass(frozen=True, slots=True)
class HttpPodcastArtworkLoader:
    """Fetch and safely normalize Podcast cover art for GUI presentation."""

    timeout_seconds: int = _TIMEOUT_SECONDS
    checkpoint: Callable[[], None] | None = None
    access: PodcastAccess | None = None

    def load_artwork(
        self,
        request: PodcastArtworkRequest,
    ) -> PodcastArtworkImage | None:
        normalized = normalize_feed_url(request.source_url)
        if not normalized:
            return None
        payload, _final_url = request_podcast_bytes(
            normalized,
            limit=_ARTWORK_LIMIT,
            timeout_seconds=self.timeout_seconds,
            accept="image/avif, image/webp, image/png, image/jpeg, image/*",
            checkpoint=self.checkpoint,
            feed_url=request.feed_url,
            access=self.access,
        )
        target_px = min(request.target_px, _ARTWORK_TARGET_LIMIT)
        try:
            with open_podcast_image(
                payload,
                target_px,
                pixel_limit=_ARTWORK_PIXEL_LIMIT,
                checkpoint=self.checkpoint,
            ) as opened:
                width, height = opened.size
                if width <= 0 or height <= 0 or width * height > _ARTWORK_PIXEL_LIMIT:
                    raise PodcastFeedError("The Podcast artwork dimensions are unsafe")
                oriented = ImageOps.exif_transpose(opened)
                pixels = rgb_image(oriented)
                if request.preserve_aspect:
                    pixels.thumbnail((target_px, target_px), Image.Resampling.LANCZOS)
                else:
                    pixels = ImageOps.fit(
                        pixels, (target_px, target_px), method=Image.Resampling.LANCZOS
                    )
                width, height = pixels.size
                rgb888 = pixels.tobytes()
        except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as error:
            raise PodcastFeedError(
                "The Podcast artwork could not be decoded"
            ) from error
        digest = hashlib.sha256(payload).hexdigest()
        return PodcastArtworkImage(
            cache_key=f"{digest}/{target_px}/{request.preserve_aspect}",
            source_url=request.source_url,
            width=width,
            height=height,
            rgb888=rgb888,
        )


def request_podcast_bytes(
    url: str,
    *,
    limit: int,
    timeout_seconds: int,
    accept: str,
    checkpoint: Callable[[], None] | None = None,
    feed_url: str = "",
    access: PodcastAccess | None = None,
    credentials: PodcastCredentials | None = None,
    user_agent: str = _USER_AGENT,
    allow_url: Callable[[str], bool] | None = None,
) -> tuple[bytes, str]:
    """Fetch a bounded Podcast resource and return its bytes and final HTTP(S) URL."""
    deadline = time.monotonic() + _REQUEST_DEADLINE_SECONDS

    def check() -> None:
        if checkpoint is not None:
            checkpoint()
        if time.monotonic() >= deadline:
            raise PodcastFeedError("The podcast request exceeded its download deadline")

    request = Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": accept,
            "Accept-Encoding": "identity",
        },
    )
    try:
        check()
        with open_podcast_request(
            request,
            timeout=timeout_seconds,
            feed_url=feed_url,
            access=access,
            credentials=credentials,
            allow_url=allow_url,
        ) as response:
            check()
            final_url = normalize_feed_url(response.url)
            if not final_url:
                raise PodcastFeedError("The request redirected outside HTTP or HTTPS")
            length = response.headers.get("Content-Length")
            if length and length.isascii() and length.isdigit() and int(length) > limit:
                raise PodcastFeedError("The response is larger than iOpenPod accepts")
            # HTTPResponse.read can wait for the whole requested amount while
            # a server trickles bytes. read1 returns after one underlying read,
            # making cancellation and the total deadline observable between chunks.
            read = cast(
                "Callable[[int], bytes]", getattr(response, "read1", response.read)
            )
            captured = bytearray()
            while len(captured) <= limit:
                check()
                chunk = read(min(_READ_CHUNK_BYTES, limit + 1 - len(captured)))
                check()
                if not chunk:
                    break
                captured.extend(chunk)
            payload = bytes(captured)
    except (TimeoutError, OSError, HTTPException):
        raise PodcastFeedError(
            "The podcast response could not be read. Try again."
        ) from None
    if len(payload) > limit:
        raise PodcastFeedError("The response is larger than iOpenPod accepts")
    if not payload:
        raise PodcastFeedError("The podcast request returned an empty response")
    return payload, final_url


def _episode(
    entry: Mapping[str, object],
    *,
    advisory: ContentAdvisory = ContentAdvisory.UNSPECIFIED,
    explicit_metadata: Mapping[str, ContentAdvisory] | None = None,
    extensions: Mapping[str, EpisodeExtensions] | None = None,
    base_url: str = "",
) -> PodcastEpisode | None:
    enclosure_url = ""
    size_bytes = 0
    for name in ("enclosures", "links"):
        for value in _sequence(entry.get(name, ())):
            link = _mapping(value)
            relation = _text(link.get("rel"))
            if name == "links" and relation != "enclosure":
                continue
            candidate = normalize_feed_url(_text(link.get("href")))
            mime = _text(link.get("type")).casefold()
            if not candidate or not (
                mime.startswith(("audio/", "video/"))
                or candidate.split("?", 1)[0].casefold().endswith(_MEDIA_EXTENSIONS)
            ):
                continue
            enclosure_url = candidate
            size_bytes = _nonnegative_integer(link.get("length"))
            break
        if enclosure_url:
            break
    if not enclosure_url:
        return None

    published_at = 0
    published = entry.get("published_parsed") or (
        entry.get("updated_parsed") if "updated_parsed" in entry else None
    )
    if isinstance(published, time.struct_time):
        try:
            # feedparser supplies UTC civil fields. Keep its external struct_time
            # at this adapter boundary; zero means unknown, not every pre-1970
            # release. Malformed feed dates remain optional metadata (ADR-0240).
            published_at = Instant.from_utc(*published[:6]).timestamp()
        except (OverflowError, ValueError):
            published_at = 0
    title = _text(entry.get("title")) or "Untitled Episode"
    guid = _text(entry.get("id"))
    episode_number = _positive_integer(entry.get("itunes_episode"))
    season_number = _positive_integer(entry.get("itunes_season"))
    explicit = (explicit_metadata or {}).get(guid) or (explicit_metadata or {}).get(
        enclosure_url
    )
    extension = (
        (extensions or {}).get(guid)
        or (extensions or {}).get(enclosure_url)
        or EpisodeExtensions()
    )
    raw_description = _text(entry.get("summary")) or _text(entry.get("subtitle"))
    website = _website_url(entry, base_url)
    link_text = "\n".join(
        (
            raw_description,
            *(
                _text(_mapping(value).get("value"))
                for value in _sequence(entry.get("content", ()))
            ),
        )
    )
    return PodcastEpisode(
        episode_identity(
            enclosure_url=enclosure_url,
            guid=guid,
            title=title,
            published_at=published_at,
            episode_number=episode_number,
            season_number=season_number,
        ),
        guid=guid,
        title=title,
        description=_plain_text(
            _text(entry.get("summary")) or _text(entry.get("subtitle"))
        ),
        subtitle=_plain_text(_text(entry.get("subtitle")))
        or _plain_text(_text(entry.get("summary")))[:255],
        content_advisory=_first_advisory(
            explicit or ContentAdvisory.UNSPECIFIED,
            _content_advisory(entry.get("itunes_explicit")),
            advisory,
        ),
        enclosure_url=enclosure_url,
        published_at=published_at,
        duration_seconds=_duration(_text(entry.get("itunes_duration"))),
        size_bytes=size_bytes,
        episode_number=episode_number,
        season_number=season_number,
        author=_plain_text(extension.author),
        episode_type=_episode_type(_text(entry.get("itunes_episodetype"))),
        website_url=website,
        links=description_links(link_text, website, base_url),
        artwork_url=publisher_url(_artwork_url(entry), base_url),
        chapter_images=extension.chapter_images,
        chapter_document_url=extension.chapter_document_url,
    )


def _website_url(value: Mapping[str, object], base_url: str) -> str:
    for link in _sequence(value.get("links", ())):
        row = _mapping(link)
        if _text(row.get("rel")) == "alternate":
            url = publisher_url(_text(row.get("href")), base_url)
            if url:
                return url
    return ""


def _show_type(value: str) -> PodcastShowType:
    try:
        return PodcastShowType(value.casefold())
    except ValueError:
        return PodcastShowType.UNSPECIFIED


def _episode_type(value: str) -> PodcastEpisodeType:
    try:
        return PodcastEpisodeType(value.casefold())
    except ValueError:
        return PodcastEpisodeType.UNSPECIFIED


def _artwork_url(feed: Mapping[str, object]) -> str:
    for name in ("image", "itunes_image"):
        image = _mapping(feed.get(name))
        url = _text(image.get("href")) or _text(image.get("url"))
        if url:
            return url
    return ""


def _explicit_metadata(
    payload: bytes,
) -> tuple[ContentAdvisory, dict[str, ContentAdvisory]]:
    """Retain modern true/false values that feedparser reduces to None.

    Only direct namespace-qualified advisories are read. Conflicting duplicate
    episode identities cannot override the feed's declaration.
    """
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError:
        return ContentAdvisory.UNSPECIFIED, {}
    channel = root.find("channel")
    if channel is None:
        channel = root
    explicit_tag = "{http://www.itunes.com/dtds/podcast-1.0.dtd}explicit"
    feed_advisory = _content_advisory(channel.findtext(explicit_tag))
    values: dict[str, ContentAdvisory] = {}
    conflicts: set[str] = set()
    for entry in channel:
        if entry.tag not in ("item", "{http://www.w3.org/2005/Atom}entry"):
            continue
        value = _content_advisory(entry.findtext(explicit_tag))
        if value is ContentAdvisory.UNSPECIFIED:
            continue
        identities = [
            entry.findtext("guid", ""),
            entry.findtext("{http://www.w3.org/2005/Atom}id", ""),
        ]
        identities.extend(child.get("url", "") for child in entry.findall("enclosure"))
        identities.extend(
            child.get("href", "")
            for child in entry.findall("{http://www.w3.org/2005/Atom}link")
            if child.get("rel") == "enclosure"
        )
        for identity in (text.strip() for text in identities if text.strip()):
            if identity in values and values[identity] != value:
                conflicts.add(identity)
            values[identity] = value
    return feed_advisory, {
        key: value for key, value in values.items() if key not in conflicts
    }


def _first_advisory(*values: ContentAdvisory) -> ContentAdvisory:
    return next(
        (value for value in values if value is not ContentAdvisory.UNSPECIFIED),
        ContentAdvisory.UNSPECIFIED,
    )


def _content_advisory(value: object) -> ContentAdvisory:
    if value is True or str(value).strip().casefold() in ("yes", "true", "explicit"):
        return ContentAdvisory.EXPLICIT
    if value is False or str(value).strip().casefold() in ("no", "false", "clean"):
        return ContentAdvisory.CLEAN
    return ContentAdvisory.UNSPECIFIED


def _category(feed: Mapping[str, object]) -> str:
    return next(iter(_categories(feed)), "")


def _categories(feed: Mapping[str, object]) -> tuple[str, ...]:
    categories: dict[str, None] = {}
    for value in _sequence(feed.get("tags", ())):
        tag = _mapping(value)
        if term := _text(tag.get("term")):
            categories.setdefault(term, None)
            if len(categories) >= 100:
                break
    return tuple(categories)


def _duration(value: str) -> int:
    if value.isascii() and value.isdigit():
        return int(value)
    parts = value.split(":")
    if len(parts) not in {2, 3} or any(not part.isdigit() for part in parts):
        return 0
    numbers = tuple(int(part) for part in parts)
    if len(numbers) == 2:
        return numbers[0] * 60 + numbers[1]
    return numbers[0] * 3600 + numbers[1] * 60 + numbers[2]


def _positive_integer(value: object) -> int | None:
    result = _nonnegative_integer(value)
    return result if result > 0 else None


def _nonnegative_integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        return 0


def _mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, dict):
        return {}
    mapping = cast("dict[object, object]", value)
    if any(not isinstance(key, str) for key in mapping):
        return {}
    return cast("Mapping[str, object]", mapping)


def _sequence(value: object) -> Sequence[object]:
    return cast("Sequence[object]", value) if isinstance(value, list) else ()


def _required_sequence(value: object, message: str) -> Sequence[object]:
    if not isinstance(value, list):
        raise PodcastFeedError(message)
    return cast("Sequence[object]", value)


def _text(value: object) -> str:
    return str(value).strip() if isinstance(value, str) else ""


def _plain_text(value: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", value)).split())


__all__ = [
    "ApplePodcastDirectoryClient",
    "FeedparserPodcastClient",
    "HttpPodcastArtworkLoader",
    "PodcastArtworkLoader",
    "PodcastDirectoryClient",
    "PodcastFeedClient",
    "PodcastFeedError",
    "request_podcast_bytes",
]
