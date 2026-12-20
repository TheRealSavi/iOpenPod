"""NetEase Cloud Music (.ncm) Host media-importer and converter plugin."""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import struct
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

from Crypto.Cipher import AES

from iOpenPod.app.plugins.models import (
    PluginFolderCandidate,
    PluginToolRequirement,
    PluginTrackMetadata,
    PreparedPluginInput,
)
from iOpenPod.app.plugins.netease_enrichment import (
    HttpFetcher,
    apply_enrichment_to_audio_file,
    audio_file_has_embedded_cover,
    default_http_fetch,
    fetch_netease_online_enrichment,
    is_valid_http_url,
)
from storage import HostPath
from storage.media_processing import MediaToolError, run_media_tool

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import BinaryIO

    from storage.media_processing import MediaToolFinder, MediaWorkspace

_NCM_MAGIC = b"CTENFDAM"
_NCM_META_KEY = bytes.fromhex("2331346C6A6B5F215C5D2630553C2728")
_NCM_META_PREFIX = b"163 key(Don't modify):"
_NCM_JSON_PREFIX = b"music:"
_MAX_KEY_BYTES = 64 * 1024
_MAX_META_BYTES = 4 * 1024 * 1024
_MAX_COVER_BYTES = 64 * 1024 * 1024
_NCMDUMP_TIMEOUT_SECONDS = 120.0


class NcmFormatError(ValueError):
    """Raised when an .ncm file header cannot be parsed safely."""


def _read_exact(stream: BinaryIO, count: int, label: str) -> bytes:
    data = stream.read(count)
    if len(data) != count:
        raise NcmFormatError(f"Unexpected end of file while reading NCM {label}")
    return data


def _read_u32_le(stream: BinaryIO, label: str) -> int:
    return cast("int", struct.unpack("<I", _read_exact(stream, 4, label))[0])


def _unpad_pkcs7(data: bytes) -> bytes:
    if not data or len(data) % 16 != 0:
        raise NcmFormatError("Invalid AES block length in NCM metadata")
    pad = data[-1]
    if pad < 1 or pad > 16 or data[-pad:] != bytes([pad]) * pad:
        raise NcmFormatError("Invalid PKCS#7 padding in NCM metadata")
    return data[:-pad]


def _decode_meta_json(raw_meta: bytes) -> dict[str, object]:
    xored = bytes(byte ^ 0x63 for byte in raw_meta)
    if not xored.startswith(_NCM_META_PREFIX):
        raise NcmFormatError("Missing NCM metadata prefix")
    encoded = xored[len(_NCM_META_PREFIX) :]
    try:
        encrypted = base64.b64decode(encoded, validate=True)
    except ValueError as error:
        raise NcmFormatError("Invalid base64 in NCM metadata") from error
    if not encrypted or len(encrypted) % 16 != 0:
        raise NcmFormatError("Invalid encrypted NCM metadata length")
    cipher = AES.new(_NCM_META_KEY, AES.MODE_ECB)
    decrypted = _unpad_pkcs7(cipher.decrypt(encrypted))
    if not decrypted.startswith(_NCM_JSON_PREFIX):
        raise NcmFormatError("Missing NCM music JSON prefix")
    try:
        parsed = json.loads(decrypted[len(_NCM_JSON_PREFIX) :].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise NcmFormatError("Invalid UTF-8 JSON in NCM metadata") from error
    if not isinstance(parsed, dict):
        raise NcmFormatError("NCM metadata payload must be a JSON object")
    return cast("dict[str, object]", parsed)


def parse_ncm_header(
    stream: BinaryIO,
    *,
    fallback_title: str,
    include_artwork: bool = True,
    checkpoint: Callable[[], None] | None = None,
) -> PluginTrackMetadata:
    """Parse NCM container metadata and optional embedded cover without decrypting audio."""
    if checkpoint is not None:
        checkpoint()
    magic = _read_exact(stream, len(_NCM_MAGIC), "magic header")
    if magic != _NCM_MAGIC:
        raise NcmFormatError("Not a valid NetEase Cloud Music (.ncm) file")
    _read_exact(stream, 2, "header gap")

    key_length = _read_u32_le(stream, "key length")
    if key_length > _MAX_KEY_BYTES:
        raise NcmFormatError("NCM key section exceeds safety limit")
    _read_exact(stream, key_length, "encrypted key")

    if checkpoint is not None:
        checkpoint()
    meta_length = _read_u32_le(stream, "metadata length")
    if meta_length > _MAX_META_BYTES:
        raise NcmFormatError("NCM metadata section exceeds safety limit")
    meta_fields: dict[str, object] = {}
    warning = ""
    if meta_length > 0:
        raw_meta = _read_exact(stream, meta_length, "metadata")
        try:
            meta_fields = _decode_meta_json(raw_meta)
        except NcmFormatError as error:
            warning = f"NCM metadata could not be decoded; basic file facts were retained: {error}"

    # CRC32 (4 bytes) + gap / image space header (5 bytes)
    _read_exact(stream, 9, "CRC and cover header")
    image_size = _read_u32_le(stream, "cover image length")
    if image_size > _MAX_COVER_BYTES:
        raise NcmFormatError("NCM cover image exceeds safety limit")
    embedded_artwork: bytes | None = None
    if image_size > 0:
        if include_artwork:
            if checkpoint is not None:
                checkpoint()
            embedded_artwork = _read_exact(stream, image_size, "cover image")
        else:
            stream.seek(image_size, 1)

    title = _string_field(meta_fields, "musicName") or fallback_title
    artist = _extract_artists(meta_fields.get("artist"))
    album = _string_field(meta_fields, "album")
    duration_ms = _int_field(meta_fields, "duration")
    raw_bitrate = _int_field(meta_fields, "bitrate")
    bitrate_kbps = round(raw_bitrate / 1000) if raw_bitrate >= 1000 else raw_bitrate
    format_hint = _string_field(meta_fields, "format").casefold()
    raw_music_id = _int_field(meta_fields, "musicId")
    external_track_id = str(raw_music_id) if raw_music_id > 0 else ""
    raw_album_pic = _string_field(meta_fields, "albumPic")
    cover_url = raw_album_pic if is_valid_http_url(raw_album_pic) else ""
    return PluginTrackMetadata(
        title=title,
        artist=artist,
        album=album,
        length_ms=max(0, duration_ms),
        bitrate_kbps=max(0, bitrate_kbps),
        format_hint=format_hint,
        embedded_artwork=embedded_artwork,
        external_track_id=external_track_id,
        cover_url=cover_url,
        warning=warning,
    )


def _string_field(fields: dict[str, object], key: str) -> str:
    value = fields.get(key)
    return value.strip() if isinstance(value, str) else ""


def _int_field(fields: dict[str, object], key: str) -> int:
    value = fields.get(key)
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return round(value)
    return 0


def _extract_artists(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, list):
        return ""
    names: list[str] = []
    for entry in cast("list[object]", value):
        if isinstance(entry, str) and entry.strip():
            names.append(entry.strip())
        elif isinstance(entry, list) and entry:
            first = cast("list[object]", entry)[0]
            if isinstance(first, str) and first.strip():
                names.append(first.strip())
    return ", ".join(names)


def _candidate_download_paths(home: Path, platform_name: str) -> tuple[Path, ...]:
    if platform_name == "darwin":
        return (
            home / "Music" / "网易云音乐",
            home / "Music" / "NeteaseMusic",
            home / "Downloads" / "CloudMusic",
        )
    if platform_name == "win32":
        return (
            home / "Music" / "CloudMusic",
            home / "Music" / "VipSongsDownload",
        )
    return (
        home / "Music" / "CloudMusic",
        home / "Music" / "网易云音乐",
        home / "Downloads" / "CloudMusic",
    )


class NeteaseNcmPlugin:
    """Import local NetEase Cloud Music (.ncm) downloads and decrypt on Sync."""

    plugin_id = "netease_ncm"
    display_name = "NetEase Cloud Music"
    supported_extensions = frozenset({".ncm"})
    tool_requirements = (
        PluginToolRequirement(
            name="ncmdump",
            display_name="ncmdump",
            setting_key="media-tools/ncmdump-path",
            version_arguments=("-v",),
            optional=True,
        ),
    )
    supports_acoustic_fingerprint = False

    def __init__(
        self,
        *,
        home_directory: Path | None = None,
        platform_name: str | None = None,
        http_fetcher: HttpFetcher | None = None,
    ) -> None:
        self._home = home_directory
        self._platform = platform_name
        self._http_fetcher = http_fetcher or default_http_fetch

    def detect_default_folders(self) -> tuple[PluginFolderCandidate, ...]:
        home = self._home or Path.home()
        platform_name = self._platform or sys.platform
        found: list[PluginFolderCandidate] = []
        seen: set[Path] = set()
        for candidate in _candidate_download_paths(home, platform_name):
            try:
                if candidate.is_dir():
                    resolved = candidate.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        found.append(
                            PluginFolderCandidate(
                                plugin_id=self.plugin_id,
                                label=f"{self.display_name} ({candidate.name})",
                                path=HostPath(candidate),
                            )
                        )
            except OSError:
                continue
        return tuple(found)

    def inspect_metadata(
        self,
        path: HostPath,
        stream: BinaryIO,
        *,
        checkpoint: Callable[[], None],
    ) -> PluginTrackMetadata:
        return parse_ncm_header(
            stream,
            fallback_title=path.path.stem,
            include_artwork=True,
            checkpoint=checkpoint,
        )

    def read_embedded_artwork(
        self,
        stream: BinaryIO,
        *,
        checkpoint: Callable[[], None],
    ) -> bytes | None:
        try:
            metadata = parse_ncm_header(
                stream,
                fallback_title="",
                include_artwork=True,
                checkpoint=checkpoint,
            )
        except NcmFormatError:
            return None
        return metadata.embedded_artwork

    def prepare_for_transcode(
        self,
        captured_source: HostPath,
        workspace: MediaWorkspace,
        *,
        find_tool: MediaToolFinder,
        checkpoint: Callable[[], None],
    ) -> PreparedPluginInput:
        checkpoint()
        executable = find_tool("ncmdump")
        if executable is None:
            raise MediaToolError(
                "media.tool_unavailable",
                "Install ncmdump and add it to PATH, or set its executable path in "
                "Settings > Media Tools, then retry Sync for NetEase Cloud Music (.ncm) files.",
            )
        work_dir = Path(os.fspath(workspace.subdirectory("ncm-work")))
        out_dir = Path(os.fspath(workspace.subdirectory("ncm-out")))
        staged_input = work_dir / "input.ncm"
        shutil.copyfile(Path(os.fspath(captured_source)), staged_input)
        checkpoint()

        try:
            run_media_tool(
                executable,
                ("-o", str(out_dir), str(staged_input)),
                checkpoint=checkpoint,
                timeout_seconds=_NCMDUMP_TIMEOUT_SECONDS,
            )
            produced = _find_decrypted_output(out_dir, exclude=set())
        except MediaToolError as first_error:
            # Older ncmdump builds may not support -o and instead write next to input.
            produced = _find_decrypted_output(out_dir, exclude=set())
            if produced is None:
                try:
                    run_media_tool(
                        executable,
                        (str(staged_input),),
                        checkpoint=checkpoint,
                        timeout_seconds=_NCMDUMP_TIMEOUT_SECONDS,
                    )
                except MediaToolError:
                    raise first_error from None
                produced = _find_decrypted_output(work_dir, exclude={staged_input.name})

        if produced is None:
            # Some ncmdump variants ignore -o and write next to input with exit 0.
            produced = _find_decrypted_output(work_dir, exclude={staged_input.name})
        if produced is None:
            raise MediaToolError(
                "media.tool_failed",
                "ncmdump completed without producing a decrypted audio file.",
            )
        return PreparedPluginInput(
            source=HostPath(produced),
            source_format=produced.suffix.lstrip(".").casefold(),
        )

    def enrich_prepared_media(
        self,
        captured_source: HostPath,
        prepared_path: Path,
        *,
        online_enabled: bool,
        checkpoint: Callable[[], None],
    ) -> bool:
        if not online_enabled:
            return False
        checkpoint()
        try:
            source_path = Path(os.fspath(captured_source))
            with source_path.open("rb") as stream:
                metadata = parse_ncm_header(
                    stream,
                    fallback_title=source_path.stem,
                    include_artwork=False,
                    checkpoint=checkpoint,
                )
            need_cover = not audio_file_has_embedded_cover(prepared_path)
            enrichment = fetch_netease_online_enrichment(
                metadata,
                need_cover=need_cover,
                fetch_url=self._http_fetcher,
            )
            checkpoint()
            return apply_enrichment_to_audio_file(prepared_path, enrichment)
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "Online metadata enrichment skipped for %s: %s",
                captured_source,
                error,
            )
            return False


def _find_decrypted_output(directory: Path, *, exclude: set[str]) -> Path | None:
    candidates = sorted(
        entry
        for entry in directory.iterdir()
        if entry.is_file()
        and entry.name not in exclude
        and entry.stat().st_size > 0
    )
    if not candidates:
        return None
    return candidates[0]
