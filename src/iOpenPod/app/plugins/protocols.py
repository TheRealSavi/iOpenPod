"""Protocol definitions for Host media-importer and converter plugins."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import BinaryIO

    from iOpenPod.app.plugins.models import (
        PluginFolderCandidate,
        PluginToolRequirement,
        PluginTrackMetadata,
        PreparedPluginInput,
    )
    from storage import HostPath
    from storage.media_processing import MediaToolFinder, MediaWorkspace


@runtime_checkable
class MediaImporterPlugin(Protocol):
    """A plugin that recognizes, inspects, and preprocesses custom audio formats."""

    @property
    def plugin_id(self) -> str: ...

    @property
    def display_name(self) -> str: ...

    @property
    def supported_extensions(self) -> frozenset[str]: ...

    @property
    def tool_requirements(self) -> tuple[PluginToolRequirement, ...]: ...

    @property
    def supports_acoustic_fingerprint(self) -> bool: ...

    def detect_default_folders(self) -> tuple[PluginFolderCandidate, ...]: ...

    def inspect_metadata(
        self,
        path: HostPath,
        stream: BinaryIO,
        *,
        checkpoint: Callable[[], None],
    ) -> PluginTrackMetadata: ...

    def read_embedded_artwork(
        self,
        stream: BinaryIO,
        *,
        checkpoint: Callable[[], None],
    ) -> bytes | None: ...

    def prepare_for_transcode(
        self,
        captured_source: HostPath,
        workspace: MediaWorkspace,
        *,
        find_tool: MediaToolFinder,
        checkpoint: Callable[[], None],
    ) -> PreparedPluginInput: ...

    def enrich_prepared_media(
        self,
        captured_source: HostPath,
        prepared_path: Path,
        *,
        online_enabled: bool,
        checkpoint: Callable[[], None],
    ) -> bool: ...
