"""Optional, offline-safe online metadata enrichment for NetEase Cloud Music (.ncm) tracks."""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import mutagen.id3 as id3_frames
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover

if TYPE_CHECKING:
    from pathlib import Path

    from iOpenPod.app.plugins.models import PluginTrackMetadata

logger = logging.getLogger(__name__)

_MP4: Any = MP4
_MP4_COVER: Any = MP4Cover
_ID3: Any = ID3
_ID3_FRAMES: Any = id3_frames
_FLAC: Any = FLAC
_PICTURE: Any = Picture

HttpFetcher = Callable[[str, float, int], bytes]

_DEFAULT_TIMEOUT_SECONDS = 5.0
_MAX_API_BYTES = 256 * 1024
_MAX_COVER_BYTES = 5 * 1024 * 1024
_USER_AGENT = "iOpenPod/2.0 (+https://github.com/TheRealSavi/iOpenPod)"
_LRC_TIMESTAMP_RE = re.compile(r"\[(?:\d{1,3}:\d{2}(?:\.\d{1,3})?)\]")
_LRC_META_TAG_RE = re.compile(r"^\[(?:ti|ar|al|by|offset|re|ve):.*\]$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class OnlineEnrichmentData:
    """Optional missing metadata fetched from online sources for one track."""

    lyrics: str = ""
    year: int = 0
    track_number: int = 0
    total_tracks: int = 0
    disc_number: int = 0
    total_discs: int = 0
    album_artist: str = ""
    cover_data: bytes | None = None
    cover_mime: str = ""

    @property
    def is_empty(self) -> bool:
        return not (
            self.lyrics
            or self.year
            or self.track_number
            or self.total_tracks
            or self.disc_number
            or self.total_discs
            or self.album_artist
            or self.cover_data
        )


def is_valid_http_url(url: str) -> bool:
    """Return true only for syntactically valid http(s) URLs with a hostname."""
    if not url or len(url) > 2048:
        return False
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def detect_image_mime(data: bytes) -> str:
    """Return the MIME type for validated JPEG or PNG image bytes, or empty string."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return ""


def default_http_fetch(url: str, timeout: float, max_bytes: int) -> bytes:
    """Fetch a bounded HTTP(S) payload without raising outside caller control."""
    if not is_valid_http_url(url):
        raise ValueError(f"Unsupported URL scheme or host: {url!r}")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json, image/jpeg, image/png, */*;q=0.5",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        content_length = response.headers.get("Content-Length")
        if content_length is not None:
            try:
                if int(content_length) > max_bytes:
                    raise ValueError(
                        f"Response exceeds maximum allowed size ({max_bytes} bytes)"
                    )
            except ValueError as error:
                if "maximum allowed size" in str(error):
                    raise
        chunk = response.read(max_bytes + 1)
        if len(chunk) > max_bytes:
            raise ValueError(
                f"Response exceeded maximum allowed size ({max_bytes} bytes)"
            )
        return bytes(chunk)


def strip_lrc_timestamps(raw_lrc: str) -> str:
    """Convert synced LRC text into clean unsynchronized lyrics."""
    lines: list[str] = []
    for raw_line in raw_lrc.splitlines():
        trimmed = raw_line.strip()
        if not trimmed or _LRC_META_TAG_RE.match(trimmed):
            continue
        cleaned = _LRC_TIMESTAMP_RE.sub("", trimmed).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines).strip()


def _parse_year_from_publish_time(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if value <= 0:
        return 0
    try:
        dt = datetime.fromtimestamp(float(value) / 1000.0, tz=UTC)
    except (OSError, OverflowError, ValueError):
        return 0
    return dt.year if 1900 <= dt.year <= 2100 else 0


def _parse_positive_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, str):
        digits = value.strip()
        if digits.isdigit():
            parsed = int(digits)
            return parsed if parsed > 0 else 0
    return 0


def _fetch_json(
    url: str,
    *,
    fetch_url: HttpFetcher,
    timeout: float,
) -> dict[str, object] | None:
    try:
        payload = fetch_url(url, timeout, _MAX_API_BYTES)
        decoded = json.loads(payload.decode("utf-8"))
    except Exception as error:  # noqa: BLE001
        logger.warning("Online enrichment request failed for %s: %s", url, error)
        return None
    if not isinstance(decoded, dict):
        return None
    return cast("dict[str, object]", decoded)


def _fetch_musicbrainz_fallback(
    title: str,
    artist: str,
    *,
    fetch_url: HttpFetcher,
    timeout: float,
) -> tuple[int, int, int, str]:
    """Return (year, track_number, total_tracks, album_artist) from MusicBrainz."""
    if not title or not artist:
        return 0, 0, 0, ""
    query = urllib.parse.quote(f'recording:"{title}" AND artist:"{artist}"')
    url = f"https://musicbrainz.org/ws/2/recording/?query={query}&fmt=json&limit=1"
    payload = _fetch_json(url, fetch_url=fetch_url, timeout=timeout)
    if not payload:
        return 0, 0, 0, ""
    recordings = payload.get("recordings")
    if not isinstance(recordings, list) or not recordings:
        return 0, 0, 0, ""
    first = recordings[0]
    if not isinstance(first, dict):
        return 0, 0, 0, ""

    year = 0
    track_number = 0
    total_tracks = 0
    album_artist = ""

    first_release_date = first.get("first-release-date")
    if isinstance(first_release_date, str) and len(first_release_date) >= 4:
        year = _parse_positive_int(first_release_date[:4])

    releases = first.get("releases")
    if isinstance(releases, list) and releases and isinstance(releases[0], dict):
        release = releases[0]
        if not year:
            release_date = release.get("date")
            if isinstance(release_date, str) and len(release_date) >= 4:
                year = _parse_positive_int(release_date[:4])
        media = release.get("media")
        if isinstance(media, list) and media and isinstance(media[0], dict):
            medium = media[0]
            total_tracks = _parse_positive_int(medium.get("track-count"))
            tracks = medium.get("track")
            if isinstance(tracks, list) and tracks and isinstance(tracks[0], dict):
                track_number = _parse_positive_int(tracks[0].get("number"))
        credits_list = release.get("artist-credit")
        if isinstance(credits_list, list):
            names = [
                entry["name"].strip()
                for entry in credits_list
                if isinstance(entry, dict)
                and isinstance(entry.get("name"), str)
                and entry["name"].strip()
            ]
            album_artist = ", ".join(names)

    return year, track_number, total_tracks, album_artist


def fetch_netease_online_enrichment(
    metadata: PluginTrackMetadata,
    *,
    need_cover: bool,
    fetch_url: HttpFetcher = default_http_fetch,
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
) -> OnlineEnrichmentData:
    """Fetch missing cover art, lyrics, and tags for a NetEase track safely."""
    year = 0
    track_number = 0
    total_tracks = 0
    disc_number = 0
    total_discs = 0
    album_artist = ""
    lyrics = ""
    cover_url = metadata.cover_url if is_valid_http_url(metadata.cover_url) else ""

    music_id = metadata.external_track_id.strip()
    if music_id.isdigit():
        detail_url = (
            f"https://music.163.com/api/song/detail/?id={music_id}&ids=[{music_id}]"
        )
        detail = _fetch_json(detail_url, fetch_url=fetch_url, timeout=timeout)
        songs = detail.get("songs") if detail else None
        if isinstance(songs, list) and songs and isinstance(songs[0], dict):
            song = songs[0]
            track_number = _parse_positive_int(song.get("no"))
            disc_number = _parse_positive_int(song.get("cd"))
            album = song.get("album")
            if isinstance(album, dict):
                year = _parse_year_from_publish_time(album.get("publishTime"))
                total_tracks = _parse_positive_int(album.get("size"))
                if not cover_url:
                    candidate_pic = album.get("picUrl")
                    if isinstance(candidate_pic, str) and is_valid_http_url(
                        candidate_pic
                    ):
                        cover_url = candidate_pic
                album_artists = album.get("artists")
                if isinstance(album_artists, list):
                    names = [
                        entry["name"].strip()
                        for entry in album_artists
                        if isinstance(entry, dict)
                        and isinstance(entry.get("name"), str)
                        and entry["name"].strip()
                    ]
                    album_artist = ", ".join(names)

        lyric_url = f"https://music.163.com/api/song/lyric?id={music_id}&lv=1&tv=-1"
        lyric_payload = _fetch_json(lyric_url, fetch_url=fetch_url, timeout=timeout)
        lrc = lyric_payload.get("lrc") if lyric_payload else None
        if isinstance(lrc, dict) and isinstance(lrc.get("lyric"), str):
            lyrics = strip_lrc_timestamps(lrc["lyric"])

    if not (year and track_number and album_artist) and metadata.title and metadata.artist:
        mb_year, mb_track, mb_total, mb_album_artist = _fetch_musicbrainz_fallback(
            metadata.title,
            metadata.artist,
            fetch_url=fetch_url,
            timeout=timeout,
        )
        year = year or mb_year
        track_number = track_number or mb_track
        total_tracks = total_tracks or mb_total
        album_artist = album_artist or mb_album_artist

    cover_data: bytes | None = None
    cover_mime = ""
    if need_cover and cover_url:
        try:
            raw_image = fetch_url(cover_url, timeout, _MAX_COVER_BYTES)
            detected_mime = detect_image_mime(raw_image)
            if detected_mime:
                cover_data = raw_image
                cover_mime = detected_mime
            else:
                logger.warning(
                    "Ignored online cover art from %s: unsupported image format",
                    cover_url,
                )
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "Online cover art download failed for %s: %s",
                cover_url,
                error,
            )

    return OnlineEnrichmentData(
        lyrics=lyrics,
        year=year,
        track_number=track_number,
        total_tracks=total_tracks,
        disc_number=disc_number,
        total_discs=total_discs,
        album_artist=album_artist,
        cover_data=cover_data,
        cover_mime=cover_mime,
    )


def audio_file_has_embedded_cover(path: Path) -> bool:
    """Return true when the prepared audio file already contains embedded artwork."""
    suffix = path.suffix.casefold()
    try:
        if suffix in {".m4a", ".mp4", ".m4b", ".m4v", ".aac"}:
            mp4 = _MP4(path)
            return bool(mp4.tags and mp4.tags.get("covr"))
        if suffix == ".mp3":
            try:
                id3 = _ID3(path)
            except ID3NoHeaderError:
                return False
            return bool(id3.getall("APIC"))
        if suffix == ".flac":
            flac = _FLAC(path)
            return bool(flac.pictures)
    except Exception as error:
        logger.warning("Could not inspect embedded cover in %s: %s", path, error)
    return False


def apply_enrichment_to_audio_file(
    path: Path,
    enrichment: OnlineEnrichmentData,
) -> bool:
    """Write only missing tags, lyrics, and cover art into a prepared audio file."""
    if enrichment.is_empty:
        return False
    suffix = path.suffix.casefold()
    try:
        if suffix in {".m4a", ".mp4", ".m4b"}:
            return _apply_mp4(path, enrichment)
        if suffix == ".mp3":
            return _apply_mp3(path, enrichment)
        if suffix == ".flac":
            return _apply_flac(path, enrichment)
    except Exception as error:
        logger.warning("Could not write enriched tags to %s: %s", path, error)
    return False


def _apply_mp4(path: Path, enrichment: OnlineEnrichmentData) -> bool:
    audio = _MP4(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    assert tags is not None
    changed = False

    if enrichment.lyrics and not _has_text_tag(tags.get("\xa9lyr")):
        tags["\xa9lyr"] = [enrichment.lyrics]
        changed = True
    if enrichment.year and not _has_text_tag(tags.get("\xa9day")):
        tags["\xa9day"] = [str(enrichment.year)]
        changed = True
    if enrichment.album_artist and not _has_text_tag(tags.get("aART")):
        tags["aART"] = [enrichment.album_artist]
        changed = True
    if enrichment.track_number and not _has_pair_tag(tags.get("trkn")):
        tags["trkn"] = [(enrichment.track_number, enrichment.total_tracks)]
        changed = True
    if enrichment.disc_number and not _has_pair_tag(tags.get("disk")):
        tags["disk"] = [(enrichment.disc_number, enrichment.total_discs)]
        changed = True
    if enrichment.cover_data and not tags.get("covr"):
        image_format = (
            _MP4_COVER.FORMAT_PNG
            if enrichment.cover_mime == "image/png"
            else _MP4_COVER.FORMAT_JPEG
        )
        tags["covr"] = [_MP4_COVER(enrichment.cover_data, imageformat=image_format)]
        changed = True

    if changed:
        audio.save()
    return changed


def _apply_mp3(path: Path, enrichment: OnlineEnrichmentData) -> bool:
    try:
        tags = _ID3(path)
    except ID3NoHeaderError:
        tags = _ID3()
    changed = False

    if enrichment.lyrics and not tags.getall("USLT"):
        tags.add(
            _ID3_FRAMES.USLT(encoding=3, lang="eng", desc="", text=enrichment.lyrics)
        )
        changed = True
    if enrichment.year and not tags.getall("TDRC") and not tags.getall("TYER"):
        tags.add(_ID3_FRAMES.TDRC(encoding=3, text=[str(enrichment.year)]))
        changed = True
    if enrichment.album_artist and not tags.getall("TPE2"):
        tags.add(_ID3_FRAMES.TPE2(encoding=3, text=[enrichment.album_artist]))
        changed = True
    if enrichment.track_number and not tags.getall("TRCK"):
        text = (
            f"{enrichment.track_number}/{enrichment.total_tracks}"
            if enrichment.total_tracks
            else str(enrichment.track_number)
        )
        tags.add(_ID3_FRAMES.TRCK(encoding=3, text=[text]))
        changed = True
    if enrichment.disc_number and not tags.getall("TPOS"):
        text = (
            f"{enrichment.disc_number}/{enrichment.total_discs}"
            if enrichment.total_discs
            else str(enrichment.disc_number)
        )
        tags.add(_ID3_FRAMES.TPOS(encoding=3, text=[text]))
        changed = True
    if enrichment.cover_data and not tags.getall("APIC"):
        tags.add(
            _ID3_FRAMES.APIC(
                encoding=3,
                mime=enrichment.cover_mime or "image/jpeg",
                type=3,
                desc="Cover",
                data=enrichment.cover_data,
            )
        )
        changed = True

    if changed:
        tags.save(path)
    return changed


def _apply_flac(path: Path, enrichment: OnlineEnrichmentData) -> bool:
    audio = _FLAC(path)
    changed = False

    if enrichment.lyrics and not _has_text_tag(audio.get("lyrics")):
        audio["lyrics"] = [enrichment.lyrics]
        changed = True
    if enrichment.year and not _has_text_tag(audio.get("date")):
        audio["date"] = [str(enrichment.year)]
        changed = True
    if enrichment.album_artist and not _has_text_tag(audio.get("albumartist")):
        audio["albumartist"] = [enrichment.album_artist]
        changed = True
    if enrichment.track_number and not _has_text_tag(audio.get("tracknumber")):
        audio["tracknumber"] = [str(enrichment.track_number)]
        changed = True
    if enrichment.total_tracks and not _has_text_tag(audio.get("tracktotal")):
        audio["tracktotal"] = [str(enrichment.total_tracks)]
        changed = True
    if enrichment.disc_number and not _has_text_tag(audio.get("discnumber")):
        audio["discnumber"] = [str(enrichment.disc_number)]
        changed = True
    if enrichment.total_discs and not _has_text_tag(audio.get("disctotal")):
        audio["disctotal"] = [str(enrichment.total_discs)]
        changed = True
    if enrichment.cover_data and not audio.pictures:
        picture = _PICTURE()
        picture.type = 3
        picture.mime = enrichment.cover_mime or "image/jpeg"
        picture.desc = "Cover"
        picture.data = enrichment.cover_data
        audio.add_picture(picture)
        changed = True

    if changed:
        audio.save()
    return changed


def _has_text_tag(value: object) -> bool:
    if isinstance(value, list):
        return any(isinstance(item, str) and bool(item.strip()) for item in value)
    if isinstance(value, str):
        return bool(value.strip())
    return False


def _has_pair_tag(value: object) -> bool:
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, tuple) and first and isinstance(first[0], int):
            return first[0] > 0
    return False
