"""Application dependency composition."""

import logging
from dataclasses import dataclass, field

from PySide6.QtWidgets import QApplication

from iOpenPod.app.artwork_controller import ArtworkController
from iOpenPod.app.backup_controller import BackupController
from iOpenPod.app.backups import BackupService
from iOpenPod.app.core.settings.media_tools import ConfiguredMediaTools
from iOpenPod.app.core.settings.service import SettingsService
from iOpenPod.app.core.settings.stores import (
    DeviceSettingsStore,
    create_global_settings_store,
)
from iOpenPod.app.core.status import ApplicationStatus
from iOpenPod.app.device_controller import DeviceController
from iOpenPod.app.extras_controller import ExtrasController
from iOpenPod.app.firmware.bootloader_controller import BootloaderController
from iOpenPod.app.firmware.bootloader_install import BootloaderInstaller
from iOpenPod.app.firmware.shared_controller import SharedFirmwareController
from iOpenPod.app.firmware.shared_install import SharedFirmwareInstaller
from iOpenPod.app.games_controller import GamesController
from iOpenPod.app.genius_analysis import FFmpegGeniusPCMDecoder, GeniusAnalysisService
from iOpenPod.app.genius_vocals import installed_genius_vocals
from iOpenPod.app.host_media_controller import HostMediaScanController
from iOpenPod.app.host_media_fingerprint import FpcalcFingerprinter
from iOpenPod.app.host_media_library import HostMediaScanner
from iOpenPod.app.ipod_media_controller import IPodMediaScanController
from iOpenPod.app.library_sync_helper import IPodMediaScanner
from iOpenPod.app.library_workspace import LibraryWorkspace
from iOpenPod.app.library_write_controller import LibraryWriteController
from iOpenPod.app.lyrics_controller import LyricsController
from iOpenPod.app.media.conversion_cache import MediaConversionCache
from iOpenPod.app.media_stream_preferences import MediaStreamPreferences
from iOpenPod.app.models.album_list_model import AlbumListModel
from iOpenPod.app.models.collection_list_model import (
    CollectionKind,
    CollectionListModel,
)
from iOpenPod.app.models.track_table_model import TrackTableModel
from iOpenPod.app.phase_analysis import PhaseAnalysisService
from iOpenPod.app.photo_controller import PhotoController
from iOpenPod.app.playback.qt_backend import QtPlaybackBackend
from iOpenPod.app.playback.video_output import PlaybackVideoOutput
from iOpenPod.app.playback_controller import PlaybackController
from iOpenPod.app.plugins import MediaPluginRegistry, create_default_plugin_registry
from iOpenPod.app.podcasts.artwork_controller import PodcastArtworkController
from iOpenPod.app.podcasts.controller import PodcastController
from iOpenPod.app.podcasts.feed_client import (
    FeedparserPodcastClient,
    HttpPodcastArtworkLoader,
)
from iOpenPod.app.preferences_controller import PreferencesController
from iOpenPod.app.services.device_coordinator import DeviceCoordinator
from iOpenPod.app.synesthesia import SynesthesiaController, WholeTrackMusicAnalyzer
from iOpenPod.app.synesthesia.audio import FFmpegDecoder
from iOpenPod.app.tone_conversion_controller import ToneConversionController
from iOpenPod.app.updates.windows import has_package_identity
from iOpenPod.GUI.presentation.genius_mix_artwork import render_mix_cover
from iOpenPod.GUI.presentation.i18n.manager import I18nManager
from iOpenPod.GUI.presentation.theme.manager import ThemeManager
from iPodDB.library import MediaKind
from storage import Storage
from storage.host_files import application_config_file
from storage.media_processing import MediaToolFinder
from storage.platform.native import native_platform_adapter


def create_firmware_controllers(
    storage: Storage,
    devices: DeviceController,
    coordinator: DeviceCoordinator,
    application: QApplication,
) -> tuple[BootloaderController | None, SharedFirmwareController | None]:
    if storage.platform_name == "windows":
        try:
            # Locally signed MSIX candidates use the same policy as the Store build.
            if has_package_identity():
                return None, None
        except OSError:
            logging.getLogger(__name__).warning(
                "Firmware installation disabled: Windows package identity unavailable",
                exc_info=True,
            )
            return None, None
    return (
        BootloaderController(BootloaderInstaller(storage), devices, application),
        SharedFirmwareController(
            SharedFirmwareInstaller(storage), devices, coordinator, application
        ),
    )


@dataclass(frozen=True, slots=True, weakref_slot=True)
class AppContext:
    """The explicit dependency graph for the application-shell prototype."""

    device_coordinator: DeviceCoordinator
    device_controller: DeviceController
    artwork_controller: ArtworkController
    photo_controller: PhotoController
    backup_controller: BackupController
    host_media_controller: HostMediaScanController
    ipod_media_controller: IPodMediaScanController
    playback_controller: PlaybackController
    lyrics_controller: LyricsController
    synesthesia_controller: SynesthesiaController
    podcast_controller: PodcastController
    podcast_artwork_controller: PodcastArtworkController
    status: ApplicationStatus
    library_workspace: LibraryWorkspace
    library_write_controller: LibraryWriteController
    track_model: TrackTableModel
    album_model: AlbumListModel
    artist_model: CollectionListModel
    genre_model: CollectionListModel
    tv_show_model: CollectionListModel
    music_video_model: AlbumListModel
    settings: SettingsService
    theme_manager: ThemeManager
    i18n_manager: I18nManager
    find_media_tool: MediaToolFinder
    media_plugins: MediaPluginRegistry = field(
        default_factory=create_default_plugin_registry
    )
    conversion_cache: MediaConversionCache | None = None
    stream_preferences: MediaStreamPreferences = field(
        default_factory=MediaStreamPreferences
    )
    playback_video_output: PlaybackVideoOutput | None = None
    bootloader_controller: BootloaderController | None = None
    shared_firmware_controller: SharedFirmwareController | None = None
    games_controller: GamesController = field(init=False)
    extras_controller: ExtrasController = field(init=False)
    tone_conversion_controller: ToneConversionController = field(init=False)
    preferences_controller: PreferencesController = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "tone_conversion_controller",
            ToneConversionController(
                self.device_controller,
                self.device_coordinator,
                self.device_controller,
                find_tool=self.find_media_tool,
            ),
        )
        object.__setattr__(
            self,
            "preferences_controller",
            PreferencesController(
                self.device_coordinator,
                self.device_controller,
                self.device_controller,
                status=self.status,
            ),
        )
        object.__setattr__(
            self,
            "extras_controller",
            ExtrasController(
                self.device_coordinator,
                self.device_controller,
                self.device_controller,
                status=self.status,
            ),
        )
        object.__setattr__(
            self,
            "games_controller",
            GamesController(
                self.device_coordinator,
                self.device_controller,
                self.device_controller,
                status=self.status,
            ),
        )
        self.library_workspace.changed.connect(self._workspace_artwork_changed)
        self.library_workspace.tracksChanged.connect(self._workspace_tracks_changed)
        self._workspace_artwork_changed()

    def _workspace_artwork_changed(self) -> None:
        self.artwork_controller.set_draft_assets(self.library_workspace.artwork_assets)

    def _workspace_tracks_changed(self, _tracks: object) -> None:
        self._workspace_artwork_changed()
        self.track_model.replace_tracks(self.library_workspace.tracks)

    @classmethod
    def create(cls, application: QApplication) -> "AppContext":
        platform = native_platform_adapter()
        storage = Storage(
            platform,
            transaction_recovery_directory=application_config_file(
                "iOpenPod", "TransactionRecovery", platform_name=platform.name
            ),
        )
        settings = SettingsService(
            create_global_settings_store(storage),
            DeviceSettingsStore(),
            application,
        )
        media_tools = ConfiguredMediaTools(settings)
        theme_manager = ThemeManager(application, settings, application)
        i18n_manager = I18nManager(application, settings, parent=application)
        track_model = TrackTableModel(application)
        album_model = AlbumListModel(track_model, application)
        artist_model = CollectionListModel(
            track_model,
            CollectionKind.ARTIST,
            application,
        )
        genre_model = CollectionListModel(
            track_model,
            CollectionKind.GENRE,
            application,
        )
        tv_show_model = CollectionListModel(
            track_model,
            CollectionKind.TV_SHOW,
            application,
        )
        music_video_model = AlbumListModel(
            track_model,
            application,
            media_kind=MediaKind.MUSIC_VIDEO,
        )
        device_coordinator = DeviceCoordinator(
            storage,
            mix_cover_renderer=render_mix_cover,
            phase_analysis=PhaseAnalysisService(find_tool=media_tools.find),
            genius_analysis=GeniusAnalysisService(
                cache_file=storage.host_cache_file(
                    "iOpenPod", "genius-acoustic-v2.json"
                ),
                decoder=FFmpegGeniusPCMDecoder(find_tool=media_tools.find),
                vocal_factory=installed_genius_vocals,
            ),
            ipod_media_scanner=IPodMediaScanner(
                fingerprinter=FpcalcFingerprinter(find_tool=media_tools.find),
                analysis_cache_file=lambda identity: storage.host_cache_file(
                    "iOpenPod", f"ipod-analysis-v1-{identity}.json"
                ),
            ),
        )
        device_controller = DeviceController(
            device_coordinator,
            track_model,
            settings,
            application,
        )
        artwork_controller = ArtworkController(
            device_coordinator,
            application,
            display_times=device_coordinator.artwork_display_times,
        )
        photo_controller = PhotoController(device_coordinator, application)
        backup_controller = BackupController(
            BackupService(device_coordinator),
            device_controller,
            settings,
            application,
        )
        media_plugins = create_default_plugin_registry()
        conversion_cache = MediaConversionCache(
            storage.host_cache_file(
                "iOpenPod",
                "media-conversion-cache-v1",
            ).path
        )
        cache_file = storage.host_cache_file(
            "iOpenPod",
            "host-media-library-v7.json",
        )
        host_media_controller = HostMediaScanController(
            HostMediaScanner(
                cache_file,
                find_tool=media_tools.find,
                plugins=media_plugins,
            ),
            application,
        )
        ipod_media_controller = IPodMediaScanController(
            device_coordinator,
            device_controller,
            application,
        )
        library_workspace = LibraryWorkspace(application)
        playback_backend = QtPlaybackBackend(device_coordinator, application)
        playback_controller = PlaybackController(
            playback_backend,
            application,
            workspace=library_workspace,
        )
        device_controller.ejectStarted.connect(playback_controller.clear_session)
        lyrics_controller = LyricsController(
            playback_controller, device_coordinator, library_workspace, application
        )
        synesthesia_controller = SynesthesiaController(
            WholeTrackMusicAnalyzer(decoder=FFmpegDecoder(find_tool=media_tools.find)),
            device_coordinator,
            application,
        )
        podcast_controller = PodcastController(
            device_coordinator,
            device_controller,
            application,
            settings=settings,
        )
        podcast_artwork_controller = PodcastArtworkController(
            HttpPodcastArtworkLoader(access=podcast_controller.access),
            application,
            feed_client=FeedparserPodcastClient(access=podcast_controller.access),
        )
        podcast_controller.loginChanged.connect(podcast_artwork_controller.invalidate)
        status = ApplicationStatus(application)
        library_write_controller = LibraryWriteController(
            device_coordinator,
            library_workspace,
            device_controller,
            settings,
            application,
        )
        device_controller.activeIPodChanged.connect(
            library_workspace.active_ipod_changed
        )
        device_controller.activeIPodChanged.connect(
            artwork_controller.active_ipod_changed
        )
        device_controller.activeIPodChanged.connect(
            photo_controller.active_ipod_changed
        )
        i18n_manager.languageChanged.connect(track_model.retranslate)
        i18n_manager.languageChanged.connect(album_model.retranslate)
        i18n_manager.languageChanged.connect(artist_model.retranslate)
        i18n_manager.languageChanged.connect(genre_model.retranslate)
        i18n_manager.languageChanged.connect(tv_show_model.retranslate)
        i18n_manager.languageChanged.connect(music_video_model.retranslate)
        i18n_manager.languageChanged.connect(
            playback_controller.queue_model.retranslate
        )
        i18n_manager.languageChanged.connect(
            playback_controller.history_model.retranslate
        )

        bootloader, firmware = create_firmware_controllers(
            storage, device_controller, device_coordinator, application
        )
        return cls(
            stream_preferences=MediaStreamPreferences(
                storage.host_config_file("iOpenPod", "media-stream-selections.json")
            ),
            device_coordinator=device_coordinator,
            device_controller=device_controller,
            artwork_controller=artwork_controller,
            photo_controller=photo_controller,
            backup_controller=backup_controller,
            host_media_controller=host_media_controller,
            ipod_media_controller=ipod_media_controller,
            playback_controller=playback_controller,
            playback_video_output=playback_backend,
            lyrics_controller=lyrics_controller,
            synesthesia_controller=synesthesia_controller,
            podcast_controller=podcast_controller,
            podcast_artwork_controller=podcast_artwork_controller,
            status=status,
            library_workspace=library_workspace,
            library_write_controller=library_write_controller,
            track_model=track_model,
            album_model=album_model,
            artist_model=artist_model,
            genre_model=genre_model,
            tv_show_model=tv_show_model,
            music_video_model=music_video_model,
            settings=settings,
            find_media_tool=media_tools.find,
            media_plugins=media_plugins,
            conversion_cache=conversion_cache,
            theme_manager=theme_manager,
            i18n_manager=i18n_manager,
            bootloader_controller=bootloader,
            shared_firmware_controller=firmware,
        )

    def shutdown(self) -> None:
        """Flush persistent state and remove installed translators."""

        if self.bootloader_controller is not None:
            self.bootloader_controller.shutdown()
        if self.shared_firmware_controller is not None:
            self.shared_firmware_controller.shutdown()
        self.synesthesia_controller.shutdown()
        self.lyrics_controller.shutdown()
        self.playback_controller.shutdown()
        self.backup_controller.shutdown()
        self.games_controller.shutdown()
        self.extras_controller.shutdown()
        self.tone_conversion_controller.shutdown()
        self.preferences_controller.shutdown()
        self.host_media_controller.shutdown()
        self.ipod_media_controller.shutdown()
        self.podcast_controller.shutdown()
        self.podcast_artwork_controller.shutdown()
        self.library_write_controller.shutdown()
        self.artwork_controller.shutdown()
        self.photo_controller.shutdown()
        self.device_controller.shutdown()
        self.settings.sync()
        self.theme_manager.close()
        self.i18n_manager.close()
