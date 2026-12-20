"""Explicit registry for Host media-importer and converter plugins."""

from __future__ import annotations

from typing import TYPE_CHECKING

from iOpenPod.app.plugins.netease_ncm import NeteaseNcmPlugin

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from iOpenPod.app.plugins.models import PluginFolderCandidate, PluginToolRequirement
    from iOpenPod.app.plugins.protocols import MediaImporterPlugin
    from storage import HostPath


class MediaPluginRegistry:
    """Immutable lookup table of registered media-importer plugins."""

    def __init__(self, plugins: Iterable[MediaImporterPlugin] = ()) -> None:
        ordered: list[MediaImporterPlugin] = []
        by_id: dict[str, MediaImporterPlugin] = {}
        by_extension: dict[str, MediaImporterPlugin] = {}
        for plugin in plugins:
            if plugin.plugin_id in by_id:
                raise ValueError(f"Duplicate media plugin id: {plugin.plugin_id}")
            by_id[plugin.plugin_id] = plugin
            ordered.append(plugin)
            for raw_extension in plugin.supported_extensions:
                extension = raw_extension.casefold()
                if not extension.startswith("."):
                    raise ValueError(
                        f"Plugin {plugin.plugin_id} extension must start with '.': {raw_extension}"
                    )
                if extension in by_extension:
                    raise ValueError(
                        f"Extension {extension} is already claimed by {by_extension[extension].plugin_id}"
                    )
                by_extension[extension] = plugin
        self._plugins = tuple(ordered)
        self._by_id = by_id
        self._by_extension = by_extension

    @property
    def plugins(self) -> tuple[MediaImporterPlugin, ...]:
        return self._plugins

    def plugin_by_id(self, plugin_id: str) -> MediaImporterPlugin | None:
        return self._by_id.get(plugin_id)

    def plugin_for_extension(self, suffix: str) -> MediaImporterPlugin | None:
        return self._by_extension.get(suffix.casefold())

    def plugin_for_path(self, path: HostPath | Path) -> MediaImporterPlugin | None:
        raw = path.path if hasattr(path, "path") else path
        return self._by_extension.get(raw.suffix.casefold())

    def supported_audio_extensions(self) -> frozenset[str]:
        return frozenset(self._by_extension)

    def tool_requirements(self) -> tuple[PluginToolRequirement, ...]:
        seen: set[str] = set()
        requirements: list[PluginToolRequirement] = []
        for plugin in self._plugins:
            for requirement in plugin.tool_requirements:
                if requirement.name not in seen:
                    seen.add(requirement.name)
                    requirements.append(requirement)
        return tuple(requirements)

    def detect_default_folders(self) -> tuple[PluginFolderCandidate, ...]:
        candidates: list[PluginFolderCandidate] = []
        for plugin in self._plugins:
            candidates.extend(plugin.detect_default_folders())
        return tuple(candidates)


def create_default_plugin_registry() -> MediaPluginRegistry:
    """Create the default application plugin registry."""
    return MediaPluginRegistry((NeteaseNcmPlugin(),))
