"""Tests for the Host media-importer plugin architecture and NetEase NCM plugin."""

from __future__ import annotations

import base64
import io
import json
import os
import stat
import struct
import sys
from pathlib import Path

import pytest
from Crypto.Cipher import AES

from iOpenPod.app.plugins import (
    MediaPluginRegistry,
    NeteaseNcmPlugin,
    create_default_plugin_registry,
)
from iOpenPod.app.plugins.netease_ncm import NcmFormatError, parse_ncm_header
from storage import HostPath
from storage.media_processing import MediaToolError, media_workspace

_NCM_META_KEY = bytes.fromhex("2331346C6A6B5F215C5D2630553C2728")


def build_ncm_bytes(
    *,
    metadata: dict[str, object] | None = None,
    cover: bytes = b"",
    audio: bytes = b"encrypted-audio-payload",
) -> bytes:
    """Build a valid synthetic .ncm binary payload for tests."""
    buf = bytearray()
    buf.extend(b"CTENFDAM")
    buf.extend(b"\x00\x00")
    fake_key = b"fake-rc4-key-bytes"
    buf.extend(struct.pack("<I", len(fake_key)))
    buf.extend(fake_key)
    if metadata is not None:
        raw_json = b"music:" + json.dumps(metadata, ensure_ascii=False).encode("utf-8")
        pad_len = 16 - (len(raw_json) % 16)
        padded = raw_json + bytes([pad_len]) * pad_len
        encrypted = AES.new(_NCM_META_KEY, AES.MODE_ECB).encrypt(padded)
        b64 = b"163 key(Don't modify):" + base64.b64encode(encrypted)
        xored = bytes(b ^ 0x63 for b in b64)
        buf.extend(struct.pack("<I", len(xored)))
        buf.extend(xored)
    else:
        buf.extend(struct.pack("<I", 0))
    # CRC32 (4 bytes) + gap (5 bytes)
    buf.extend(b"\x00" * 9)
    buf.extend(struct.pack("<I", len(cover)))
    buf.extend(cover)
    buf.extend(audio)
    return bytes(buf)


def _noop_checkpoint() -> None:
    return None


def _write_fake_ncmdump(directory: Path, script_body: str) -> HostPath:
    if sys.platform == "win32":
        script = directory / "ncmdump.cmd"
        script.write_text(script_body, encoding="utf-8")
        return HostPath(script)
    script = directory / "ncmdump"
    script.write_text(f"#!{sys.executable}\n{script_body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return HostPath(script)


def test_default_plugin_registry_registers_netease_ncm() -> None:
    registry = create_default_plugin_registry()
    plugin = registry.plugin_for_extension(".NCM")
    assert plugin is not None
    assert plugin.plugin_id == "netease_ncm"
    assert ".ncm" in registry.supported_audio_extensions()
    assert registry.plugin_for_path(Path("/tmp/song.ncm")) is plugin
    assert registry.plugin_for_path(HostPath("/tmp/song.mp3")) is None
    assert [req.name for req in registry.tool_requirements()] == ["ncmdump"]


def test_registry_rejects_duplicate_plugin_ids_and_extensions() -> None:
    with pytest.raises(ValueError, match="Duplicate media plugin id"):
        MediaPluginRegistry((NeteaseNcmPlugin(), NeteaseNcmPlugin()))


def test_parse_ncm_header_extracts_metadata_and_cover() -> None:
    cover_bytes = b"\xff\xd8\xff\xe0fake-jpeg-cover"
    payload = build_ncm_bytes(
        metadata={
            "musicName": "晴天",
            "artist": [["周杰伦", 6452], ["Guest", 1]],
            "album": "叶惠美",
            "bitrate": 320000,
            "duration": 269000,
            "format": "flac",
        },
        cover=cover_bytes,
    )
    meta = parse_ncm_header(io.BytesIO(payload), fallback_title="fallback")
    assert meta.title == "晴天"
    assert meta.artist == "周杰伦, Guest"
    assert meta.album == "叶惠美"
    assert meta.bitrate_kbps == 320
    assert meta.length_ms == 269000
    assert meta.format_hint == "flac"
    assert meta.embedded_artwork == cover_bytes
    assert meta.warning == ""


def test_parse_ncm_header_rejects_bad_magic_and_oversized_sections() -> None:
    with pytest.raises(NcmFormatError, match="Not a valid"):
        parse_ncm_header(io.BytesIO(b"NOTANCM!0000"), fallback_title="x")

    oversized_key = b"CTENFDAM\x00\x00" + struct.pack("<I", 10 * 1024 * 1024)
    with pytest.raises(NcmFormatError, match="safety limit"):
        parse_ncm_header(io.BytesIO(oversized_key), fallback_title="x")


def test_netease_plugin_detects_default_folders(tmp_path: Path) -> None:
    netease_dir = tmp_path / "Music" / "网易云音乐"
    netease_dir.mkdir(parents=True)
    plugin = NeteaseNcmPlugin(home_directory=tmp_path, platform_name="darwin")
    candidates = plugin.detect_default_folders()
    assert len(candidates) == 1
    assert candidates[0].path == HostPath(netease_dir)
    assert candidates[0].plugin_id == "netease_ncm"


def test_netease_plugin_prepare_for_transcode_invokes_ncmdump(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("POSIX python-shebang fake CLI helper")
    source_file = tmp_path / "track.ncm"
    source_file.write_bytes(build_ncm_bytes(metadata={"musicName": "Test"}))

    fake_ncmdump = _write_fake_ncmdump(
        tmp_path,
        """
import sys
from pathlib import Path
args = sys.argv[1:]
assert args[0] == "-o"
out_dir = Path(args[1])
inp = Path(args[2])
assert inp.suffix == ".ncm"
(out_dir / (inp.stem + ".mp3")).write_bytes(b"ID3-decrypted-mp3-bytes")
""",
    )
    plugin = NeteaseNcmPlugin()
    with media_workspace(checkpoint=_noop_checkpoint) as workspace:
        captured = workspace.capture(HostPath(source_file))
        prepared = plugin.prepare_for_transcode(
            captured.snapshot,
            workspace,
            find_tool=lambda name: fake_ncmdump if name == "ncmdump" else None,
            checkpoint=_noop_checkpoint,
        )
        assert prepared.source_format == "mp3"
        assert Path(str(prepared.source)).read_bytes() == b"ID3-decrypted-mp3-bytes"
        # Original Host folder was never modified.
        assert list(tmp_path.glob("*.mp3")) == []


def test_netease_plugin_prepare_falls_back_when_ncmdump_lacks_o_flag(
    tmp_path: Path,
) -> None:
    if sys.platform == "win32":
        pytest.skip("POSIX python-shebang fake CLI helper")
    source_file = tmp_path / "track.ncm"
    source_file.write_bytes(build_ncm_bytes(metadata={"musicName": "Test"}))

    fake_ncmdump = _write_fake_ncmdump(
        tmp_path,
        """
import sys
from pathlib import Path
args = sys.argv[1:]
if "-o" in args:
    sys.stderr.write("unknown option -o\\n")
    sys.exit(2)
inp = Path(args[0])
(inp.parent / (inp.stem + ".flac")).write_bytes(b"fLaC-decrypted-bytes")
""",
    )
    plugin = NeteaseNcmPlugin()
    with media_workspace(checkpoint=_noop_checkpoint) as workspace:
        captured = workspace.capture(HostPath(source_file))
        prepared = plugin.prepare_for_transcode(
            captured.snapshot,
            workspace,
            find_tool=lambda name: fake_ncmdump if name == "ncmdump" else None,
            checkpoint=_noop_checkpoint,
        )
        assert prepared.source_format == "flac"
        assert Path(str(prepared.source)).read_bytes() == b"fLaC-decrypted-bytes"
        assert os.listdir(tmp_path)  # untouched original dir has no .flac
        assert list(tmp_path.glob("*.flac")) == []


def test_netease_plugin_prepare_missing_tool_raises_clear_error(tmp_path: Path) -> None:
    source_file = tmp_path / "track.ncm"
    source_file.write_bytes(build_ncm_bytes(metadata={"musicName": "Test"}))
    plugin = NeteaseNcmPlugin()
    with (
        media_workspace(checkpoint=_noop_checkpoint) as workspace,
        pytest.raises(MediaToolError, match="Settings > Media Tools"),
    ):
        captured = workspace.capture(HostPath(source_file))
        plugin.prepare_for_transcode(
            captured.snapshot,
            workspace,
            find_tool=lambda _name: None,
            checkpoint=_noop_checkpoint,
        )
