"""Persistent Host disk cache for final iPod-ready converted media files."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from storage import AtomicHostFile, HostPath
from storage.host_files import lock_host_file

if TYPE_CHECKING:
    from collections.abc import Callable

    from device_registry import DeviceProfile
    from iOpenPod.app.media.transcoding import TranscodeSettings

_CACHE_SCHEMA_VERSION = 1
_INDEX_FILENAME = "index.json"
_HASH_CHUNK_SIZE = 1024 * 1024
_SAFE_SUFFIX_RE = re.compile(r"\.[a-z0-9]{1,8}")
_SAFE_KEY_RE = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class ConversionCacheStats:
    """Summary of cached converted files on disk."""

    entry_count: int
    total_bytes: int


@dataclass(frozen=True, slots=True)
class CachedConversionRecord:
    """Metadata describing one verified cached iPod-ready media artifact."""

    cache_key: str
    artifact_name: str
    artifact_sha256: str
    artifact_size: int
    encoding: str
    was_transcoded: bool
    warnings: tuple[str, ...] = ()
    normalization_gain_db: float | None = None
    variable_bitrate: bool | None = None
    source_path: str = ""
    source_size: int = 0
    source_modified_ns: int = 0
    source_sha256: str = ""


@dataclass(frozen=True, slots=True)
class CachedConversionHit:
    """A verified cached artifact ready to be staged for Sync."""

    record: CachedConversionRecord
    artifact_path: HostPath


def build_conversion_cache_key(
    *,
    source_sha256: str,
    plugin_id: str,
    profile: DeviceProfile,
    settings: TranscodeSettings,
    encoders: frozenset[str],
    spoken_word: bool,
    rockbox_metadata: bool,
    normalize_tags: bool,
    compute_sound_check: bool,
    online_enrichment: bool = False,
    stream_selection_sha256: str = "",
    metadata_tag_sha256: str = "",
) -> str:
    """Build a deterministic SHA-256 key from source content and conversion recipe."""
    payload = {
        "schema_version": _CACHE_SCHEMA_VERSION,
        "source_sha256": source_sha256,
        "plugin_id": plugin_id,
        "online_enrichment": online_enrichment,
        "audio_capabilities": asdict(profile.capabilities.audio),
        "video_capabilities": asdict(profile.capabilities.video),
        "settings": {
            "lossy_encoder": settings.lossy_encoder.value,
            "quality": settings.quality.value,
            "lossless_to_lossy": settings.lossless_to_lossy,
            "retranscode_lossy": settings.retranscode_lossy,
            "wav_aiff_to_alac": settings.wav_aiff_to_alac,
            "normalize_44100": settings.normalize_44100,
            "smart_spoken_word": settings.smart_spoken_word,
            "spoken_word_mono": settings.spoken_word_mono,
            "spoken_word_bitrate_kbps": settings.spoken_word_bitrate_kbps,
            "bitrate_mode": settings.bitrate_mode.value,
            "bitrate_kbps": settings.bitrate_kbps,
            "vbr_quality": settings.vbr_quality,
            "bandwidth_cutoff_hz": settings.bandwidth_cutoff_hz,
            "afterburner": settings.afterburner,
            "tns": settings.tns,
            "pns": settings.pns,
            "mid_side_stereo": settings.mid_side_stereo,
            "intensity_stereo": settings.intensity_stereo,
        },
        "encoders": sorted(encoders),
        "spoken_word": spoken_word,
        "rockbox_metadata": rockbox_metadata,
        "normalize_tags": normalize_tags,
        "compute_sound_check": compute_sound_check,
        "stream_selection_sha256": stream_selection_sha256,
        "metadata_tag_sha256": metadata_tag_sha256,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class MediaConversionCache:
    """Thread-safe, content-verified Host disk cache for converted Sync media."""

    def __init__(self, cache_directory: Path) -> None:
        self._directory = cache_directory
        self._index_path = cache_directory / _INDEX_FILENAME

    @property
    def directory(self) -> Path:
        return self._directory

    def lookup(
        self,
        cache_key: str,
        *,
        checkpoint: Callable[[], None],
    ) -> CachedConversionHit | None:
        """Return a verified cached artifact for cache_key, or None on miss/corruption."""
        if _SAFE_KEY_RE.fullmatch(cache_key) is None:
            return None
        checkpoint()
        if not self._index_path.exists():
            return None
        with lock_host_file(self._index_path):
            entries = self._load_entries()
            record = entries.get(cache_key)
        if record is None:
            return None
        artifact_path = self._directory / record.artifact_name
        if not self._verify_artifact(
            artifact_path,
            expected_size=record.artifact_size,
            expected_sha256=record.artifact_sha256,
            checkpoint=checkpoint,
        ):
            self._evict(cache_key, artifact_path)
            return None
        return CachedConversionHit(record=record, artifact_path=HostPath(artifact_path))

    def store(
        self,
        *,
        cache_key: str,
        source_file: HostPath,
        suffix: str,
        encoding: str,
        was_transcoded: bool,
        warnings: tuple[str, ...] = (),
        normalization_gain_db: float | None = None,
        variable_bitrate: bool | None = None,
        source_path: str = "",
        source_size: int = 0,
        source_modified_ns: int = 0,
        source_sha256: str = "",
        checkpoint: Callable[[], None],
    ) -> CachedConversionRecord:
        """Atomically persist a converted artifact and update the cache index."""
        if _SAFE_KEY_RE.fullmatch(cache_key) is None:
            raise ValueError("Invalid conversion cache key")
        normalized_suffix = suffix.casefold()
        if _SAFE_SUFFIX_RE.fullmatch(normalized_suffix) is None:
            raise ValueError(f"Unsafe conversion cache suffix: {suffix}")
        checkpoint()
        self._directory.mkdir(parents=True, exist_ok=True)
        artifact_name = f"{cache_key}{normalized_suffix}"
        artifact_path = self._directory / artifact_name
        artifact_size, artifact_sha256 = self._copy_atomically(
            Path(os.fspath(source_file)), artifact_path, checkpoint=checkpoint
        )
        record = CachedConversionRecord(
            cache_key=cache_key,
            artifact_name=artifact_name,
            artifact_sha256=artifact_sha256,
            artifact_size=artifact_size,
            encoding=encoding,
            was_transcoded=was_transcoded,
            warnings=warnings,
            normalization_gain_db=normalization_gain_db,
            variable_bitrate=variable_bitrate,
            source_path=source_path,
            source_size=source_size,
            source_modified_ns=source_modified_ns,
            source_sha256=source_sha256,
        )
        with lock_host_file(self._index_path):
            entries = self._load_entries()
            entries[cache_key] = record
            self._save_entries(entries)
        return record

    def stats(self) -> ConversionCacheStats:
        """Return entry count and total bytes of existing cached artifacts."""
        if not self._index_path.exists():
            return ConversionCacheStats(0, 0)
        with lock_host_file(self._index_path):
            entries = self._load_entries()
        count = 0
        total_bytes = 0
        for record in entries.values():
            artifact = self._directory / record.artifact_name
            try:
                size = artifact.stat().st_size
            except OSError:
                continue
            count += 1
            total_bytes += size
        return ConversionCacheStats(count, total_bytes)

    def clear(self) -> None:
        """Remove all cached artifacts and clear the index."""
        if not self._directory.exists():
            return
        self._directory.mkdir(parents=True, exist_ok=True)
        with lock_host_file(self._index_path):
            entries = self._load_entries()
            for record in entries.values():
                (self._directory / record.artifact_name).unlink(missing_ok=True)
            for item in self._directory.iterdir():
                if (
                    item.is_file()
                    and item.name != _INDEX_FILENAME
                    and not item.name.startswith(".")
                ):
                    item.unlink(missing_ok=True)
            self._save_entries({})

    def _evict(self, cache_key: str, artifact_path: Path) -> None:
        if not self._directory.exists():
            return
        with lock_host_file(self._index_path):
            entries = self._load_entries()
            if cache_key in entries:
                entries.pop(cache_key, None)
                self._save_entries(entries)
            artifact_path.unlink(missing_ok=True)

    def _load_entries(self) -> dict[str, CachedConversionRecord]:
        raw = AtomicHostFile(self._index_path).read_bytes(max_bytes=32 * 1024 * 1024)
        if raw is None:
            return {}
        try:
            document = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        if (
            not isinstance(document, dict)
            or document.get("version") != _CACHE_SCHEMA_VERSION
            or not isinstance(document.get("entries"), dict)
        ):
            return {}
        result: dict[str, CachedConversionRecord] = {}
        raw_entries = cast("dict[object, object]", document["entries"])
        for key, value in raw_entries.items():
            if not isinstance(key, str) or _SAFE_KEY_RE.fullmatch(key) is None:
                continue
            record = _deserialize_record(key, value)
            if record is not None:
                result[key] = record
        return result

    def _save_entries(self, entries: dict[str, CachedConversionRecord]) -> None:
        document = {
            "version": _CACHE_SCHEMA_VERSION,
            "entries": {
                key: _serialize_record(record) for key, record in entries.items()
            },
        }
        payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        AtomicHostFile(self._index_path).replace_bytes(payload)

    def _copy_atomically(
        self,
        source: Path,
        destination: Path,
        *,
        checkpoint: Callable[[], None],
    ) -> tuple[int, str]:
        descriptor, temp_name = tempfile.mkstemp(
            dir=self._directory,
            prefix=f".{destination.name}.",
            suffix=".tmp",
        )
        temp_path = Path(temp_name)
        digest = hashlib.sha256()
        total = 0
        try:
            with os.fdopen(descriptor, "wb") as out_stream, source.open("rb") as inp:
                while chunk := inp.read(_HASH_CHUNK_SIZE):
                    checkpoint()
                    out_stream.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
                out_stream.flush()
                os.fsync(out_stream.fileno())
            if os.name != "nt":
                temp_path.chmod(0o600)
            os.replace(temp_path, destination)
        finally:
            temp_path.unlink(missing_ok=True)
        return total, digest.hexdigest()

    def _verify_artifact(
        self,
        path: Path,
        *,
        expected_size: int,
        expected_sha256: str,
        checkpoint: Callable[[], None],
    ) -> bool:
        try:
            stat_result = path.stat()
        except OSError:
            return False
        if stat_result.st_size != expected_size or expected_size <= 0:
            return False
        digest = hashlib.sha256()
        try:
            with path.open("rb") as stream:
                while chunk := stream.read(_HASH_CHUNK_SIZE):
                    checkpoint()
                    digest.update(chunk)
        except OSError:
            return False
        return digest.hexdigest() == expected_sha256


def _serialize_record(record: CachedConversionRecord) -> dict[str, object]:
    return {
        "artifact_name": record.artifact_name,
        "artifact_sha256": record.artifact_sha256,
        "artifact_size": record.artifact_size,
        "encoding": record.encoding,
        "was_transcoded": record.was_transcoded,
        "warnings": list(record.warnings),
        "normalization_gain_db": record.normalization_gain_db,
        "variable_bitrate": record.variable_bitrate,
        "source_path": record.source_path,
        "source_size": record.source_size,
        "source_modified_ns": record.source_modified_ns,
        "source_sha256": record.source_sha256,
    }


def _deserialize_record(cache_key: str, raw: object) -> CachedConversionRecord | None:
    if not isinstance(raw, dict):
        return None
    fields = cast("dict[object, object]", raw)
    artifact_name = fields.get("artifact_name")
    artifact_sha256 = fields.get("artifact_sha256")
    artifact_size = fields.get("artifact_size")
    encoding = fields.get("encoding")
    was_transcoded = fields.get("was_transcoded")
    warnings = fields.get("warnings", [])
    gain = fields.get("normalization_gain_db")
    vbr = fields.get("variable_bitrate")
    if (
        not isinstance(artifact_name, str)
        or "/" in artifact_name
        or "\\" in artifact_name
        or not isinstance(artifact_sha256, str)
        or _SAFE_KEY_RE.fullmatch(artifact_sha256) is None
        or not isinstance(artifact_size, int)
        or isinstance(artifact_size, bool)
        or artifact_size <= 0
        or not isinstance(encoding, str)
        or not isinstance(was_transcoded, bool)
        or not isinstance(warnings, list)
        or any(not isinstance(item, str) for item in cast("list[object]", warnings))
        or (
            gain is not None
            and (not isinstance(gain, (int, float)) or isinstance(gain, bool))
        )
        or (vbr is not None and not isinstance(vbr, bool))
    ):
        return None
    raw_source_size = fields.get("source_size")
    raw_source_modified_ns = fields.get("source_modified_ns")
    return CachedConversionRecord(
        cache_key=cache_key,
        artifact_name=artifact_name,
        artifact_sha256=artifact_sha256,
        artifact_size=artifact_size,
        encoding=encoding,
        was_transcoded=was_transcoded,
        warnings=tuple(cast("list[str]", warnings)),
        normalization_gain_db=float(gain) if gain is not None else None,
        variable_bitrate=vbr,
        source_path=str(fields.get("source_path", "")),
        source_size=raw_source_size
        if isinstance(raw_source_size, int) and not isinstance(raw_source_size, bool)
        else 0,
        source_modified_ns=raw_source_modified_ns
        if isinstance(raw_source_modified_ns, int)
        and not isinstance(raw_source_modified_ns, bool)
        else 0,
        source_sha256=str(fields.get("source_sha256", "")),
    )
