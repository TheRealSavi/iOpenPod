"""Application coordination across Storage, Device Registry, and iPodDB."""

from __future__ import annotations

import contextlib
import logging
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, cast

from device_registry import (
    DEFAULT_DEVICE_REGISTRY,
    SYSINFO_AUTHORITY_FILENAME,
    DeviceEvidence,
    DeviceIdentifier,
    DeviceProfile,
    DeviceRegistry,
    EvidenceAuthority,
    ExtrasSupport,
    FeatureSupport,
    FirmwareTarget,
    IdentificationResult,
    IdentificationStatus,
    UsbIdentifier,
    normalize_product_serial,
    parse_sysinfo,
    parse_sysinfo_extended,
    reconcile_device_metadata,
    resolve_extras_support,
    resolve_preferences_support,
    strongest_values,
)
from iOpenPod.app import developer_flags
from iOpenPod.app.artwork_policy import (
    application_artwork_read_formats,
    application_artwork_root_value,
    application_chapter_formats,
    application_cover_formats,
)
from iOpenPod.app.core.settings.device import (
    DeviceSettings,
    load_device_settings,
    save_device_settings,
)
from iOpenPod.app.display_text import exception_text, source_text
from iOpenPod.app.firmware.bootloader_report import read_bootloader_report
from iOpenPod.app.genius_analysis import (
    GENIUS_AUDIO_DURATION_LIMIT_ISSUE,
    GeniusAnalysisService,
)
from iOpenPod.app.genius_generation import generate_genius_update
from iOpenPod.app.genius_mix_artwork import (
    MixCoverRenderer,
    mix_artwork_format,
    mix_artwork_updates,
)
from iOpenPod.app.genius_mixes import (
    GENIUS_MIX_POLICY,
    MixPolicy,
    MixState,
    supports_mix_creation,
)
from iOpenPod.app.library_sync_helper import (
    LIBRARY_SYNC_HELPER_PATH,
    IPodMediaLibrary,
    IPodMediaScanner,
    IPodMediaScanProgress,
    LibrarySyncHelperCancelledError,
    LibrarySyncHelperError,
    SyncedImage,
    SyncedTrack,
    publish_sync_helper,
    read_track_sync_paths,
    retain_retagged_sync_details,
)
from iOpenPod.app.library_write import WriteItemProgress, WriteProgress
from iOpenPod.app.media.photo_image import photo_viewing_image
from iOpenPod.app.media.progress import MediaPreparationPhase, MediaPreparationProgress
from iOpenPod.app.models.artwork import (
    ArtworkDeferredError,
    ArtworkImage,
    ArtworkRequest,
)
from iOpenPod.app.models.device import (
    ActiveIPod,
    DeviceCandidate,
    DeviceCandidateId,
    DeviceCandidateIssue,
    DeviceCandidateIssueCode,
    DeviceDiscovery,
    DeviceDiscoveryIssue,
    DeviceReadiness,
)
from iOpenPod.app.models.extras import (
    CreateAlarm,
    CreateClockAlarm,
    CreateTone,
    RemoveAlarm,
    SaveAlarm,
)
from iOpenPod.app.models.photos import (
    FULL_RESOLUTION_REQUEST_ID,
    PhotoImage,
    PhotoRequest,
)
from iOpenPod.app.phase_analysis import PhaseAnalysisService
from iOpenPod.app.playback.backend import PlaybackSourceError
from iOpenPod.app.podcasts.models import (
    PodcastIssue,
    PodcastIssueCode,
)
from iOpenPod.app.podcasts.store import LoadedPodcastState, PodcastDeviceStore
from iOpenPod.app.services import (
    alarm_playlists,
    alarm_tones,
    extras,
    firmware_preferences,
    game_download,
    game_installation,
    game_library,
    game_uninstallation,
    games,
    library_initialization,
    library_resources,
    photo_shard_resources,
    volume_presentation,
)
from iOpenPod.app.services.device_storage import (
    ALBUM_ARTWORK_STORAGE_ROOTS,
    GAME_STORAGE_ROOTS,
    capture_folder_storage_bytes,
)
from iOpenPod.app.services.genius_browse import capture_genius_browse
from iOpenPod.app.services.genius_mixes import (
    capture_mix_ownership,
    load_mix_state,
    prepare_mix_changes,
    prune_mix_ownership,
)
from iOpenPod.app.services.ipod_preferences import capture_ipod_preferences
from iOpenPod.app.services.linux_identity import UDEV_RULE_VERSION
from iOpenPod.app.services.phase import (
    PhasePublication,
    capture_phase_selection,
    phase_playlist_changed,
    prepare_phase,
)
from iOpenPod.app.smart_playlist_preview import (
    can_refresh_smart_playlist,
    refresh_smart_playlists,
)
from iPodDB.library import (
    IPodLibrary,
    PhotoPixelFormat,
    PhotoRepresentationKind,
    PhotoThumbnailFormat,
    PlaylistKind,
    resolve_phase_playlist,
)
from iPodDB.library.genius import (
    GeniusCollectionKind,
    GeniusUpdate,
    project_genius_browse,
)
from storage import (
    AccessMode,
    ConcurrentModificationError,
    ConnectionGeneration,
    CopyResult,
    DeviceEntryKind,
    DevicePath,
    DevicePathNotFoundError,
    EjectResult,
    FileFingerprint,
    FileIdentity,
    FilePrecondition,
    FilesystemSession,
    HardwareProbeIssueCode,
    HardwareProbeResult,
    HostPath,
    MountedVolume,
    MountInspectionError,
    RecoverableWriteError,
    ScsiVpdPagePlan,
    SessionClosedError,
    SessionInvalidatedError,
    Storage,
    StorageCapacityError,
    StorageError,
    StorageTransaction,
    TransactionActivity,
    TransactionActivityPhase,
    TransactionDurabilityPendingError,
    TransactionProgress,
    TransactionState,
    VolumeId,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from pathlib import Path

    from iOpenPod.app.backups.models import BackupDeviceContext
    from iOpenPod.app.genius_analysis import (
        GeniusAnalysisIssue,
        GeniusAnalysisProgress,
        GeniusAnalysisResult,
    )
    from iOpenPod.app.library_write import (
        LibraryPreparationRequest,
        LibraryReview,
        LibrarySaveResult,
    )
    from iOpenPod.app.models.extras import ExtrasCatalog, ExtrasChange
    from iOpenPod.app.models.ipod_preferences import (
        IPodPreferenceEdit,
        IPodPreferencesCatalog,
    )
    from iOpenPod.app.playback.backend import PlaybackSource
    from iOpenPod.app.playlist_sync import PlaylistAssociation
    from iPodDB.library import (
        ArtworkGroupReference,
        ArtworkRead,
        CoverFormat,
        GeniusMixArtwork,
        Hash72Material,
        LibraryWritePlan,
        Photo,
        PhotoRead,
        PreparedPhoto,
        Track,
    )
    from storage.content_workspace import ContentWorkspace

logger = logging.getLogger(__name__)

_SYSINFO_PATH = DevicePath("iPod_Control/Device/SysInfo")
_SYSINFO_EXTENDED_PATH = DevicePath("iPod_Control/Device/SysInfoExtended")
_SYSINFO_AUTHORITY_PATH = DevicePath(
    f"iPod_Control/Device/{SYSINFO_AUTHORITY_FILENAME}"
)
_IPOD_CONTROL_PATH = DevicePath("iPod_Control")
_ITUNESDB_PATH = DevicePath("iPod_Control/iTunes/iTunesDB")
_ITUNESCDB_PATH = DevicePath("iPod_Control/iTunes/iTunesCDB")
_HASHINFO_PATH = DevicePath("iPod_Control/Device/HashInfo")
_ARTWORKDB_PATH = DevicePath("iPod_Control/Artwork/ArtworkDB")
_ARTWORK_DIRECTORY = DevicePath("iPod_Control/Artwork")
_PHOTOSDB_PATH = DevicePath("Photos/Photo Database")
_PHOTOS_DIRECTORY = DevicePath("Photos")
_DEVICE_METADATA_LIMIT = 1024 * 1024
# Reading an existing database does not authorize writing beyond hardware limits.
_DATABASE_READ_LIMIT = 1024 * 1024 * 1024
_ARTWORK_PAYLOAD_LIMIT = 32 * 1024 * 1024
# How often a cover read rechecks for a save's Artwork Read Snapshot while
# another thread holds the state lock (ADR-0314).
_ARTWORK_LOCK_POLL_SECONDS = 0.05
_PHOTO_PAYLOAD_LIMIT = 32 * 1024 * 1024
_PHOTO_ORIGINAL_PAYLOAD_LIMIT = 64 * 1024 * 1024
_TRANSACTION_CLEANUP_ISSUE_CODES = {
    DeviceCandidateIssueCode.TRANSACTION_CLEANUP_PENDING,
    DeviceCandidateIssueCode.TRANSACTION_CLEANUP_FLUSH_PENDING,
}
_IPOD_SYSINFO_VPD_PLAN = ScsiVpdPagePlan(
    index_page=0xC0,
    first_data_page=0xC2,
    last_data_page=0xFF,
    scan_range_when_index_empty=True,
)


class DeviceCoordinationError(Exception):
    """Base class for device-workflow failures reported by iOpenPod."""


class DeviceCandidateNotFoundError(DeviceCoordinationError):
    """The requested candidate is no longer in the latest discovery snapshot."""


class DeviceNotSelectableError(DeviceCoordinationError):
    """The requested candidate cannot safely become the Active iPod."""


class DeviceChangedError(DeviceCoordinationError):
    """Identity or database content changed while selection was in progress."""


class DeviceAccessError(DeviceCoordinationError):
    """Storage could not safely access the selected Volume."""


class SyncRecoveryRequiredError(DeviceCoordinationError):
    """An interrupted transaction needs the user's restore-or-keep decision."""

    def __init__(self, recovery_path: str) -> None:
        self.recovery_path = recovery_path
        super().__init__(
            source_text(
                "An interrupted transaction is still present on this iPod. Restore it "
                "or choose Keep Current Contents before another Sync: {path}",
                path=recovery_path,
            )
        )


class SyncRecoveryDeclinedError(DeviceCoordinationError):
    """Recovery was declined, but reloading or flushing needs user attention."""


class SyncRecoveryRestoredError(DeviceCoordinationError):
    """Restoration and cleanup succeeded, but the Library needs manual reloading."""


class SyncCleanupCompletedError(DeviceCoordinationError):
    """Recovery files were removed, but final flush needs safe device ejection."""


class SyncRestoredCleanupPendingError(DeviceCoordinationError):
    """The original files verified; only recovery namespace cleanup remains."""


class DeviceEjectError(DeviceCoordinationError):
    """The Host did not confirm safe removal of the Active iPod."""


class DeviceLibraryLoadError(DeviceCoordinationError):
    """The selected Library could not be parsed or its sidecars committed."""


class DeviceArtworkLoadError(DeviceCoordinationError):
    """Artwork metadata or pixels could not be read and decoded safely."""


class DevicePhotoLoadError(DeviceCoordinationError):
    """Photo metadata or thumbnail pixels could not be read and decoded safely."""


class DeviceTrackExportError(DeviceCoordinationError):
    """A Track could not be safely read from the Active iPod for export."""


class DevicePhotoExportError(DeviceCoordinationError):
    """A Photo could not be safely read from the Active iPod for export."""


@dataclass(frozen=True, slots=True)
class _CandidateRecord:
    mounted_volume: MountedVolume
    candidate: DeviceCandidate
    database_path: DevicePath | None
    hardware_evidence: DeviceEvidence = field(default_factory=DeviceEvidence)
    device_evidence: DeviceEvidence = field(default_factory=DeviceEvidence)
    live_sysinfo_extended: bytes = b""
    persistent_issues: tuple[DeviceCandidateIssue, ...] = ()


@dataclass(slots=True)
class _ActiveConnection:
    session: FilesystemSession
    record: _CandidateRecord
    active_ipod: ActiveIPod
    library_source: IPodLibrary
    sidecar_preconditions: tuple[FilePrecondition, ...] = ()
    phase_precondition: FilePrecondition | None = None


@dataclass(frozen=True, slots=True)
class _VolumePresentationPolicy:
    enabled: bool
    itunes_107_artwork: bool = False


@dataclass(frozen=True, slots=True)
class _PreparedLibraryWrite:
    review: LibraryReview
    transaction: StorageTransaction | None
    presentation_policy: _VolumePresentationPolicy
    temporary_files: contextlib.ExitStack
    files: tuple[FilePrecondition, ...]
    discarded_track_media: tuple[library_resources.DiscardedTrackMedia, ...] = ()
    genius_analysis: GeniusAnalysisResult | None = None
    genius_mix_state: MixState | None = None


@dataclass(frozen=True, slots=True)
class _DevicePlaybackSource:
    reader: Callable[[int, int], bytes]
    byte_count: int
    file_name: str

    def read_at(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise ValueError("Playback Source offsets and lengths must be non-negative")
        if offset >= self.byte_count or length == 0:
            return b""
        return self.reader(
            offset,
            min(length, self.byte_count - offset),
        )


@dataclass(frozen=True, slots=True)
class _IthmbByteCacheKey:
    generation: ConnectionGeneration
    path: DevicePath
    identity: FileIdentity
    offset: int
    length: int


@dataclass(frozen=True, slots=True)
class _ArtworkReadSnapshot:
    """Immutable cover-read state, usable without the state lock (ADR-0314).

    A Library save publishes one while it holds the state lock. ``replaced``
    names the iTHMB files its transaction may replace or remove; ``identities``
    records every other iTHMB file as it was when the save began. Both use
    case-folded path keys because the iPod filesystem ignores case. Outside a
    save, a snapshot is captured under the lock and has no identities.
    """

    active: _ActiveConnection
    library_source: IPodLibrary
    formats: tuple[CoverFormat, ...]
    generation: ConnectionGeneration
    artwork_fingerprint: FileFingerprint | None
    replaced: frozenset[str] = frozenset()
    identities: Mapping[str, FileIdentity] | None = None


def _path_key(path: DevicePath) -> str:
    """Match device paths as the case-insensitive iPod filesystem does."""
    return str(path).casefold()


def _artwork_paths(transaction: StorageTransaction) -> frozenset[str]:
    return frozenset(
        _path_key(path)
        for path in (
            *(write.path for write in transaction.writes),
            *(removal.path for removal in transaction.removals),
        )
        if path.is_relative_to(_ARTWORK_DIRECTORY)
    )


def _ignore_game_progress(
    _progress: game_installation.GameInstallationProgress
    | game_uninstallation.GameRemovalProgress,
) -> None:
    """Allow game workflows to run without a progress observer."""


class DeviceCoordinator:
    """Own one Active iPod while hiding all filesystem mechanics from the GUI.

    This is the deep Application Layer seam.  Discovery and selection both
    revalidate a Storage Connection Generation, Device Registry is only given
    already-read evidence, and iPodDB is only given already-read bytes.
    """

    def __init__(
        self,
        storage: Storage,
        registry: DeviceRegistry = DEFAULT_DEVICE_REGISTRY,
        library_loader: Callable[[bytes], IPodLibrary] = IPodLibrary.parse,
        *,
        ithmb_cache_byte_limit: int = 16 * 1024 * 1024,
        ipod_media_scanner: IPodMediaScanner | None = None,
        genius_analysis: GeniusAnalysisService | None = None,
        mix_cover_renderer: MixCoverRenderer | None = None,
        phase_analysis: PhaseAnalysisService | None = None,
        volume_presentation_enabled: bool = True,
    ) -> None:
        if ithmb_cache_byte_limit <= 0:
            raise ValueError("The iTHMB byte-cache limit must be positive")
        self._storage = storage
        self._registry = registry
        self._library_loader = library_loader
        self._records: dict[DeviceCandidateId, _CandidateRecord] = {}
        self._discovery = DeviceDiscovery(candidates=())
        self._discovery_volumes: dict[DeviceCandidateId, MountedVolume] = {}
        self._active: _ActiveConnection | None = None
        self._extras_catalog: tuple[ActiveIPod, ExtrasCatalog] | None = None
        self._preferences_catalog: tuple[ActiveIPod, IPodPreferencesCatalog] | None = (
            None
        )
        self._prepared_for_save: _PreparedLibraryWrite | None = None
        self._preparation_generation = 0
        self._lock = threading.RLock()
        self._presentation_policy_lock = threading.Lock()
        self._presentation_policy = _VolumePresentationPolicy(
            volume_presentation_enabled
        )
        self._ithmb_cache_byte_limit = ithmb_cache_byte_limit
        # Guards only the iTHMB byte cache, so cover reads never need the
        # state lock that a Library save holds (ADR-0314).
        self._ithmb_lock = threading.Lock()
        self._ithmb_cache_bytes = 0
        self._save_artwork_snapshot: _ArtworkReadSnapshot | None = None
        # Set while selection saves a connection that is not yet published.
        self._selection_save = False
        self._ithmb_bytes: OrderedDict[_IthmbByteCacheKey, bytes] = OrderedDict()
        self._podcast_store = PodcastDeviceStore()
        self._ipod_media_scanner = ipod_media_scanner or IPodMediaScanner()
        self._genius_analysis = genius_analysis or GeniusAnalysisService()
        self._mix_cover_renderer = mix_cover_renderer
        self._phase_analysis = phase_analysis or PhaseAnalysisService()
        self._recovery_observations: dict[
            str, tuple[MountedVolume, FileFingerprint]
        ] = {}
        self._sync_cleanup_path = ""

    @property
    def volume_presentation_enabled(self) -> bool:
        return self._current_presentation_policy().enabled

    def _current_presentation_policy(self) -> _VolumePresentationPolicy:
        with self._presentation_policy_lock:
            return self._presentation_policy

    def set_volume_presentation_enabled(self, enabled: bool) -> None:
        """Retire older policies without making the GUI wait for device I/O."""
        with self._presentation_policy_lock:
            if self._presentation_policy.enabled != enabled:
                self._presentation_policy = replace(
                    self._presentation_policy, enabled=enabled
                )

    def set_itunes_107_artwork(self, enabled: bool) -> None:
        """Capture the artwork choice with each Volume presentation policy."""
        with self._presentation_policy_lock:
            if self._presentation_policy.itunes_107_artwork != enabled:
                self._presentation_policy = replace(
                    self._presentation_policy, itunes_107_artwork=enabled
                )

    @property
    def sync_cleanup_path(self) -> str:
        """Terminal cleanup found while selecting the current iPod."""
        with self._lock:
            return self._sync_cleanup_path

    def _check_sync_recovery(self, session: FilesystemSession) -> str:
        journals = self._terminal_sync_journals(session)
        return str(journals[0][0]) if journals else ""

    def _terminal_sync_journals(
        self, session: FilesystemSession
    ) -> tuple[tuple[DevicePath, TransactionState], ...]:
        try:
            return _terminal_transaction_journals(session)
        except SyncRecoveryRequiredError as error:
            self._recovery_observations[error.recovery_path] = (
                session.mounted_volume,
                session.transaction_journal_fingerprint(
                    DevicePath(error.recovery_path)
                ),
            )
            raise

    @property
    def discovery(self) -> DeviceDiscovery:
        with self._lock:
            return self._discovery

    @property
    def active_ipod(self) -> ActiveIPod | None:
        with self._lock:
            return self._active.active_ipod if self._active is not None else None

    @property
    def active_volume_id(self) -> VolumeId | None:
        """Return the stable Volume Identity for the Active iPod, when loaded."""

        with self._lock:
            if self._active is None:
                return None
            return self._active.record.mounted_volume.volume.id

    def scrobble_context(self, expected: ActiveIPod) -> tuple[str, Callable[[], None]]:
        """Capture stable receipt identity and checks for read-only scrobbling."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError("The Active iPod changed before scrobbling.")
            session = active.session
            identity = active.record.mounted_volume.volume.id.value
        database_path = library_resources.database_path(expected.database_name)

        def checkpoint() -> None:
            with self._lock:
                if self._active is not active or active.active_ipod is not expected:
                    raise DeviceChangedError(
                        "The Active iPod changed during scrobbling."
                    )
            # Storage revalidates the actual connection, including unplugging.
            session.stat(database_path)

        checkpoint()
        if session.fingerprint(database_path) != expected.database_fingerprint:
            raise DeviceChangedError(
                "The iPod Library changed. Reload before scrobbling."
            )
        return identity, checkpoint

    def scan_ipod_media(
        self,
        expected: ActiveIPod,
        progress: Callable[[IPodMediaScanProgress], None],
        cancelled: threading.Event,
    ) -> IPodMediaLibrary:
        """Scan the current iPod files and safely refresh its Sync helper."""

        def checkpoint() -> None:
            if cancelled.is_set():
                raise LibrarySyncHelperCancelledError

        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before its media scan began."
                )
            mounted = active.record.mounted_volume
            # A pre-Review scan supplies evidence only. Sync publishes its helper
            # after the Library transaction has been verified successfully.
            persist = False
            active_session = active.session

        managed_session = (
            self._storage.open_session(mounted, access=AccessMode.READ_WRITE)
            if persist
            else contextlib.nullcontext(active_session)
        )
        database_path = library_resources.database_path(expected.database_name)

        def validate_source() -> None:
            checkpoint()
            with self._lock:
                if self._active is not active or not active_session.is_active:
                    raise DeviceChangedError(
                        "The Active iPod disconnected or changed during its media scan."
                    )
            try:
                fingerprint = session.fingerprint(database_path)
            except DevicePathNotFoundError as error:
                raise DeviceChangedError(
                    "The iPod Library is no longer present. Reload the iPod "
                    "from the Device Picker and try again."
                ) from error
            if fingerprint != expected.database_fingerprint:
                raise DeviceChangedError(
                    "The iPod Library changed during its media scan. Reload and try again."
                )

        with managed_session as session:
            validate_source()
            result = self._ipod_media_scanner.scan(
                session,
                expected.library,
                library_sha256=expected.database_fingerprint.sha256,
                persist=persist,
                checkpoint=checkpoint,
                progress=progress,
                validate_source=validate_source,
                report_read_only=not mounted.volume.capabilities.safe_for_writes,
            )
            validate_source()
        return result

    @contextlib.contextmanager
    def sync_session(
        self, expected: ActiveIPod, *, access: AccessMode = AccessMode.READ_ONLY
    ) -> Generator[FilesystemSession]:
        """Bind Sync checks and helper publication to one exact selected Library."""

        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError("The Active iPod changed. Rescan before Sync.")
            mounted = active.record.mounted_volume
            if not mounted.volume.capabilities.safe_for_writes:
                raise DeviceAccessError(
                    "The iPod is not safely writable. Reconnect on a writable volume."
                )
        with self._storage.open_session(mounted, access=access) as session:

            def validate() -> None:
                with self._lock:
                    if self._active is not active or active.active_ipod is not expected:
                        raise DeviceChangedError("The Active iPod changed during Sync.")
                if (
                    not active.session.is_active
                    or session.fingerprint(
                        library_resources.database_path(expected.database_name)
                    )
                    != expected.database_fingerprint
                ):
                    raise DeviceChangedError(
                        "The iPod Library changed. Reload and review Sync again."
                    )

            validate()
            self._check_sync_recovery(session)
            yield session
            validate()

    def pack_photo_shards(
        self,
        expected: ActiveIPod,
        assets: tuple[PreparedPhoto, ...],
        workspace: ContentWorkspace,
        checkpoint: Callable[[], None],
        *,
        max_file_bytes: int | None = None,
        progress: Callable[[WriteProgress], None] = lambda _: None,
    ) -> tuple[PreparedPhoto, ...]:
        """Pack Photos against one source-checked, read-only device capture."""
        from iPodDB.library import WriteTarget

        if not assets:
            return ()
        checkpoint()
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError("The Active iPod changed. Rescan before Sync.")
            retained = active.library_source.photo_thumbnail_files

        with self.sync_session(expected) as session:

            def validate_photos() -> None:
                checkpoint()
                fingerprint = (
                    session.fingerprint(_PHOTOSDB_PATH)
                    if session.exists(_PHOTOSDB_PATH)
                    else None
                )
                if fingerprint != expected.photos_database_fingerprint:
                    raise DeviceChangedError(
                        "The source Photo Database changed. Reload the Library before preparing changes."
                    )

            validate_photos()
            packed = photo_shard_resources.capture_and_pack(
                session,
                assets,
                retained,
                expected.library.photos,
                workspace,
                checkpoint,
                max_file_bytes=(
                    WriteTarget().max_photo_file_bytes
                    if max_file_bytes is None
                    else max_file_bytes
                ),
                progress=progress,
            )
            validate_photos()
            return packed

    def publish_sync_success(
        self,
        expected: ActiveIPod,
        previous: IPodMediaLibrary | None,
        tracks: tuple[SyncedTrack, ...],
        images: tuple[SyncedImage, ...] = (),
        *,
        playlists: tuple[PlaylistAssociation, ...] = (),
    ) -> IPodMediaLibrary:
        """Refresh the non-authoritative helper after a verified Library commit."""

        with self.sync_session(expected, access=AccessMode.READ_WRITE) as session:
            return publish_sync_helper(
                session,
                expected.library,
                previous,
                tracks,
                images,
                library_sha256=expected.database_fingerprint.sha256,
                playlists=playlists,
            )

    def finalize_sync_success(self, expected: ActiveIPod, recovery_path: str) -> None:
        """Remove recovery payloads only after the committed Library was verified."""

        with self.sync_session(expected, access=AccessMode.READ_WRITE) as session:
            _finalize_committed_transaction(session, DevicePath(recovery_path))

    def recover_failed_sync(
        self,
        expected: ActiveIPod,
        recovery_path: str,
        progress: Callable[[WriteProgress], None] | None = None,
    ) -> None:
        """Restore and clean a failed Sync while its selected device remains bound.

        Storage validates observed publication state before restoring any file. A
        disconnect or conflicting external change retains the journal for recovery.
        """

        with self._lock:
            active = self._active
            if (
                active is None
                or active.active_ipod is not expected
                or not active.session.is_active
            ):
                raise DeviceChangedError(
                    "Reconnect the same iPod to recover the interrupted Sync."
                )
            mounted = active.record.mounted_volume
        with self._storage.open_session(
            mounted, access=AccessMode.READ_WRITE
        ) as session:

            def activity(event: TransactionActivity) -> None:
                if progress is not None:
                    progress(_transaction_activity_progress(event, recovery=True))

            def restoring(event: TransactionProgress) -> None:
                if progress is not None:
                    progress(
                        WriteProgress(
                            "save.recovery.restoring",
                            "Restoring the previous Library. Keep the iPod connected.",
                            completed=event.completed,
                            total=event.total,
                            current_item=str(event.path or ""),
                            unit="files",
                        )
                    )

            recovery = session.inspect_transaction(
                DevicePath(recovery_path), activity=activity
            )
            restored = session.restore_transaction(
                recovery, progress=restoring, activity=activity
            )
            if progress is not None:
                progress(
                    WriteProgress(
                        "save.recovery.cleanup",
                        "Previous Library restored. Removing recovery files…",
                    )
                )
            try:
                flushed = session.finalize_transaction(restored.recovery)
            except TransactionDurabilityPendingError as error:
                _raise_if_cleanup_completed(session, recovery.journal_path, error)
                raise SyncRestoredCleanupPendingError(str(error)) from error
            except StorageError as error:
                raise SyncRestoredCleanupPendingError(str(error)) from error
            if not flushed.complete:
                raise SyncCleanupCompletedError(
                    source_text(
                        "The previous Library was restored and Sync recovery files were removed. "
                        "Safely eject before unplugging; device flushing could not be confirmed. {detail}",
                        detail=flushed.detail,
                    )
                )

    def recover_sync_journal(self, recovery_path: str) -> ActiveIPod:
        """Reconnect to the exact journal's device and restore before loading it.

        A partially published database need not be loadable for recovery. Storage
        validates the journal's Physical Device and Volume identities, and every
        observed file, before it grants restoration authority.
        """
        path = DevicePath(recovery_path)
        with self._lock:
            volumes = self._storage.discover().volumes
            matches: list[MountedVolume] = []
            for mounted in volumes:
                if not mounted.volume.capabilities.safe_for_writes:
                    continue
                with self._storage.open_session(mounted) as session:
                    if session.has_transaction(path):
                        session.read_transaction_state(path)
                        matches.append(mounted)
            if len(matches) != 1:
                raise DeviceChangedError(
                    "Reconnect the same writable iPod. Its recovery journal must "
                    "be present on exactly one connected volume."
                )
            mounted = matches[0]
            with self._storage.open_session(
                mounted, access=AccessMode.READ_WRITE
            ) as session:
                # A previous restoration may have succeeded before cleanup failed.
                # Its verified terminal state needs cleanup, not another rollback.
                try:
                    if (
                        session.read_transaction_state(path)
                        is TransactionState.RESTORED
                    ):
                        flushed = session.finalize_restored_transaction(path)
                    else:
                        recovery = session.inspect_transaction(path)
                        restored = session.restore_transaction(recovery)
                        flushed = session.finalize_transaction(restored.recovery)
                except TransactionDurabilityPendingError as error:
                    try:
                        _raise_if_cleanup_completed(session, path, error)
                    except SyncCleanupCompletedError as completed:
                        self._deactivate_locked()
                        raise SyncRecoveryRestoredError(
                            source_text(
                                "The previous Library was restored. Sync recovery files were removed, "
                                "but device flushing could not be confirmed. Safely eject before unplugging. {detail}",
                                detail=str(error),
                            )
                        ) from completed
                    raise SyncRestoredCleanupPendingError(str(error)) from error
                except StorageError as error:
                    # Cleanup only runs after a verified RESTORED state above.
                    # Failures during inspection/restoration must keep their own
                    # recovery diagnosis, so confirm the journal before classifying.
                    if (
                        session.read_transaction_state(path)
                        is TransactionState.RESTORED
                    ):
                        raise SyncRestoredCleanupPendingError(str(error)) from error
                    raise
                if not flushed.complete:
                    self._deactivate_locked()
                    raise SyncRecoveryRestoredError(
                        source_text(
                            "The previous Library was restored and Sync recovery files were removed. "
                            "Safely eject before unplugging; device flushing could not be confirmed. {detail}",
                            detail=flushed.detail,
                        )
                    )
            self._deactivate_locked()
            try:
                self.discover_devices()
                candidate = self.candidate_id_for_volume(mounted.volume.id)
                if candidate is None:
                    raise DeviceChangedError("The restored iPod is not ready to load.")
                return self.select_device(
                    candidate, reconcile_sidecars=False, initialize_missing=False
                )
            except SyncRecoveryRequiredError:
                # A different pending transaction remains actionable on its own.
                raise
            except Exception as error:
                raise SyncRecoveryRestoredError(
                    source_text(
                        "The previous Library was restored and temporary files were cleaned up. "
                        "The iPod could not be reloaded. Refresh the Device Picker and select it again. {detail}",
                        detail=str(error),
                    )
                ) from error

    def keep_sync_contents(self, recovery_path: str) -> ActiveIPod:
        """Retire one journal without restoring or deleting any Library files.

        The journal is renamed beside its retained payloads. Its original bytes
        remain available for manual diagnosis, but discovery no longer treats it
        as an unresolved operation. This does not certify a successful Sync.
        """
        path = DevicePath(recovery_path)
        if (
            re.fullmatch(
                r"\.iopenpod-recovery/[0-9a-f]{32}/transaction\.json", str(path)
            )
            is None
        ):
            raise DeviceAccessError("The Sync recovery journal path is invalid.")
        namespace = path.parent
        assert namespace is not None
        with self._lock:
            observed = self._recovery_observations.get(recovery_path)
            matches: list[tuple[MountedVolume, FileFingerprint | None]] = []
            for mounted in self._storage.discover().volumes:
                if not mounted.volume.capabilities.safe_for_writes:
                    continue
                if observed is not None and (
                    mounted.physical_device.id != observed[0].physical_device.id
                    or mounted.volume.id != observed[0].volume.id
                ):
                    continue
                with self._storage.open_session(mounted) as session:
                    if observed is not None:
                        # A corrupt journal can be declined because its location
                        # and bytes were observed on this exact Physical Device.
                        matches.append(
                            (
                                mounted,
                                observed[1] if session.has_transaction(path) else None,
                            )
                        )
                    elif session.has_transaction(path):
                        # Results from this run may precede discovery. Validate
                        # their journal identity before accepting a path alone.
                        session.read_transaction_state(path)
                        matches.append(
                            (mounted, session.transaction_journal_fingerprint(path))
                        )
            if len(matches) != 1:
                raise DeviceChangedError(
                    "Reconnect the same writable iPod before keeping its current contents."
                )
            mounted, expected = matches[0]
            if expected is not None:
                self._recovery_observations[recovery_path] = (mounted, expected)
            with self._storage.open_session(
                mounted, access=AccessMode.READ_WRITE
            ) as session:
                if expected is not None:
                    session.decline_transaction(path, expected=expected)
                flushed = session.flush()
            self._recovery_observations.pop(recovery_path, None)
            self._deactivate_locked()
            if not flushed.complete:
                raise SyncRecoveryDeclinedError(
                    source_text(
                        "Current contents were kept and recovery was declined. "
                        "Safely eject before unplugging; device flushing could not be confirmed. {detail}",
                        detail=flushed.detail,
                    )
                )
            try:
                self.discover_devices()
                candidate = self.candidate_id_for_volume(mounted.volume.id)
                if candidate is None:
                    raise DeviceChangedError("The iPod is not ready to load.")
                return self.select_device(
                    candidate, reconcile_metadata=False, reconcile_sidecars=False
                )
            except SyncRecoveryRequiredError:
                raise
            except Exception as error:
                raise SyncRecoveryDeclinedError(
                    source_text(
                        "Current contents were kept and recovery was declined. "
                        "The current Library could not be loaded; the interrupted Sync may "
                        "be incomplete. Recovery copies remain beside declined-transaction.json. "
                        "Refresh the Device Picker after repairing the Library. {detail}",
                        detail=str(error),
                    )
                ) from error

    def cleanup_sync_journal(self, recovery_path: str) -> None:
        """Retry terminal transaction cleanup without restoring the previous Library."""
        path = DevicePath(recovery_path)
        if (
            re.fullmatch(
                r"\.iopenpod-recovery/[0-9a-f]{32}/transaction\.json", str(path)
            )
            is None
        ):
            raise DeviceAccessError("The Sync cleanup journal path is invalid.")
        namespace = path.parent
        assert namespace is not None
        with self._lock:
            matches: list[MountedVolume] = []
            for mounted in self._storage.discover().volumes:
                if not mounted.volume.capabilities.safe_for_writes:
                    continue
                with self._storage.open_session(mounted) as session:
                    if session.has_transaction(path):
                        state = session.read_transaction_state(path)
                        if state not in (
                            TransactionState.COMMITTED,
                            TransactionState.RESTORED,
                        ):
                            raise SyncRecoveryRequiredError(str(path))
                        matches.append(mounted)
                    elif session.exists(namespace):
                        # Storage only removes an empty namespace without its journal.
                        matches.append(mounted)
            if not matches:
                raise DeviceChangedError(
                    "Reconnect the original iPod and retry cleanup. Its Sync cleanup "
                    "journal is not present on a connected writable volume."
                )
            if len(matches) != 1:
                raise DeviceChangedError(
                    "The Sync cleanup journal was found on more than one connected "
                    "volume. Connect only its original iPod and retry cleanup."
                )
            with self._storage.open_session(
                matches[0], access=AccessMode.READ_WRITE
            ) as session:
                try:
                    if not session.has_transaction(path):
                        flushed = session.finalize_missing_transaction(path)
                    elif (
                        session.read_transaction_state(path)
                        is TransactionState.COMMITTED
                    ):
                        flushed = session.finalize_committed_transaction(path)
                    else:
                        flushed = session.finalize_restored_transaction(path)
                except TransactionDurabilityPendingError as error:
                    _raise_if_cleanup_completed(session, path, error)
                    raise
                if not flushed.complete:
                    raise SyncCleanupCompletedError(
                        source_text(
                            "Sync recovery files were removed, but device flushing could not be "
                            "confirmed. Safely eject before unplugging. {detail}",
                            detail=flushed.detail,
                        )
                    )

    def backup_device_context(self) -> BackupDeviceContext | None:
        """Describe the Active iPod for archive association without a Host path."""

        with self._lock:
            return (
                _backup_device_context(self._active)
                if self._active is not None
                else None
            )

    def require_backup_host_paths(self, *paths: Path) -> None:
        """Require backup Host paths to be outside the Active iPod's disk."""

        with self._lock:
            active = self._active
            if active is None:
                return
            for path in paths:
                try:
                    self._storage.require_host_path_off_physical_device(
                        HostPath(path),
                        active.record.mounted_volume,
                    )
                except StorageError as error:
                    raise DeviceAccessError(
                        source_text(
                            "A selected backup path could not be proven to be on another Physical Device: {detail}",
                            detail=str(error),
                        )
                    ) from error

    @contextlib.contextmanager
    def backup_session(
        self,
        expected: ActiveIPod,
        backup_root: Path,
        *,
        access: AccessMode,
    ) -> Generator[tuple[BackupDeviceContext, FilesystemSession]]:
        """Bind one backup operation to the exact Active iPod connection."""

        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before the backup operation began."
                )
            try:
                self._storage.require_host_path_off_physical_device(
                    HostPath(backup_root),
                    active.record.mounted_volume,
                )
            except StorageError as error:
                raise DeviceAccessError(
                    source_text(
                        "The backup location could not be proven to be on another Physical Device: {detail}",
                        detail=str(error),
                    )
                ) from error
            context = _backup_device_context(active)

        if access is AccessMode.READ_ONLY:
            # Capture retains the identity-bound session, but must not retain the
            # coordinator lock. Playback, artwork, and other foreground reads
            # acquire that lock briefly to validate the same Active iPod.
            yield context, active.session
            return

        with self._lock:
            if self._active is not active or not active.session.is_active:
                raise DeviceChangedError(
                    "The Active iPod changed before restore write access opened."
                )
            with self._storage.open_session(
                active.record.mounted_volume,
                access=AccessMode.READ_WRITE,
            ) as session:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The Active iPod changed before restore write access opened."
                    )
                yield context, session

    def candidate_id_for_volume(self, volume_id: VolumeId) -> DeviceCandidateId | None:
        """Resolve one ready candidate by stable Volume Identity.

        Duplicate Volume Identities fail closed instead of choosing an arbitrary
        currently connected candidate.
        """

        with self._lock:
            matches = tuple(
                record.candidate.id
                for record in self._records.values()
                if record.mounted_volume.volume.id == volume_id
                and record.candidate.selectable
            )
        return matches[0] if len(matches) == 1 else None

    def load_podcast_state(self, expected: ActiveIPod) -> LoadedPodcastState:
        """Load, reconcile, and when safe persist Podcast state for this Library."""

        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before Podcast state could be loaded."
                )
            writable = active.record.mounted_volume.volume.capabilities.safe_for_writes
            loaded = self._podcast_store.load(
                active.session,
                expected.library.tracks,
                writable=writable,
            )
            if not loaded.requires_persistence:
                return loaded
            try:
                return self._save_podcast_state(active, expected, loaded)
            except (StorageError, ValueError) as error:
                return replace(
                    loaded,
                    snapshot=replace(
                        loaded.snapshot,
                        writable=False,
                        issues=(
                            *loaded.snapshot.issues,
                            PodcastIssue(
                                PodcastIssueCode.PERSISTENCE_FAILED,
                                "Podcast state was loaded, but its reconciled files "
                                "could not be saved to the iPod.",
                                str(error),
                            ),
                        ),
                    ),
                    requires_persistence=False,
                )

    def load_preferences(
        self, expected: ActiveIPod, cancelled: threading.Event
    ) -> IPodPreferencesCatalog:
        """Capture optional settings without changing Library state or device time."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before loading preferences."
                )

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Loading preferences was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected while loading preferences."
                    )

        checkpoint()
        metadata, _issues = _read_device_metadata(active.session)
        evidence = active.record.hardware_evidence.merged_with(metadata)
        support = resolve_preferences_support(expected.profile, evidence)
        identification = self._registry.identify(evidence)
        if identification.profile != expected.profile:
            raise DeviceChangedError(
                "The iPod identity changed. Select it again before editing preferences."
            )
        catalog = firmware_preferences.read_preferences_catalog(
            active.session,
            expected.profile,
            support,
            firmware_versions=strongest_values(evidence.firmware_versions),
            updater_family_ids=strongest_values(evidence.updater_family_ids),
            checkpoint=checkpoint,
        )
        with self._lock:
            checkpoint()
            self._preferences_catalog = (expected, catalog)
        return catalog

    def save_preferences(
        self,
        expected: ActiveIPod,
        catalog: IPodPreferencesCatalog,
        changes: tuple[IPodPreferenceEdit, ...],
        cancelled: threading.Event,
    ) -> IPodPreferencesCatalog:
        """Publish qualified edits against an issued source and current identity.

        Preferences are optional evidence for Library interpretation, but their
        source and qualification metadata are mandatory preconditions when this
        operation explicitly changes the Preferences file itself.
        """
        if not developer_flags.ENABLE_IPOD_PREFERENCES_WRITES:
            raise DeviceAccessError("Writing iPod preferences is disabled.")

        with self._lock:
            active = self._active
            issued = self._preferences_catalog
            if (
                active is None
                or active.active_ipod is not expected
                or issued is None
                or issued[0] is not expected
                or issued[1] is not catalog
            ):
                raise DeviceChangedError("Preferences changed. Reload before saving.")

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Saving preferences was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected while saving preferences."
                    )

        try:
            with self.sync_session(expected, access=AccessMode.READ_WRITE) as session:
                checkpoint()
                dependencies = tuple(
                    FilePrecondition(
                        path,
                        session.fingerprint(path) if session.exists(path) else None,
                    )
                    for path in (
                        _SYSINFO_PATH,
                        _SYSINFO_EXTENDED_PATH,
                        _SYSINFO_AUTHORITY_PATH,
                    )
                )
                metadata, _issues = _read_device_metadata(session)
                evidence = active.record.hardware_evidence.merged_with(metadata)
                support = resolve_preferences_support(expected.profile, evidence)
                identification = self._registry.identify(evidence)
                if (
                    support != catalog.support
                    or identification.profile != expected.profile
                ):
                    raise DeviceChangedError(
                        "The iPod firmware evidence changed. Reload preferences."
                    )
                transaction = firmware_preferences.prepare_preferences_change(
                    catalog, changes, dependencies=dependencies, checkpoint=checkpoint
                )
                checkpoint()
                library_resources.recheck(session, dependencies)
                library_resources.recheck(
                    session,
                    (firmware_preferences.preferences_source(catalog),),
                )
                if transaction is not None:
                    committed = session.execute_transaction(
                        transaction, checkpoint=checkpoint
                    )
                    if not committed.flush.complete:
                        raise SyncRecoveryRequiredError(
                            str(committed.recovery.journal_path)
                        )
                    try:
                        _finalize_committed_transaction(
                            session, committed.recovery.journal_path
                        )
                    except Exception as error:
                        raise SyncRecoveryRequiredError(
                            str(committed.recovery.journal_path)
                        ) from error
                updated = firmware_preferences.read_preferences_catalog(
                    session,
                    expected.profile,
                    support,
                    firmware_versions=strongest_values(evidence.firmware_versions),
                    updater_family_ids=strongest_values(evidence.updater_family_ids),
                    checkpoint=checkpoint,
                )
                with self._lock:
                    checkpoint()
                    self._preferences_catalog = (expected, updated)
                    # Mini/Video alarms share this artifact. Existing Extras
                    # captures must be refreshed before any subsequent edit.
                    self._extras_catalog = None
                return updated
        except RecoverableWriteError as error:
            raise SyncRecoveryRequiredError(error.recovery_path) from error
        except (MountInspectionError, SessionClosedError, SessionInvalidatedError):
            with self._lock:
                if self._active is active:
                    self._deactivate_locked()
            raise

    def load_extras(
        self, expected: ActiveIPod, cancelled: threading.Event
    ) -> ExtrasCatalog:
        """Read optional Extras independently of Library loading and playback."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before loading Extras."
                )
            support = resolve_extras_support(
                expected.profile, active.record.device_evidence
            )

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Loading Extras was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected while loading Extras."
                    )

        catalog = self._read_extras_catalog(
            active, expected, active.session, support, checkpoint
        )
        with self._lock:
            checkpoint()
            self._extras_catalog = (expected, catalog)
        return catalog

    @staticmethod
    def _read_extras_catalog(
        active: _ActiveConnection,
        expected: ActiveIPod,
        session: FilesystemSession,
        support: ExtrasSupport,
        checkpoint: Callable[[], None],
    ) -> ExtrasCatalog:
        layout = extras.alarm_playlist_layout(support)
        playlists = None
        source = None
        playlist_dependencies: tuple[FilePrecondition, ...] = ()
        if support.alarm_firmware is FirmwareTarget.NANO_5_1_0_2:
            captured = alarm_playlists.capture_sqlite_alarm_playlists(
                session, checkpoint
            )
            playlists = captured.catalog
            playlist_dependencies = captured.dependencies
        elif layout is not None:
            path = library_resources.database_path(expected.database_name)
            if (
                session.exists(path)
                and session.fingerprint(path) == expected.database_fingerprint
            ):
                playlists = active.library_source.alarm_playlists(layout)
                source = FilePrecondition(path, expected.database_fingerprint)
        return extras.read_extras(
            session,
            support,
            checkpoint,
            alarm_playlists=playlists,
            playlist_source=source,
            playlist_dependencies=playlist_dependencies,
        )

    def save_extras(
        self,
        expected: ActiveIPod,
        catalog: ExtrasCatalog,
        change: ExtrasChange,
        cancelled: threading.Event,
    ) -> ExtrasCatalog:
        """Publish an explicit edit against the issued connection and file revision."""
        with self._lock:
            active = self._active
            issued = self._extras_catalog
            if (
                active is None
                or active.active_ipod is not expected
                or issued is None
                or issued[0] is not expected
                or issued[1] is not catalog
            ):
                raise DeviceChangedError("Extras changed. Reload before saving.")

        created_tone_path: str | None = None

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Saving Extras was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected while saving Extras."
                    )
            if (
                isinstance(change, CreateTone)
                or (
                    isinstance(change, SaveAlarm | CreateAlarm)
                    and change.sound is not None
                    and change.sound.tone_name is not None
                )
            ) and catalog.tone_inventory is not None:
                inventories = {catalog.tone_inventory}
                if isinstance(change, CreateTone) and created_tone_path is not None:
                    inventories.add(
                        tuple(sorted((*catalog.tone_inventory, created_tone_path)))
                    )
                if alarm_tones.tone_inventory(session) not in inventories:
                    raise DeviceChangedError(
                        "The iPod's tone collection changed. Reload Extras."
                    )

        try:
            with self.sync_session(expected, access=AccessMode.READ_WRITE) as session:
                checkpoint()
                support = catalog.support
                if support is None:
                    raise DeviceChangedError("Reload Extras before saving.")
                dependencies: tuple[FilePrecondition, ...] = ()
                if isinstance(
                    change,
                    CreateAlarm
                    | CreateClockAlarm
                    | RemoveAlarm
                    | SaveAlarm
                    | CreateTone,
                ):
                    previous_support = support
                    dependencies = tuple(
                        FilePrecondition(
                            path,
                            session.fingerprint(path) if session.exists(path) else None,
                        )
                        for path in (
                            _SYSINFO_PATH,
                            _SYSINFO_EXTENDED_PATH,
                            _SYSINFO_AUTHORITY_PATH,
                        )
                    )
                    metadata, _issues = _read_device_metadata(session)
                    evidence = active.record.hardware_evidence.merged_with(metadata)
                    support = resolve_extras_support(expected.profile, evidence)
                    if support != previous_support:
                        raise DeviceChangedError(
                            "The iPod firmware evidence changed. Reload Extras."
                        )
                dependencies += extras.alarm_sound_preconditions(catalog, change)
                transaction = extras.prepare_change(
                    catalog, change, dependencies=dependencies, checkpoint=checkpoint
                )
                if isinstance(change, CreateTone) and transaction is not None:
                    created_tone_path = str(transaction.writes[0].path)
                checkpoint()
                library_resources.recheck(session, dependencies)
                if transaction is not None:
                    committed = session.execute_transaction(
                        transaction, checkpoint=checkpoint
                    )
                    if not committed.flush.complete:
                        raise SyncRecoveryRequiredError(
                            str(committed.recovery.journal_path)
                        )
                    try:
                        _finalize_committed_transaction(
                            session, committed.recovery.journal_path
                        )
                    except Exception as error:
                        raise SyncRecoveryRequiredError(
                            str(committed.recovery.journal_path)
                        ) from error
                updated = self._read_extras_catalog(
                    active, expected, session, support, checkpoint
                )
                with self._lock:
                    checkpoint()
                    self._extras_catalog = (expected, updated)
                return updated
        except RecoverableWriteError as error:
            raise SyncRecoveryRequiredError(error.recovery_path) from error
        except (MountInspectionError, SessionClosedError, SessionInvalidatedError):
            with self._lock:
                if self._active is active:
                    self._deactivate_locked()
            raise

    def load_installed_games(
        self, expected: ActiveIPod, cancelled: threading.Event
    ) -> game_library.GameCatalog:
        """Read game display metadata without reserving or mutating the device."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before loading games."
                )

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Loading games was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected while loading games."
                    )

        return game_library.read_game_catalog(active.session, checkpoint)

    def games_unavailable_reason(
        self, expected: ActiveIPod, *, blocked_reason: str = ""
    ) -> str:
        """Expose capability qualification without device I/O on the GUI thread."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                return "Select an iPod before preparing game authorization."
            evidence = active.record.device_evidence
            if blocked_reason:
                return games.describe_unavailability(evidence, blocked_reason)
            if not active.record.mounted_volume.volume.capabilities.safe_for_writes:
                return games.describe_unavailability(
                    evidence, source_text("The selected iPod is read-only.")
                )
        return ""

    def games_compatibility(self, expected: ActiveIPod) -> games.GameCompatibility:
        """Capture the compatibility warning without performing device I/O."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before preparing games."
                )
            return games.compatibility(active.record.device_evidence, expected.profile)

    def install_game_authorizations(
        self,
        expected: ActiveIPod,
        cancelled: threading.Event,
        *,
        compatibility: games.GameCompatibility | None = None,
    ) -> games.GamesResult:
        """Merge authorization bytes through an identity-bound Storage Transaction."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before game authorization."
                )

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Game authorization was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected during game authorization."
                    )

        try:
            with self.sync_session(expected, access=AccessMode.READ_WRITE) as session:
                checkpoint()
                dependencies = tuple(
                    FilePrecondition(
                        path,
                        session.fingerprint(path) if session.exists(path) else None,
                    )
                    for path in (
                        _SYSINFO_PATH,
                        _SYSINFO_EXTENDED_PATH,
                        _SYSINFO_AUTHORITY_PATH,
                    )
                )
                metadata, _issues = _read_device_metadata(session)
                evidence = active.record.hardware_evidence.merged_with(metadata)
                family = games.execution_family(
                    evidence, expected.profile, compatibility
                )
                if family != games.execution_family(
                    active.record.device_evidence, expected.profile, compatibility
                ):
                    raise DeviceChangedError("The iPod family changed after selection.")
                guid = _read_device_guid(session, active.record.hardware_evidence)
                if len(guid) != 8:
                    raise DeviceChangedError(
                        "The iPod has no unambiguous FireWire GUID."
                    )
                selected_guid = _read_device_guid(
                    session, active.record.device_evidence
                )
                if guid != selected_guid:
                    raise DeviceChangedError(
                        "The iPod FireWire GUID changed after selection."
                    )
                source, source_guid = games.bundled_source()
                prepared = games.prepare(
                    session,
                    source=source,
                    source_guid=source_guid,
                    destination_guid=guid,
                    family=family,
                    dependencies=dependencies,
                )
                checkpoint()
                library_resources.recheck(session, dependencies)
                if prepared.transaction is not None:
                    committed = session.execute_transaction(
                        prepared.transaction, checkpoint=checkpoint
                    )
                    if not committed.flush.complete:
                        raise SyncRecoveryRequiredError(
                            str(committed.recovery.journal_path)
                        )
                    _finalize_committed_transaction(
                        session, committed.recovery.journal_path
                    )
                return prepared.result
        except RecoverableWriteError as error:
            raise SyncRecoveryRequiredError(error.recovery_path) from error
        except (MountInspectionError, SessionClosedError, SessionInvalidatedError):
            with self._lock:
                if self._active is active:
                    self._deactivate_locked()
            raise

    def install_games(
        self,
        expected: ActiveIPod,
        identifiers: tuple[str, ...],
        cancelled: threading.Event,
        *,
        compatibility: games.GameCompatibility | None = None,
        progress: Callable[
            [game_installation.GameInstallationProgress], None
        ] = _ignore_game_progress,
    ) -> game_library.GameCatalog:
        """Install selected Host games through one create-only transaction."""
        phase = game_installation.GameInstallationPhase
        report = game_installation.GameInstallationProgress
        publication_started = False

        def transaction_progress(value: TransactionProgress) -> None:
            nonlocal publication_started
            if value.state in {TransactionState.PUBLISHING, TransactionState.COMMITTED}:
                publication_started = True
            stage = (
                phase.INSTALLING
                if value.state is TransactionState.PUBLISHING
                else phase.PREPARING
            )
            if value.state is TransactionState.COMMITTED:
                stage = phase.VERIFYING
            progress(report(stage, value.completed, value.total, value.path))

        def transaction_activity(value: TransactionActivity) -> None:
            progress(
                report(
                    phase.VERIFYING if publication_started else phase.PREPARING,
                    value.completed,
                    value.total or 0,
                    value.path,
                )
            )

        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before installing games."
                )

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Installing games was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected while installing games."
                    )

        try:
            progress(report(phase.PREPARING))
            with self.sync_session(expected, access=AccessMode.READ_WRITE) as session:
                checkpoint()
                dependencies = tuple(
                    FilePrecondition(
                        path,
                        session.fingerprint(path) if session.exists(path) else None,
                    )
                    for path in (
                        _SYSINFO_PATH,
                        _SYSINFO_EXTENDED_PATH,
                        _SYSINFO_AUTHORITY_PATH,
                        games.AUTHORIZATION_PATH,
                    )
                )
                metadata, _issues = _read_device_metadata(session)
                evidence = active.record.hardware_evidence.merged_with(metadata)
                family = games.execution_family(
                    evidence, expected.profile, compatibility
                )
                if family != games.execution_family(
                    active.record.device_evidence, expected.profile, compatibility
                ):
                    raise DeviceChangedError("The iPod family changed after selection.")
                if not session.exists(games.AUTHORIZATION_PATH):
                    raise DeviceAccessError(
                        "Prepare game authorization before adding games."
                    )
                packages = game_download.resolve_packages(expected.profile, identifiers)
                with game_installation.prepare_installation(
                    session,
                    packages,
                    dependencies=dependencies,
                    checkpoint=checkpoint,
                    progress=progress,
                ) as prepared:
                    checkpoint()
                    library_resources.recheck(session, dependencies)
                    game_installation.validate_destinations(
                        session, packages, checkpoint
                    )
                    # Empty folders are harmless if staging is interrupted and
                    # reusable on retry. File bytes remain fully transactional.
                    for directory in prepared.directories:
                        checkpoint()
                        session.create_directory(directory)
                    committed = session.execute_transaction(
                        prepared.transaction,
                        checkpoint=checkpoint,
                        progress=transaction_progress,
                        activity=transaction_activity,
                    )
                    if not committed.flush.complete:
                        raise SyncRecoveryRequiredError(
                            str(committed.recovery.journal_path)
                        )
                    progress(report(phase.FINALIZING))
                    _finalize_committed_transaction(
                        session, committed.recovery.journal_path
                    )
                return game_library.read_game_catalog(session, checkpoint)
        except RecoverableWriteError as error:
            raise SyncRecoveryRequiredError(error.recovery_path) from error
        except (MountInspectionError, SessionClosedError, SessionInvalidatedError):
            with self._lock:
                if self._active is active:
                    self._deactivate_locked()
            raise

    def prepare_game_files(
        self,
        expected: ActiveIPod,
        cancelled: threading.Event,
        *,
        progress: Callable[
            [game_installation.GameInstallationProgress], None
        ] = _ignore_game_progress,
    ) -> None:
        """Prepare the complete Host collection before exposing the game picker."""

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Preparing game files was cancelled.")
            with self._lock:
                if (
                    self._active is None
                    or self._active.active_ipod is not expected
                    or not self._active.session.is_active
                ):
                    raise DeviceChangedError(
                        "The Active iPod changed while preparing game files."
                    )

        checkpoint()
        game_download.GameDownloadService().prepare(checkpoint, progress)

    def uninstall_game(
        self,
        expected: ActiveIPod,
        game: game_library.InstalledGame,
        cancelled: threading.Event,
        *,
        progress: Callable[
            [game_uninstallation.GameRemovalProgress], None
        ] = _ignore_game_progress,
    ) -> game_library.GameCatalog:
        """Remove one game's executable, data and stats with verified recovery."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before uninstalling the game."
                )
        if not expected.profile.capabilities.supports_games:
            raise DeviceAccessError("This iPod does not support click-wheel games.")
        phase = game_uninstallation.GameRemovalPhase
        report = game_uninstallation.GameRemovalProgress

        def transaction_progress(value: TransactionProgress) -> None:
            stage = (
                phase.REMOVING
                if value.state is TransactionState.PUBLISHING
                else phase.PREPARING
            )
            if value.state is TransactionState.COMMITTED:
                stage = phase.VERIFYING
            progress(report(stage, value.completed, value.total, value.path))

        def transaction_activity(value: TransactionActivity) -> None:
            progress(
                report(phase.VERIFYING, value.completed, value.total or 0, value.path)
            )

        def checkpoint() -> None:
            if cancelled.is_set():
                raise DeviceAccessError("Uninstalling the game was cancelled.")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The iPod disconnected while uninstalling the game."
                    )

        try:
            progress(report(phase.PREPARING))
            with self.sync_session(expected, access=AccessMode.READ_WRITE) as session:
                checkpoint()
                dependencies = tuple(
                    FilePrecondition(
                        path,
                        session.fingerprint(path) if session.exists(path) else None,
                    )
                    for path in (
                        _SYSINFO_PATH,
                        _SYSINFO_EXTENDED_PATH,
                        _SYSINFO_AUTHORITY_PATH,
                    )
                )
                prepared = game_uninstallation.prepare_uninstallation(
                    session, game, dependencies=dependencies, checkpoint=checkpoint
                )
                checkpoint()
                library_resources.recheck(session, dependencies)
                game_uninstallation.recheck_uninstallation(
                    session, prepared, checkpoint
                )
                committed = session.execute_transaction(
                    prepared.transaction,
                    checkpoint=checkpoint,
                    progress=transaction_progress,
                    activity=transaction_activity,
                )
                if not committed.flush.complete:
                    raise SyncRecoveryRequiredError(
                        str(committed.recovery.journal_path)
                    )
                try:
                    total = len(prepared.directories)
                    for index, directory in enumerate(prepared.directories):
                        checkpoint()
                        progress(report(phase.CLEANING, index, total, directory.path))
                        if session.exists(directory.path):
                            session.remove_empty_directory(directory.path)
                    progress(report(phase.CLEANING, total, total))
                    progress(report(phase.FINALIZING))
                    _finalize_committed_transaction(
                        session, committed.recovery.journal_path
                    )
                except Exception as error:
                    raise SyncRecoveryRequiredError(
                        str(committed.recovery.journal_path)
                    ) from error
                with self._lock:
                    if self._active is active and active.phase_precondition is not None:
                        path = active.phase_precondition.path
                        if any(
                            item.path == path for item in prepared.transaction.removals
                        ):
                            active.phase_precondition = FilePrecondition(path, None)
                return game_library.read_game_catalog(session, checkpoint)
        except RecoverableWriteError as error:
            raise SyncRecoveryRequiredError(error.recovery_path) from error
        except (MountInspectionError, SessionClosedError, SessionInvalidatedError):
            with self._lock:
                if self._active is active:
                    self._deactivate_locked()
            raise

    def save_settings(
        self,
        expected: ActiveIPod,
        previous: DeviceSettings,
        values: dict[str, object],
    ) -> DeviceSettings:
        """Bind settings publication to the selected connection and captured revision."""
        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before settings were saved."
                )
            try:
                with self._storage.open_session(
                    active.record.mounted_volume, access=AccessMode.READ_WRITE
                ) as session:
                    if not active.session.is_active:
                        raise SessionClosedError(
                            "The iPod disconnected before settings were saved."
                        )
                    self._check_sync_recovery(session)
                    return save_device_settings(session, previous, values)
            except (MountInspectionError, SessionClosedError, SessionInvalidatedError):
                self._deactivate_locked()
                raise

    def save_podcast_state(
        self,
        expected: ActiveIPod,
        state: LoadedPodcastState,
    ) -> LoadedPodcastState:
        """Persist an exact Podcast state revision for the current Active iPod."""

        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before Podcast state could be saved."
                )
            return self._save_podcast_state(active, expected, state)

    def _save_podcast_state(
        self,
        active: _ActiveConnection,
        expected: ActiveIPod,
        state: LoadedPodcastState,
    ) -> LoadedPodcastState:
        with self._storage.open_session(
            active.record.mounted_volume,
            access=AccessMode.READ_WRITE,
        ) as session:
            if self._active is not active or not active.session.is_active:
                raise DeviceChangedError(
                    "The Active iPod changed before Podcast state publication."
                )
            if (
                session.fingerprint(
                    library_resources.database_path(expected.database_name)
                )
                != expected.database_fingerprint
            ):
                raise DeviceChangedError(
                    "The iTunesDB changed; reload before saving Podcast state."
                )
            return self._podcast_store.save(session, state)

    def prepare_library(
        self,
        request: LibraryPreparationRequest,
        progress: Callable[[WriteProgress], None],
        cancelled: threading.Event,
        *,
        podcast_state: LoadedPodcastState | None = None,
        podcast_subscriptions: bool = False,
        allow_unchanged: bool = False,
        prepare_phase_companions: bool = True,
    ) -> LibraryReview:
        """Prepare a review with private Host staging and read-only device access.

        Sync may explicitly retain an unchanged review to verify a new association
        or refresh Smart Playlists. Explicit requests can regenerate the SQLite
        firmware projection. Ordinary Library saves require file changes.
        """
        from iOpenPod.app.library_tag_updates import with_rockbox_edits
        from iOpenPod.app.library_write import (
            LibraryReview,
            PreparationCancelledError,
            WriteProgress,
        )
        from iOpenPod.app.sync_bpm import with_missing_bpm
        from iPodDB.library import (
            IssueSeverity,
            LibraryWriteResult,
            WriteChecksum,
            WriteIssue,
            WritePhase,
            WriteResources,
            WriteTarget,
        )

        expected, snapshot = request.source, request.snapshot

        def cancellation_checkpoint() -> None:
            if cancelled.is_set():
                raise PreparationCancelledError

        def checkpoint(
            phase: str,
            message: str,
            *,
            completed: int | None = None,
            total: int | None = None,
            current_item: str = "",
            unit: str = "",
            active_items: tuple[WriteItemProgress, ...] = (),
        ) -> None:
            cancellation_checkpoint()
            progress(
                WriteProgress(
                    phase,
                    message,
                    completed=completed,
                    total=total,
                    current_item=current_item,
                    unit=unit,
                    active_items=active_items,
                )
            )

        def database_progress(phase: WritePhase) -> None:
            labels = {
                WritePhase.VALIDATION: source_text("Validating Library changes"),
                WritePhase.RESOURCES: source_text("Validating required resources"),
                WritePhase.RECONCILIATION: source_text(
                    "Reconciling retained database records"
                ),
                WritePhase.ARTWORK: source_text(
                    "Preparing artwork relationships and assets"
                ),
                WritePhase.SERIALIZATION: source_text("Serializing database artifacts"),
                WritePhase.SIGNING: source_text("Finalizing database signatures"),
                WritePhase.VERIFICATION: source_text(
                    "Reparsing and verifying candidate output"
                ),
            }
            checkpoint(
                "database." + phase.value,
                labels[phase],
                completed=tuple(labels).index(phase) + 1,
                total=len(labels),
                current_item=labels[phase],
                unit="steps",
            )

        with self._lock:
            active = self._active
            self._discard_prepared_write()
            self._preparation_generation += 1
            preparation_generation = self._preparation_generation
            presentation_policy = self._current_presentation_policy()
            if active is None or active.active_ipod.library is not expected.library:
                return LibraryReview(
                    None,
                    LibraryWriteResult(
                        (
                            WriteIssue(
                                "source.changed",
                                "The Active iPod changed. Review the current Library instead.",
                            ),
                        )
                    ),
                )
            source = active.library_source
        plan: LibraryWritePlan | None = None
        resources: WriteResources | None = None
        result: LibraryWriteResult | None = None
        genius_analysis: GeniusAnalysisResult | None = None
        checkpoint("source.check", "Checking source")
        temporary_files = contextlib.ExitStack()
        try:
            if (
                active.session.fingerprint(
                    library_resources.database_path(expected.database_name)
                )
                != expected.database_fingerprint
            ):
                raise DeviceChangedError(
                    "The source iTunesDB changed. Reload the Library before preparing changes."
                )
            if (
                expected.artwork_database_fingerprint is not None
                and active.session.fingerprint(_ARTWORKDB_PATH)
                != expected.artwork_database_fingerprint
            ):
                raise DeviceChangedError(
                    "The source ArtworkDB changed. Reload the Library before preparing changes."
                )
            photos_fingerprint = (
                active.session.fingerprint(_PHOTOSDB_PATH)
                if active.session.exists(_PHOTOSDB_PATH)
                else None
            )
            if photos_fingerprint != expected.photos_database_fingerprint:
                raise DeviceChangedError(
                    "The source Photo Database changed. Reload the Library before preparing changes."
                )
            capabilities = expected.profile.capabilities
            checksum = WriteChecksum(capabilities.database.checksum.value)
            sqlite_checksum = WriteChecksum(capabilities.database.sqlite_checksum.value)
            guid = _read_device_guid(
                active.session,
                active.record.hardware_evidence,
                signing_profile=expected.profile,
            )
            hash72_material: Hash72Material | None = None
            if WriteChecksum.HASH72 in (checksum, sqlite_checksum):
                if active.session.exists(_HASHINFO_PATH):
                    hash72_material = _read_hash72_material(
                        active.session,
                        source.serialize().itunes,
                        guid,
                        max_database_bytes=_DATABASE_READ_LIMIT,
                    )
                else:
                    with contextlib.suppress(ValueError, StorageError):
                        hash72_material = _read_hash72_material(
                            active.session,
                            source.serialize().itunes,
                            guid,
                            max_database_bytes=_DATABASE_READ_LIMIT,
                        )
            sqlite_postprocess_commands: tuple[str, ...] = ()
            sqlite_postprocess_preconditions: tuple[FilePrecondition, ...] = ()
            if capabilities.database.uses_sqlite_database:
                (
                    sqlite_postprocess_commands,
                    sqlite_postprocess_preconditions,
                ) = _read_sqlite_postprocess_commands(active.session)
            target = WriteTarget(
                checksum=checksum,
                supports_lyrics=capabilities.audio.supports_lyrics,
                database_version=capabilities.database.binary_version,
                firewire_guid=guid,
                max_database_bytes=capabilities.database.max_database_bytes,
                compressed_database=capabilities.database.supports_compressed_database,
                sqlite_database=capabilities.database.uses_sqlite_database,
                classic_genius_mixes=(
                    expected.profile.family == "iPod Classic"
                    and supports_mix_creation(expected.profile)
                ),
                genius_mix_artwork_format=mix_artwork_format(expected.profile),
                sqlite_checksum=sqlite_checksum,
                hash72_material=hash72_material,
                sqlite_postprocess_commands=sqlite_postprocess_commands,
                artwork_root_value=application_artwork_root_value(expected.profile),
                include_auxiliary_image_records=(
                    capabilities.artwork.include_auxiliary_image_records
                ),
                photos_root_value=capabilities.artwork.photos_root_value,
                photo_formats=tuple(
                    PhotoThumbnailFormat(
                        f.format_id,
                        f.width,
                        f.height,
                        f.row_bytes,
                        PhotoPixelFormat(f.pixel_format.value),
                    )
                    for f in capabilities.artwork.photo_formats
                ),
                supports_sparse_artwork=capabilities.artwork.supports_sparse_artwork,
                cover_formats=application_cover_formats(expected.profile),
                chapter_formats=application_chapter_formats(expected.profile),
            )
            # Calendar evidence is a best-effort interpretation captured at load.
            # Changing or unreadable Preferences must not block a Library save.
            library_resources.recheck(active.session, active.sidecar_preconditions)
            if active.phase_precondition is not None:
                library_resources.recheck(active.session, (active.phase_precondition,))
            snapshot = resolve_phase_playlist(
                snapshot,
                next((p.playlist_id for p in snapshot.playlists if p.is_phase), 0),
            )
            prepared_snapshot = snapshot
            retained_live_smart_ids = frozenset(
                playlist.playlist_id
                for playlist in source.snapshot.playlists
                if can_refresh_smart_playlist(playlist)
            )
            request = replace(request, snapshot=snapshot)
            genius_update = None
            genius_mix_state = None
            mix_preconditions: tuple[FilePrecondition, ...] = ()
            mix_write = None
            known_collections = {
                collection.collection_id: collection
                for collection in expected.genius.collections
            }
            if (
                len(set(request.remove_genius_collections))
                != len(request.remove_genius_collections)
                or not set(request.remove_genius_collections)
                <= known_collections.keys()
            ):
                raise ValueError(
                    "A selected Genius collection changed. Reload the iPod."
                )
            removed = tuple(
                known_collections[identity]
                for identity in request.remove_genius_collections
            )
            mix_removals = tuple(
                collection.native_playlist_id
                for collection in removed
                if collection.kind is GeniusCollectionKind.MIX
                and collection.native_playlist_id is not None
            )
            if any(
                collection.kind is GeniusCollectionKind.MIX
                and collection.native_playlist_id is None
                for collection in removed
            ):
                raise ValueError("The selected Genius Mix has no native identity.")
            for collection in removed:
                if collection.kind is not GeniusCollectionKind.PLAYLIST:
                    continue
                if any(
                    playlist.playlist_id == collection.native_playlist_id
                    and playlist.kind is PlaylistKind.GENIUS
                    for playlist in expected.library.playlists
                ) and (
                    any(
                        playlist.playlist_id == collection.native_playlist_id
                        for playlist in request.snapshot.playlists
                    )
                    or not request.delete_omissions
                ):
                    raise ValueError(
                        "The selected Genius Playlist was not removed from the draft."
                    )
            if (
                request.add_genius_mixes or request.rotate_genius_mixes or mix_removals
            ) and (
                not supports_mix_creation(expected.profile)
                or (
                    (request.add_genius_mixes or request.rotate_genius_mixes)
                    and not request.regenerate_genius
                )
            ):
                raise ValueError(
                    "Native Genius Mix creation is unavailable for this iPod."
                )

            def genius_checkpoint() -> None:
                # The generator checks every Track and collision probe.
                # Cancellation must not enqueue a GUI event for each check.
                if cancelled.is_set():
                    raise PreparationCancelledError

            if request.regenerate_genius or request.compute_missing_bpm:
                if (
                    request.regenerate_genius
                    and capabilities.genius.playlists is not FeatureSupport.SUPPORTED
                ):
                    raise ValueError(
                        "Native Genius generation requires a supported iPod."
                    )
                checkpoint(
                    "draft.genius",
                    source_text("Preparing music analysis")
                    if request.compute_missing_bpm
                    else source_text("Preparing Genius for music Tracks"),
                )

                def genius_progress(value: GeniusAnalysisProgress) -> None:
                    checkpoint(
                        "draft.genius.audio",
                        source_text("Analyzing music")
                        if request.compute_missing_bpm
                        else source_text("Analyzing music for Genius"),
                        completed=value.completed,
                        total=value.total,
                        current_item=value.title,
                        unit="tracks",
                        active_items=tuple(
                            WriteItemProgress(
                                f"genius:{item.track_id}",
                                item.title,
                                MediaPreparationProgress(
                                    MediaPreparationPhase.ANALYZING,
                                    source_text("Analyzing audio")
                                    if request.compute_missing_bpm
                                    else source_text("Analyzing audio for Genius"),
                                ),
                            )
                            for item in value.active
                        ),
                    )

                if request.compute_missing_bpm:
                    snapshot = with_missing_bpm(snapshot, expected.library, {})
                analysis_snapshot = (
                    snapshot
                    if request.regenerate_genius
                    else replace(
                        snapshot,
                        tracks=tuple(t for t in snapshot.tracks if t.metadata.bpm == 0),
                    )
                )
                analysis_ids = {t.track_id for t in analysis_snapshot.tracks}
                mix_policy = dict(expected.settings.values).get(
                    GENIUS_MIX_POLICY.key, GENIUS_MIX_POLICY.default
                )
                automatic_mixes_enabled = (
                    request.rotate_genius_mixes
                    and GENIUS_MIX_POLICY.validate(mix_policy)
                    and MixPolicy.decode(mix_policy).count > 0
                )
                genius_analysis = self._genius_analysis.analyze(
                    analysis_snapshot,
                    active.session,
                    media=tuple(
                        source
                        for source in request.media
                        if source.media.track_id in analysis_ids
                    ),
                    host_sources=request.genius_host_sources,
                    checkpoint=genius_checkpoint,
                    progress=genius_progress,
                    analyze_vocals=(
                        "focus" in request.add_genius_mixes or automatic_mixes_enabled
                    ),
                    skip_requested=(
                        request.genius_analysis_skip.is_set
                        if request.genius_analysis_skip is not None
                        else None
                    ),
                )
                if request.compute_missing_bpm:
                    snapshot = with_missing_bpm(
                        snapshot, expected.library, genius_analysis.profiles
                    )
                request = replace(request, snapshot=snapshot)
            if request.regenerate_genius:
                assert genius_analysis is not None
                checkpoint(
                    "draft.genius.rank", source_text("Ranking Genius candidates")
                )
                genius_update = generate_genius_update(
                    snapshot,
                    profiles=genius_analysis.profiles,
                    checkpoint=genius_checkpoint,
                )
            if request.add_genius_mixes or request.rotate_genius_mixes or mix_removals:
                genius_update, genius_mix_state, mix_preconditions, mix_write = (
                    prepare_mix_changes(
                        active.session,
                        request,
                        genius_update
                        if genius_update is not None
                        else GeniusUpdate(None),
                        profiles=(
                            None
                            if genius_analysis is None
                            else genius_analysis.profiles
                        ),
                        remove_ids=mix_removals,
                        reserved_artwork_ids=source.artwork_owner_ids,
                    )
                )
            snapshot = refresh_smart_playlists(
                snapshot,
                checkpoint=lambda: checkpoint(
                    "draft.smart_playlists", source_text("Evaluating Smart Playlists")
                ),
            )
            request = with_rockbox_edits(
                replace(request, snapshot=snapshot),
                source,
                prepared_snapshot=prepared_snapshot,
            )
            checkpoint("draft.analysis", "Analyzing changes")
            mix_covers: tuple[GeniusMixArtwork, ...] = ()
            if (
                target.genius_mix_artwork_format is not None
                and not expected.genius_mix_state.error
            ):
                planned_mix_state = genius_mix_state or expected.genius_mix_state
                known_mix_ids = {
                    collection.native_playlist_id
                    for collection in expected.genius.collections
                    if collection.kind is GeniusCollectionKind.MIX
                }
                if genius_update is not None:
                    known_mix_ids.update(
                        m.container_id for m in genius_update.mix_additions
                    )
                before = replace(
                    expected.genius_mix_state,
                    entries=tuple(
                        e
                        for e in expected.genius_mix_state.entries
                        if e.container_id in known_mix_ids
                    ),
                )
                after = replace(
                    planned_mix_state,
                    entries=tuple(
                        e
                        for e in planned_mix_state.entries
                        if e.container_id in known_mix_ids
                    ),
                )
                mix_covers = mix_artwork_updates(
                    before,
                    after,
                    render_cover=self._mix_cover_renderer,
                    size=target.genius_mix_artwork_format.width,
                )
                if mix_covers:
                    ownership = capture_mix_ownership(
                        active.session, expected.genius_mix_state
                    )
                    mix_preconditions = (
                        *tuple(
                            p for p in mix_preconditions if p.path != ownership.path
                        ),
                        ownership,
                    )
            plan = source.analyze(
                source.begin_draft(
                    snapshot,
                    delete_omissions=request.delete_omissions,
                    replace_media=request.replace_media,
                    lyrics_updates=request.lyrics_updates,
                    replace_photos=request.replace_photos,
                    retag_tracks=tuple(
                        update.track_id for update in request.rockbox_media
                    ),
                    regenerate_sqlite=request.regenerate_sqlite
                    and capabilities.database.uses_sqlite_database,
                    rebuild_album_indexes=request.rebuild_album_indexes,
                    repair_podcast_links=request.repair_podcast_links,
                    normalize_podcasts=request.normalize_podcasts,
                    refresh_smart_playlists=tuple(
                        playlist.playlist_id
                        for playlist in snapshot.playlists
                        if can_refresh_smart_playlist(playlist)
                        and playlist.playlist_id in retained_live_smart_ids
                    ),
                    genius_update=genius_update,
                    genius_mix_artwork=mix_covers,
                ),
                target,
            )
            checkpoint("resources.capture", "Capturing required resources")
            request = replace(request, snapshot=plan.draft.snapshot)

            def source_artwork_paths(
                reference: ArtworkGroupReference,
            ) -> tuple[str, ...]:
                paths: dict[str, None] = {}
                for format_ in application_artwork_read_formats(expected.profile):
                    read = source.artwork_read(
                        reference.artwork_id,
                        (format_,),
                        max(format_.width, format_.height),
                        display_time_ms=reference.display_time_ms,
                    )
                    if read is not None:
                        paths.setdefault(read.relative_path, None)
                return tuple(paths)

            captured = library_resources.capture(
                active.session,
                request,
                plan,
                cancellation_checkpoint,
                progress=progress,
                temporary_files=temporary_files,
                source_artwork_display_times=source.artwork_display_times,
                source_artwork_paths=source_artwork_paths,
                source_artwork_file_paths=source.artwork_file_paths,
                source_mix_artwork_paths=source.genius_mix_artwork_paths(
                    tuple(u.mix_id for u in mix_covers)
                ),
                additional_preconditions=(
                    *sqlite_postprocess_preconditions,
                    *mix_preconditions,
                    *(
                        (active.phase_precondition,)
                        if active.phase_precondition
                        else ()
                    ),
                ),
                volume_presentation_enabled=presentation_policy.enabled,
                itunes_107_artwork=presentation_policy.itunes_107_artwork,
                consumed_sidecars=source.consumed_sidecars,
                loaded_sidecars=active.sidecar_preconditions,
            )
            if mix_write is not None:
                captured = replace(
                    captured,
                    genius_mix_write=mix_write,
                )
            resources = captured.resources
            if genius_analysis is not None:
                genius_analysis = genius_analysis.with_tagged_media(resources.lyrics)
            result = source.prepare(plan, resources, progress=database_progress)
            if result.prepared is not None and (
                plan.draft.delete_omissions
                or plan.draft.replace_media
                or plan.draft.genius_update is not None
            ):
                planned_state = genius_mix_state or expected.genius_mix_state
                prior_mix_ids = frozenset(
                    collection.native_playlist_id
                    for collection in expected.genius.collections
                    if collection.kind is GeniusCollectionKind.MIX
                    and collection.native_playlist_id is not None
                )
                if any(e.container_id in prior_mix_ids for e in planned_state.entries):
                    final_browse = project_genius_browse(
                        replace(result.prepared.snapshot, playlists=()),
                        sqlite_library=(
                            result.prepared.sqlite.library
                            if result.prepared.sqlite is not None
                            else None
                        ),
                        classic_mixes=(
                            IPodLibrary(result.prepared.itunes).classic_genius_mixes()
                            if result.prepared.sqlite is None
                            else None
                        ),
                    )
                    if final_browse.issues:
                        raise ValueError("Prepared Genius Mixes could not be verified.")
                    removed_mix_ids = prior_mix_ids - {
                        collection.native_playlist_id
                        for collection in final_browse.collections
                    }
                    if removed_mix_ids:
                        genius_mix_state, state_before, ownership_write = (
                            prune_mix_ownership(
                                active.session,
                                expected.genius_mix_state,
                                planned_state,
                                removed_mix_ids,
                            )
                        )
                        captured = replace(
                            captured,
                            genius_mix_write=ownership_write,
                            files=(
                                *tuple(
                                    f
                                    for f in captured.files
                                    if f.path != state_before.path
                                ),
                                state_before,
                            ),
                        )
            genius_issues: tuple[WriteIssue, ...] = ()
            if genius_analysis is not None:
                checkpoint(
                    "draft.genius.verify",
                    source_text("Verifying music sources")
                    if request.compute_missing_bpm
                    else source_text("Verifying Genius sources"),
                )
                genius_analysis.validate_sources(
                    active.session,
                    checkpoint=cancellation_checkpoint,
                )
                genius_issues = tuple(
                    WriteIssue(
                        issue.code,
                        issue.detail,
                        severity=IssueSeverity.WARNING,
                        phase="resources",
                        subject="track",
                        record_id=issue.track_id,
                    )
                    for issue in genius_analysis.issues
                    if issue.code == GENIUS_AUDIO_DURATION_LIMIT_ISSUE
                )
                other_issues = tuple(
                    issue
                    for issue in genius_analysis.issues
                    if issue.code != GENIUS_AUDIO_DURATION_LIMIT_ISSUE
                )
                if other_issues:
                    track_by_id = {track.track_id: track for track in snapshot.tracks}

                    def issue_detail(issue: GeniusAnalysisIssue) -> str:
                        track = (
                            track_by_id.get(issue.track_id)
                            if issue.track_id is not None
                            else None
                        )
                        if track is None:
                            return issue.detail
                        return (
                            f"{track.title} (Track {track.track_id}, "
                            f"{track.metadata.location}): {issue.detail}"
                        )

                    genius_issues += (
                        WriteIssue(
                            "genius.analysis_warning",
                            (
                                "Some music analysis or cache work was unavailable. "
                                "BPM remains unchanged where no tempo could be measured."
                                if request.compute_missing_bpm
                                else "Some Genius audio analysis or cache work was unavailable. "
                                "Tracks without an audio profile use metadata candidates."
                            ),
                            severity=IssueSeverity.WARNING,
                            phase="resources",
                            detail="\n".join(
                                issue_detail(issue) for issue in other_issues[:10]
                            ),
                        ),
                    )
            result = replace(
                result,
                issues=(
                    *result.issues,
                    *genius_issues,
                    *library_resources.preparation_issues(captured, result.prepared),
                ),
            )
            checkpoint("source.recheck", "Verifying source revision")
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceChangedError(
                        "The Active iPod disconnected or changed during preparation."
                    )
            write = None
            if result.prepared is not None:
                library_resources.recheck_discarded_track_media(
                    active.session, captured.discarded_track_media
                )
                phase_publication = (
                    prepare_phase(
                        active.session,
                        source.snapshot,
                        result.prepared.snapshot,
                        checkpoint=cancellation_checkpoint,
                        analyzer=self._phase_analysis,
                        media_writes=captured.media_writes,
                        skip_requested=request.phase_analysis_skip.is_set,
                        analysis_progress=lambda value: progress(
                            WriteProgress(
                                "resources.phase",
                                value.message,
                                completed=value.completed,
                                total=value.total,
                                current_item=value.title,
                                unit="tracks",
                                eta=value.eta,
                            )
                        ),
                    )
                    if prepare_phase_companions
                    and phase_playlist_changed(
                        source.snapshot, result.prepared.snapshot, captured.media_writes
                    )
                    else PhasePublication(
                        files=(active.phase_precondition,)
                        if active.phase_precondition is not None
                        else (),
                    )
                )
                if active.phase_precondition is not None and any(
                    file.path == active.phase_precondition.path
                    and file != active.phase_precondition
                    for file in phase_publication.files
                ):
                    raise DeviceChangedError(
                        "The Phase Library changed during preparation. Reload the iPod."
                    )
                captured = replace(
                    captured,
                    files=tuple(
                        {
                            file.path: file
                            for file in (*captured.files, *phase_publication.files)
                        }.values()
                    ),
                    phase_writes=phase_publication.writes,
                )
                original = source.serialize()
                write = library_resources.transaction(
                    active.session,
                    captured,
                    result.prepared,
                    original.itunes,
                    original.artwork,
                    original.photos,
                    primary_database=library_resources.database_path(
                        expected.database_name
                    ),
                    allow_unchanged=allow_unchanged or bool(mix_covers),
                )
                if podcast_state is not None:
                    history = self._podcast_store.state_transaction(
                        podcast_state, include_subscriptions=podcast_subscriptions
                    )
                    write = (
                        replace(
                            history,
                            dependencies=(*captured.files, *history.dependencies),
                        )
                        if write is None
                        else replace(
                            write,
                            writes=(*write.writes, *history.writes),
                            dependencies=(*write.dependencies, *history.dependencies),
                        )
                    )
                if write is None:
                    # Association-only Sync has no transaction to validate.
                    library_resources.recheck(active.session, captured.files)
                else:
                    # Validate the complete plan once, after adding Podcast
                    # state, instead of rereading the Library files for each part.
                    active.session.validate_transaction(write)
            review = LibraryReview(
                plan,
                result,
                resources=resources,
                file_changes=library_resources.describe(
                    write, captured.discarded_track_media
                )
                if write is not None
                else (),
            )
            with self._lock:
                if (
                    self._active is active
                    and result.prepared is not None
                    and (write is not None or allow_unchanged)
                    and preparation_generation == self._preparation_generation
                    and presentation_policy is self._current_presentation_policy()
                ):
                    self._prepared_for_save = _PreparedLibraryWrite(
                        review,
                        write,
                        presentation_policy,
                        temporary_files.pop_all(),
                        captured.files,
                        captured.discarded_track_media,
                        genius_analysis,
                        genius_mix_state,
                    )
            return review
        except (StorageError, DeviceChangedError, ValueError, OSError) as error:
            code = "source.unavailable"
            message = "The source could not be verified. Reconnect or reload before reviewing."
            if isinstance(error, StorageCapacityError):
                code = "resources.insufficient_space"
                message = "There is not enough free space to stage these changes and retain recovery data."
            elif isinstance(error, ValueError):
                code = "resources.invalid_input"
                message = "Required resources could not be prepared. Review the details and correct the input."
            elif isinstance(error, OSError):
                code = "resources.host_staging_failed"
                message = source_text(
                    "Temporary Host files could not be prepared. Check free space and file access, then retry."
                )
            return LibraryReview(
                plan,
                LibraryWriteResult(
                    (
                        *(
                            result.issues
                            if result is not None
                            else plan.issues
                            if plan is not None
                            else ()
                        ),
                        WriteIssue(
                            code,
                            message,
                            phase="resources",
                            detail=str(error),
                        ),
                    ),
                    measurements=result.measurements if result is not None else (),
                ),
                resources=resources,
            )
        finally:
            temporary_files.close()

    def save_library(
        self,
        review: LibraryReview,
        expected: ActiveIPod,
        progress: Callable[[WriteProgress], None],
        cancelled: threading.Event,
        *,
        retain_recovery: bool = False,
        validate_sources: Callable[[FilesystemSession], None] | None = None,
    ) -> LibrarySaveResult:
        """Publish the issued review; covers stay readable meanwhile (ADR-0314)."""

        with self._lock:
            self._save_artwork_snapshot = (
                None if self._selection_save else self._artwork_snapshot_for_save()
            )
            try:
                return self._save_library_locked(
                    review,
                    expected,
                    progress,
                    cancelled,
                    retain_recovery=retain_recovery,
                    validate_sources=validate_sources,
                )
            finally:
                self._save_artwork_snapshot = None

    def _artwork_snapshot_for_save(self) -> _ArtworkReadSnapshot | None:
        """Record iTHMB identities before the issued transaction can change them."""

        active, issued = self._active, self._prepared_for_save
        if active is None or issued is None or issued.transaction is None:
            return None
        replaced = _artwork_paths(issued.transaction)
        identities: dict[str, FileIdentity] = {}
        try:
            for name in active.library_source.artwork_file_paths():
                path = DevicePath(name)
                key = _path_key(path)
                if key in replaced or not path.is_relative_to(_ARTWORK_DIRECTORY):
                    continue
                with contextlib.suppress(DevicePathNotFoundError):
                    identities[key] = active.session.file_identity(path)
        except (StorageError, ValueError):
            return None
        return replace(
            self._artwork_snapshot(active),
            replaced=replaced,
            identities=identities,
        )

    def _save_library_locked(
        self,
        review: LibraryReview,
        expected: ActiveIPod,
        progress: Callable[[WriteProgress], None],
        cancelled: threading.Event,
        *,
        retain_recovery: bool,
        validate_sources: Callable[[FilesystemSession], None] | None,
    ) -> LibrarySaveResult:
        """Publish the issued review and clean its verified transaction by default.

        Sync explicitly retains recovery until its post-commit provenance step,
        then owns finalization. Ordinary saves must not leave that work to callers.
        Caller-owned source assertions run before staging and publication using
        this save's bound Filesystem Session.
        """
        from iOpenPod.app.library_write import (
            LibrarySaveResult,
            PreparationCancelledError,
            WriteProgress,
        )
        from iPodDB.library import (
            IssueSeverity,
            WriteIssue,
        )

        def failure(
            code: str, message: str, detail: str = "", recovery: str = ""
        ) -> LibrarySaveResult:
            return LibrarySaveResult(
                (
                    WriteIssue(
                        code,
                        message,
                        phase="save",
                        detail=detail,
                        artifact=str(
                            library_resources.database_path(expected.database_name)
                        ),
                    ),
                ),
                recovery_path=recovery,
            )

        with self._lock:
            active = self._active
            issued = self._prepared_for_save
            plan, prepared = review.plan, review.result.prepared
            if (
                active is None
                or active.active_ipod.library is not expected.library
                or issued is None
                or review is not issued.review
                or issued.presentation_policy is not self._current_presentation_policy()
                or plan is None
                or prepared is None
                or prepared.source_revision
                != active.library_source.begin_draft().source_revision
            ):
                return failure(
                    "save.stale",
                    "The review no longer belongs to the Active iPod. Prepare again.",
                )
            if issued.discarded_track_media and retain_recovery:
                return failure(
                    "save.incompatible_recovery",
                    "Permanent Track deletion requires ordinary Library save cleanup.",
                )
            # Construct the next authoritative source before touching the device.
            updated_source = IPodLibrary.parse(
                prepared.itunes, device_time=active.library_source.device_time
            ).with_phase_playlist(
                next(
                    (p.playlist_id for p in prepared.snapshot.playlists if p.is_phase),
                    0,
                )
            )
            if prepared.artwork is not None:
                updated_source = updated_source.with_artwork(prepared.artwork)
            if prepared.photos is not None:
                updated_source = updated_source.with_photos(prepared.photos)
            if updated_source.snapshot != prepared.snapshot:
                return failure(
                    "save.verification_failed",
                    "The prepared Library did not verify.",
                )
            try:
                with self._storage.open_session(
                    active.record.mounted_volume, access=AccessMode.READ_WRITE
                ) as session:

                    def cancel_checkpoint() -> None:
                        if cancelled.is_set():
                            raise PreparationCancelledError
                        if self._active is not active or not active.session.is_active:
                            raise DeviceChangedError(
                                "The Active iPod changed during staging"
                            )

                    def checkpoint() -> None:
                        if cancelled.is_set():
                            raise PreparationCancelledError
                        if self._active is not active or not active.session.is_active:
                            raise DeviceChangedError(
                                "The Active iPod changed before publication"
                            )
                        # Database fingerprints are already transaction write
                        # preconditions or dependencies. Storage checks the full
                        # set before staging and again before publication. Keep
                        # only application-owned checks at this callback.
                        if (
                            plan.requires_sidecar_inventory
                            and library_resources.pending_sidecars(
                                session,
                                tuple(file.path for file in issued.files)
                                if issued.transaction is None
                                else tuple(
                                    file.path
                                    for file in issued.transaction.dependencies
                                )
                                + tuple(
                                    write.path for write in issued.transaction.writes
                                )
                                + tuple(
                                    removal.path
                                    for removal in issued.transaction.removals
                                ),
                            )
                        ):
                            raise DeviceChangedError(
                                "Playback sidecars appeared after review; reload before retrying"
                            )
                        if plan.target.firewire_guid and (
                            _read_device_guid(
                                session,
                                active.record.hardware_evidence,
                                signing_profile=expected.profile,
                            )
                            != plan.target.firewire_guid
                        ):
                            raise DeviceChangedError(
                                "The device signing identity changed"
                            )
                        if plan.target.hash72_material is not None:
                            try:
                                material = _read_hash72_material(
                                    session,
                                    active.library_source.serialize().itunes,
                                    plan.target.firewire_guid,
                                    max_database_bytes=_DATABASE_READ_LIMIT,
                                )
                            except ValueError as error:
                                raise DeviceChangedError(
                                    "The device HASH72 signing material changed"
                                ) from error
                            if not material.matches(plan.target.hash72_material):
                                raise DeviceChangedError(
                                    "The device HASH72 signing material changed"
                                )
                        if validate_sources is not None:
                            validate_sources(session)
                        if issued.genius_analysis is not None:
                            issued.genius_analysis.validate_sources(
                                session,
                                checkpoint=cancel_checkpoint,
                            )

                    progress(
                        WriteProgress(
                            "save.source_check", "Checking the reviewed source"
                        )
                    )
                    checkpoint()
                    library_resources.recheck_discarded_track_media(
                        session, issued.discarded_track_media
                    )
                    if issued.transaction is None:
                        if prepared.snapshot != expected.library:
                            return failure(
                                "save.verification_failed",
                                "An unchanged review must retain the existing Library.",
                            )
                        library_resources.recheck(session, issued.files)
                        checkpoint()
                        self._discard_prepared_write()
                        return LibrarySaveResult((), expected)
                    progress(
                        WriteProgress(
                            "save.storage_transaction",
                            "Staging and verifying Library files…",
                        )
                    )

                    def transaction_progress(event: TransactionProgress) -> None:
                        progress(
                            WriteProgress(
                                "save.storage." + event.state.value,
                                _transaction_progress_text(event),
                                completed=event.completed,
                                total=event.total,
                                current_item=str(event.path or ""),
                                unit="files",
                            )
                        )
                        if event.state is TransactionState.PREPARED:
                            checkpoint()
                            library_resources.recheck_discarded_track_media(
                                session, issued.discarded_track_media
                            )

                    transaction = issued.transaction
                    if not retain_recovery:
                        # Sync publishes its own provenance after committing. An
                        # ordinary save must carry existing associations through
                        # known tag rewrites without claiming a new Host Sync.
                        replaced = set(plan.required_media) | set(
                            plan.draft.replace_media
                        )
                        database_path = library_resources.database_path(
                            expected.database_name
                        )
                        transaction = retain_retagged_sync_details(
                            session,
                            transaction,
                            expected.library,
                            updated_source.snapshot,
                            tuple(
                                identity
                                for identity in plan.required_lyrics
                                if identity not in replaced
                            ),
                            library_sha256=next(
                                (
                                    write.content.sha256
                                    for write in transaction.writes
                                    if write.path == database_path
                                ),
                                expected.database_fingerprint.sha256,
                            ),
                        )
                    # Build optional browse state before publication, using the
                    # prepared companion when it changes. Post-commit display
                    # reads must not turn a verified save into a failed save.
                    updated_genius = capture_genius_browse(
                        session,
                        updated_source.snapshot,
                        sqlite=expected.profile.capabilities.database.uses_sqlite_database,
                        classic_mixes=(
                            updated_source.classic_genius_mixes()
                            if not expected.profile.capabilities.database.uses_sqlite_database
                            else None
                        ),
                        excluded_sidecars=frozenset(
                            removal.path.name.casefold()
                            for removal in transaction.removals
                            if removal.path.is_relative_to(
                                DevicePath("iPod_Control/iTunes")
                            )
                        ),
                        sqlite_library=(
                            prepared.sqlite.library
                            if prepared.sqlite is not None
                            else None
                        ),
                    )
                    published = self._save_artwork_snapshot
                    if (
                        published is not None
                        and not _artwork_paths(transaction) <= published.replaced
                    ):
                        # Never read an iTHMB file the transaction may replace.
                        self._save_artwork_snapshot = None
                    committed = session.execute_transaction(
                        transaction,
                        checkpoint=cancel_checkpoint,
                        progress=transaction_progress,
                        activity=lambda event: progress(
                            _transaction_activity_progress(event)
                        ),
                    )
                    # Storage verified the entire committed artifact by SHA-256.
                    fingerprints = {
                        file.path: file.fingerprint for file in committed.recovery.files
                    }
                    primary_database = library_resources.database_path(
                        expected.database_name
                    )
                    database_fingerprint = fingerprints[primary_database]
                    assert database_fingerprint is not None
                    updated = replace(
                        expected,
                        library=updated_source.snapshot,
                        database_fingerprint=database_fingerprint,
                        artwork_database_fingerprint=fingerprints[_ARTWORKDB_PATH],
                        artwork_files_revision=expected.artwork_files_revision
                        + bool(_artwork_paths(transaction)),
                        photos_database_fingerprint=fingerprints[_PHOTOSDB_PATH],
                        artwork_repairs_pending=bool(updated_source.artwork_repairs)
                        or updated_source.artwork_geometry_repairs_pending(
                            application_cover_formats(expected.profile)
                        ),
                        photos_repairs_pending=bool(updated_source.photos_repairs),
                        genius=updated_genius,
                        genius_mix_state=issued.genius_mix_state
                        or expected.genius_mix_state,
                    )
                    active.library_source = updated_source
                    if active.phase_precondition is not None:
                        path = active.phase_precondition.path
                        active.phase_precondition = FilePrecondition(
                            path,
                            fingerprints.get(
                                path, active.phase_precondition.fingerprint
                            ),
                        )
                    active.sidecar_preconditions = tuple(
                        FilePrecondition(
                            file.path, fingerprints.get(file.path, file.fingerprint)
                        )
                        for file in active.sidecar_preconditions
                        if not any(
                            r.path == file.path for r in issued.transaction.removals
                        )
                    )
                    active.active_ipod = updated
                    self._discard_prepared_write()
                    self._clear_ithmb_bytes()
                    issues: tuple[WriteIssue, ...] = (
                        ()
                        if committed.flush.complete
                        else (
                            WriteIssue(
                                "save.flush_incomplete",
                                "Library changes were verified, but the system could not confirm a complete device flush. Use the operating system's safe eject before unplugging.",
                                severity=IssueSeverity.WARNING,
                                phase="save",
                                detail=committed.flush.detail,
                            ),
                        )
                    )
                    if issued.genius_analysis is not None:
                        try:
                            self._genius_analysis.remember_committed(
                                issued.genius_analysis,
                                updated.library,
                                session,
                                fingerprints,
                            )
                        except Exception as error:
                            # This disposable Host cache cannot undo a verified
                            # Library commit or turn it into a failed save.
                            issues += (
                                WriteIssue(
                                    "save.genius_cache_warning",
                                    "Library changes were saved, but Genius audio profiles could not be cached for the iPod. A later Sync may repeat audio analysis.",
                                    severity=IssueSeverity.WARNING,
                                    phase="save",
                                    detail=exception_text(error),
                                ),
                            )
                    if (
                        not retain_recovery
                        and any(
                            change.subject == "track" and change.action == "delete"
                            for change in plan.changes
                        )
                        and not any(
                            write.path == LIBRARY_SYNC_HELPER_PATH
                            for write in transaction.writes
                        )
                    ):
                        # Sync refreshes its helper separately. Ordinary removals
                        # must also prune cached identities after verified commit,
                        # without inventing new Sync Details or creating a cache.
                        try:
                            if session.exists(LIBRARY_SYNC_HELPER_PATH):
                                helper = publish_sync_helper(
                                    session,
                                    updated.library,
                                    None,
                                    (),
                                    library_sha256=database_fingerprint.sha256,
                                )
                                issues += tuple(
                                    WriteIssue(
                                        "save.sync_helper_warning",
                                        item.detail,
                                        severity=IssueSeverity.WARNING,
                                        phase="save",
                                    )
                                    for item in helper.issues
                                )
                        except Exception as error:
                            # The Library is already committed; keep its accepted
                            # state even if this non-authoritative cache fails.
                            issues += (
                                WriteIssue(
                                    "save.sync_helper_failed",
                                    "Library changes were saved, but Sync history could not be updated. "
                                    "Keep the iPod connected and rescan before another Sync.",
                                    severity=IssueSeverity.WARNING,
                                    phase="save",
                                    detail=exception_text(error),
                                ),
                            )
                    if (
                        issued.presentation_policy.enabled
                        and expected.library.device_name != updated.library.device_name
                    ):
                        details = volume_presentation.apply_native(
                            session, updated.library.device_name
                        )
                        if details:
                            issues += (
                                WriteIssue(
                                    "save.volume_presentation_incomplete",
                                    "The iPod name was saved, but its desktop name or icon could not be applied exactly.",
                                    severity=IssueSeverity.WARNING,
                                    phase="save",
                                    detail="\n".join(details),
                                ),
                            )
                    recovery_path = str(committed.recovery.journal_path)
                    recovery_finalized = False
                    if not retain_recovery:
                        try:
                            progress(
                                WriteProgress(
                                    "save.cleanup",
                                    "Cleaning verified Library recovery files…",
                                )
                            )
                            _finalize_committed_transaction(
                                session, committed.recovery.journal_path
                            )
                            recovery_path = ""
                            recovery_finalized = True
                        except SyncCleanupCompletedError as error:
                            recovery_path = ""
                            issues += (
                                WriteIssue(
                                    "save.cleanup_flush_pending",
                                    "Library changes were saved and recovery files were removed, "
                                    "but the final device flush could not be confirmed. "
                                    "Safely eject before unplugging.",
                                    severity=IssueSeverity.WARNING,
                                    phase="save",
                                    detail=str(error),
                                ),
                            )
                        except Exception as error:
                            # Publication is already verified. A cleanup failure
                            # must never turn the accepted Library into a failed save.
                            issues += (
                                WriteIssue(
                                    "save.cleanup_pending",
                                    "Library changes were saved, but recovery-file cleanup "
                                    "could not finish. Reload the iPod to retry cleanup.",
                                    severity=IssueSeverity.WARNING,
                                    phase="save",
                                    detail=str(error),
                                    artifact=recovery_path,
                                ),
                            )
                    if issued.discarded_track_media:
                        if not recovery_finalized or not committed.flush.complete:
                            issues += (
                                WriteIssue(
                                    "save.media_deletion_skipped",
                                    "The Library was saved, but obsolete Track files remain because device durability or recovery cleanup could not be confirmed.",
                                    severity=IssueSeverity.WARNING,
                                    phase="save",
                                ),
                            )
                        else:
                            failed: list[str] = []
                            deleted = 0
                            total = len(issued.discarded_track_media)
                            progress(
                                WriteProgress(
                                    "save.media_deletion",
                                    "Deleting obsolete Track files.",
                                    completed=0,
                                    total=total,
                                    unit="files",
                                )
                            )
                            for index, file in enumerate(issued.discarded_track_media):
                                try:
                                    session.delete_unrecoverably(
                                        file.path, expected=file.identity
                                    )
                                    deleted += 1
                                except StorageError as error:
                                    failed.append(f"{file.path}: {error}")
                                    if not session.is_active:
                                        failed.extend(
                                            str(item.path)
                                            for item in issued.discarded_track_media[
                                                index + 1 :
                                            ]
                                        )
                                        break
                                if (index + 1) % 25 == 0 or index + 1 == total:
                                    progress(
                                        WriteProgress(
                                            "save.media_deletion",
                                            "Deleting obsolete Track files.",
                                            completed=index + 1,
                                            total=total,
                                            unit="files",
                                        )
                                    )
                            if failed:
                                issues += (
                                    WriteIssue(
                                        "save.media_deletion_incomplete",
                                        f"The Library was saved, but {len(failed)} obsolete Track files could not be deleted.",
                                        severity=IssueSeverity.WARNING,
                                        phase="save",
                                        detail="\n".join(failed[:10]),
                                    ),
                                )
                            if deleted:
                                try:
                                    deletion_flush = session.flush()
                                    if not deletion_flush.complete:
                                        raise StorageError(deletion_flush.detail)
                                except (StorageError, OSError) as error:
                                    issues += (
                                        WriteIssue(
                                            "save.media_deletion_flush_pending",
                                            "Track files were deleted, but the device flush could not be confirmed. Safely eject before unplugging.",
                                            severity=IssueSeverity.WARNING,
                                            phase="save",
                                            detail=str(error),
                                        ),
                                    )
                    return LibrarySaveResult(issues, updated, recovery_path)
            except RecoverableWriteError as error:
                self._discard_prepared_write()
                if not error.publication_started and isinstance(
                    error.__cause__, PreparationCancelledError
                ):
                    return failure(
                        "save.cancelled",
                        "Saving was cancelled.",
                        recovery=error.recovery_path,
                    )
                return failure(
                    "save.recovery_required"
                    if error.publication_started
                    else "save.failed",
                    "Saving could not be verified. Reload the iPod before retrying; a recovery copy may be available.",
                    str(error),
                    error.recovery_path,
                )
            except (StorageError, DeviceChangedError, LibrarySyncHelperError) as error:
                return failure(
                    "save.source_unavailable",
                    "The iPod could not be saved. Reconnect or reload before retrying.",
                    str(error),
                )

    @property
    def cached_ithmb_byte_count(self) -> int:
        with self._ithmb_lock:
            return self._ithmb_cache_bytes

    def discover_devices(self, *, refresh_known: bool = True) -> DeviceDiscovery:
        """Replace candidate state from one complete Storage discovery pass."""

        with self._lock:
            result = self._storage.discover()
            records = tuple(
                record
                for item in result.volumes
                if (record := self._discover_record(item, refresh_known)) is not None
            )
            records = tuple(
                sorted(
                    records,
                    key=lambda item: (
                        item.candidate.display_name.casefold(),
                        item.candidate.id.value,
                    ),
                )
            )
            self._records = {record.candidate.id: record for record in records}
            self._discovery_volumes = {
                DeviceCandidateId(item.connection_generation.value): item
                for item in result.volumes
            }
            active_id = self._reconcile_active_connection(
                refresh_candidate=refresh_known,
            )
            self._discovery = DeviceDiscovery(
                candidates=tuple(record.candidate for record in records),
                issues=tuple(
                    DeviceDiscoveryIssue(issue.source, issue.detail)
                    for issue in result.issues
                ),
                active_candidate_id=active_id,
            )
            return self._discovery

    def _discover_record(
        self, mounted: MountedVolume, refresh_known: bool
    ) -> _CandidateRecord | None:
        previous = self._records.get(
            DeviceCandidateId(mounted.connection_generation.value)
        )
        current: _CandidateRecord | None
        try:
            if (
                not refresh_known
                and previous is not None
                and previous.candidate.readiness is DeviceReadiness.READY
                and self._discovery_volumes.get(previous.candidate.id) == mounted
            ):
                with self._storage.open_session(mounted) as session:
                    self._check_sync_recovery(session)
                current = previous
            else:
                current = self._inspect_mounted_volume(mounted)
            active = self._active
            if (
                current is not None
                and previous is not None
                and active is not None
                and active.record.mounted_volume.connection_generation
                == mounted.connection_generation
            ):
                with self._storage.open_session(mounted) as session:
                    self._sync_cleanup_path = self._check_sync_recovery(session)
                cleanup_issues = tuple(
                    issue
                    for issue in previous.persistent_issues
                    if issue.code
                    is DeviceCandidateIssueCode.TRANSACTION_CLEANUP_FLUSH_PENDING
                    or (
                        issue.code
                        is DeviceCandidateIssueCode.TRANSACTION_CLEANUP_PENDING
                        and self._sync_cleanup_path
                    )
                )
                current = replace(
                    current,
                    candidate=replace(
                        current.candidate,
                        issues=tuple(
                            issue
                            for issue in current.candidate.issues
                            if issue.code not in _TRANSACTION_CLEANUP_ISSUE_CODES
                        )
                        + cleanup_issues,
                    ),
                    persistent_issues=tuple(
                        issue
                        for issue in current.persistent_issues
                        if issue.code not in _TRANSACTION_CLEANUP_ISSUE_CODES
                    )
                    + cleanup_issues,
                )
            if (
                current is not None
                and current.candidate.readiness is DeviceReadiness.INSPECTION_FAILED
                and (
                    previous is None
                    or previous.candidate.readiness != current.candidate.readiness
                    or previous.candidate.issues != current.candidate.issues
                )
            ):
                logger.warning(
                    "Could not prepare device access at %s: %s",
                    mounted.mount_point.path,
                    "; ".join(issue.detail for issue in current.candidate.issues),
                )
            return current
        except SyncRecoveryRequiredError as error:
            # Discovery must still list every other iPod. Selection opens the
            # recovery choice before parsing this iPod's interrupted Library.
            hardware = _hardware_evidence(mounted)
            record = previous or _inspection_failed_record(
                mounted,
                self._registry.identify(hardware),
                hardware,
                StorageError(str(error)),
            )
            return replace(
                record,
                candidate=replace(
                    record.candidate,
                    readiness=DeviceReadiness.SYNC_RECOVERY_REQUIRED,
                    issues=(),
                ),
            )

    def select_device(
        self,
        candidate_id: DeviceCandidateId,
        *,
        reconcile_metadata: bool = True,
        reconcile_sidecars: bool = True,
        initialize_missing: bool = True,
        cancelled: threading.Event | None = None,
    ) -> ActiveIPod:
        """Commit captured sidecars before exposing the selected Library.

        Recovery reloads disable reconciliation to show the restored or explicitly
        kept database without immediately changing the user's recovery outcome.
        """

        from iOpenPod.app.library_write import PreparationCancelledError

        cancellation = cancelled if cancelled is not None else threading.Event()
        if cancellation.is_set():
            raise PreparationCancelledError("Device loading was cancelled.")
        with self._lock:
            self._deactivate_locked()
            record = self._records.get(candidate_id)
            if record is None:
                raise DeviceCandidateNotFoundError(
                    "This device is no longer connected. Refresh the Device Picker."
                )
            # Metadata reconciliation may normalize disagreeing files. Preserve
            # captured evidence so that does not silently resolve a display conflict.
            summary_evidence = record.device_evidence
            record = replace(
                record,
                candidate=replace(
                    record.candidate,
                    issues=tuple(
                        issue
                        for issue in record.candidate.issues
                        if issue.code not in _TRANSACTION_CLEANUP_ISSUE_CODES
                    ),
                ),
                persistent_issues=tuple(
                    issue
                    for issue in record.persistent_issues
                    if issue.code not in _TRANSACTION_CLEANUP_ISSUE_CODES
                ),
            )
            if not record.candidate.selectable:
                raise DeviceNotSelectableError(
                    source_text(
                        "{name} is not ready to load ({readiness}).",
                        name=record.candidate.display_name,
                        readiness=record.candidate.readiness.value,
                    )
                )

            try:
                with self._storage.open_session(
                    record.mounted_volume
                ) as preflight_session:
                    self._sync_cleanup_path = self._check_sync_recovery(
                        preflight_session
                    )
            except StorageError as error:
                raise DeviceAccessError(str(error)) from error
            if reconcile_metadata:
                cleanup_issues = self._cleanup_selected_transactions(record)
                for issue in cleanup_issues:
                    record = _with_persistent_issue(record, issue)
                if (
                    initialize_missing
                    and record.candidate.readiness
                    is DeviceReadiness.DATABASE_INITIALIZABLE
                ):
                    record = self._initialize_missing_database(record)
                record = self._reconcile_device_metadata(record)
            self._records[candidate_id] = record

            try:
                session = self._storage.open_session(
                    record.mounted_volume,
                    access=AccessMode.READ_ONLY,
                )
            except StorageError as error:
                raise DeviceAccessError(str(error)) from error

            try:
                current = self._inspect_open_session(
                    session,
                    record.hardware_evidence,
                    live_sysinfo_extended=record.live_sysinfo_extended,
                    persistent_issues=record.persistent_issues,
                )
                _require_same_profile(record, current)
                database_path = current.database_path
                profile = current.candidate.profile
                if database_path is None or profile is None:
                    raise DeviceNotSelectableError(
                        "The selected iPod no longer has a supported iTunesDB."
                    )

                snapshot = session.read_snapshot(
                    database_path,
                    max_bytes=_DATABASE_READ_LIMIT,
                )
                try:
                    preferences = capture_ipod_preferences(
                        session,
                        profile,
                        firmware_versions=strongest_values(
                            current.device_evidence.firmware_versions
                        ),
                        updater_family_ids=strongest_values(
                            current.device_evidence.updater_family_ids
                        ),
                    )
                    library = self._library_loader(snapshot.data).with_device_time(
                        preferences.device_time
                    )
                except (TypeError, ValueError) as error:
                    raise DeviceLibraryLoadError(
                        "The selected iPod's primary Library database could not be parsed."
                    ) from error

                current_fingerprint = session.fingerprint(database_path)
                if current_fingerprint != snapshot.fingerprint:
                    raise DeviceChangedError(
                        "The iTunesDB changed while it was loading. Refresh and try again."
                    )

                current, library, artwork_fingerprint = self._load_optional_artwork(
                    session, current, library
                )
                current, library, photos_fingerprint = self._load_optional_photos(
                    session, current, library
                )

                try:
                    sidecars, sidecar_preconditions = library_resources.load_sidecars(
                        session
                    )
                    if reconcile_sidecars:
                        library = library.with_sidecars(sidecars)
                except ValueError as error:
                    raise DeviceLibraryLoadError(str(error)) from error
                if session.fingerprint(database_path) != current_fingerprint:
                    raise DeviceChangedError(
                        "The iTunesDB changed while playback sidecars were loading. Reload the iPod."
                    )

                genius = capture_genius_browse(
                    session,
                    library.snapshot,
                    sqlite=profile.capabilities.database.uses_sqlite_database,
                    classic_mixes=(
                        library.classic_genius_mixes()
                        if not profile.capabilities.database.uses_sqlite_database
                        else None
                    ),
                    sidecars=sidecars,
                )
                phase_id, phase_precondition = capture_phase_selection(session)
                library = library.with_phase_playlist(phase_id)
                if session.fingerprint(database_path) != current_fingerprint:
                    raise DeviceChangedError(
                        "The iTunesDB changed while Genius collections were loading. Reload the iPod."
                    )

                time_warnings = library.time_warnings
                if time_warnings:
                    current = replace(
                        current,
                        candidate=replace(
                            current.candidate,
                            issues=(
                                *current.candidate.issues,
                                *(
                                    DeviceCandidateIssue(
                                        DeviceCandidateIssueCode.TIMEZONE_UNCERTAIN,
                                        f"{issue.message} {issue.detail}"
                                        if issue.detail
                                        else issue.message,
                                    )
                                    for issue in time_warnings
                                ),
                            ),
                        ),
                    )
                summary_evidence = summary_evidence.merged_with(current.device_evidence)

                def storage_checkpoint() -> None:
                    if cancellation.is_set():
                        raise PreparationCancelledError("Device loading was cancelled.")

                def capture_storage(roots: tuple[DevicePath, ...]) -> int | None:
                    try:
                        return capture_folder_storage_bytes(
                            session, roots, storage_checkpoint
                        )
                    except (
                        MountInspectionError,
                        SessionClosedError,
                        SessionInvalidatedError,
                    ):
                        raise
                    except StorageError as error:
                        logger.warning(
                            "Could not measure storage in %s: %s", roots, error
                        )
                        return None

                game_storage_bytes = capture_storage(GAME_STORAGE_ROOTS)
                album_artwork_storage_bytes = capture_storage(
                    ALBUM_ARTWORK_STORAGE_ROOTS
                )
                active_ipod = ActiveIPod(
                    candidate=current.candidate,
                    profile=profile,
                    library=library.snapshot,
                    database_name=database_path.name,
                    database_fingerprint=current_fingerprint,
                    artwork_database_fingerprint=artwork_fingerprint,
                    photos_database_fingerprint=photos_fingerprint,
                    preferences=preferences.sections,
                    settings=load_device_settings(session),
                    artwork_repairs_pending=bool(library.artwork_repairs)
                    or library.artwork_geometry_repairs_pending(
                        application_cover_formats(profile)
                    ),
                    photos_repairs_pending=bool(library.photos_repairs),
                    genius=genius,
                    genius_mix_state=load_mix_state(session),
                    firmware_version=_summary_identifier(
                        summary_evidence.firmware_versions
                    ),
                    updater_family_id=_summary_updater_family(
                        summary_evidence.updater_family_ids
                    ),
                    firmware_version_current=bool(
                        _summary_identifier(current.hardware_evidence.firmware_versions)
                    ),
                    updater_family_current=(
                        _summary_updater_family(
                            current.hardware_evidence.updater_family_ids
                        )
                        is not None
                    ),
                    bootloader_report=read_bootloader_report(
                        current.live_sysinfo_extended,
                        serial=_summary_identifier(
                            summary_evidence.product_serials,
                            normalize=normalize_product_serial,
                        ),
                        model=profile.model_number,
                    ),
                    serial_number=_summary_identifier(
                        summary_evidence.product_serials,
                        normalize=normalize_product_serial,
                    ),
                    game_storage_bytes=game_storage_bytes,
                    album_artwork_storage_bytes=album_artwork_storage_bytes,
                )
                if reconcile_metadata:
                    presentation_issues = self._reconcile_volume_presentation(
                        current, active_ipod
                    )
                    if presentation_issues:
                        current = replace(
                            current,
                            candidate=replace(
                                current.candidate,
                                issues=(
                                    *current.candidate.issues,
                                    *presentation_issues,
                                ),
                            ),
                        )
                        active_ipod = replace(active_ipod, candidate=current.candidate)
                    remaining_cleanup = self._check_sync_recovery(session)
                    if not self._sync_cleanup_path:
                        self._sync_cleanup_path = remaining_cleanup
                    if session.fingerprint(database_path) != current_fingerprint:
                        raise DeviceChangedError(
                            "The iTunesDB changed while desktop presentation was updated. Reload the iPod."
                        )
                self._records[candidate_id] = current
                connection = _ActiveConnection(
                    session=session,
                    record=current,
                    active_ipod=active_ipod,
                    library_source=library,
                    sidecar_preconditions=sidecar_preconditions,
                    phase_precondition=phase_precondition,
                )
                # The selection lock keeps this private connection out of the
                # published application state until its transaction is verified.
                self._active = connection
                if reconcile_sidecars:
                    self._commit_selected_sidecars(connection, cancellation)
                active_ipod = connection.active_ipod
                current = connection.record
                self._records[candidate_id] = current
                self._discovery = replace(
                    self._discovery,
                    candidates=tuple(
                        current.candidate if item.id == candidate_id else item
                        for item in self._discovery.candidates
                    ),
                    active_candidate_id=candidate_id,
                )
                return active_ipod
            except StorageError as error:
                session.close()
                self._deactivate_locked()
                raise DeviceAccessError(str(error)) from error
            except Exception:
                session.close()
                self._deactivate_locked()
                raise

    def _commit_selected_sidecars(
        self,
        active: _ActiveConnection,
        cancelled: threading.Event,
    ) -> None:
        """Use the normal signed, verified save while selection owns the lock."""
        from iOpenPod.app.library_write import LibraryPreparationRequest
        from iPodDB.library import IssueSeverity, WriteIssue

        def load_error(issues: tuple[WriteIssue, ...]) -> DeviceLibraryLoadError:
            return DeviceLibraryLoadError(
                source_text(
                    "Playback history and On-The-Go Playlists could not be saved "
                    "while loading the iPod. {detail}",
                    detail="\n".join(
                        f"{issue.message} {issue.detail}".strip()
                        for issue in issues
                        if issue.severity is IssueSeverity.ERROR
                    ),
                )
            )

        source = active.library_source
        if any(
            issue.severity is IssueSeverity.ERROR for issue in source.sidecar_issues
        ):
            raise load_error(source.sidecar_issues)
        if not source.consumed_sidecars:
            return
        expected = active.active_ipod
        review = self.prepare_library(
            LibraryPreparationRequest(expected.library, expected, 0, 0),
            lambda _: None,
            cancelled,
            prepare_phase_companions=False,
        )
        if review.result.prepared is None:
            raise load_error(review.result.issues)
        # The selected connection is not published yet: publish no Artwork Read
        # Snapshot for it (ADR-0314). The state lock is already held.
        self._selection_save = True
        try:
            saved = self.save_library(review, expected, lambda _: None, cancelled)
        finally:
            self._selection_save = False
        if saved.active is None:
            if saved.recovery_path:
                # Keep recovery actionable even if the device disconnected and
                # the selection session can no longer inspect the journal.
                raise SyncRecoveryRequiredError(saved.recovery_path)
            raise load_error(saved.issues)
        if saved.recovery_path:
            self._sync_cleanup_path = saved.recovery_path
        for issue in saved.issues:
            code = {
                "save.cleanup_pending": DeviceCandidateIssueCode.TRANSACTION_CLEANUP_PENDING,
                "save.cleanup_flush_pending": DeviceCandidateIssueCode.TRANSACTION_CLEANUP_FLUSH_PENDING,
            }.get(issue.code, DeviceCandidateIssueCode.PLAYBACK_SIDECAR_FLUSH_PENDING)
            active.record = _with_persistent_issue(
                active.record,
                DeviceCandidateIssue(code, f"{issue.message} {issue.detail}".strip()),
            )
        active.active_ipod = replace(saved.active, candidate=active.record.candidate)

    def _cleanup_selected_transactions(
        self, record: _CandidateRecord
    ) -> tuple[DeviceCandidateIssue, ...]:
        """Reclaim verified terminal transactions only for the selected iPod."""
        if not self._sync_cleanup_path:
            return ()
        if not record.mounted_volume.volume.capabilities.safe_for_writes:
            return (
                DeviceCandidateIssue(
                    DeviceCandidateIssueCode.TRANSACTION_CLEANUP_PENDING,
                    "Recovery files could not be cleaned because the Volume is read-only or unsafe for writes.",
                ),
            )
        issues: list[DeviceCandidateIssue] = []
        pending = ""
        try:
            with self._storage.open_session(
                record.mounted_volume, access=AccessMode.READ_WRITE
            ) as session:
                # Examine every journal before deleting any recovery copies. An
                # unfinished or malformed transaction still requires a decision.
                journals = self._terminal_sync_journals(session)
                for path, state in journals:
                    self._sync_cleanup_path = pending or str(path)
                    try:
                        flushed = (
                            session.finalize_committed_transaction(path)
                            if state is TransactionState.COMMITTED
                            else session.finalize_restored_transaction(path)
                        )
                    except StorageError as error:
                        if not session.is_active:
                            raise
                        remains = session.exists(path)
                        if remains and not pending:
                            pending = str(path)
                        issues.append(
                            DeviceCandidateIssue(
                                DeviceCandidateIssueCode.TRANSACTION_CLEANUP_PENDING
                                if remains
                                else DeviceCandidateIssueCode.TRANSACTION_CLEANUP_FLUSH_PENDING,
                                (
                                    source_text(
                                        "Recovery-file cleanup could not finish for {path}: {error}",
                                        path=str(path),
                                        error=str(error),
                                    )
                                    if remains
                                    else source_text(
                                        "Recovery files were removed, but device flushing could not be confirmed. "
                                        "Safely eject before unplugging. {error}",
                                        error=str(error),
                                    )
                                ),
                            )
                        )
                    else:
                        if not flushed.complete:
                            issues.append(
                                DeviceCandidateIssue(
                                    DeviceCandidateIssueCode.TRANSACTION_CLEANUP_FLUSH_PENDING,
                                    source_text(
                                        "Recovery files were removed, but device flushing could not be confirmed. "
                                        "Safely eject before unplugging. {detail}",
                                        detail=flushed.detail,
                                    ),
                                )
                            )
        except StorageError as error:
            return (
                *issues,
                DeviceCandidateIssue(
                    DeviceCandidateIssueCode.TRANSACTION_CLEANUP_PENDING,
                    source_text(
                        "Recovery-file cleanup could not finish: {error}",
                        error=str(error),
                    ),
                ),
            )
        self._sync_cleanup_path = pending
        return tuple(issues)

    def _reconcile_volume_presentation(
        self, record: _CandidateRecord, active: ActiveIPod
    ) -> tuple[DeviceCandidateIssue, ...]:
        """Provision only the selected iPod, with its saved name as a dependency."""
        policy = self._current_presentation_policy()
        if not policy.enabled:
            return ()
        if not record.mounted_volume.volume.capabilities.safe_for_writes:
            return (
                DeviceCandidateIssue(
                    DeviceCandidateIssueCode.VOLUME_PRESENTATION_INCOMPLETE,
                    "Desktop appearance was not updated because the Volume is read-only or unsafe for writes.",
                ),
            )
        try:
            with self._storage.open_session(
                record.mounted_volume, access=AccessMode.READ_WRITE
            ) as session:
                presentation = volume_presentation.capture(
                    session,
                    active.library.device_name,
                    active.profile.product_image,
                    itunes_107=policy.itunes_107_artwork,
                )
                if presentation.writes:
                    changed = {write.path for write in presentation.writes}
                    transaction = StorageTransaction(
                        presentation.writes,
                        dependencies=(
                            FilePrecondition(
                                library_resources.database_path(active.database_name),
                                active.database_fingerprint,
                            ),
                            *(
                                file
                                for file in presentation.files
                                if file.path not in changed
                            ),
                        ),
                    )
                    committed = session.execute_transaction(transaction)
                    session.finalize_committed_transaction(
                        committed.recovery.journal_path
                    )
                library_resources.recheck(
                    session,
                    (
                        FilePrecondition(
                            library_resources.database_path(active.database_name),
                            active.database_fingerprint,
                        ),
                    ),
                )
                details = volume_presentation.apply_native(
                    session, active.library.device_name
                )
        except (StorageError, OSError, ValueError) as error:
            details = (str(error),)
        return tuple(
            DeviceCandidateIssue(
                DeviceCandidateIssueCode.VOLUME_PRESENTATION_INCOMPLETE, detail
            )
            for detail in details
        )

    def artwork_display_times(self, artwork_id: int) -> tuple[int, ...]:
        """Expose retained time-group metadata without opening any device file."""

        snapshot = self._current_artwork_snapshot()
        if snapshot is None:
            return ()
        return snapshot.library_source.artwork_display_times(artwork_id)

    def _artwork_snapshot(self, active: _ActiveConnection) -> _ArtworkReadSnapshot:
        return _ArtworkReadSnapshot(
            active,
            active.library_source,
            application_artwork_read_formats(active.active_ipod.profile),
            active.record.mounted_volume.connection_generation,
            active.active_ipod.artwork_database_fingerprint,
        )

    def _current_artwork_snapshot(self) -> _ArtworkReadSnapshot | None:
        """Hold the state lock briefly, or use a running save's snapshot."""

        while not self._lock.acquire(timeout=_ARTWORK_LOCK_POLL_SECONDS):
            published = self._save_artwork_snapshot
            if published is not None:
                return published
        try:
            active = self._active
            return None if active is None else self._artwork_snapshot(active)
        finally:
            self._lock.release()

    def load_artwork(self, request: ArtworkRequest) -> ArtworkImage | None:
        """Read and decode the best available cover for one current image ID."""

        snapshot = self._current_artwork_snapshot()
        if snapshot is None:
            return None
        active = snapshot.active
        try:
            read = snapshot.library_source.artwork_read(
                request.artwork_id,
                snapshot.formats,
                request.target_px,
                display_time_ms=request.display_time_ms,
            )
        except ValueError as error:
            raise DeviceArtworkLoadError(str(error)) from error
        if read is None:
            return None
        generation = snapshot.generation
        artwork_fingerprint = snapshot.artwork_fingerprint

        try:
            if not 0 < read.length <= _ARTWORK_PAYLOAD_LIMIT:
                raise DeviceArtworkLoadError("Artwork declares an unsafe byte length")
            path = DevicePath(read.relative_path)
            if not path.is_relative_to(_ARTWORK_DIRECTORY):
                raise DeviceArtworkLoadError("Artwork is outside iPod_Control/Artwork")
            payload = self._read_snapshot_ithmb_payload(snapshot, path, read)
            decoded = read.decode(payload)
        except (StorageError, ValueError) as error:
            raise DeviceArtworkLoadError(
                f"Artwork {request.artwork_id} could not be loaded: {error}"
            ) from error

        if self._active is not active:
            return None
        fingerprint_key = (
            artwork_fingerprint.sha256 if artwork_fingerprint is not None else "none"
        )
        return ArtworkImage(
            cache_key=(
                f"{generation}:{fingerprint_key}:{request.artwork_id}:{read.format_id}"
                f":{request.display_time_ms}:{read.relative_path}:{read.offset}:{read.length}"
            ),
            artwork_id=request.artwork_id,
            format_id=read.format_id,
            width=decoded.width,
            height=decoded.height,
            rgb888=decoded.rgb888,
            display_time_ms=request.display_time_ms,
        )

    def load_photo(self, request: PhotoRequest) -> PhotoImage | None:
        """Read and decode one display representation for a current Photo."""

        full_resolution_path: DevicePath | None = None
        read: PhotoRead | None = None
        with self._lock:
            active = self._active
            if active is None:
                return None
            if request.format_id == FULL_RESOLUTION_REQUEST_ID:
                photos = active.active_ipod.library.photos
                current = (
                    None
                    if photos is None
                    else next(
                        (
                            candidate
                            for candidate in photos.photos
                            if candidate.photo_id == request.photo_id
                        ),
                        None,
                    )
                )
                if current is None:
                    return None
                full_resolution_path = self._full_resolution_path(active, current)
                if full_resolution_path is None:
                    return None
                generation = active.record.mounted_volume.connection_generation
                photos_fingerprint = active.active_ipod.photos_database_fingerprint
            else:
                try:
                    read = active.library_source.photo_read(
                        request.photo_id,
                        tuple(
                            PhotoThumbnailFormat(
                                image_format.format_id,
                                image_format.width,
                                image_format.height,
                                image_format.row_bytes,
                                PhotoPixelFormat(image_format.pixel_format.value),
                            )
                            for image_format in active.active_ipod.profile.capabilities.artwork.photo_formats
                        ),
                        request.target_px,
                        format_id=request.format_id,
                    )
                except ValueError as error:
                    raise DevicePhotoLoadError(str(error)) from error
                if read is None:
                    return None
                generation = active.record.mounted_volume.connection_generation
                photos_fingerprint = active.active_ipod.photos_database_fingerprint

        if full_resolution_path is not None:
            try:
                snapshot = active.session.read_snapshot(
                    full_resolution_path,
                    max_bytes=_PHOTO_ORIGINAL_PAYLOAD_LIMIT,
                )
                width, height, rgb888 = _decode_full_resolution_photo(
                    snapshot.data,
                    request.target_px,
                )
            except (StorageError, ValueError) as error:
                raise DevicePhotoLoadError(
                    f"Photo {request.photo_id} could not be loaded: {error}"
                ) from error

            with self._lock:
                if self._active is not active:
                    return None
            return PhotoImage(
                cache_key=(
                    f"{generation}:{snapshot.fingerprint.sha256}:"
                    f"{request.photo_id}:{FULL_RESOLUTION_REQUEST_ID}:"
                    f"{request.target_px}"
                ),
                photo_id=request.photo_id,
                format_id=FULL_RESOLUTION_REQUEST_ID,
                width=width,
                height=height,
                rgb888=rgb888,
            )

        if read is None:
            return None
        try:
            if not 0 < read.length <= _PHOTO_PAYLOAD_LIMIT:
                raise DevicePhotoLoadError("Photo declares an unsafe byte length")
            path = DevicePath(read.relative_path)
            if not path.is_relative_to(_PHOTOS_DIRECTORY):
                raise DevicePhotoLoadError("Photo is outside Photos")
            payload = self._read_ithmb_payload(
                active,
                path,
                offset=read.offset,
                length=read.length,
            )
            decoded = read.decode(payload)
        except (StorageError, ValueError) as error:
            raise DevicePhotoLoadError(
                f"Photo {request.photo_id} could not be loaded: {error}"
            ) from error

        with self._lock:
            if self._active is not active:
                return None
        fingerprint_key = (
            photos_fingerprint.sha256 if photos_fingerprint is not None else "none"
        )
        return PhotoImage(
            cache_key=(
                f"{generation}:{fingerprint_key}:{request.photo_id}:{read.format_id}"
            ),
            photo_id=request.photo_id,
            format_id=read.format_id,
            width=decoded.width,
            height=decoded.height,
            rgb888=decoded.rgb888,
        )

    def _full_resolution_path(
        self,
        active: _ActiveConnection,
        photo: Photo,
    ) -> DevicePath | None:
        for representation in photo.representations:
            if (
                representation.kind is not PhotoRepresentationKind.FULL_RESOLUTION
                or not representation.relative_path
            ):
                continue
            try:
                path = DevicePath(representation.relative_path)
            except ValueError:
                continue
            if not path.is_relative_to(_PHOTOS_DIRECTORY):
                continue
            if not active.session.exists(path):
                continue
            entry = active.session.stat(path)
            if entry.kind is DeviceEntryKind.FILE and entry.size > 0:
                return path
        return None

    def reference_for_photo(self, photo: Photo) -> HostPath | None:
        """Return a readable full-resolution Host path for naming, when present."""

        try:
            with self._lock:
                active, _current, path = self._photo_export_source(photo)
                if path is None:
                    return None
                root = active.session.mounted_volume.mount_point.path
                return HostPath(root.joinpath(*path.parts))
        except DevicePhotoExportError:
            raise
        except (StorageError, ValueError) as error:
            raise DevicePhotoExportError(
                source_text(
                    "The selected Photo cannot be referenced on the iPod: {error}",
                    error=str(error),
                )
            ) from error

    def require_photo_export_directory(self, directory: HostPath) -> None:
        """Require Photo export output to be outside the Active iPod's disk."""

        try:
            with self._lock:
                active = self._active
                if active is None:
                    raise DevicePhotoExportError(
                        source_text("Select an Active iPod before exporting Photos.")
                    )
                self._storage.require_host_path_off_physical_device(
                    directory,
                    active.record.mounted_volume,
                )
        except DevicePhotoExportError:
            raise
        except StorageError as error:
            raise DevicePhotoExportError(
                source_text(
                    "The Photo export folder could not be proven to be on another Physical Device: {error}",
                    error=str(error),
                )
            ) from error

    def copy_photo_to_host(
        self,
        photo: Photo,
        destination: HostPath,
        *,
        source: HostPath,
    ) -> CopyResult:
        """Stream one full-resolution Photo into a create-only Host destination."""

        try:
            with self._lock:
                active, _current, path = self._photo_export_source(photo)
                if path is None:
                    raise DevicePhotoExportError(
                        source_text(
                            "The Photo's full-resolution file is no longer readable."
                        )
                    )
                root = active.session.mounted_volume.mount_point.path
                if HostPath(root.joinpath(*path.parts)) != source:
                    raise DevicePhotoExportError(
                        source_text(
                            "The Photo's full-resolution file changed before export."
                        )
                    )
            result = active.session.copy_to_host(path, destination)
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DevicePhotoExportError(
                        source_text(
                            "The Active iPod changed while the Photo was exported."
                        )
                    )
            return result
        except DevicePhotoExportError:
            raise
        except (StorageError, ValueError) as error:
            raise DevicePhotoExportError(
                source_text(
                    "The selected Photo could not be exported: {error}",
                    error=str(error),
                )
            ) from error

    def image_for_photo_export(
        self,
        photo: Photo,
        *,
        format_id: int,
    ) -> PhotoImage | None:
        """Decode one exact retained iTHMB format for Photo export."""

        try:
            with self._lock:
                active, current, _path = self._photo_export_source(photo)
            image = self.load_photo(
                PhotoRequest(current.photo_id, 8192, format_id=format_id)
            )
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DevicePhotoExportError(
                        source_text(
                            "The Active iPod changed while the Photo was exported."
                        )
                    )
            return image
        except DevicePhotoExportError:
            raise
        except (DevicePhotoLoadError, StorageError, ValueError) as error:
            raise DevicePhotoExportError(
                source_text(
                    "The selected Photo could not be decoded for export: {error}",
                    error=str(error),
                )
            ) from error

    def _photo_export_source(
        self,
        photo: Photo,
    ) -> tuple[_ActiveConnection, Photo, DevicePath | None]:
        active = self._active
        if active is None:
            raise DevicePhotoExportError(
                source_text("Select an Active iPod before exporting Photos.")
            )
        photos = active.active_ipod.library.photos
        current = (
            None
            if photos is None
            else next(
                (
                    candidate
                    for candidate in photos.photos
                    if candidate.photo_id == photo.photo_id
                ),
                None,
            )
        )
        if current is None:
            raise DevicePhotoExportError(
                source_text(
                    "This Photo is not stored in the Active iPod Photo Library."
                )
            )
        return active, current, self._full_resolution_path(active, current)

    def open_playback_source(self, track: Track) -> PlaybackSource:
        """Open one current Library Track without exposing its Mount Point."""

        try:
            with self._lock:
                active = self._active
                if active is None:
                    raise PlaybackSourceError(
                        source_text("Select an Active iPod before starting playback.")
                    )
                current_track = next(
                    (
                        candidate
                        for candidate in active.active_ipod.library.tracks
                        if candidate.track_id == track.track_id
                    ),
                    None,
                )
                if current_track is None:
                    raise PlaybackSourceError(
                        source_text(
                            "This Track is no longer part of the Active iPod Library."
                        )
                    )
                path = _track_device_path(current_track)
                entry = active.session.stat(path)
                if entry.kind is not DeviceEntryKind.FILE:
                    raise PlaybackSourceError(
                        source_text(
                            "The selected Track does not reference a readable media file."
                        )
                    )
                identity = active.session.file_identity(path)
                if identity.size <= 0:
                    raise PlaybackSourceError(
                        source_text(
                            "The selected Track does not reference a readable media file."
                        )
                    )

                def read_payload(offset: int, length: int) -> bytes:
                    return self._read_playback_payload(
                        active,
                        path,
                        identity,
                        offset=offset,
                        length=length,
                    )

                return _DevicePlaybackSource(
                    reader=read_payload,
                    byte_count=identity.size,
                    file_name=path.name,
                )
        except PlaybackSourceError:
            raise
        except (StorageError, ValueError) as error:
            raise PlaybackSourceError(
                source_text(
                    "The selected Track's media could not be opened: {error}",
                    error=str(error),
                )
            ) from error

    def sync_paths_for_tracks(
        self, tracks: tuple[Track, ...], *, checkpoint: Callable[[], None]
    ) -> dict[int, str]:
        """Read committed Host associations from the Active iPod's helper."""
        with self._lock:
            active = self._active
            if active is None:
                raise DeviceTrackExportError(
                    source_text("Select an Active iPod before exporting Tracks.")
                )
            expected = active.active_ipod

        paths = read_track_sync_paths(active.session, tracks, checkpoint=checkpoint)
        checkpoint()
        active.session.stat(library_resources.database_path(expected.database_name))
        with self._lock:
            if self._active is not active or active.active_ipod is not expected:
                raise DeviceTrackExportError(
                    source_text("The Active iPod changed during Playlist export.")
                )
        return paths

    def reference_for_track(self, track: Track) -> HostPath:
        """Return the current absolute Host path for one validated iPod Track."""

        try:
            with self._lock:
                active, path = self._track_export_source(track)
                root = active.session.mounted_volume.mount_point.path
                return HostPath(root.joinpath(*path.parts))
        except DeviceTrackExportError:
            raise
        except (StorageError, ValueError) as error:
            raise DeviceTrackExportError(
                source_text(
                    "The selected Track cannot be referenced on the iPod: {error}",
                    error=str(error),
                )
            ) from error

    def copy_track_to_host(
        self,
        track: Track,
        destination: HostPath,
        *,
        prepare_staged: Callable[[HostPath], None] | None = None,
    ) -> CopyResult:
        """Stream one validated iPod Track into a create-only Host destination."""

        try:
            with self._lock:
                active, path = self._track_export_source(track)
            result = active.session.copy_to_host(
                path,
                destination,
                prepare_staged=prepare_staged,
            )
            with self._lock:
                if self._active is not active or not active.session.is_active:
                    raise DeviceTrackExportError(
                        source_text(
                            "The Active iPod changed while the Track was exported."
                        )
                    )
            return result
        except DeviceTrackExportError:
            raise
        except (StorageError, ValueError) as error:
            raise DeviceTrackExportError(
                source_text(
                    "The selected Track could not be exported: {error}",
                    error=str(error),
                )
            ) from error

    def artwork_for_track(self, track: Track) -> ArtworkImage | None:
        """Load the largest available cover linked to one current iPod Track."""

        with self._lock:
            active, _path = self._track_export_source(track)
            current_track = next(
                candidate
                for candidate in active.active_ipod.library.tracks
                if candidate.track_id == track.track_id
            )
            artwork_id = current_track.artwork_id
        if artwork_id <= 0:
            return None
        return self.load_artwork(ArtworkRequest(artwork_id, 4096))

    def _track_export_source(
        self, track: Track
    ) -> tuple[_ActiveConnection, DevicePath]:
        active = self._active
        if active is None:
            raise DeviceTrackExportError(
                source_text("Select an Active iPod before exporting Tracks.")
            )
        current_track = next(
            (
                candidate
                for candidate in active.active_ipod.library.tracks
                if candidate.track_id == track.track_id
            ),
            None,
        )
        if current_track is None:
            raise DeviceTrackExportError(
                source_text("This Track is not stored in the Active iPod Library.")
            )
        try:
            path = _track_device_path(current_track)
        except PlaybackSourceError as error:
            raise DeviceTrackExportError(exception_text(error)) from error
        entry = active.session.stat(path)
        if entry.kind is not DeviceEntryKind.FILE or entry.size <= 0:
            raise DeviceTrackExportError(
                source_text(
                    "The selected Track does not reference a readable media file."
                )
            )
        return active, path

    def firmware_volume(self, expected: ActiveIPod) -> MountedVolume:
        """Capture the selected connection before retiring its filesystem access."""
        with self._lock:
            active = self._active
            if (
                active is None
                or active.active_ipod is not expected
                or not active.session.is_active
            ):
                raise DeviceChangedError(
                    "The selected iPod changed before firmware installation"
                )
            return active.record.mounted_volume

    def deactivate(self) -> None:
        """End the Active iPod Filesystem Session and clear device state."""

        with self._lock:
            self._deactivate_locked()

    def eject_active_ipod(self, expected: ActiveIPod) -> EjectResult:
        """Close iOpenPod access, then safely eject the exact Physical Device."""

        with self._lock:
            active = self._active
            if active is None or active.active_ipod is not expected:
                raise DeviceChangedError(
                    "The Active iPod changed before safe eject could begin."
                )
            mounted_volume = active.record.mounted_volume
            active.session.close()
            try:
                result = self._storage.eject(mounted_volume)
            except StorageError as error:
                try:
                    restored_session = self._storage.open_session(
                        mounted_volume,
                        access=AccessMode.READ_ONLY,
                    )
                except StorageError:
                    self._forget_ejected_physical_device_locked(active)
                    raise DeviceEjectError(
                        source_text(
                            "{detail} iOpenPod can no longer verify this connection; "
                            "refresh after completing safe removal in the operating system.",
                            detail=str(error),
                        )
                    ) from error
                active.session = restored_session
                raise DeviceEjectError(str(error)) from error

            self._forget_ejected_physical_device_locked(active)
            return result

    def _load_optional_artwork(
        self,
        session: FilesystemSession,
        record: _CandidateRecord,
        library: IPodLibrary,
    ) -> tuple[_CandidateRecord, IPodLibrary, FileFingerprint | None]:
        """Load optional artwork without weakening connection failure semantics."""

        try:
            if not session.exists(_ARTWORKDB_PATH):
                return record, library, None
            entry = session.stat(_ARTWORKDB_PATH)
            if entry.kind is not DeviceEntryKind.FILE or entry.size <= 0:
                return _unreadable_artwork(
                    record,
                    library,
                    "ArtworkDB is empty or is not a regular file.",
                )
            if entry.size > _DATABASE_READ_LIMIT:
                return _unreadable_artwork(
                    record,
                    library,
                    "ArtworkDB exceeds the safe metadata read limit.",
                )

            snapshot = session.read_snapshot(
                _ARTWORKDB_PATH,
                max_bytes=_DATABASE_READ_LIMIT,
            )
            artwork_library = library.with_artwork(snapshot.data)
            fingerprint = session.fingerprint(_ARTWORKDB_PATH)
            if fingerprint != snapshot.fingerprint:
                return _unreadable_artwork(
                    record,
                    library,
                    "ArtworkDB changed while it was loading.",
                )
            return record, artwork_library, fingerprint
        except StorageError as error:
            if not session.is_active:
                raise
            return _unreadable_artwork(record, library, f"ArtworkDB: {error}")
        except (TypeError, ValueError) as error:
            return _unreadable_artwork(record, library, f"ArtworkDB: {error}")

    def _load_optional_photos(
        self,
        session: FilesystemSession,
        record: _CandidateRecord,
        library: IPodLibrary,
    ) -> tuple[_CandidateRecord, IPodLibrary, FileFingerprint | None]:
        """Load optional PhotosDB metadata without weakening device selection."""

        try:
            if not session.exists(_PHOTOSDB_PATH):
                return record, library, None
            entry = session.stat(_PHOTOSDB_PATH)
            if entry.kind is not DeviceEntryKind.FILE or entry.size <= 0:
                return _unreadable_photos(
                    record,
                    library,
                    "Photo Database is empty or is not a regular file.",
                )
            if entry.size > _DATABASE_READ_LIMIT:
                return _unreadable_photos(
                    record,
                    library,
                    "Photo Database exceeds the safe metadata read limit.",
                )

            snapshot = session.read_snapshot(
                _PHOTOSDB_PATH,
                max_bytes=_DATABASE_READ_LIMIT,
            )
            photo_library = library.with_photos(snapshot.data)
            fingerprint = session.fingerprint(_PHOTOSDB_PATH)
            if fingerprint != snapshot.fingerprint:
                return _unreadable_photos(
                    record,
                    library,
                    "Photo Database changed while it was loading.",
                )
            return record, photo_library, fingerprint
        except StorageError as error:
            if not session.is_active:
                raise
            return _unreadable_photos(record, library, f"Photo Database: {error}")
        except (TypeError, ValueError) as error:
            return _unreadable_photos(record, library, f"Photo Database: {error}")

    def close(self) -> None:
        """Release every Filesystem Session owned by this coordinator."""

        with self._lock:
            self._deactivate_locked()
            self._storage.close_all_sessions()

    def _inspect_mounted_volume(
        self,
        mounted: MountedVolume,
    ) -> _CandidateRecord | None:
        hardware_evidence = _hardware_evidence(mounted)
        try:
            with self._storage.open_session(
                mounted,
                access=AccessMode.READ_ONLY,
            ) as preflight_session:
                if not preflight_session.exists(_IPOD_CONTROL_PATH):
                    return None
                self._check_sync_recovery(preflight_session)
                # Files on the data partition can survive a firmware replacement.
                # Probe once per discovery/explicit refresh; background polling
                # already reuses records within the same connection generation.
        except StorageError as error:
            return _inspection_failed_record(
                mounted,
                self._registry.identify(hardware_evidence),
                hardware_evidence,
                error,
            )

        live_sysinfo_extended = b""
        persistent_issues: tuple[DeviceCandidateIssue, ...] = ()
        try:
            probe = self._storage.probe_hardware(
                mounted,
                page_plan=_IPOD_SYSINFO_VPD_PLAN,
            )
        except StorageError as error:
            persistent_issues = (
                DeviceCandidateIssue(
                    DeviceCandidateIssueCode.HARDWARE_PROBE_FAILED,
                    str(error),
                ),
            )
        else:
            probe_evidence, live_sysinfo_extended = _probe_evidence(
                mounted,
                probe,
            )
            hardware_evidence = hardware_evidence.merged_with(probe_evidence)
            persistent_issues = _probe_candidate_issues(probe)
            persistent_issues = (
                *persistent_issues,
                *_platform_probe_candidate_issues(
                    self._storage.platform_name,
                    mounted,
                    probe,
                ),
            )
        try:
            with self._storage.open_session(
                mounted,
                access=AccessMode.READ_ONLY,
            ) as session:
                return self._inspect_open_session(
                    session,
                    hardware_evidence,
                    live_sysinfo_extended=live_sysinfo_extended,
                    persistent_issues=persistent_issues,
                )
        except StorageError as error:
            return _inspection_failed_record(
                mounted,
                self._registry.identify(hardware_evidence),
                hardware_evidence,
                error,
                live_sysinfo_extended,
                persistent_issues,
            )

    def _inspect_open_session(
        self,
        session: FilesystemSession,
        hardware_evidence: DeviceEvidence | None = None,
        *,
        live_sysinfo_extended: bytes = b"",
        persistent_issues: tuple[DeviceCandidateIssue, ...] = (),
    ) -> _CandidateRecord:
        mounted = session.mounted_volume
        evidence = hardware_evidence or _hardware_evidence(mounted)
        metadata_evidence, metadata_issues = _read_device_metadata(session)
        if live_sysinfo_extended:
            # A live OS response supersedes the whole cached firmware identity,
            # including fields it omits. Never combine a new version with an old
            # updater family to qualify a Preferences/Extras contract.
            metadata_evidence = replace(
                metadata_evidence, firmware_versions=(), updater_family_ids=()
            )
        issues = (*persistent_issues, *metadata_issues)
        device_evidence = evidence.merged_with(metadata_evidence)
        identification = self._registry.identify(device_evidence)
        readiness = _identification_readiness(identification.status)
        database_path: DevicePath | None = None

        profile = identification.profile
        if profile is not None and readiness is DeviceReadiness.READY:
            database = profile.capabilities.database
            database_path, database_readiness, database_issues = _locate_database(
                session,
                compressed=database.supports_compressed_database,
            )
            readiness = database_readiness
            issues = (*issues, *database_issues)
            if (
                readiness is DeviceReadiness.DATABASE_MISSING
                and mounted.volume.capabilities.safe_for_writes
                and library_initialization.available(
                    session, compressed=database.supports_compressed_database
                )
            ):
                readiness = DeviceReadiness.DATABASE_INITIALIZABLE

        candidate = _candidate_from(
            mounted,
            identification,
            readiness,
            issues,
        )
        return _CandidateRecord(
            mounted,
            candidate,
            database_path,
            evidence,
            device_evidence,
            live_sysinfo_extended,
            persistent_issues,
        )

    def _initialize_missing_database(
        self, record: _CandidateRecord
    ) -> _CandidateRecord:
        """Initialize only the selected, reidentified connection, before activation."""
        from iPodDB.library import WriteChecksum, WriteTarget

        try:
            with self._storage.open_session(
                record.mounted_volume, access=AccessMode.READ_WRITE
            ) as session:
                self._check_sync_recovery(session)
                dependencies = tuple(
                    FilePrecondition(
                        path,
                        session.fingerprint(path) if session.exists(path) else None,
                    )
                    for path in (_SYSINFO_PATH, _SYSINFO_EXTENDED_PATH, _HASHINFO_PATH)
                )
                current = self._inspect_open_session(
                    session,
                    record.hardware_evidence,
                    live_sysinfo_extended=record.live_sysinfo_extended,
                    persistent_issues=record.persistent_issues,
                )
                _require_same_profile(record, current)
                # An external writer may have supplied the database since discovery.
                if current.database_path is not None:
                    return current
                profile = current.candidate.profile
                if (
                    profile is None
                    or current.candidate.readiness
                    is not DeviceReadiness.DATABASE_INITIALIZABLE
                ):
                    raise DeviceChangedError(
                        "The selected iPod can no longer be initialized."
                    )
                database = profile.capabilities.database
                checksum = WriteChecksum(database.checksum.value)
                sqlite_checksum = WriteChecksum(database.sqlite_checksum.value)
                guid = _read_device_guid(
                    session, current.hardware_evidence, signing_profile=profile
                )
                material = None
                if WriteChecksum.HASH72 in (checksum, sqlite_checksum):
                    material = _read_hash72_material(
                        session, b"", guid, max_database_bytes=_DATABASE_READ_LIMIT
                    )
                commands: tuple[str, ...] = ()
                if database.uses_sqlite_database:
                    commands, _ = _read_sqlite_postprocess_commands(session)
                target = WriteTarget(
                    checksum=checksum,
                    database_version=database.binary_version,
                    firewire_guid=guid,
                    max_database_bytes=database.max_database_bytes,
                    compressed_database=database.supports_compressed_database,
                    sqlite_database=database.uses_sqlite_database,
                    sqlite_checksum=sqlite_checksum,
                    hash72_material=material,
                    sqlite_postprocess_commands=commands,
                    supports_lyrics=profile.capabilities.audio.supports_lyrics,
                )
                plan = library_initialization.prepare(
                    session,
                    profile,
                    target,
                    current.candidate.display_name,
                    dependencies,
                )
                # Check captured identity/signing files before any directory creation;
                # Storage checks the same dependencies under its publication lease.
                library_resources.recheck(session, dependencies)
                self._check_sync_recovery(session)
                for directory in library_initialization.DIRECTORIES:
                    library_initialization.recheck(session)
                    session.create_directory(directory)
                committed = session.execute_transaction(
                    plan, checkpoint=lambda: library_initialization.recheck(session)
                )
                if not committed.flush.complete:
                    raise SyncRecoveryRequiredError(
                        str(committed.recovery.journal_path)
                    )
                _finalize_committed_transaction(
                    session, committed.recovery.journal_path
                )
                verified = self._inspect_open_session(
                    session,
                    current.hardware_evidence,
                    live_sysinfo_extended=current.live_sysinfo_extended,
                    persistent_issues=current.persistent_issues,
                )
                _require_same_profile(current, verified)
                return verified
        except RecoverableWriteError as error:
            raise SyncRecoveryRequiredError(error.recovery_path) from error
        except StorageError as error:
            raise DeviceAccessError(str(error)) from error
        except ValueError as error:
            raise DeviceLibraryLoadError(
                source_text(
                    "The missing iPod Library could not be created safely. {detail}",
                    detail=str(error),
                )
            ) from error

    def _reconcile_device_metadata(
        self,
        record: _CandidateRecord,
    ) -> _CandidateRecord:
        profile = record.candidate.profile
        if profile is None:
            return record
        writable = record.mounted_volume.volume.capabilities.safe_for_writes
        access = AccessMode.READ_WRITE if writable else AccessMode.READ_ONLY
        try:
            with self._storage.open_session(
                record.mounted_volume,
                access=access,
            ) as session:
                sysinfo, sysinfo_fingerprint = _read_optional_metadata(
                    session,
                    _SYSINFO_PATH,
                )
                extended, extended_fingerprint = _read_optional_metadata(
                    session,
                    _SYSINFO_EXTENDED_PATH,
                )
                authority, authority_fingerprint = _read_optional_metadata(
                    session,
                    _SYSINFO_AUTHORITY_PATH,
                )
                metadata_evidence = parse_sysinfo(
                    sysinfo,
                    source=_SYSINFO_PATH.name,
                ).merged_with(
                    parse_sysinfo_extended(
                        extended,
                        source=_SYSINFO_EXTENDED_PATH.name,
                    )
                )
                combined_evidence = record.hardware_evidence.merged_with(
                    metadata_evidence
                )
                identification = self._registry.identify(combined_evidence)
                if (
                    identification.profile is None
                    or identification.profile.model_number != profile.model_number
                ):
                    raise DeviceChangedError(
                        "The selected iPod's identity changed before metadata repair."
                    )
                plan = reconcile_device_metadata(
                    evidence=combined_evidence,
                    profile=identification.profile,
                    existing_sysinfo=sysinfo,
                    existing_sysinfo_extended=extended,
                    existing_authority=authority,
                    live_sysinfo_extended=record.live_sysinfo_extended,
                )
                if not plan.changed:
                    return record
                if not writable:
                    return _with_persistent_issue(
                        record,
                        DeviceCandidateIssue(
                            DeviceCandidateIssueCode.METADATA_RECONCILIATION_SKIPPED,
                            "Device identity metadata needs repair, but this Volume "
                            "is not safe for writes.",
                        ),
                    )
                if plan.sysinfo_changed:
                    session.atomic_write(
                        _SYSINFO_PATH,
                        plan.sysinfo,
                        expected=sysinfo_fingerprint,
                        create_parents=True,
                    )
                if plan.sysinfo_extended_changed:
                    session.atomic_write(
                        _SYSINFO_EXTENDED_PATH,
                        plan.sysinfo_extended,
                        expected=extended_fingerprint,
                        create_parents=True,
                    )
                if plan.authority_changed:
                    session.atomic_write(
                        _SYSINFO_AUTHORITY_PATH,
                        plan.authority,
                        expected=authority_fingerprint,
                        create_parents=True,
                    )
                if (
                    session.read(
                        _SYSINFO_PATH,
                        max_bytes=_DEVICE_METADATA_LIMIT,
                    )
                    != plan.sysinfo
                    or session.read(
                        _SYSINFO_EXTENDED_PATH,
                        max_bytes=_DEVICE_METADATA_LIMIT,
                    )
                    != plan.sysinfo_extended
                    or session.read(
                        _SYSINFO_AUTHORITY_PATH,
                        max_bytes=_DEVICE_METADATA_LIMIT,
                    )
                    != plan.authority
                ):
                    raise DeviceChangedError(
                        "Device metadata did not verify after its atomic repair."
                    )
                flush = session.flush()
                flush_issue = (
                    ()
                    if flush.complete
                    else (
                        DeviceCandidateIssue(
                            DeviceCandidateIssueCode.METADATA_RECONCILIATION_FAILED,
                            source_text(
                                "Metadata was verified but the Host could not confirm "
                                "its flush: {detail}",
                                detail=flush.detail,
                            ),
                        ),
                    )
                )
        except DeviceChangedError:
            raise
        except StorageError as error:
            return _with_persistent_issue(
                record,
                DeviceCandidateIssue(
                    DeviceCandidateIssueCode.METADATA_RECONCILIATION_FAILED,
                    str(error),
                ),
            )

        persistent_issues = (*record.persistent_issues, *flush_issue)
        try:
            with self._storage.open_session(
                record.mounted_volume,
                access=AccessMode.READ_ONLY,
            ) as verification_session:
                verified = self._inspect_open_session(
                    verification_session,
                    record.hardware_evidence,
                    live_sysinfo_extended=record.live_sysinfo_extended,
                    persistent_issues=persistent_issues,
                )
        except StorageError as error:
            raise DeviceAccessError(str(error)) from error
        _require_same_profile(record, verified)
        return verified

    def _reconcile_active_connection(
        self, *, refresh_candidate: bool = True
    ) -> DeviceCandidateId | None:
        active = self._active
        if active is None:
            return None
        candidate_id = active.record.candidate.id
        current = self._records.get(candidate_id)
        same_profile = (
            current is not None
            and current.candidate.readiness is DeviceReadiness.READY
            and current.candidate.model_number == active.record.candidate.model_number
        )
        if not active.session.is_active or not same_profile or current is None:
            self._deactivate_locked()
            return None

        firmware_version = _summary_identifier(
            current.device_evidence.firmware_versions
        )
        updater_family = _summary_updater_family(
            current.device_evidence.updater_family_ids
        )
        if refresh_candidate and (
            firmware_version != active.active_ipod.firmware_version
            or updater_family != active.active_ipod.updater_family_id
        ):
            # Preferences and feature contracts were loaded against the old OS.
            # Let DeviceController reload the remembered device under new evidence.
            self._deactivate_locked()
            return None

        active.record = current
        cleanup_changed = tuple(
            issue
            for issue in active.active_ipod.candidate.issues
            if issue.code in _TRANSACTION_CLEANUP_ISSUE_CODES
        ) != tuple(
            issue
            for issue in current.candidate.issues
            if issue.code in _TRANSACTION_CLEANUP_ISSUE_CODES
        )
        if refresh_candidate or cleanup_changed:
            refreshed = replace(
                active.active_ipod,
                candidate=current.candidate,
                firmware_version_current=bool(
                    _summary_identifier(current.hardware_evidence.firmware_versions)
                ),
                updater_family_current=_summary_updater_family(
                    current.hardware_evidence.updater_family_ids
                )
                is not None,
                bootloader_report=read_bootloader_report(
                    current.live_sysinfo_extended,
                    serial=active.active_ipod.serial_number,
                    model=active.active_ipod.profile.model_number,
                ),
            )
            if refreshed != active.active_ipod:
                active.active_ipod = refreshed
        return candidate_id

    def _discard_prepared_write(self) -> None:
        """Release private media copies when their issued review is retired."""
        issued, self._prepared_for_save = self._prepared_for_save, None
        if issued is not None:
            try:
                issued.temporary_files.close()
            except OSError:
                logger.warning(
                    "Could not remove private Library staging files", exc_info=True
                )

    def _deactivate_locked(self) -> None:
        self._extras_catalog = None
        self._preferences_catalog = None
        active = self._active
        self._active = None
        self._sync_cleanup_path = ""
        self._discard_prepared_write()
        self._clear_ithmb_bytes()
        if active is not None:
            active.session.close()
        self._discovery = replace(self._discovery, active_candidate_id=None)

    def _forget_ejected_physical_device_locked(
        self,
        active: _ActiveConnection,
    ) -> None:
        """Clear every candidate from the Physical Device that left Storage."""

        physical_id = active.record.mounted_volume.physical_device.id
        removed_ids = {
            candidate_id
            for candidate_id, record in self._records.items()
            if record.mounted_volume.physical_device.id == physical_id
        }
        self._records = {
            candidate_id: record
            for candidate_id, record in self._records.items()
            if candidate_id not in removed_ids
        }
        if self._active is active:
            self._active = None
        self._discard_prepared_write()
        self._clear_ithmb_bytes()
        active.session.close()
        self._discovery = replace(
            self._discovery,
            candidates=tuple(
                candidate
                for candidate in self._discovery.candidates
                if candidate.id not in removed_ids
            ),
            active_candidate_id=None,
        )

    def _read_snapshot_ithmb_payload(
        self,
        snapshot: _ArtworkReadSnapshot,
        path: DevicePath,
        read: ArtworkRead,
    ) -> bytes:
        """Read one cover range, deferring it while a save may change its file."""

        identities = snapshot.identities
        if identities is None:
            return self._read_ithmb_payload(
                snapshot.active, path, offset=read.offset, length=read.length
            )
        # Files the save may replace never have a recorded identity.
        expected = identities.get(_path_key(path))
        if expected is None:
            raise ArtworkDeferredError(f"{path} may change during this save")
        try:
            return self._read_ithmb_payload(
                snapshot.active,
                path,
                offset=read.offset,
                length=read.length,
                expected=expected,
            )
        except (ConcurrentModificationError, DevicePathNotFoundError) as error:
            raise ArtworkDeferredError(str(error)) from error

    def _read_ithmb_payload(
        self,
        active: _ActiveConnection,
        path: DevicePath,
        *,
        offset: int,
        length: int,
        expected: FileIdentity | None = None,
    ) -> bytes:
        session = active.session
        generation = active.record.mounted_volume.connection_generation
        identity = session.file_identity(path)
        if expected is not None and identity != expected:
            raise ArtworkDeferredError(f"{path} changed after its artwork snapshot")
        key = _IthmbByteCacheKey(generation, path, identity, offset, length)
        with self._ithmb_lock:
            if self._active is active:
                cached = self._ithmb_bytes.get(key)
                if cached is not None:
                    self._ithmb_bytes.move_to_end(key)
                    return cached

        snapshot = session.read_range_snapshot(path, offset=offset, length=length)
        if expected is not None and snapshot.identity != expected:
            raise ArtworkDeferredError(f"{path} changed while it was read")
        key = _IthmbByteCacheKey(
            generation,
            path,
            snapshot.identity,
            offset,
            length,
        )
        with self._ithmb_lock:
            if self._active is active:
                self._discard_stale_ithmb_bytes(key)
                self._retain_ithmb_bytes(key, snapshot.data)
        return snapshot.data

    def _clear_ithmb_bytes(self) -> None:
        with self._ithmb_lock:
            self._ithmb_bytes.clear()
            self._ithmb_cache_bytes = 0

    def _read_playback_payload(
        self,
        active: _ActiveConnection,
        path: DevicePath,
        identity: FileIdentity,
        *,
        offset: int,
        length: int,
    ) -> bytes:
        with self._lock:
            if self._active is not active:
                raise PlaybackSourceError(
                    source_text("Playback stopped because the Active iPod changed.")
                )
        try:
            snapshot = active.session.read_range_snapshot(
                path,
                offset=offset,
                length=length,
            )
        except StorageError as error:
            raise PlaybackSourceError(
                source_text(
                    "Playback could not read the selected Track: {error}",
                    error=str(error),
                )
            ) from error
        with self._lock:
            if self._active is not active:
                raise PlaybackSourceError(
                    source_text("Playback stopped because the Active iPod changed.")
                )
        if snapshot.identity != identity:
            raise PlaybackSourceError(
                source_text(
                    "Playback stopped because the selected Track changed on the iPod."
                )
            )
        return snapshot.data

    def _discard_stale_ithmb_bytes(self, current: _IthmbByteCacheKey) -> None:
        stale = tuple(
            key
            for key in self._ithmb_bytes
            if key.generation == current.generation
            and key.path == current.path
            and key.identity != current.identity
        )
        for key in stale:
            self._ithmb_cache_bytes -= len(self._ithmb_bytes.pop(key))

    def _retain_ithmb_bytes(self, key: _IthmbByteCacheKey, data: bytes) -> None:
        if len(data) > self._ithmb_cache_byte_limit:
            return
        retained = self._ithmb_bytes.pop(key, None)
        if retained is not None:
            self._ithmb_cache_bytes -= len(retained)
        self._ithmb_bytes[key] = data
        self._ithmb_cache_bytes += len(data)
        while self._ithmb_cache_bytes > self._ithmb_cache_byte_limit:
            _discarded_key, discarded = self._ithmb_bytes.popitem(last=False)
            self._ithmb_cache_bytes -= len(discarded)


def _decode_full_resolution_photo(
    payload: bytes,
    target_px: int,
) -> tuple[int, int, bytes]:
    """Decode and downsample one bounded ordinary image for display."""

    from io import BytesIO

    from PIL import Image, UnidentifiedImageError

    try:
        edge = min(target_px, 8192)
        with photo_viewing_image(BytesIO(payload), (edge, edge)) as rgb:
            return rgb.width, rgb.height, rgb.tobytes()
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as error:
        raise ValueError("Full-resolution Photo is not a supported image") from error


def _hardware_evidence(mounted: MountedVolume) -> DeviceEvidence:
    identifiers = mounted.physical_device.identifiers
    source = f"{mounted.physical_device.bus.value} hardware"
    usb_identifiers: tuple[DeviceIdentifier[UsbIdentifier], ...] = ()
    if identifiers.usb_vendor_id is not None and identifiers.usb_product_id is not None:
        usb_identifiers = (
            DeviceIdentifier(
                UsbIdentifier(
                    identifiers.usb_vendor_id,
                    identifiers.usb_product_id,
                ),
                source,
                EvidenceAuthority.CURRENT_HARDWARE,
            ),
        )

    return DeviceEvidence(
        product_serials=_current_text_identifier(
            identifiers.product_serial,
            source,
        ),
        transport_serials=_current_text_identifier(
            identifiers.transport_serial,
            source,
        ),
        usb_identifiers=usb_identifiers,
    )


def _backup_device_context(active: _ActiveConnection) -> BackupDeviceContext:
    from iOpenPod.app.backups.models import (
        BackupDeviceContext,
        BackupDeviceIdentity,
        BackupDeviceMetadata,
        BackupIdentityClaim,
        BackupIdentityClaimKind,
        LegacyIdentityClaim,
    )

    evidence = active.record.device_evidence
    product_serials = tuple(
        item.value.strip() for item in evidence.product_serials if item.value.strip()
    )
    transport_serials = tuple(
        item.value.strip() for item in evidence.transport_serials if item.value.strip()
    )
    mounted = active.record.mounted_volume
    identity = BackupDeviceIdentity(
        (
            *tuple(
                BackupIdentityClaim.from_hardware(
                    BackupIdentityClaimKind.PRODUCT_SERIAL,
                    value,
                )
                for value in product_serials
            ),
            *tuple(
                BackupIdentityClaim.from_hardware(
                    BackupIdentityClaimKind.TRANSPORT_SERIAL,
                    value,
                )
                for value in transport_serials
            ),
            BackupIdentityClaim.from_hardware(
                BackupIdentityClaimKind.VOLUME_ID,
                mounted.volume.id.value,
            ),
        )
    )
    profile = active.active_ipod.profile
    return BackupDeviceContext(
        archive_key=None,
        display_name=active.active_ipod.display_name,
        identity=identity,
        filesystem_type=mounted.volume.filesystem_type,
        metadata=BackupDeviceMetadata(
            family=profile.family,
            generation=profile.generation,
            color=profile.finish,
            display_name=profile.display_name,
            product_image=profile.product_image,
        ),
        legacy_identity_claims=tuple(
            LegacyIdentityClaim.from_original_key(value)
            for value in (*product_serials, *transport_serials)
        ),
    )


def _inspection_failed_record(
    mounted: MountedVolume,
    identification: IdentificationResult,
    hardware_evidence: DeviceEvidence,
    error: StorageError,
    live_sysinfo_extended: bytes = b"",
    persistent_issues: tuple[DeviceCandidateIssue, ...] = (),
) -> _CandidateRecord:
    candidate = _candidate_from(
        mounted,
        identification,
        DeviceReadiness.INSPECTION_FAILED,
        (
            *persistent_issues,
            DeviceCandidateIssue(
                DeviceCandidateIssueCode.INSPECTION_FAILED,
                str(error),
            ),
        ),
    )

    return _CandidateRecord(
        mounted,
        candidate,
        None,
        hardware_evidence,
        hardware_evidence,
        live_sysinfo_extended,
        persistent_issues,
    )


def _probe_evidence(
    mounted: MountedVolume,
    result: HardwareProbeResult,
) -> tuple[DeviceEvidence, bytes]:
    evidence = DeviceEvidence()
    live_sysinfo_extended = b""
    identifiers = mounted.physical_device.identifiers
    for observation in result.observations:
        source = observation.source
        host_properties = {
            property_.name: property_.value for property_ in observation.host_properties
        }
        udev_product_serial = host_properties.get(
            "ID_IOPENPOD_PRODUCT_SERIAL",
            "",
        )
        apple_device = identifiers.usb_vendor_id == 0x05AC or (
            observation.vendor.casefold().startswith("apple")
            and observation.product.casefold().startswith("ipod")
        )
        observation_evidence = DeviceEvidence(
            product_serials=(
                (
                    *_product_serial_identifier(
                        observation.unit_serial,
                        source,
                    ),
                    *_product_serial_identifier(
                        udev_product_serial,
                        "udev_scsi_id",
                    ),
                )
                if apple_device
                else ()
            ),
            transport_serials=_current_text_identifier(
                observation.transport_serial,
                source,
            ),
            transport_revisions=_current_text_identifier(
                observation.firmware_revision,
                source,
            ),
        )
        if observation.vendor_payload:
            observation_evidence = observation_evidence.merged_with(
                parse_sysinfo_extended(
                    observation.vendor_payload,
                    source=source,
                    authority=EvidenceAuthority.CURRENT_HARDWARE,
                )
            )
            if not live_sysinfo_extended:
                live_sysinfo_extended = observation.vendor_payload
        evidence = evidence.merged_with(observation_evidence)
    return evidence, live_sysinfo_extended


def _probe_candidate_issues(
    result: HardwareProbeResult,
) -> tuple[DeviceCandidateIssue, ...]:
    return tuple(
        DeviceCandidateIssue(
            (
                DeviceCandidateIssueCode.HARDWARE_PROBE_SETUP_REQUIRED
                if issue.code is HardwareProbeIssueCode.SETUP_REQUIRED
                else DeviceCandidateIssueCode.HARDWARE_PROBE_FAILED
            ),
            issue.detail,
        )
        for issue in result.issues
    )


def _platform_probe_candidate_issues(
    platform_name: str,
    mounted: MountedVolume,
    result: HardwareProbeResult,
) -> tuple[DeviceCandidateIssue, ...]:
    if (
        platform_name != "linux"
        or mounted.physical_device.identifiers.usb_vendor_id != 0x05AC
    ):
        return ()
    properties = {
        property_.name: property_.value
        for observation in result.observations
        for property_ in observation.host_properties
    }
    rule_version = properties.get("ID_IOPENPOD_RULE_VERSION", "").strip()
    udev_product_serial = normalize_product_serial(
        properties.get("ID_IOPENPOD_PRODUCT_SERIAL", "")
    )
    direct_product_serial = any(
        normalize_product_serial(observation.unit_serial)
        for observation in result.observations
    )
    if rule_version == UDEV_RULE_VERSION:
        logger.info(
            "Linux iPod udev runtime properties: expected rule version %s "
            "observed for the current connection",
            UDEV_RULE_VERSION,
        )
    elif rule_version:
        logger.info(
            "Linux iPod udev runtime properties: cached version marker differs "
            "from bundled version %s",
            UDEV_RULE_VERSION,
        )
    else:
        logger.info(
            "Linux iPod udev runtime properties: identity-rule marker not observed "
            "for the current connection"
        )

    if udev_product_serial:
        logger.info(
            "Linux iPod udev runtime property supplied the product serial for the "
            "current connection; this does not prove the rule file is still installed"
        )
        return ()
    if direct_product_serial:
        logger.info(
            "Linux direct SCSI probing supplied the product serial; the udev "
            "identity rule was not used for this result"
        )
        return ()
    if rule_version == UDEV_RULE_VERSION:
        logger.info(
            "Linux iPod identity rule ran but did not publish a valid product serial"
        )
        return (
            DeviceCandidateIssue(
                DeviceCandidateIssueCode.HARDWARE_PROBE_FAILED,
                "The iOpenPod Linux identity rule ran, but this iPod did not "
                "publish its product serial. Reconnect it and refresh devices.",
            ),
        )
    return (
        DeviceCandidateIssue(
            DeviceCandidateIssueCode.HARDWARE_PROBE_SETUP_REQUIRED,
            "Linux needs the bundled 61-iopenpod.rules identity rule before "
            "iOpenPod can verify this model. Install it in /etc/udev/rules.d, "
            "reload udev rules, then reconnect the iPod.",
        ),
    )


def _current_text_identifier(
    value: str,
    source: str,
) -> tuple[DeviceIdentifier[str], ...]:
    normalized = value.strip()
    if not normalized:
        return ()
    return (
        DeviceIdentifier(
            normalized,
            source,
            EvidenceAuthority.CURRENT_HARDWARE,
        ),
    )


def _product_serial_identifier(
    value: str,
    source: str,
) -> tuple[DeviceIdentifier[str], ...]:
    serial = normalize_product_serial(value)
    return _current_text_identifier(serial, source)


def _summary_updater_family(
    identifiers: tuple[DeviceIdentifier[int], ...],
) -> int | None:
    """Expose one observed updater ID without deriving it from a model/release."""
    observed = tuple(
        item for item in identifiers if item.authority > EvidenceAuthority.DERIVED
    )
    values = set(strongest_values(observed))
    return next(iter(values)) if len(values) == 1 else None


def _summary_identifier(
    identifiers: tuple[DeviceIdentifier[str], ...],
    *,
    normalize: Callable[[str], str] = str.strip,
) -> str:
    """Present one observed value without guessing through equally ranked conflicts.

    Model-table derivations are not observations of this iPod. RetailOS firmware
    and product serials are passed separately; transport revisions and GUIDs must
    never substitute for either value on Device Summary.
    """

    observed = tuple(
        (value, item.authority)
        for item in identifiers
        if item.authority > EvidenceAuthority.DERIVED
        and (value := normalize(item.value))
        and value.casefold() not in {"unknown", "unavailable", "n/a", "none"}
    )
    if not observed:
        return ""
    authority = max(level for _, level in observed)
    values = {
        value.casefold(): value for value, level in observed if level == authority
    }
    return next(iter(values.values())) if len(values) == 1 else ""


def _read_device_metadata(
    session: FilesystemSession,
) -> tuple[DeviceEvidence, tuple[DeviceCandidateIssue, ...]]:
    evidence = DeviceEvidence()
    issues: list[DeviceCandidateIssue] = []
    readers = (
        (_SYSINFO_PATH, parse_sysinfo),
        (_SYSINFO_EXTENDED_PATH, parse_sysinfo_extended),
    )
    for path, parser in readers:
        try:
            if not session.exists(path):
                continue
            payload = session.read(path, max_bytes=_DEVICE_METADATA_LIMIT)
            evidence = evidence.merged_with(parser(payload, source=path.name))
        except (StorageError, ValueError) as error:
            issues.append(
                DeviceCandidateIssue(
                    DeviceCandidateIssueCode.METADATA_UNREADABLE,
                    f"{path.name}: {error}",
                )
            )
    return evidence, tuple(issues)


def _read_optional_metadata(
    session: FilesystemSession,
    path: DevicePath,
) -> tuple[bytes, FileFingerprint | None]:
    if not session.exists(path):
        return b"", None
    snapshot = session.read_snapshot(path, max_bytes=_DEVICE_METADATA_LIMIT)
    return snapshot.data, snapshot.fingerprint


def _read_device_guid(
    session: FilesystemSession,
    hardware_evidence: DeviceEvidence,
    *,
    signing_profile: DeviceProfile | None = None,
) -> bytes:
    """Use connection-bound hardware identity before optional metadata caches."""
    evidence = hardware_evidence
    if not evidence.transport_serials:
        evidence, _issues = _read_device_metadata(session)
    candidates = {
        value.strip().lower().removeprefix("0x")
        for value in strongest_values(evidence.transport_serials)
    }
    if signing_profile is not None and signing_profile.family == "iPod Classic":
        # Classic firmware prints the low 24 bits of 000A270002xxxxxx GUIDs as
        # 12 hex digits in the USB serial. See ADR-0115.
        candidates = {
            f"000a270002{value[6:]}"
            if value != "000000000000" and re.fullmatch(r"000000[0-9a-f]{6}", value)
            else value
            for value in candidates
        }
    if len(candidates) != 1:
        return b""
    try:
        result = bytes.fromhex(next(iter(candidates)))
    except ValueError:
        return b""
    return result if len(result) == 8 else b""


def _read_hash72_material(
    session: FilesystemSession,
    retained_database: bytes,
    guid: bytes,
    *,
    max_database_bytes: int,
) -> Hash72Material:
    from iPodDB.library import (
        parse_hash72_info,
        recover_hash72_checksum_book_material,
        recover_hash72_material,
    )

    if session.exists(_HASHINFO_PATH):
        material = parse_hash72_info(
            session.read(_HASHINFO_PATH, max_bytes=_DEVICE_METADATA_LIMIT)
        )
        if not material.belongs_to_guid(guid):
            raise ValueError(
                "The device HashInfo UUID does not match its FireWire GUID"
            )
        return material
    try:
        return recover_hash72_material(retained_database)
    except ValueError:
        locations_path = library_resources.sqlite_database_path("Locations.itdb")
        cbk_path = library_resources.sqlite_database_path("Locations.itdb.cbk")
        if not session.exists(locations_path) or not session.exists(cbk_path):
            raise
    locations = session.read(locations_path, max_bytes=max_database_bytes)
    cbk_limit = 66 + 20 * ((max_database_bytes + 1023) // 1024)
    cbk = session.read(cbk_path, max_bytes=cbk_limit)
    return recover_hash72_checksum_book_material(locations, cbk)


def _read_sqlite_postprocess_commands(
    session: FilesystemSession,
) -> tuple[tuple[str, ...], tuple[FilePrecondition, ...]]:
    """Supplement the built-in SQLite projection with usable optional commands."""
    if not session.exists(_SYSINFO_EXTENDED_PATH):
        return (), ()
    snapshot = session.read_snapshot(
        _SYSINFO_EXTENDED_PATH, max_bytes=_DEVICE_METADATA_LIMIT
    )
    try:
        commands = _parse_sqlite_postprocess_commands(snapshot.data)
    except ValueError as error:
        logger.warning(
            "Ignoring unusable optional SQLite postprocess metadata: %s", error
        )
        return (), ()
    if not commands:
        return (), ()
    return commands, (FilePrecondition(_SYSINFO_EXTENDED_PATH, snapshot.fingerprint),)


def _parse_sqlite_postprocess_commands(
    data: bytes,
) -> tuple[str, ...]:
    import plistlib
    from xml.parsers.expat import ExpatError

    if not data.strip():
        return ()
    try:
        root_value: object = plistlib.loads(data)
    except (plistlib.InvalidFileException, ValueError, ExpatError) as error:
        raise ValueError("SysInfoExtended is not a readable property list") from error
    if not isinstance(root_value, dict):
        return ()
    root = cast("dict[object, object]", root_value)
    definition = root.get("com.apple.mobile.iTunes.SQLMusicLibraryPostProcessCommands")
    if definition is None:
        return ()
    if not isinstance(definition, dict):
        raise ValueError("SQLite postprocess metadata is not a dictionary")
    definition_values = cast("dict[object, object]", definition)
    sql_commands_value = definition_values.get("SQLCommands")
    version_sets_value = definition_values.get("UserVersionCommandSets")
    if not isinstance(sql_commands_value, dict) or not isinstance(
        version_sets_value, dict
    ):
        raise ValueError("SQLite postprocess metadata is incomplete")
    sql_commands = cast("dict[object, object]", sql_commands_value)
    version_sets = cast("dict[object, object]", version_sets_value)
    versions: list[tuple[int, object]] = []
    for key, value in version_sets.items():
        if not isinstance(key, str):
            continue
        try:
            number = int(key)
        except ValueError:
            continue
        if number > 0:
            versions.append((number, value))
    if not versions:
        raise ValueError("SQLite postprocess metadata has no command-set version")
    selected_value = max(versions, key=lambda item: item[0])[1]
    if not isinstance(selected_value, dict):
        raise ValueError("SQLite postprocess command set is malformed")
    selected = cast("dict[object, object]", selected_value)
    commands_value = selected.get("Commands")
    if not isinstance(commands_value, list):
        raise ValueError("SQLite postprocess command set is malformed")
    commands = cast("list[object]", commands_value)
    result: list[str] = []
    for command_name in commands:
        if not isinstance(command_name, str):
            raise ValueError("SQLite postprocess command reference is invalid")
        command = sql_commands.get(command_name)
        if not isinstance(command, str) or not command.strip():
            raise ValueError("SQLite postprocess command reference is invalid")
        result.append(command)
    return tuple(result)


def _locate_database(
    session: FilesystemSession,
    *,
    compressed: bool = False,
) -> tuple[
    DevicePath | None,
    DeviceReadiness,
    tuple[DeviceCandidateIssue, ...],
]:
    issues: list[DeviceCandidateIssue] = []
    primary = _ITUNESCDB_PATH if compressed else _ITUNESDB_PATH
    if session.exists(primary):
        entry = session.stat(primary)
        if entry.kind is DeviceEntryKind.FILE and entry.size > 0:
            return primary, DeviceReadiness.READY, ()
        issues.append(
            DeviceCandidateIssue(
                DeviceCandidateIssueCode.DATABASE_EMPTY,
                source_text(
                    "{name} is empty or is not a regular file.", name=primary.name
                ),
            )
        )
    if not compressed and session.exists(_ITUNESCDB_PATH):
        entry = session.stat(_ITUNESCDB_PATH)
        if entry.kind is DeviceEntryKind.FILE and entry.size > 0:
            return None, DeviceReadiness.DATABASE_UNSUPPORTED, tuple(issues)
    return None, DeviceReadiness.DATABASE_MISSING, tuple(issues)


def _identification_readiness(status: IdentificationStatus) -> DeviceReadiness:
    return {
        IdentificationStatus.EXACT: DeviceReadiness.READY,
        IdentificationStatus.UNKNOWN: DeviceReadiness.UNKNOWN,
        IdentificationStatus.AMBIGUOUS: DeviceReadiness.AMBIGUOUS,
        IdentificationStatus.CONFLICTING: DeviceReadiness.CONFLICTING,
        IdentificationStatus.RECOVERY_MODE: DeviceReadiness.RECOVERY_MODE,
    }[status]


def _candidate_from(
    mounted: MountedVolume,
    identification: IdentificationResult,
    readiness: DeviceReadiness,
    issues: tuple[DeviceCandidateIssue, ...],
) -> DeviceCandidate:
    volume = mounted.volume
    physical_device = mounted.physical_device
    display_name = (
        volume.label.strip()
        or physical_device.display_name.strip()
        or "Removable Volume"
    )
    return DeviceCandidate(
        id=DeviceCandidateId(mounted.connection_generation.value),
        display_name=display_name,
        host_description=physical_device.display_name.strip(),
        bus=physical_device.bus.value,
        identification_status=identification.status,
        readiness=readiness,
        profile=identification.profile,
        total_bytes=volume.total_bytes,
        available_bytes=volume.available_bytes,
        issues=issues,
    )


def _require_same_profile(
    discovered: _CandidateRecord,
    current: _CandidateRecord,
) -> None:
    if not current.candidate.selectable:
        raise DeviceChangedError(
            "The selected iPod's identity or database changed. Refresh and try again."
        )
    if discovered.candidate.model_number != current.candidate.model_number:
        raise DeviceChangedError(
            "The selected connection now identifies as a different iPod."
        )


def _with_candidate_issue(
    record: _CandidateRecord,
    issue: DeviceCandidateIssue,
) -> _CandidateRecord:
    return replace(
        record,
        candidate=replace(
            record.candidate,
            issues=(*record.candidate.issues, issue),
        ),
    )


def _with_persistent_issue(
    record: _CandidateRecord,
    issue: DeviceCandidateIssue,
) -> _CandidateRecord:
    return replace(
        _with_candidate_issue(record, issue),
        persistent_issues=(*record.persistent_issues, issue),
    )


def _unreadable_artwork(
    record: _CandidateRecord,
    library: IPodLibrary,
    detail: str,
) -> tuple[_CandidateRecord, IPodLibrary, None]:
    return (
        _with_candidate_issue(
            record,
            DeviceCandidateIssue(
                DeviceCandidateIssueCode.ARTWORK_DATABASE_UNREADABLE,
                detail,
            ),
        ),
        library,
        None,
    )


def _unreadable_photos(
    record: _CandidateRecord,
    library: IPodLibrary,
    detail: str,
) -> tuple[_CandidateRecord, IPodLibrary, None]:
    return (
        _with_candidate_issue(
            record,
            DeviceCandidateIssue(
                DeviceCandidateIssueCode.PHOTOS_DATABASE_UNREADABLE,
                detail,
            ),
        ),
        library,
        None,
    )


def _finalize_committed_transaction(
    session: FilesystemSession, path: DevicePath
) -> None:
    try:
        flushed = session.finalize_committed_transaction(path)
    except TransactionDurabilityPendingError as error:
        _raise_if_cleanup_completed(session, path, error)
        raise
    if not flushed.complete:
        raise SyncCleanupCompletedError(
            source_text(
                "Recovery files were removed, but device flushing could not be confirmed. "
                "Safely eject before unplugging. {detail}",
                detail=flushed.detail,
            )
        )


def _raise_if_cleanup_completed(
    session: FilesystemSession,
    path: DevicePath,
    error: TransactionDurabilityPendingError,
) -> None:
    try:
        removed = not session.has_transaction(path)
    except StorageError:
        return
    if removed:
        raise SyncCleanupCompletedError(
            source_text(
                "Sync recovery files were removed, but device flushing could not be confirmed. "
                "Safely eject before unplugging. {detail}",
                detail=str(error),
            )
        ) from error


def _terminal_transaction_journals(
    session: FilesystemSession,
) -> tuple[tuple[DevicePath, TransactionState], ...]:
    """Recognize crash recovery from durable device journals before any mutation."""
    recovery_root = DevicePath(".iopenpod-recovery")
    journals = set(session.host_transaction_journals())
    cleanup: list[tuple[DevicePath, TransactionState]] = []
    for entry in (
        session.list_directory(recovery_root) if session.exists(recovery_root) else ()
    ):
        if (
            entry.kind is not DeviceEntryKind.DIRECTORY
            or re.fullmatch(r"[0-9a-f]{32}", entry.path.name) is None
        ):
            continue
        journal = entry.path.joinpath("transaction.json")
        if not session.exists(journal):
            continue
        journals.add(journal)
    for journal in sorted(journals, key=str):
        try:
            status = session.read_transaction_status(journal)
        except (StorageError, ValueError) as error:
            raise SyncRecoveryRequiredError(str(journal)) from error
        if status.state not in (TransactionState.COMMITTED, TransactionState.RESTORED):
            raise SyncRecoveryRequiredError(str(journal))
        # Host identities can change across reconnects. Completed journals are
        # not interrupted work, but only matching identities may offer cleanup.
        if status.identity_matches:
            cleanup.append((journal, status.state))
    return tuple(cleanup)


def _track_device_path(track: Track) -> DevicePath:
    location = track.metadata.location.strip()
    if not location:
        raise PlaybackSourceError(
            source_text("The selected Track has no media location.")
        )
    path = DevicePath(location)
    if not path.is_relative_to(_IPOD_CONTROL_PATH):
        raise PlaybackSourceError(
            source_text("The selected Track's media location is outside iPod_Control.")
        )
    return path


def _transaction_progress_text(event: TransactionProgress) -> str:
    parameters = {"completed": str(event.completed), "total": str(event.total)}
    labels = {
        TransactionState.STAGING: source_text(
            "Staging Library files: {completed} of {total}", **parameters
        ),
        TransactionState.PREPARED: source_text(
            "Prepared Library files: {completed} of {total}", **parameters
        ),
        TransactionState.PUBLISHING: source_text(
            "Publishing Library files: {completed} of {total}", **parameters
        ),
        TransactionState.COMMITTED: source_text(
            "Committed Library files: {completed} of {total}", **parameters
        ),
        TransactionState.RESTORING: source_text(
            "Restoring Library files: {completed} of {total}", **parameters
        ),
        TransactionState.RESTORED: source_text(
            "Restored Library files: {completed} of {total}", **parameters
        ),
    }
    return labels[event.state]


def _transaction_activity_progress(
    event: TransactionActivity,
    *,
    recovery: bool = False,
) -> WriteProgress:
    labels = (
        {
            TransactionActivityPhase.VERIFYING_STAGED: source_text(
                "Verifying staged files before publication before completing recovery…"
            ),
            TransactionActivityPhase.VERIFYING_WRITES: source_text(
                "Verifying files on the iPod before completing recovery…"
            ),
            TransactionActivityPhase.VERIFYING_RECOVERY: source_text(
                "Verifying Library files and recovery copies before completing recovery…"
            ),
            TransactionActivityPhase.CHECKING_DEPENDENCIES: source_text(
                "Checking retained Library files before completing recovery…"
            ),
            TransactionActivityPhase.INSPECTING: source_text(
                "Reading transaction files for verification before completing recovery…"
            ),
            TransactionActivityPhase.RECHECKING: source_text(
                "Rechecking captured file contents before completing recovery…"
            ),
            TransactionActivityPhase.FLUSHING: source_text(
                "Waiting for the iPod to finish writing data before completing recovery…"
            ),
        }
        if recovery
        else {
            TransactionActivityPhase.VERIFYING_STAGED: source_text(
                "Verifying staged files before publication…"
            ),
            TransactionActivityPhase.VERIFYING_WRITES: source_text(
                "Verifying files on the iPod…"
            ),
            TransactionActivityPhase.VERIFYING_RECOVERY: source_text(
                "Verifying Library files and recovery copies…"
            ),
            TransactionActivityPhase.CHECKING_DEPENDENCIES: source_text(
                "Checking retained Library files…"
            ),
            TransactionActivityPhase.INSPECTING: source_text(
                "Reading transaction files for verification…"
            ),
            TransactionActivityPhase.RECHECKING: source_text(
                "Rechecking captured file contents…"
            ),
            TransactionActivityPhase.FLUSHING: source_text(
                "Waiting for the iPod to finish writing data…"
            ),
        }
    )
    return WriteProgress(
        ("save.recovery." if recovery else "save.storage.") + event.phase.value,
        labels[event.phase],
        completed=event.completed,
        total=event.total,
        current_item=str(event.path or ""),
        unit="files",
    )


__all__ = [
    "DeviceAccessError",
    "DeviceArtworkLoadError",
    "DeviceCandidateNotFoundError",
    "DeviceChangedError",
    "DeviceCoordinationError",
    "DeviceCoordinator",
    "DeviceLibraryLoadError",
    "DeviceNotSelectableError",
    "DevicePhotoExportError",
    "DevicePhotoLoadError",
    "DeviceTrackExportError",
    "SyncCleanupCompletedError",
    "SyncRecoveryDeclinedError",
    "SyncRecoveryRequiredError",
    "SyncRecoveryRestoredError",
    "SyncRestoredCleanupPendingError",
]
