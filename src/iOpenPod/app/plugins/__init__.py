"""Host media-importer and converter plugin subsystem."""

from iOpenPod.app.plugins.models import (
    PluginFolderCandidate,
    PluginToolRequirement,
    PluginTrackMetadata,
    PreparedPluginInput,
)
from iOpenPod.app.plugins.netease_ncm import NeteaseNcmPlugin
from iOpenPod.app.plugins.protocols import MediaImporterPlugin
from iOpenPod.app.plugins.registry import (
    MediaPluginRegistry,
    create_default_plugin_registry,
)

__all__ = [
    "MediaImporterPlugin",
    "MediaPluginRegistry",
    "NeteaseNcmPlugin",
    "PluginFolderCandidate",
    "PluginToolRequirement",
    "PluginTrackMetadata",
    "PreparedPluginInput",
    "create_default_plugin_registry",
]
