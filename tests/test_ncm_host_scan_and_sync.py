"""End-to-end tests for NetEase Cloud Music (.ncm) scanning, transcoding, caching, and GUI."""

from __future__ import annotations

import base64
import json
import struct
import zlib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from PySide6.QtWidgets import QFileDialog, QLabel, QLineEdit, QPushButton

import iOpenPod.app.media.inspection as inspection_module
import iOpenPod.app.media.transcoding as transcoding_module
import iOpenPod.app.plugins.netease_ncm as netease_ncm_module
from device_registry.data.catalog import DEFAULT_CATALOG
from iOpenPod.app.core.settings.definitions import NETEASE_ONLINE_ENRICHMENT
from iOpenPod.app.core.settings.service import SettingsService
from iOpenPod.app.core.settings.stores import DeviceSettingsStore, GlobalSettingsStore
from iOpenPod.app.host_media_folders import HostMediaFolder
from iOpenPod.app.host_media_library import (
    HostMediaScanner,
    embedded_artwork_from_file,
)
from iOpenPod.app.media.conversion_cache import MediaConversionCache
from iOpenPod.app.media.transcoding import (
    MediaTools,
    MediaTranscoder,
    TranscodeSettings,
)
from iOpenPod.app.plugins import (
    MediaPluginRegistry,
    NeteaseNcmPlugin,
    PluginFolderCandidate,
)
from iOpenPod.app.services.media_tools import (
    MediaToolInstallPlan,
    MediaToolSetup,
    MediaToolStatus,
)
from iOpenPod.GUI.dialogs.media_folders import MediaFoldersDialog
from iOpenPod.GUI.widgets.media_tools_settings import MediaToolsSettings
from iOpenPod.GUI.widgets.toggle_switch import ToggleSwitch
from storage import AtomicHostFile, HostPath
from storage.host_input import LocalHostFile
from storage.media_processing import MediaToolError, ToolOutput
from tests.iOpenPod.GUI.application_shell_test_support import APPLICATION

_NCM_META_KEY = bytes.fromhex("2331346C6A6B5F215C5D2630553C2728")


def _make_valid_png() -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (2, 2), color=(200, 30, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


_FAKE_PNG = _make_valid_png()


def _build_ncm_bytes(
    metadata: dict[str, object],
    *,
    cover: bytes = _FAKE_PNG,
    payload: bytes = b"encrypted-ncm-audio-bytes",
) -> bytes:
    plaintext = b"music:" + json.dumps(metadata, ensure_ascii=False).encode("utf-8")
    encrypted = AES.new(_NCM_META_KEY, AES.MODE_ECB).encrypt(
        pad(plaintext, AES.block_size)
    )
    meta_raw = b"163 key(Don't modify):" + base64.b64encode(encrypted)
    meta_xored = bytes(byte ^ 0x63 for byte in meta_raw)
    key_data = b"\x01" * 16
    return b"".join(
        (
            b"CTENFDAM",
            b"\x00\x00",
            struct.pack("<I", len(key_data)),
            key_data,
            struct.pack("<I", len(meta_xored)),
            meta_xored,
            struct.pack("<I", zlib.crc32(meta_raw) & 0xFFFFFFFF),
            b"\x00" * 5,
            struct.pack("<I", len(cover)),
            cover,
            payload,
        )
    )


def _write_minimal_mp3(path: Path) -> None:
    # Minimal valid MPEG-1 Layer III frame (128kbps, 44.1kHz, 417 bytes).
    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    path.write_bytes(frame * 4)


def test_host_scanner_imports_mixed_ncm_and_mp3_folder(tmp_path: Path) -> None:
    download_dir = tmp_path / "NeteaseCloudMusic"
    download_dir.mkdir()
    ncm_file = download_dir / "track01.ncm"
    ncm_file.write_bytes(
        _build_ncm_bytes(
            {
                "musicName": "夜曲",
                "artist": [["周杰伦", 6452]],
                "album": "十一月的萧邦",
                "duration": 226000,
                "bitrate": 320000,
                "format": "flac",
            }
        )
    )
    mp3_file = download_dir / "regular.mp3"
    _write_minimal_mp3(mp3_file)

    tool_calls: list[str] = []

    def _find_tool(name: str) -> HostPath | None:
        tool_calls.append(name)
        return None

    registry = MediaPluginRegistry((NeteaseNcmPlugin(),))
    scanner = HostMediaScanner(
        AtomicHostFile(tmp_path / "host-scan-cache.json"),
        find_tool=_find_tool,
        plugins=registry,
    )

    first_pending = scanner.scan(
        (HostMediaFolder(HostPath(download_dir)),), checkpoint=lambda: None
    )
    first = scanner.complete(first_pending, frozenset(), checkpoint=lambda: None)
    by_name = {
        source.path.path.name: track
        for source, track in zip(first.sources, first.snapshot.tracks, strict=True)
    }

    assert set(by_name) == {"track01.ncm", "regular.mp3"}
    ncm_track = by_name["track01.ncm"]
    assert ncm_track.title == "夜曲"
    assert ncm_track.artist == "周杰伦"
    assert ncm_track.album == "十一月的萧邦"
    assert ncm_track.length_ms == 226000
    assert any(art.path == HostPath(ncm_file) for art in first.artwork_sources)
    assert "ncmdump" not in tool_calls

    st = ncm_file.stat()
    artwork = embedded_artwork_from_file(
        LocalHostFile(
            HostPath(ncm_file),
            st.st_size,
            st.st_mtime_ns,
            st.st_dev,
            st.st_ino,
        ),
        checkpoint=lambda: None,
        plugins=registry,
    )
    assert artwork == _FAKE_PNG

    # Second scan reuses the warm cache for the unchanged .ncm file.
    second_pending = scanner.scan(
        (HostMediaFolder(HostPath(download_dir)),), checkpoint=lambda: None
    )
    assert second_pending.cache.reused >= 1
    second = scanner.complete(second_pending, frozenset(), checkpoint=lambda: None)
    assert any(source.path.path.name == "track01.ncm" for source in second.sources)


def test_transcoder_converts_ncm_once_and_reuses_persistent_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ncm_file = tmp_path / "song.ncm"
    ncm_file.write_bytes(
        _build_ncm_bytes(
            {
                "musicName": "稻香",
                "artist": [["周杰伦", 6452]],
                "album": "魔杰座",
                "duration": 223000,
                "format": "flac",
            }
        )
    )

    calls: list[tuple[str, tuple[str, ...]]] = []

    def _find_tool(name: str) -> HostPath | None:
        if name in {"ncmdump", "ffmpeg", "ffprobe"}:
            return HostPath(tmp_path / "bin" / name)
        return None

    def _fake_run_media_tool(
        executable: HostPath,
        arguments: Sequence[str],
        *,
        checkpoint: Callable[[], None],
        timeout_seconds: float = 60.0,
        progress: object = None,
    ) -> ToolOutput:
        del checkpoint, timeout_seconds, progress
        tool_name = executable.path.name
        calls.append((tool_name, tuple(arguments)))
        if tool_name == "ncmdump":
            out_dir = Path(arguments[arguments.index("-o") + 1])
            (out_dir / "input.flac").write_bytes(b"fLaC" + b"\x00" * 64)
            return ToolOutput(stdout=b"", stderr=b"")
        if tool_name == "ffprobe":
            target = Path(arguments[-1])
            is_m4a = target.suffix.casefold() == ".m4a"
            payload = {
                "format": {
                    "format_name": "mov,mp4,m4a,3gp,3g2,mj2" if is_m4a else "flac",
                    "duration": "223.0",
                    "bit_rate": "256000" if is_m4a else "900000",
                    "tags": {"title": "稻香", "artist": "周杰伦", "album": "魔杰座"},
                },
                "streams": [
                    {
                        "index": 0,
                        "codec_type": "audio",
                        "codec_name": "aac" if is_m4a else "flac",
                        "codec_tag_string": "mp4a" if is_m4a else "fLaC",
                        "profile": "LC" if is_m4a else "",
                        "bit_rate": "256000" if is_m4a else "900000",
                        "sample_rate": "44100",
                        "channels": 2,
                    }
                ],
            }
            return ToolOutput(
                stdout=json.dumps(payload).encode("utf-8"),
                stderr=b"",
            )
        if tool_name == "ffmpeg":
            if "-f" in arguments and arguments[arguments.index("-f") + 1] == "null":
                return ToolOutput(stdout=b"", stderr=b"")
            output_path = Path(arguments[-1])
            output_path.write_bytes(b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 64)
            return ToolOutput(stdout=b"", stderr=b"")
        raise AssertionError(f"Unexpected tool: {executable}")

    def _fake_probe(
        executable: HostPath,
        source: HostPath,
        checkpoint: Callable[[], None],
        **_kwargs: object,
    ) -> bytes:
        del executable, checkpoint
        calls.append(("ffprobe", (str(source),)))
        is_m4a = source.path.suffix.casefold() == ".m4a"
        file_size = Path(str(source)).stat().st_size
        payload = {
            "format": {
                "format_name": "mov,mp4,m4a,3gp,3g2,mj2" if is_m4a else "flac",
                "duration": "223.0",
                "size": str(file_size),
                "bit_rate": "256000" if is_m4a else "900000",
                "tags": {"title": "稻香", "artist": "周杰伦", "album": "魔杰座"},
            },
            "streams": [
                {
                    "index": 0,
                    "codec_type": "audio",
                    "codec_name": "aac" if is_m4a else "flac",
                    "codec_tag_string": "mp4a" if is_m4a else "fLaC",
                    "profile": "LC" if is_m4a else "",
                    "bit_rate": "256000" if is_m4a else "900000",
                    "sample_rate": "44100",
                    "channels": 2,
                }
            ],
        }
        return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(netease_ncm_module, "run_media_tool", _fake_run_media_tool)
    monkeypatch.setattr(transcoding_module, "run_media_tool", _fake_run_media_tool)
    monkeypatch.setattr(inspection_module, "probe", _fake_probe)

    cache = MediaConversionCache(tmp_path / "conversion-cache")
    registry = MediaPluginRegistry((NeteaseNcmPlugin(),))
    transcoder = MediaTranscoder(
        find_tool=_find_tool,
        plugins=registry,
        conversion_cache=cache,
    )
    profile = DEFAULT_CATALOG.profiles[0]
    tools = MediaTools(
        ffmpeg=HostPath(tmp_path / "bin" / "ffmpeg"),
        ffprobe=HostPath(tmp_path / "bin" / "ffprobe"),
        fpcalc=None,
        encoders=frozenset({"aac"}),
    )
    settings = TranscodeSettings(lossless_to_lossy=True, bitrate_kbps=256)

    with transcoder.prepare(
        HostPath(ncm_file),
        profile,
        settings,
        checkpoint=lambda: None,
        tools=tools,
    ) as first:
        first_fingerprint = first.original_fingerprint
        assert first.was_transcoded is True
        assert first.source.path.suffix == ".m4a"
        assert (
            Path(str(first.source)).read_bytes().startswith(b"\x00\x00\x00\x18ftypM4A ")
        )
        assert first_fingerprint.size == ncm_file.stat().st_size
        assert any(name == "ncmdump" for name, _ in calls)
        assert any(name == "ffmpeg" for name, _ in calls)
        assert cache.stats().entry_count == 1

    # Second prepare on the same file + policy must reuse the conversion cache
    # without calling ncmdump or ffmpeg.
    calls.clear()
    with transcoder.prepare(
        HostPath(ncm_file),
        profile,
        settings,
        checkpoint=lambda: None,
        tools=tools,
    ) as second:
        assert second.was_transcoded is True
        assert second.source.path.suffix == ".m4a"
        assert (
            Path(str(second.source))
            .read_bytes()
            .startswith(b"\x00\x00\x00\x18ftypM4A ")
        )
        assert second.original_fingerprint == first_fingerprint
        assert not any(name in {"ncmdump", "ffmpeg"} for name, _ in calls)

    # Changing the conversion policy invalidates the cache key and re-converts.
    calls.clear()
    different_settings = TranscodeSettings(lossless_to_lossy=True, bitrate_kbps=192)
    with transcoder.prepare(
        HostPath(ncm_file),
        profile,
        different_settings,
        checkpoint=lambda: None,
        tools=tools,
    ):
        assert any(name == "ncmdump" for name, _ in calls)
        assert cache.stats().entry_count == 2


def test_transcoder_reports_missing_ncmdump_clearly(tmp_path: Path) -> None:
    ncm_file = tmp_path / "song.ncm"
    ncm_file.write_bytes(_build_ncm_bytes({"musicName": "Test"}))

    transcoder = MediaTranscoder(
        find_tool=lambda name: (
            HostPath(tmp_path / "bin" / name) if name != "ncmdump" else None
        ),
        plugins=MediaPluginRegistry((NeteaseNcmPlugin(),)),
    )
    profile = DEFAULT_CATALOG.profiles[0]
    tools = MediaTools(
        ffmpeg=HostPath(tmp_path / "bin" / "ffmpeg"),
        ffprobe=HostPath(tmp_path / "bin" / "ffprobe"),
        fpcalc=None,
        encoders=frozenset({"aac"}),
    )
    with (
        pytest.raises(MediaToolError, match="ncmdump"),
        transcoder.prepare(
            HostPath(ncm_file),
            profile,
            TranscodeSettings(),
            checkpoint=lambda: None,
            tools=tools,
        ),
    ):
        pass


def test_media_tools_settings_shows_optional_ncmdump_enrichment_and_cache(
    tmp_path: Path,
) -> None:
    _ = APPLICATION
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    cache = MediaConversionCache(tmp_path / "conv-cache")
    sample = tmp_path / "out.m4a"
    sample.write_bytes(b"a" * 2048)
    cache.store(
        cache_key="a" * 64,
        source_file=HostPath(sample),
        suffix=".m4a",
        encoding="aac",
        was_transcoded=True,
        source_path=str(tmp_path / "song.ncm"),
        source_size=1024,
        source_modified_ns=123456,
        source_sha256="b" * 64,
        checkpoint=lambda: None,
    )

    widget = MediaToolsSettings(settings=settings, conversion_cache=cache)
    widget.set_status(
        MediaToolSetup(
            tools=(
                MediaToolStatus("ffmpeg", "/usr/bin/ffmpeg", "7.0", frozenset({"aac"})),
                MediaToolStatus("ffprobe", "/usr/bin/ffprobe", "7.0"),
                MediaToolStatus("fpcalc", "/usr/bin/fpcalc", "1.5.1"),
                MediaToolStatus("ncmdump", "", optional=True),
            ),
            plan=MediaToolInstallPlan("none", ""),
        ),
        checking=False,
        busy=False,
        message="Media tools ready.",
    )

    ncm_status = widget.findChild(QLabel, "mediaToolStatus_ncmdump")
    ncm_edit = widget.findChild(QLineEdit, "mediaToolPath_ncmdump")
    enrichment_toggle = widget.findChild(ToggleSwitch, "neteaseOnlineEnrichment")
    install_button = widget.findChild(QPushButton, "setupMediaTools")
    clear_cache = widget.findChild(QPushButton, "clearConversionCache")
    assert ncm_status is not None
    assert ncm_edit is not None
    assert enrichment_toggle is not None
    assert install_button is not None
    assert clear_cache is not None

    assert ncm_status.text() == "Not installed (optional)"
    assert install_button.isHidden() is True
    assert enrichment_toggle.isChecked() is False
    enrichment_toggle.setChecked(True)
    assert settings.get_global(NETEASE_ONLINE_ENRICHMENT) is True

    assert clear_cache.isEnabled() is True
    clear_cache.click()
    assert cache.stats().entry_count == 0
    assert clear_cache.isEnabled() is False


def test_media_folders_dialog_quick_imports_netease_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = APPLICATION
    detected_dir = tmp_path / "CloudMusic"
    detected_dir.mkdir()
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    plugin = NeteaseNcmPlugin()
    monkeypatch.setattr(
        plugin,
        "detect_default_folders",
        lambda: (
            PluginFolderCandidate(
                plugin_id="netease_ncm",
                label="NetEase Cloud Music (CloudMusic)",
                path=HostPath(detected_dir),
            ),
        ),
    )

    dialog = MediaFoldersDialog(
        settings,
        plugins=MediaPluginRegistry((plugin,)),
    )

    button = dialog.findChild(QPushButton, "importPluginFolder_netease_ncm")
    assert button is not None
    assert "NetEase Cloud Music" in button.text()

    button.click()
    assert [folder.path.path for folder in dialog.folders] == [detected_dir]

    # Clicking again when already added falls back to the folder picker.
    picked = tmp_path / "CustomNetease"
    picked.mkdir()
    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        lambda *_args, **_kwargs: str(picked),
    )
    button.click()
    assert [folder.path.path for folder in dialog.folders] == [detected_dir, picked]
