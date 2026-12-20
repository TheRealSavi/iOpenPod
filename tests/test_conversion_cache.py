"""Tests for the persistent MediaConversionCache."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from device_registry.data.catalog import DEFAULT_CATALOG
from iOpenPod.app.media.conversion_cache import (
    MediaConversionCache,
    build_conversion_cache_key,
)
from iOpenPod.app.media.transcoding import (
    BitrateMode,
    LossyEncoder,
    TranscodeSettings,
)
from storage import HostPath

if TYPE_CHECKING:
    from device_registry.models import DeviceProfile


def _noop() -> None:
    return None


def _profile() -> DeviceProfile:
    return DEFAULT_CATALOG.profiles[0]


def test_cache_key_changes_when_source_or_conversion_parameters_change() -> None:
    profile = _profile()
    base = build_conversion_cache_key(
        source_sha256="a" * 64,
        plugin_id="netease_ncm",
        profile=profile,
        settings=TranscodeSettings(),
        encoders=frozenset({"aac", "libmp3lame"}),
        spoken_word=False,
        rockbox_metadata=False,
        normalize_tags=False,
        compute_sound_check=False,
    )
    different_source = build_conversion_cache_key(
        source_sha256="b" * 64,
        plugin_id="netease_ncm",
        profile=profile,
        settings=TranscodeSettings(),
        encoders=frozenset({"aac", "libmp3lame"}),
        spoken_word=False,
        rockbox_metadata=False,
        normalize_tags=False,
        compute_sound_check=False,
    )
    different_settings = build_conversion_cache_key(
        source_sha256="a" * 64,
        plugin_id="netease_ncm",
        profile=profile,
        settings=TranscodeSettings(
            lossy_encoder=LossyEncoder.MP3,
            bitrate_mode=BitrateMode.CBR,
            bitrate_kbps=256,
        ),
        encoders=frozenset({"aac", "libmp3lame"}),
        spoken_word=False,
        rockbox_metadata=False,
        normalize_tags=False,
        compute_sound_check=False,
    )
    different_encoders = build_conversion_cache_key(
        source_sha256="a" * 64,
        plugin_id="netease_ncm",
        profile=profile,
        settings=TranscodeSettings(),
        encoders=frozenset({"libfdk_aac", "aac", "libmp3lame"}),
        spoken_word=False,
        rockbox_metadata=False,
        normalize_tags=False,
        compute_sound_check=False,
    )
    assert len({base, different_source, different_settings, different_encoders}) == 4


def test_store_lookup_stats_and_clear(tmp_path: Path) -> None:
    cache = MediaConversionCache(tmp_path / "cache")
    key = build_conversion_cache_key(
        source_sha256="1" * 64,
        plugin_id="netease_ncm",
        profile=_profile(),
        settings=TranscodeSettings(),
        encoders=frozenset({"aac"}),
        spoken_word=False,
        rockbox_metadata=False,
        normalize_tags=False,
        compute_sound_check=False,
    )
    assert cache.lookup(key, checkpoint=_noop) is None
    assert cache.stats().entry_count == 0

    converted = tmp_path / "output.m4a"
    converted.write_bytes(b"ipod-ready-aac-bytes")
    cache.store(
        cache_key=key,
        source_file=HostPath(converted),
        suffix=".m4a",
        encoding="aac",
        was_transcoded=True,
        warnings=("Resampled to 44.1 kHz",),
        normalization_gain_db=-1.5,
        variable_bitrate=False,
        source_path="/music/song.ncm",
        source_size=1234,
        source_modified_ns=5678,
        source_sha256="1" * 64,
        checkpoint=_noop,
    )

    hit = cache.lookup(key, checkpoint=_noop)
    assert hit is not None
    assert Path(str(hit.artifact_path)).read_bytes() == b"ipod-ready-aac-bytes"
    assert hit.record.encoding == "aac"
    assert hit.record.was_transcoded is True
    assert hit.record.warnings == ("Resampled to 44.1 kHz",)
    assert hit.record.normalization_gain_db == -1.5

    stats = cache.stats()
    assert stats.entry_count == 1
    assert stats.total_bytes == len(b"ipod-ready-aac-bytes")

    cache.clear()
    assert cache.lookup(key, checkpoint=_noop) is None
    assert cache.stats().entry_count == 0
    assert cache.stats().total_bytes == 0


def test_corrupted_cached_artifact_is_evicted_and_returns_miss(tmp_path: Path) -> None:
    cache = MediaConversionCache(tmp_path / "cache")
    key = "c" * 64
    converted = tmp_path / "output.mp3"
    converted.write_bytes(b"original-valid-mp3")
    record = cache.store(
        cache_key=key,
        source_file=HostPath(converted),
        suffix=".mp3",
        encoding="mp3",
        was_transcoded=False,
        checkpoint=_noop,
    )
    # Tamper with cached artifact on disk.
    (cache.directory / record.artifact_name).write_bytes(b"tampered-valid-mp3")
    assert cache.lookup(key, checkpoint=_noop) is None
    assert not (cache.directory / record.artifact_name).exists()
    assert cache.stats().entry_count == 0


def test_concurrent_stores_preserve_all_entries(tmp_path: Path) -> None:
    cache = MediaConversionCache(tmp_path / "cache")

    def worker(index: int) -> str:
        key = f"{index:064x}"
        src = tmp_path / f"item-{index}.m4a"
        src.write_bytes(f"payload-{index}".encode())
        cache.store(
            cache_key=key,
            source_file=HostPath(src),
            suffix=".m4a",
            encoding="aac",
            was_transcoded=True,
            checkpoint=_noop,
        )
        return key

    with ThreadPoolExecutor(max_workers=6) as pool:
        keys = list(pool.map(worker, range(12)))

    assert cache.stats().entry_count == 12
    for index, key in enumerate(keys):
        hit = cache.lookup(key, checkpoint=_noop)
        assert hit is not None
        assert Path(str(hit.artifact_path)).read_bytes() == f"payload-{index}".encode()
