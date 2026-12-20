"""Typed data contracts for Host media-importer and converter plugins."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from storage import HostPath


@dataclass(frozen=True, slots=True)
class PluginToolRequirement:
    """An optional external CLI executable required by a media plugin at Sync time."""

    name: str
    display_name: str
    setting_key: str
    version_arguments: tuple[str, ...] = ("-v",)
    optional: bool = True


@dataclass(frozen=True, slots=True)
class PluginFolderCandidate:
    """A detected local folder that a plugin can offer for quick import."""

    plugin_id: str
    label: str
    path: HostPath


@dataclass(frozen=True, slots=True)
class PluginTrackMetadata:
    """Track metadata and optional embedded cover extracted during Host media scan."""

    title: str
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    genre: str = ""
    year: int = 0
    track_number: int = 0
    total_tracks: int = 0
    disc_number: int = 0
    total_discs: int = 0
    length_ms: int = 0
    bitrate_kbps: int = 0
    sample_rate_hz: int = 0
    format_hint: str = ""
    embedded_artwork: bytes | None = None
    external_track_id: str = ""
    cover_url: str = ""
    warning: str = ""


@dataclass(frozen=True, slots=True)
class PreparedPluginInput:
    """A decrypted or preprocessed audio file staged inside a private MediaWorkspace."""

    source: HostPath
    source_format: str
    warnings: tuple[str, ...] = ()
