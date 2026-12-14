"""Execute reviewed Sync intent through verified Library/Storage transactions."""

from __future__ import annotations

import hashlib
import logging
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from enum import StrEnum
from io import BytesIO
from pathlib import Path
from threading import Event, Lock
from typing import TYPE_CHECKING, NamedTuple
from uuid import uuid4

from whenever import Instant

from device_registry import ArtworkUsage, FeatureSupport
from iOpenPod.app.artwork_policy import (
    application_artwork_formats,
    rockbox_artwork,
    rockbox_tag_policy,
)
from iOpenPod.app.back_sync import back_sync_ratings
from iOpenPod.app.display_text import exception_text, source_text
from iOpenPod.app.genius_host_sources import GeniusHostSource
from iOpenPod.app.genius_mixes import supports_mix_creation
from iOpenPod.app.host_media_fingerprint import FpcalcError, FpcalcFingerprinter
from iOpenPod.app.host_media_library import HostMediaFileKind
from iOpenPod.app.library_sync_helper import (
    RATING_SYNC_PATH,
    PendingRatingWrite,
    SyncDetails,
    SyncedImage,
    SyncedTrack,
    read_sync_history,
    stage_rating_writes,
)
from iOpenPod.app.library_write import (
    LibraryPreparationRequest,
    PreparationCancelledError,
    RockboxMediaUpdate,
    WriteItemProgress,
    WriteProgress,
)
from iOpenPod.app.media.audio_formats import audio_file_details
from iOpenPod.app.media.importing import (
    ImportedSong,
    LibraryMediaSource,
    relocate_song,
)
from iOpenPod.app.media.music_paths import MusicPathAllocator
from iOpenPod.app.media.photo_image import photo_source_size
from iOpenPod.app.media.photo_sync import (
    MAX_PHOTO_SOURCE_BYTES,
    photo_library_with_asset,
    photo_still_from_stream,
    prepare_sync_photo,
)
from iOpenPod.app.media.progress import MediaPreparationPhase, MediaPreparationProgress
from iOpenPod.app.media.stream_selection_codec import selection_digest
from iOpenPod.app.media.sync_artwork import (
    capture_embedded_artwork,
    capture_embedded_chapter_artwork,
    capture_sync_artwork,
)
from iOpenPod.app.media.transcoding import MediaTranscoder, TranscodeSettings
from iOpenPod.app.media.video_artwork import capture_video_frame
from iOpenPod.app.playlist_sync import (
    PlaylistAssociation,
    PlaylistSyncChoice,
    PlaylistSyncReviewItem,
    reconcile_playlist_sync,
)
from iOpenPod.app.playlist_sync import (
    PlaylistSyncChange as PlaylistSyncChange,
)
from iOpenPod.app.playlist_sync import (
    playlist_changes as _playlist_changes,
)
from iOpenPod.app.podcasts.credentials import PodcastAccess
from iOpenPod.app.podcasts.feed_client import FeedparserPodcastClient
from iOpenPod.app.podcasts.media import download_episode, episode_track
from iOpenPod.app.podcasts.sync_artwork import (
    MAX_PODCAST_COVER_BYTES,
    PodcastArtworkPreparation,
)
from iOpenPod.app.podcasts.sync_preparation import (
    prepare_podcast_sync,
    state_after_podcast_sync,
)
from iOpenPod.app.scrobbling.models import Account, ScrobbleError
from iOpenPod.app.services.device_coordinator import (
    SyncCleanupCompletedError,
    SyncRecoveryRequiredError,
    SyncRestoredCleanupPendingError,
)
from iOpenPod.app.smart_playlist_preview import can_refresh_smart_playlist
from iOpenPod.app.sync_artwork_fallback import (
    pending_cover_provenance,
    without_cover_changes,
)
from iOpenPod.app.sync_diagnostics import describe_track_issues, unique_issues
from iOpenPod.app.sync_plan import (
    SyncPlanAction,
    SyncPlanBasis,
    SyncPlanItem,
    SyncPlanMediaKind,
    host_path_identity,
    prepare_sync_plan,
    resolve_sync_duplicates,
    with_stream_selection,
)
from iOpenPod.app.sync_progress import CountedProgress
from iOpenPod.app.sync_track_details import (
    apply_track_tags,
    sync_lyrics_enabled,
    track_tag_edit_issues,
    track_tag_sha256,
)
from iOpenPod.app.tag_normalizer import normalize_tags, tag_profile
from iOpenPod.app.track_playback_policy import (
    enforce_library_playback_policy,
    enforce_track_playback_policy,
)
from iPodDB.library import (
    ArtworkAsset,
    ArtworkPixels,
    AudioEncoding,
    FileDependency,
    IssueSeverity,
    LibrarySnapshot,
    MediaContent,
    MediaKind,
    MediaType,
    PhotoPixelFormat,
    PhotoThumbnailFormat,
    Playlist,
    PreparedPhoto,
    TimedArtworkAsset,
    TimedArtworkFrame,
    Track,
    TrackEditError,
    WriteIssue,
    content_chunks,
    edit_track_metadata,
    incoming_track_issues,
    prepared_audio,
    prepared_video,
)
from storage import AccessMode, DeviceEntry, DeviceEntryKind, DevicePath, StorageError
from storage.content_workspace import content_workspace
from storage.device_capture import capture_device_file_with_fingerprint
from storage.host_input import LocalHostFile
from storage.host_staging import staging_free_bytes
from storage.media_processing import MediaToolFinder, available_compute_threads

logger = logging.getLogger(__name__)
_FAILURE_LOG_LIMIT = 5

_PHOTO_MEMORY_BUDGET = 2 * 1024 * 1024 * 1024
_SYNC_BATCH_BYTES = 50 * 1024**3
# Scanned Host suffixes that may hold a lossy stream the iPod plays unchanged.
# Raw ADTS .aac is always re-encoded, so it is not listed.
_LOSSY_COPY_SUFFIXES = frozenset({"mp3", "m4a", "m4b"})
_MAX_LOSSY_COPY_KBPS = 320
_PODCAST_PREPARATION_WORKERS = 4

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from iOpenPod.app.host_media_library import HostMediaLibrary, HostMediaSource
    from iOpenPod.app.library_sync_helper import IPodMediaLibrary
    from iOpenPod.app.library_write import LibraryReview
    from iOpenPod.app.media.transcoding import PreparedTranscode
    from iOpenPod.app.models.device import ActiveIPod
    from iOpenPod.app.podcasts.models import PodcastEpisode
    from iOpenPod.app.podcasts.sync import (
        PodcastEpisodeAddition,
        PodcastSyncPlan,
        PodcastSyncRequest,
    )
    from iOpenPod.app.podcasts.sync_preparation import PreparedPodcastSync
    from iOpenPod.app.scrobbling.service import ScrobbleService
    from iOpenPod.app.services.device_coordinator import DeviceCoordinator
    from iOpenPod.app.sync_plan import SyncPlan
    from iPodDB.library import TrackFieldEdit
    from storage import FilesystemSession, HostPath
    from storage.content_workspace import ContentWorkspace
    from storage.media_processing import MediaTools


class SyncExecutionStatus(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    CANCELLED = "cancelled"
    FAILED = "failed"
    RECOVERY_REQUIRED = "recovery_required"


@dataclass(frozen=True, slots=True)
class SyncOptions:
    analyze_for_genius: bool = True
    compute_sound_check: bool = False
    normalize_tags: bool = False
    rotate_tall_photos: bool = False
    fit_thumbnails: bool = False
    rockbox_metadata: bool = False
    scrobble: bool = True
    compute_missing_bpm: bool = False
    scrobble_ratings: bool = False


@dataclass(frozen=True, slots=True)
class SyncExecutionRequest:
    plan: SyncPlan
    host: HostMediaLibrary
    ipod: IPodMediaLibrary
    source: ActiveIPod
    workspace_generation: int
    workspace_revision: int
    settings: TranscodeSettings = field(default_factory=TranscodeSettings)
    options: SyncOptions = field(default_factory=SyncOptions)
    reconcile_playlists: bool = True
    podcasts: PodcastSyncRequest | None = None
    scrobble_accounts: tuple[Account, ...] = ()
    playlist_choices: tuple[PlaylistSyncChoice, ...] = ()
    genius_analysis_skip: Event = field(
        default_factory=Event, compare=False, repr=False, kw_only=True
    )
    phase_analysis_skip: Event = field(
        default_factory=Event, compare=False, repr=False, kw_only=True
    )

    @property
    def include_lyrics(self) -> bool:
        return sync_lyrics_enabled(
            self.source.profile, rockbox_metadata=self.options.rockbox_metadata
        )


@dataclass(frozen=True, slots=True)
class SyncExecutionResult:
    status: SyncExecutionStatus
    active: ActiveIPod | None = None
    completed: tuple[SyncPlanItem, ...] = ()
    issues: tuple[WriteIssue, ...] = ()
    recovery_path: str = ""
    helper: IPodMediaLibrary | None = None
    playlist_change_count: int = 0


@dataclass(slots=True)
class _PreparedTrack:
    item: SyncPlanItem
    song: ImportedSong
    provenance: SyncedTrack
    resources: ExitStack
    warnings: tuple[str, ...]
    output: PreparedTranscode | None = None


@dataclass(slots=True)
class _PreparedMetadataUpdate:
    item: SyncPlanItem
    provenance: SyncedTrack
    artwork: ArtworkPixels | None = None


@dataclass(frozen=True, slots=True)
class _PreparedPhoto:
    item: SyncPlanItem
    asset: PreparedPhoto
    provenance: SyncedImage


@dataclass(frozen=True, slots=True)
class _PreparedPodcast:
    item: SyncPlanItem
    song: ImportedSong
    replaces_track_id: int | None = None
    subscription_id: str = ""
    acoustic_fingerprint: str = ""
    # The download's lifetime stays in the execution ExitStack. Transcoded media
    # may have lost its embedded pictures, so inspect this captured source.
    cover_source: HostPath | None = None
    chapter_artwork: tuple[TimedArtworkFrame, ...] = ()
    episode: PodcastEpisode | None = None


@dataclass(frozen=True, slots=True)
class _PodcastArtworkRepair:
    track_id: int
    pixels: ArtworkPixels
    item: SyncPlanItem | None = None
    dependency: FileDependency | None = None


class _HostStage:
    """Host preparation of the next batch while the current batch publishes.

    It never opens a Filesystem Session, so Storage keeps its single device
    writer (ADR-0076). Its progress is held back until the batch attaches, so
    it cannot interleave with the publishing batch's messages (ADR-0307).
    """

    def __init__(
        self,
        pool: ThreadPoolExecutor,
        prepare: Callable[
            [ExitStack, Callable[[WriteProgress], None], Callable[[], None]],
            tuple[list[_PreparedTrack], list[WriteIssue]],
        ],
        cancelled: Event,
    ) -> None:
        self._stop = Event()
        self._lock = Lock()
        self._target: Callable[[WriteProgress], None] | None = None
        self._latest: WriteProgress | None = None
        self._cleanup_error: Exception | None = None

        def checkpoint() -> None:
            if cancelled.is_set() or self._stop.is_set():
                raise PreparationCancelledError

        def run() -> tuple[list[_PreparedTrack], list[WriteIssue], ExitStack]:
            owned = ExitStack()
            try:
                prepared, issues = prepare(owned, self._progress, checkpoint)
            except BaseException:
                try:
                    owned.close()
                except Exception as error:
                    # Keep the stage's own failure; close() reports this one.
                    self._cleanup_error = error
                raise
            return prepared, issues, owned

        self._future = pool.submit(run)

    def _progress(self, event: WriteProgress) -> None:
        with self._lock:
            if self._target is None:
                self._latest = event
                return
            target = self._target
        target(event)

    def attach(
        self, progress: Callable[[WriteProgress], None]
    ) -> tuple[list[_PreparedTrack], list[WriteIssue], ExitStack]:
        """Show further progress, then wait; the caller owns the returned files."""
        with self._lock:
            self._target = progress
            if self._latest is not None:
                progress(self._latest)
        return self._future.result()

    def close(self) -> None:
        """Stop unfinished work and release whatever the batch did not take."""
        self._stop.set()
        try:
            _, _, owned = self._future.result()
        except Exception:
            # A failed or stopped stage released its files, unless that failed.
            if self._cleanup_error is not None:
                raise self._cleanup_error from None
            return
        owned.close()


class SyncExecutor:
    """Keep CPU work on the Host and publish sequentially over the USB 2.0 bus."""

    def __init__(
        self,
        coordinator: DeviceCoordinator,
        *,
        transcoder: MediaTranscoder | None = None,
        workers: int | None = None,
        scrobbler: ScrobbleService | None = None,
        podcast_access: PodcastAccess | None = None,
        find_tool: MediaToolFinder | None = None,
    ) -> None:
        self._coordinator = coordinator
        self._scrobbler = scrobbler
        self._podcast_access = podcast_access or PodcastAccess()
        self._find_tool = find_tool
        self._transcoder = transcoder or MediaTranscoder(find_tool=find_tool)
        self._default_transcoder = transcoder is None
        self._workers = (
            max(1, min(16, available_compute_threads())) if workers is None else workers
        )
        if self._workers < 1:
            raise ValueError("Sync needs at least one preparation worker.")

    def execute(
        self,
        request: SyncExecutionRequest,
        progress: Callable[[WriteProgress], None],
        cancelled: Event,
    ) -> SyncExecutionResult:
        issues: list[WriteIssue] = []

        def checkpoint() -> None:
            if cancelled.is_set():
                raise PreparationCancelledError

        try:
            checkpoint()
            progress(
                WriteProgress("sync.validate", "Validating the selected Sync Plan…")
            )
            if (
                request.options.compute_missing_bpm
                and not request.plan.items
                and not request.reconcile_playlists
                and not request.ipod.tracks
            ):
                with self._coordinator.sync_session(request.source) as session:
                    request = replace(
                        request, ipod=read_sync_history(session, request.source.library)
                    )
            comparison = _validate_plan(request)
            self._validate_sources(request, checkpoint, progress=progress)
            if request.options.scrobble and request.scrobble_accounts:
                progress(
                    WriteProgress("sync.scrobble", "Scrobbling pending iPod plays…")
                )
                try:
                    if self._scrobbler is None:
                        raise ScrobbleError("The scrobbling service is unavailable.")
                    scrobbles = self._scrobbler.run(
                        request.source,
                        request.scrobble_accounts,
                        cancelled,
                        lambda update: progress(
                            WriteProgress(
                                f"sync.scrobble.{update.phase}",
                                update.message,
                                update.completed,
                                update.total,
                                update.current_item,
                                update.unit,
                            )
                        ),
                        ratings=request.options.scrobble_ratings,
                    )
                except (ScrobbleError, OSError, StorageError) as error:
                    return SyncExecutionResult(
                        SyncExecutionStatus.FAILED,
                        issues=(
                            WriteIssue(
                                "sync.scrobble_capture_failed",
                                "Pending plays could not be safely retained. Sync stopped before changing the iPod.",
                                detail=exception_text(error),
                            ),
                        ),
                    )
                progress(WriteProgress("sync.scrobble", scrobbles.summary))
                if scrobbles.notices:
                    issues.append(
                        WriteIssue(
                            "sync.scrobble_dates_adjusted",
                            scrobbles.summary,
                            severity=IssueSeverity.INFO,
                            detail="\n".join(scrobbles.notices),
                        )
                    )
                if scrobbles.issues or scrobbles.skipped:
                    issues.append(
                        WriteIssue(
                            "sync.scrobble_pending",
                            scrobbles.summary,
                            severity=IssueSeverity.WARNING,
                            detail="\n".join(scrobbles.issues),
                        )
                    )
                checkpoint()
            batches = _sized_media_batches(request)
        except Exception as error:
            return _interrupted_execution(error, issues)
        if len(batches) == 1:
            return self._execute_batch(
                request, comparison, progress, cancelled, issues=issues
            )
        return self._execute_batches(
            request, comparison, batches, progress, cancelled, issues
        )

    def _execute_batches(
        self,
        reviewed: SyncExecutionRequest,
        comparison: SyncPlan,
        batches: list[_MediaBatch],
        progress: Callable[[WriteProgress], None],
        cancelled: Event,
        issues: list[WriteIssue],
    ) -> SyncExecutionResult:
        active = reviewed.source
        helper = reviewed.ipod
        completed: list[SyncPlanItem] = []
        partial = False
        # At most one later batch prepares on the Host while a batch publishes.
        ahead: _HostStage | None = None

        def batch_request(index: int) -> SyncExecutionRequest:
            final = index == len(batches)
            return replace(
                reviewed,
                plan=replace(reviewed.plan, items=batches[index - 1].items),
                source=active,
                ipod=helper,
                reconcile_playlists=final and reviewed.reconcile_playlists,
                podcasts=reviewed.podcasts if final else None,
            )

        def release(stage: _HostStage) -> None:
            try:
                stage.close()
            except Exception as error:
                issues.append(
                    WriteIssue(
                        "sync.host_cleanup_pending",
                        "Temporary Host files prepared for a later batch could not all be removed. "
                        "Close applications using the reported temporary files before removing them.",
                        severity=IssueSeverity.WARNING,
                        detail=exception_text(error),
                    )
                )

        with ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="sync-next-batch"
        ) as pool:

            def start_next(tools: MediaTools) -> None:
                nonlocal ahead
                # Other processes may have used Host space since planning. Keep
                # ADR-0293's quarter-of-free-space rule for the batch staged second.
                if staging_free_bytes() < 4 * batches[index].staged_bytes:
                    logger.info("Sync batch overlap skipped: Host staging is low")
                    return
                # Host work reads only Host sources, the device profile and the
                # Sync Details of its own items, which earlier batches keep.
                upcoming = batch_request(index + 1)
                try:
                    ahead = _HostStage(
                        pool,
                        lambda owned, report, check: self._prepare_host_tracks(
                            upcoming, tools, owned, report, check
                        ),
                        cancelled,
                    )
                except Exception:
                    # The batch can still prepare itself later, without overlap.
                    logger.warning("Sync batch overlap could not start", exc_info=True)

            try:
                for index, batch in enumerate(batches, 1):
                    final = index == len(batches)
                    request = batch_request(index)
                    # A batch that exceeds its budget must not share staging space.
                    overlap = not final and batch.fits and batches[index].fits
                    current, ahead = ahead, None
                    try:
                        progress(
                            WriteProgress(
                                "sync.batch",
                                source_text(
                                    "Syncing batch {index} of {total}.",
                                    index=str(index),
                                    total=str(len(batches)),
                                ),
                                index - 1,
                                len(batches),
                                unit="batches",
                            )
                        )
                        result = self._execute_batch(
                            request,
                            comparison,
                            progress,
                            cancelled,
                            issues=[],
                            reviewed=reviewed,
                            published=_committed_track_mapping(completed, helper)
                            if request.reconcile_playlists
                            else None,
                            final=final,
                            ahead=current,
                            start_next=start_next if overlap else None,
                        )
                    except Exception as error:
                        result = _interrupted_execution(error, [], batched=True)
                    finally:
                        if current is not None:
                            release(current)
                    if result.status not in (
                        SyncExecutionStatus.SUCCESS,
                        SyncExecutionStatus.PARTIAL,
                    ):
                        if completed:
                            issues.append(
                                WriteIssue(
                                    "sync.batches_committed",
                                    "Earlier Sync batches were saved and verified. Rescan to review the remaining changes.",
                                    severity=IssueSeverity.WARNING,
                                )
                            )
                            if (
                                result.status
                                is not SyncExecutionStatus.RECOVERY_REQUIRED
                            ):
                                result = replace(
                                    result,
                                    status=SyncExecutionStatus.PARTIAL,
                                    active=result.active or active,
                                    helper=helper,
                                )
                        break
                    partial |= result.status is SyncExecutionStatus.PARTIAL
                    if final:
                        if partial:
                            result = replace(result, status=SyncExecutionStatus.PARTIAL)
                        if (
                            completed
                            and result.helper is None
                            and result.active is active
                        ):
                            result = replace(result, helper=helper)
                        break
                    if (
                        result.recovery_path
                        or result.helper is None
                        or result.active is None
                    ):
                        issues.append(
                            WriteIssue(
                                "sync.batches_stopped",
                                "The saved batch needs attention. Rescan before continuing the remaining Sync changes.",
                                severity=IssueSeverity.WARNING,
                            )
                        )
                        result = replace(result, status=SyncExecutionStatus.PARTIAL)
                        break
                    active = result.active
                    helper = result.helper
                    completed.extend(result.completed)
                    issues.extend(result.issues)
                else:
                    raise ValueError("Sync requires at least one batch.")
            finally:
                # A stopped, failed or cancelled batch releases the next one's files.
                if ahead is not None:
                    release(ahead)
        return replace(
            result,
            completed=(*completed, *result.completed),
            issues=unique_issues((*issues, *result.issues)),
        )

    def _execute_batch(
        self,
        request: SyncExecutionRequest,
        comparison: SyncPlan,
        progress: Callable[[WriteProgress], None],
        cancelled: Event,
        *,
        issues: list[WriteIssue],
        reviewed: SyncExecutionRequest | None = None,
        published: dict[str, int] | None = None,
        final: bool = True,
        ahead: _HostStage | None = None,
        start_next: Callable[[MediaTools], None] | None = None,
    ) -> SyncExecutionResult:
        def checkpoint() -> None:
            if cancelled.is_set():
                raise PreparationCancelledError

        committed_result: SyncExecutionResult | None = None
        artwork_deferred = False
        selection = reviewed or request
        selected_media = replace(request, plan=selection.plan)
        # Later helper revisions carry our commits. The original scan remains
        # the precondition for every device file still awaiting its reviewed action.
        source_check = replace(request, ipod=selection.ipod)
        try:
            checkpoint()
            podcast_plan = None
            podcast_sync = None
            if request.podcasts is not None:
                progress(
                    WriteProgress(
                        "sync.podcasts",
                        "Refreshing Podcasts and preparing their Sync settings…",
                    )
                )
                podcast_sync = prepare_podcast_sync(
                    request.podcasts,
                    request.source,
                    self._coordinator,
                    checkpoint,
                    feeds=FeedparserPodcastClient(access=self._podcast_access),
                    progress=progress,
                )
                podcast_plan = podcast_sync.plan
                issues.extend(podcast_plan.issues)
                # Reviewed Host changes take precedence over automatic Podcast policy.
                affected = {
                    item.ipod_id
                    for item in selection.plan.items
                    if item.media_kind is SyncPlanMediaKind.TRACK
                    and item.action
                    in (
                        SyncPlanAction.REMOVE,
                        SyncPlanAction.UPDATE,
                        SyncPlanAction.UNCHANGED,
                    )
                }
                podcast_plan = replace(
                    podcast_plan,
                    additions=tuple(
                        addition
                        for addition in podcast_plan.additions
                        if addition.replaces_track_id is None
                        or addition.replaces_track_id not in affected
                    ),
                    removals=tuple(
                        identity
                        for identity in podcast_plan.removals
                        if identity not in affected
                    ),
                )
            podcast_changes = (
                len(podcast_plan.additions)
                + len(podcast_plan.removals)
                + sum(
                    addition.replaces_track_id is not None
                    for addition in podcast_plan.additions
                )
                if podcast_plan is not None
                else 0
            )
            requested_rows: list[PlaylistSyncReviewItem] = []
            requested_playlists = (
                _preview_playlist_sync(
                    selection, comparison=comparison, rows=requested_rows
                )
                if request.reconcile_playlists
                else ()
            )
            host_jobs = sum(
                item.media_kind is SyncPlanMediaKind.TRACK
                and _requires_media_preparation(item)
                for item in request.plan.items
            )
            podcast_jobs = (
                len(podcast_plan.additions) if podcast_plan is not None else 0
            )
            track_jobs = host_jobs + podcast_jobs
            if self._default_transcoder:
                self._transcoder = MediaTranscoder(
                    find_tool=self._find_tool,
                    threads_per_job=max(
                        1,
                        available_compute_threads()
                        // min(
                            self._workers,
                            max(
                                host_jobs,
                                min(_PODCAST_PREPARATION_WORKERS, podcast_jobs),
                                1,
                            ),
                        ),
                    ),
                )
            with ExitStack() as resources:
                prepared: list[_PreparedTrack] = []
                metadata_updates, failures = self._prepare_metadata_updates(
                    request, checkpoint, progress=progress
                )
                issues.extend(failures)
                podcast_tracks: list[_PreparedPodcast] = []
                if track_jobs:
                    progress(
                        WriteProgress(
                            "sync.tools",
                            "Checking tools needed to prepare the selected Tracks…",
                        )
                    )
                    try:
                        tools = self._transcoder.preflight(checkpoint=checkpoint)
                    except PreparationCancelledError:
                        raise
                    except (OSError, StorageError) as error:
                        issues.append(
                            WriteIssue(
                                "sync.tools_unavailable",
                                source_text(
                                    "{count} selected Tracks could not be prepared. Their existing iPod copies were kept; independent Photo and removal changes can continue.",
                                    count=f"{track_jobs:,}",
                                ),
                                detail=exception_text(error),
                            )
                        )
                    else:
                        prepared, failures = self._prepare_tracks(
                            request,
                            tools,
                            resources,
                            progress,
                            checkpoint,
                            ahead=ahead,
                            start_next=start_next,
                        )
                        issues.extend(failures)
                        if podcast_plan is not None:
                            podcast_tracks, failures = self._prepare_podcasts(
                                request,
                                podcast_plan,
                                tools,
                                resources,
                                progress,
                                checkpoint,
                                tuple(
                                    item.song.track.metadata.location
                                    for item in prepared
                                ),
                            )
                            issues.extend(failures)
                checkpoint()
                issues.extend(
                    _capture_artwork(
                        request,
                        prepared,
                        metadata_updates,
                        checkpoint,
                        progress=progress,
                        find_tool=self._find_tool,
                    )
                )
                if request.options.rockbox_metadata:
                    issues.extend(
                        self._embed_rockbox_artwork(
                            request, prepared, checkpoint, progress=progress
                        )
                    )
                podcast_artwork_repairs: tuple[_PodcastArtworkRepair, ...] = ()
                if podcast_sync is not None and podcast_plan is not None:
                    podcast_tracks, podcast_artwork_repairs, cover_issues = (
                        _capture_podcast_artwork(
                            selected_media,
                            podcast_sync,
                            podcast_plan,
                            podcast_tracks,
                            progress,
                            checkpoint,
                            find_tool=self._find_tool,
                            access=self._podcast_access,
                        )
                    )
                    issues.extend(cover_issues)
                    podcast_changes += len(podcast_artwork_repairs)
                if final:
                    embedded_repairs, embedded_issues = (
                        _capture_retained_podcast_artwork(
                            selected_media,
                            self._coordinator,
                            podcast_tracks,
                            podcast_artwork_repairs,
                            () if podcast_plan is None else podcast_plan.removals,
                            progress,
                            checkpoint,
                        )
                    )
                    podcast_artwork_repairs += embedded_repairs
                    issues.extend(embedded_issues)
                photos, photo_issues, photo_workspace = self._prepare_photos(
                    request, progress, checkpoint, resources
                )
                issues.extend(photo_issues)
                stable: list[_PreparedTrack] = []
                stable_photos: list[_PreparedPhoto] = []
                stable_metadata: list[_PreparedMetadataUpdate] = []
                sources = {
                    host_path_identity(str(source.path)): source
                    for source in request.host.sources
                }
                candidates: tuple[
                    _PreparedTrack | _PreparedPhoto | _PreparedMetadataUpdate, ...
                ] = (
                    *prepared,
                    *photos,
                    *metadata_updates,
                )
                source_progress = CountedProgress(
                    progress,
                    "sync.sources",
                    "Rechecking prepared Host sources…",
                    unit="items",
                )
                for result in source_progress.items(
                    candidates, lambda result: result.item.name
                ):
                    checkpoint()
                    source = sources[host_path_identity(result.item.host_path or "")]
                    try:
                        _validate_host_source(source)
                    except (OSError, ValueError, StorageError) as error:
                        issues.append(
                            WriteIssue(
                                "sync.source_changed",
                                source_text(
                                    "{name} changed during preparation "
                                    "and was skipped. Rescan this source before retrying.",
                                    name=result.item.name,
                                ),
                                detail=exception_text(error),
                                artifact=result.item.host_path or "",
                            )
                        )
                    else:
                        if isinstance(result, _PreparedTrack):
                            stable.append(result)
                        elif isinstance(result, _PreparedPhoto):
                            stable_photos.append(result)
                        else:
                            stable_metadata.append(result)
                prepared = stable
                photos = tuple(stable_photos)
                if photos:
                    assert photo_workspace is not None
                    packed = self._coordinator.pack_photo_shards(
                        request.source,
                        tuple(photo.asset for photo in photos),
                        photo_workspace,
                        checkpoint,
                        progress=progress,
                    )
                    photos = tuple(
                        replace(photo, asset=asset)
                        for photo, asset in zip(photos, packed, strict=True)
                    )
                metadata_updates = stable_metadata
                invalid_playlists = _validate_playlist_sources(
                    request, issues, checkpoint, progress=progress, published=published
                )
                draft_request = replace(
                    request,
                    host=replace(
                        request.host,
                        incomplete_playlist_ids=tuple(
                            set(request.host.incomplete_playlist_ids)
                            | invalid_playlists
                        ),
                    ),
                )
                playlist_associations: list[PlaylistAssociation] = []
                draft, completed, library_changed = _draft(
                    draft_request,
                    prepared,
                    issues,
                    photos,
                    metadata_updates,
                    tuple(podcast_tracks),
                    podcast_plan.removals if podcast_plan is not None else (),
                    podcast_artwork_repairs,
                    comparison=comparison,
                    playlist_associations=playlist_associations,
                    selection=selection.plan,
                    published=published,
                    final=final,
                )
                playlist_changes = (
                    _playlist_changes(
                        _playlist_baseline(
                            request,
                            frozenset(
                                track.track_id for track in draft.snapshot.tracks
                            ),
                        ),
                        draft.snapshot.playlists,
                    )
                    if draft_request.reconcile_playlists
                    else ()
                )
                skipped_playlists = {
                    row.host_playlist_id for row in requested_rows if row.actionable
                } - {item.host_playlist_id for item in playlist_associations}
                if skipped_playlists:
                    issues.append(
                        WriteIssue(
                            "sync.playlist_changes_skipped",
                            source_text(
                                "{count} reviewed Playlist change(s) could not "
                                "be applied. Resolve the reported source or Track problem, "
                                "then rescan and review the remaining Playlist changes.",
                                count=str(len(skipped_playlists)),
                            ),
                            severity=IssueSeverity.WARNING,
                        )
                    )
                unchanged_draft = (
                    not completed
                    and not library_changed
                    and not request.source.artwork_repairs_pending
                    and not request.source.photos_repairs_pending
                )
                association_changes = any(
                    item not in request.ipod.playlist_associations
                    for item in playlist_associations
                )
                if unchanged_draft and not association_changes:
                    if not final:
                        # Independent preparation failures left this batch empty.
                        return SyncExecutionResult(
                            SyncExecutionStatus.PARTIAL,
                            active=request.source,
                            helper=request.ipod,
                            issues=tuple(issues),
                        )
                    requested_changes = bool(
                        request.plan.change_count
                        or any(row.actionable for row in requested_rows)
                        or podcast_changes
                        or any(
                            issue.severity is IssueSeverity.ERROR for issue in issues
                        )
                    )
                    if requested_changes or (
                        not draft.regenerate_sqlite
                        and not draft.regenerate_genius
                        and not draft.compute_missing_bpm
                        and not draft.rebuild_album_indexes
                        and not draft.normalize_podcasts
                        and not any(
                            can_refresh_smart_playlist(playlist)
                            for playlist in draft.snapshot.playlists
                        )
                    ):
                        return SyncExecutionResult(
                            SyncExecutionStatus.FAILED
                            if requested_changes
                            else SyncExecutionStatus.SUCCESS,
                            active=request.source if not requested_changes else None,
                            issues=tuple(issues),
                        )
                # A source edited during Host computation must never be published
                # against the older Review, even if its temporary result is valid.
                self._validate_sources(source_check, checkpoint)
                podcast_state = (
                    state_after_podcast_sync(
                        podcast_sync,
                        podcast_plan,
                        draft.snapshot,
                        unsubscribe_subscription_id=(
                            request.podcasts.unsubscribe_subscription_id
                            if request.podcasts is not None
                            else None
                        ),
                    )
                    if podcast_sync is not None and podcast_plan is not None
                    else None
                )
                podcast_subscriptions = (
                    podcast_state is not None
                    and request.podcasts is not None
                    and request.podcasts.unsubscribe_subscription_id is not None
                    and podcast_state.snapshot.subscription(
                        request.podcasts.unsubscribe_subscription_id
                    )
                    is None
                )
                has_user_match = any(
                    item.basis
                    in (SyncPlanBasis.USER_MATCH, SyncPlanBasis.RATING_BACK_SYNC)
                    for item in completed
                )
                # Optional frame failure can leave an artwork-only Update with
                # the exact current Library. Still verify it and retain the
                # previous cover baseline without an empty Storage transaction.
                allow_unchanged = (
                    has_user_match
                    or unchanged_draft
                    or any(
                        issue.code == "sync.video_artwork_skipped" for issue in issues
                    )
                )
                if allow_unchanged:
                    review = self._coordinator.prepare_library(
                        draft,
                        progress,
                        cancelled,
                        podcast_state=podcast_state,
                        podcast_subscriptions=podcast_subscriptions,
                        allow_unchanged=True,
                    )
                elif podcast_state is not None:
                    review = self._coordinator.prepare_library(
                        draft,
                        progress,
                        cancelled,
                        podcast_state=podcast_state,
                        podcast_subscriptions=podcast_subscriptions,
                    )
                else:
                    review = self._coordinator.prepare_library(
                        draft, progress, cancelled
                    )
                checkpoint()
                if review.result.prepared is None:
                    fallback = without_cover_changes(draft)
                    if fallback is not None:
                        failed_issues = review.result.issues
                        progress(
                            WriteProgress(
                                "sync.database",
                                "Retrying Library preparation while keeping existing covers…",
                            )
                        )
                        if (
                            allow_unchanged
                            or fallback.snapshot == request.source.library
                        ):
                            review = self._coordinator.prepare_library(
                                fallback,
                                progress,
                                cancelled,
                                podcast_state=podcast_state,
                                podcast_subscriptions=podcast_subscriptions,
                                allow_unchanged=True,
                            )
                        elif podcast_state is not None:
                            review = self._coordinator.prepare_library(
                                fallback,
                                progress,
                                cancelled,
                                podcast_state=podcast_state,
                                podcast_subscriptions=podcast_subscriptions,
                            )
                        else:
                            review = self._coordinator.prepare_library(
                                fallback, progress, cancelled
                            )
                        checkpoint()
                        if review.result.prepared is not None:
                            artwork_deferred = True
                            issues.append(
                                WriteIssue(
                                    "sync.artwork_deferred",
                                    "Cover changes were skipped so the remaining Sync changes could continue. "
                                    "Existing covers were kept; new Tracks may have no cover. "
                                    "A later Sync can retry the covers.",
                                    severity=IssueSeverity.WARNING,
                                    detail="\n".join(
                                        f"{issue.code}: {issue.message} {issue.detail}"
                                        for issue in failed_issues
                                    ),
                                )
                            )
                        else:
                            issues.extend(failed_issues)
                issues.extend(review.result.issues)
                issues = list(
                    describe_track_issues(
                        unique_issues(issues),
                        (*request.source.library.tracks, *draft.snapshot.tracks),
                    )
                )
                if review.result.prepared is None:
                    return SyncExecutionResult(
                        SyncExecutionStatus.FAILED, issues=tuple(issues)
                    )

                pending = {
                    item.ipod_id: PendingRatingWrite(
                        decision.host_rating, decision.ipod_target
                    )
                    for item in completed
                    if item.ipod_id is not None
                    and (decision := item.rating) is not None
                    and decision.host_target is not None
                }
                staged_rating_revision = None

                def validate_sources(session: FilesystemSession) -> None:
                    _validate_device_sources(
                        source_check,
                        session,
                        checkpoint,
                        progress=progress,
                        phase="save.source_check.media",
                    )
                    if staged_rating_revision is not None and (
                        session.fingerprint(RATING_SYNC_PATH) != staged_rating_revision
                    ):
                        raise ValueError(
                            "Rating Sync state changed after Review. Rescan before retrying."
                        )
                    for update in metadata_updates:
                        checkpoint()
                        _validate_host_source(
                            sources[host_path_identity(update.item.host_path or "")]
                        )

                if pending:
                    checkpoint()
                    with self._coordinator.sync_session(
                        request.source, access=AccessMode.READ_WRITE
                    ) as session:
                        validate_sources(session)
                        request = replace(
                            request,
                            ipod=stage_rating_writes(session, request.ipod, pending),
                        )
                        staged_rating_revision = request.ipod.rating_revision

                saved = self._coordinator.save_library(
                    review,
                    request.source,
                    progress,
                    cancelled,
                    retain_recovery=True,
                    validate_sources=validate_sources,
                )
                issues.extend(saved.issues)
                if saved.active is None:
                    return self._failed_save(
                        request, saved.recovery_path, issues, cancelled, progress
                    )
                if cancelled.is_set() and review.file_changes:
                    issues.append(
                        WriteIssue(
                            "sync.cancellation_after_publication",
                            "Cancellation arrived after publication began. Sync finished and "
                            "verified the selected changes to keep the iPod Library consistent.",
                            severity=IssueSeverity.WARNING,
                        )
                    )
                # Cancellation after publication cannot turn a verified commit into
                # failure. Finish its lightweight provenance update before returning.
                helper = None
                host_rating_written = False
                retained_updates = _retained_metadata_updates(
                    request,
                    saved.active.library,
                    frozenset(
                        item.ipod_id
                        for item in (
                            *(p.item for p in prepared),
                            *(u.item for u in metadata_updates),
                        )
                        if item.ipod_id is not None
                    ),
                )
                try:
                    progress(
                        WriteProgress(
                            "sync.helper", "Recording successful Sync details…"
                        )
                    )
                    if not review.file_changes:
                        # For an unchanged Library this helper is the first write.
                        # Cancellation may still stop before its atomic publication.
                        checkpoint()
                        self._validate_sources(
                            source_check,
                            checkpoint,
                            progress=progress,
                            phase="sync.helper.validate",
                        )
                        for update in metadata_updates:
                            _validate_host_source(
                                sources[host_path_identity(update.item.host_path or "")]
                            )
                        checkpoint()
                    if (
                        request.plan.change_count
                        or requested_playlists
                        or podcast_changes
                        or association_changes
                        or retained_updates
                    ):
                        synced_tracks = (
                            *retained_updates,
                            *(
                                _pending_cover_provenance(request, item)
                                if artwork_deferred
                                else item.provenance
                                for item in prepared
                            ),
                            *(
                                _pending_cover_provenance(request, item)
                                if artwork_deferred
                                else item.provenance
                                for item in metadata_updates
                            ),
                            *(
                                SyncedTrack(
                                    DevicePath(item.song.track.metadata.location),
                                    item.acoustic_fingerprint,
                                )
                                for item in podcast_tracks
                                if item.acoustic_fingerprint
                            ),
                        )
                        with self._coordinator.sync_session(saved.active) as session:
                            if staged_rating_revision is not None and (
                                session.fingerprint(RATING_SYNC_PATH)
                                != staged_rating_revision
                            ):
                                raise ValueError(
                                    "Rating Sync state changed before the Host write. Rescan before retrying."
                                )

                            def validate_rating_device() -> None:
                                if cancelled.is_set():
                                    raise OSError(
                                        "Rating Back Sync was cancelled after device publication."
                                    )
                                session.stat(DevicePath("iPod_Control"))

                            (
                                synced_tracks,
                                rating_issues,
                                host_rating_written,
                            ) = back_sync_ratings(
                                request,
                                saved.active,
                                completed,
                                synced_tracks,
                                validate_device=validate_rating_device,
                                progress=progress,
                            )
                            issues.extend(rating_issues)
                        progress(
                            WriteProgress(
                                "sync.helper", "Recording successful Sync details…"
                            )
                        )
                        helper = self._coordinator.publish_sync_success(
                            saved.active,
                            request.ipod
                            if request.reconcile_playlists
                            or request.plan.items
                            or request.ipod.persisted
                            else None,
                            synced_tracks,
                            tuple(item.provenance for item in photos),
                            playlists=_committed_playlist_associations(
                                tuple(playlist_associations), review
                            ),
                        )
                        issues.extend(
                            WriteIssue(
                                "sync.helper_warning",
                                item.detail,
                                severity=IssueSeverity.WARNING,
                            )
                            for item in helper.issues
                        )
                except PreparationCancelledError:
                    raise
                except Exception as error:
                    if not review.file_changes and not host_rating_written:
                        return SyncExecutionResult(
                            SyncExecutionStatus.FAILED,
                            active=saved.active,
                            issues=(
                                *issues,
                                WriteIssue(
                                    "sync.association_failed",
                                    "The Library was left unchanged, but the chosen matches could not be saved. "
                                    "Rescan and review these matches before retrying Sync.",
                                    detail=exception_text(error),
                                ),
                            ),
                        )
                    issues.append(
                        WriteIssue(
                            "sync.helper_failed",
                            "Sync changes were saved, but Sync history could not be updated. "
                            "Keep the iPod connected and rescan before another Sync.",
                            severity=IssueSeverity.ERROR
                            if host_rating_written
                            else IssueSeverity.WARNING,
                            detail=exception_text(error),
                        )
                    )
                partial = (
                    artwork_deferred
                    or len(completed) < request.plan.change_count + podcast_changes
                    or bool(skipped_playlists)
                    or any(issue.severity is IssueSeverity.ERROR for issue in issues)
                )
                recovery_path = saved.recovery_path
                if recovery_path:
                    try:
                        progress(
                            WriteProgress(
                                "sync.cleanup", "Cleaning verified Sync recovery files…"
                            )
                        )
                        self._coordinator.finalize_sync_success(
                            saved.active, recovery_path
                        )
                        recovery_path = ""
                    except SyncCleanupCompletedError as error:
                        recovery_path = ""
                        issues.append(
                            WriteIssue(
                                "sync.cleanup_flush_pending",
                                "Sync succeeded and recovery files were removed, but the final "
                                "device flush could not be confirmed. Safely eject before unplugging.",
                                severity=IssueSeverity.WARNING,
                                detail=exception_text(error),
                            )
                        )
                    except Exception as error:
                        issues.append(
                            WriteIssue(
                                "sync.cleanup_pending",
                                "Sync succeeded, but recovery-file cleanup could not finish. "
                                "Keep the iPod connected and choose Retry Cleanup before unplugging.",
                                severity=IssueSeverity.WARNING,
                                detail=exception_text(error),
                                artifact=recovery_path,
                            )
                        )
                committed_result = SyncExecutionResult(
                    SyncExecutionStatus.PARTIAL
                    if partial
                    else SyncExecutionStatus.SUCCESS,
                    saved.active,
                    completed,
                    tuple(issues),
                    recovery_path,
                    helper,
                    len(playlist_changes),
                )
                # Preserve this result if ExitStack cleanup raises after the return.
                return committed_result  # noqa: RET504
        except Exception as error:
            if committed_result is not None:
                return replace(
                    committed_result,
                    issues=(
                        *committed_result.issues,
                        WriteIssue(
                            "sync.host_cleanup_pending",
                            "Sync succeeded, but temporary Host files could not all be removed. "
                            "Close applications using the reported temporary files before removing them.",
                            severity=IssueSeverity.WARNING,
                            detail=exception_text(error),
                        ),
                    ),
                )
            return _interrupted_execution(error, issues, batched=reviewed is not None)

    def _failed_save(
        self,
        request: SyncExecutionRequest,
        recovery_path: str,
        issues: list[WriteIssue],
        cancelled: Event,
        progress: Callable[[WriteProgress], None],
    ) -> SyncExecutionResult:
        if recovery_path:
            try:
                progress(
                    WriteProgress(
                        "save.recovery.inspect",
                        "Sync could not finish. Checking recovery files before restoring the previous Library…",
                    )
                )
                self._coordinator.recover_failed_sync(
                    request.source, recovery_path, progress
                )
            except SyncRestoredCleanupPendingError as error:
                issues.append(
                    WriteIssue(
                        "sync.restored_cleanup_pending",
                        "The previous Library was restored and verified. Recovery files could not all be removed; retry recovery to finish cleanup before another Sync.",
                        detail=exception_text(error),
                        artifact=recovery_path,
                    )
                )
                return SyncExecutionResult(
                    SyncExecutionStatus.RECOVERY_REQUIRED,
                    issues=tuple(issues),
                    recovery_path=recovery_path,
                )
            except SyncCleanupCompletedError as error:
                issues.append(
                    WriteIssue(
                        "sync.cleanup_flush_pending",
                        "The previous Library was restored and recovery files were removed, "
                        "but the final device flush could not be confirmed. Safely eject before unplugging.",
                        severity=IssueSeverity.WARNING,
                        detail=exception_text(error),
                    )
                )
            except Exception as error:
                issues.append(
                    WriteIssue(
                        "sync.recovery_required",
                        "Sync was interrupted and its previous Library could not be restored. "
                        "Reconnect the same iPod and recover this transaction before further writes.",
                        detail=exception_text(error),
                        artifact=recovery_path,
                    )
                )
                return SyncExecutionResult(
                    SyncExecutionStatus.RECOVERY_REQUIRED,
                    issues=tuple(issues),
                    recovery_path=recovery_path,
                )
            issues.append(
                WriteIssue(
                    "sync.restored",
                    "The previous Library was restored and staged device files were cleaned up.",
                    severity=IssueSeverity.WARNING,
                )
            )
        return SyncExecutionResult(
            SyncExecutionStatus.CANCELLED
            if cancelled.is_set()
            else SyncExecutionStatus.FAILED,
            issues=tuple(issues),
        )

    def _validate_sources(
        self,
        request: SyncExecutionRequest,
        checkpoint: Callable[[], None],
        *,
        progress: Callable[[WriteProgress], None] = lambda _: None,
        phase: str = "sync.validate.media",
    ) -> None:
        with self._coordinator.sync_session(request.source) as session:
            _validate_device_sources(
                request, session, checkpoint, progress=progress, phase=phase
            )

    def _prepare_tracks(
        self,
        request: SyncExecutionRequest,
        tools: MediaTools,
        resources: ExitStack,
        progress: Callable[[WriteProgress], None],
        checkpoint: Callable[[], None],
        *,
        ahead: _HostStage | None = None,
        start_next: Callable[[MediaTools], None] | None = None,
    ) -> tuple[list[_PreparedTrack], list[WriteIssue]]:
        if ahead is None:
            prepared, issues = self._prepare_host_tracks(
                request, tools, resources, progress, checkpoint
            )
        else:
            prepared, issues, owned = ahead.attach(progress)
            resources.enter_context(owned)
        # The next batch's Host work may overlap everything that follows,
        # including this batch's publication (ADR-0307).
        if start_next is not None:
            start_next(tools)
        if not prepared:
            return prepared, issues
        return self._allocate_tracks(request, prepared, issues, progress, checkpoint)

    def _prepare_host_tracks(
        self,
        request: SyncExecutionRequest,
        tools: MediaTools,
        resources: ExitStack,
        progress: Callable[[WriteProgress], None],
        checkpoint: Callable[[], None],
    ) -> tuple[list[_PreparedTrack], list[WriteIssue]]:
        """Capture, probe, convert and verify on the Host; never touch the iPod."""
        sources = {
            host_path_identity(str(item.path)): item for item in request.host.sources
        }
        tracks = {
            host_path_identity(track.metadata.location): track
            for track in request.host.snapshot.tracks
        }
        normalization = (
            _normalization_edits(request, request.host.snapshot.tracks, checkpoint)
            if request.options.normalize_tags
            else {}
        )
        changes = [
            item
            for item in request.plan.items
            if item.media_kind is SyncPlanMediaKind.TRACK
            and _requires_media_preparation(item)
        ]
        prepared: list[_PreparedTrack] = []
        issues: list[WriteIssue] = []
        cleanup_lock = Lock()
        activity_lock = Lock()
        activity_updated = Event()
        active: dict[SyncPlanItem, MediaPreparationProgress] = {}
        activity_changed = False
        preparation_order = {item: index for index, item in enumerate(changes)}
        completed = 0
        failed = 0

        def snapshot() -> tuple[WriteItemProgress, ...]:
            with activity_lock:
                return tuple(
                    WriteItemProgress(
                        host_path_identity(item.host_path or ""),
                        item.name,
                        active[item],
                    )
                    for item in sorted(active, key=preparation_order.__getitem__)
                )

        def report_activity(
            item: SyncPlanItem, update: MediaPreparationProgress
        ) -> None:
            nonlocal activity_changed
            # Coalesce samples from each worker so slow consumers cannot accumulate
            # an unbounded queue. Only the executor thread publishes GUI messages.
            with activity_lock:
                active[item] = update
                activity_changed = True
                activity_updated.set()

        progress(
            WriteProgress(
                "sync.prepare",
                source_text(
                    "Preparing {count} selected Tracks on the Host…",
                    count=f"{len(changes):,}",
                ),
                completed=0,
                total=len(changes),
                unit="Tracks",
            )
        )

        def prepare(item: SyncPlanItem) -> _PreparedTrack:
            nonlocal activity_changed
            report_activity(
                item,
                MediaPreparationProgress(
                    MediaPreparationPhase.READING, "Starting Host media preparation"
                ),
            )
            try:
                track = tracks[host_path_identity(item.host_path or "")]
                host_tag_hash = track_tag_sha256(track)
                if track.track_id in normalization:
                    track = edit_track_metadata(track, normalization[track.track_id])
                result = self._prepare_one(
                    request,
                    item,
                    sources[host_path_identity(item.host_path or "")],
                    track,
                    tools,
                    checkpoint,
                    lambda update: report_activity(item, update),
                )
                with ExitStack() as pending:
                    pending.callback(result.resources.close)
                    if invalid := incoming_track_issues(result.song.track):
                        raise TrackEditError(invalid)
                    # Compare future scans with the original Host projection, before
                    # normalization changes the representation prepared for the iPod.
                    if result.provenance.sync is not None:
                        result.provenance = replace(
                            result.provenance,
                            sync=replace(
                                result.provenance.sync,
                                host_tag_sha256=host_tag_hash,
                            ),
                        )
                    # Failed validation releases its captures immediately. Successful
                    # work stays owned even if the progress consumer subsequently fails.
                    with cleanup_lock:
                        resources.callback(pending.pop_all().close)
                return result
            finally:
                with activity_lock:
                    active.pop(item, None)
                    activity_changed = True
                    activity_updated.set()

        # Independent preparation runs concurrently; publication uses the single
        # ordered Storage transaction, avoiding competing USB writers.
        max_workers = min(self._workers, len(changes) or 1)
        in_flight_limit = max_workers * 2
        with ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="sync-media",
        ) as pool:
            futures: dict[Future[_PreparedTrack], SyncPlanItem] = {}
            remaining = iter(changes)
            was_cancelled = False

            def finished() -> Generator[Future[_PreparedTrack]]:
                nonlocal activity_changed, was_cancelled
                while True:
                    if not was_cancelled:
                        try:
                            checkpoint()
                        except PreparationCancelledError:
                            was_cancelled = True
                    # Bound queued work and consume completed Futures promptly.
                    # Failed Futures retain tracebacks and decoder working data.
                    while not was_cancelled and len(futures) < in_flight_limit:
                        item = next(remaining, None)
                        if item is None:
                            break
                        futures[pool.submit(prepare, item)] = item
                    if not futures:
                        return
                    activity_updated.wait(timeout=0.1)
                    activity_updated.clear()
                    done = wait(futures, timeout=0, return_when=FIRST_COMPLETED).done
                    with activity_lock:
                        changed = activity_changed
                        activity_changed = False
                    if changed:
                        items = snapshot()
                        progress(
                            WriteProgress(
                                "sync.prepare",
                                "Preparing selected Tracks on the Host…",
                                completed=completed,
                                total=len(changes),
                                current_item=items[-1].name if items else "",
                                unit="Tracks",
                                active_items=items,
                            )
                        )
                    while done:
                        yield done.pop()

            for future in finished():
                item = futures.pop(future)
                try:
                    result = future.result()
                except PreparationCancelledError:
                    was_cancelled = True
                except Exception as error:
                    failed += 1
                    if failed <= _FAILURE_LOG_LIMIT:
                        logger.warning(
                            "Sync Track preparation failed item=%.240s source=%.512s error=%.2048s",
                            item.name,
                            item.host_path,
                            exception_text(error),
                        )
                    issues.extend(
                        _track_failure_issues(
                            item,
                            tracks[host_path_identity(item.host_path or "")],
                            error,
                        )
                    )
                else:
                    prepared.append(result)
                    issues.extend(
                        WriteIssue(
                            "sync.media_warning",
                            warning,
                            severity=IssueSeverity.INFO
                            if warning.startswith(
                                (
                                    "Re-encoding a lossy",
                                    "Resampled ",
                                    "Downmixed ",
                                    "Reduced lossless",
                                )
                            )
                            else IssueSeverity.WARNING,
                            artifact=item.host_path or "",
                        )
                        for warning in result.warnings
                    )
                # Break the last failed Future's traceback cycle through this
                # frame; otherwise it can retain the whole batch until cyclic GC.
                del future
                completed += 1
                progress(
                    WriteProgress(
                        "sync.prepare",
                        source_text(
                            "Processed {completed} of {total} Tracks; {ready} ready, {skipped} skipped.",
                            completed=f"{completed:,}",
                            total=f"{len(changes):,}",
                            ready=f"{len(prepared):,}",
                            skipped=f"{completed - len(prepared):,}",
                        ),
                        completed=completed,
                        total=len(changes),
                        current_item=item.name,
                        unit="Tracks",
                        active_items=snapshot(),
                    )
                )
            if failed > _FAILURE_LOG_LIMIT:
                logger.warning(
                    "Sync Track preparation failures total=%d logged=%d omitted=%d; complete details are retained in the Sync result",
                    failed,
                    _FAILURE_LOG_LIMIT,
                    failed - _FAILURE_LOG_LIMIT,
                )
            if was_cancelled:
                raise PreparationCancelledError
        order = {item: index for index, item in enumerate(request.plan.items)}
        prepared.sort(key=lambda result: order[result.item])
        return prepared, issues

    def _allocate_tracks(
        self,
        request: SyncExecutionRequest,
        prepared: list[_PreparedTrack],
        issues: list[WriteIssue],
        progress: Callable[[WriteProgress], None],
        checkpoint: Callable[[], None],
    ) -> tuple[list[_PreparedTrack], list[WriteIssue]]:
        allocated: list[_PreparedTrack] = []
        # Reserve destinations serially: CPU workers must not compete for USB
        # metadata reads. Even replaced/removed paths stay reserved until commit.
        with self._coordinator.sync_session(request.source) as session:
            allocator = MusicPathAllocator(
                request.source.profile.capabilities.database.music_directory_count,
                (track.metadata.location for track in request.source.library.tracks),
                exists=session.exists,
            )
            allocation = CountedProgress(
                progress,
                "sync.prepare.allocate",
                "Reserving iPod media locations…",
                unit="Tracks",
            )
            for result in allocation.items(prepared, lambda result: result.item.name):
                checkpoint()
                try:
                    extension = result.song.source.media.file.relative_path.rsplit(
                        ".", 1
                    )[-1]
                    location = allocator.allocate(extension, checkpoint=checkpoint)
                    song = relocate_song(result.song, location)
                except (OSError, ValueError, StorageError) as error:
                    issues.append(
                        WriteIssue(
                            "sync.filename_failed",
                            source_text(
                                "{name} was skipped because an unused four-character "
                                "media filename could not be reserved. Its existing iPod copy was kept. "
                                "Resolve the reported Music-folder problem, then rescan and retry.",
                                name=result.item.name,
                            ),
                            subject="track",
                            record_id=result.item.ipod_id,
                            detail=exception_text(error),
                            artifact=result.item.host_path or "",
                        )
                    )
                else:
                    allocated.append(
                        replace(
                            result,
                            song=song,
                            provenance=replace(
                                result.provenance, path=DevicePath(location)
                            ),
                        )
                    )
        return allocated, issues

    def _prepare_metadata_updates(
        self,
        request: SyncExecutionRequest,
        checkpoint: Callable[[], None],
        *,
        progress: Callable[[WriteProgress], None] = lambda _: None,
    ) -> tuple[list[_PreparedMetadataUpdate], list[WriteIssue]]:
        """Prepare desired Track metadata without opening an encoder."""

        host_tracks = {
            host_path_identity(track.metadata.location): track
            for track in request.host.snapshot.tracks
        }
        ipod_tracks = {track.track_id: track for track in request.ipod.tracks}
        original_tracks = {
            track.track_id: track for track in request.source.library.tracks
        }
        sources = {
            host_path_identity(str(source.path)): source
            for source in request.host.sources
        }
        updates: list[_PreparedMetadataUpdate] = []
        issues: list[WriteIssue] = []
        candidates = tuple(
            item
            for item in request.plan.items
            if item.media_kind is SyncPlanMediaKind.TRACK
            and item.action is SyncPlanAction.UPDATE
            and not item.audio_payload_changed
        )
        metadata = CountedProgress(
            progress,
            "sync.metadata",
            "Preparing Track metadata updates…",
            unit="Tracks",
        )
        for item in metadata.items(candidates, lambda item: item.name):
            checkpoint()
            if item.host_path is None or item.ipod_id is None:
                raise ValueError("A metadata-only Track update needs both sources.")
            host_track = host_tracks.get(host_path_identity(item.host_path))
            old_track = original_tracks.get(item.ipod_id)
            scanned = ipod_tracks.get(item.ipod_id)
            source = sources.get(host_path_identity(item.host_path))
            if (
                host_track is None
                or old_track is None
                or scanned is None
                or source is None
            ):
                raise ValueError(
                    "A metadata-only Track update lost its scanned source."
                )
            try:
                _validate_host_source(source)
                desired = (
                    apply_track_tags(
                        old_track,
                        host_track,
                        include_lyrics=request.include_lyrics,
                    )
                    if item.metadata_changed
                    else old_track
                )
                if (
                    request.options.compute_sound_check
                    and host_track.metadata.normalization_gain_db is not None
                ):
                    desired = replace(
                        desired,
                        metadata=replace(
                            desired.metadata,
                            normalization_gain_db=host_track.metadata.normalization_gain_db,
                        ),
                    )
                if invalid := track_tag_edit_issues(old_track, desired):
                    raise TrackEditError(invalid)
                prior = scanned.sync
                sync = (
                    SyncDetails(
                        last_synced_at=Instant.now()
                        .to_fixed_offset()
                        .format_iso(unit="microsecond"),
                        host_path_hint=str(source.path),
                        host_size_bytes=source.size_bytes,
                        host_modified_ns=source.modified_ns,
                        source_format=source.path.path.suffix.lstrip(".").casefold(),
                        ipod_format=Path(old_track.metadata.location)
                        .suffix.lstrip(".")
                        .casefold(),
                        was_transcoded=False,
                        stream_selection_sha256=selection_digest(item.stream_selection),
                        host_tag_sha256=track_tag_sha256(host_track),
                        host_artwork_sha256="" if not host_track.artwork_id else None,
                        file_tag_policy=rockbox_tag_policy(request.source.profile)
                        if request.options.rockbox_metadata
                        else None,
                    )
                    if prior is None or item.basis is SyncPlanBasis.USER_MATCH
                    else replace(
                        prior,
                        last_synced_at=Instant.now()
                        .to_fixed_offset()
                        .format_iso(unit="microsecond"),
                        host_path_hint=str(source.path),
                        host_size_bytes=source.size_bytes,
                        host_modified_ns=source.modified_ns,
                        source_format=source.path.path.suffix.lstrip(".").casefold(),
                        host_tag_sha256=track_tag_sha256(host_track),
                        file_tag_policy=rockbox_tag_policy(request.source.profile)
                        if request.options.rockbox_metadata
                        else None,
                    )
                )
                updates.append(
                    _PreparedMetadataUpdate(
                        item,
                        SyncedTrack(
                            DevicePath(old_track.metadata.location),
                            scanned.acoustic_fingerprint,
                            sync,
                            track_id=old_track.track_id,
                        ),
                    )
                )
            except PreparationCancelledError:
                raise
            except (OSError, ValueError, StorageError) as error:
                issues.extend(_track_failure_issues(item, host_track, error))
        return updates, issues

    def _embed_rockbox_artwork(
        self,
        request: SyncExecutionRequest,
        tracks: list[_PreparedTrack],
        checkpoint: Callable[[], None],
        *,
        progress: Callable[[WriteProgress], None] = lambda _: None,
    ) -> tuple[WriteIssue, ...]:
        issues: list[WriteIssue] = []
        candidates = tuple(
            result
            for result in tracks
            if result.song.artwork is not None and result.output is not None
        )
        artwork = CountedProgress(
            progress, "sync.artwork.embed", "Embedding Rockbox artwork…", unit="Tracks"
        )
        for result in artwork.items(candidates, lambda result: result.item.name):
            assert result.song.artwork is not None and result.output is not None
            try:
                embedded = rockbox_artwork(request.source.profile, result.song.artwork)
                output = self._transcoder.embed_artwork(
                    result.output,
                    result.song.track,
                    embedded,
                    checkpoint=checkpoint,
                )
            except PreparationCancelledError:
                raise
            except Exception as error:
                if result.provenance.sync is not None:
                    result.provenance = replace(
                        result.provenance,
                        sync=replace(result.provenance.sync, file_tag_policy=None),
                    )
                issues.append(
                    WriteIssue(
                        "sync.artwork_embedding_skipped",
                        source_text(
                            "Rockbox artwork for {name} was not embedded. "
                            "The media and iOpenPod artwork can still Sync; retry after correcting the file.",
                            name=result.item.name,
                        ),
                        severity=IssueSeverity.WARNING,
                        detail=exception_text(error),
                        artifact=result.item.host_path or "",
                    )
                )
            else:
                result.output = output
                result.song = _song_with_output(result.song, output)
        return tuple(issues)

    def _prepare_podcasts(
        self,
        request: SyncExecutionRequest,
        plan: PodcastSyncPlan,
        tools: MediaTools,
        resources: ExitStack,
        progress: Callable[[WriteProgress], None],
        checkpoint: Callable[[], None],
        reserved: tuple[str, ...],
    ) -> tuple[list[_PreparedPodcast], list[WriteIssue]]:
        if not plan.additions:
            return [], []
        completed = 0
        ready: dict[int, _PreparedPodcast] = {}
        failures: dict[int, list[WriteIssue]] = {}
        cleanup_lock = Lock()
        activity_lock = Lock()
        activity_updated = Event()
        stopped = Event()
        active: dict[int, MediaPreparationProgress] = {}

        def check() -> None:
            if stopped.is_set():
                raise PreparationCancelledError
            checkpoint()

        def report(index: int, update: MediaPreparationProgress) -> None:
            # Coalesce worker samples; only this Sync's owning thread calls the GUI.
            with activity_lock:
                active[index] = update
                activity_updated.set()

        def publish() -> None:
            with activity_lock:
                items = tuple(
                    WriteItemProgress(
                        f"podcast:{index}",
                        plan.additions[index].episode.title,
                        update,
                    )
                    for index, update in sorted(active.items())
                )
            progress(
                WriteProgress(
                    "sync.podcast_prepare",
                    "Preparing Podcast media for the iPod…",
                    completed=completed,
                    total=len(plan.additions),
                    unit="episodes",
                    active_items=items,
                )
            )

        def prepare(
            index: int,
        ) -> tuple[_PreparedPodcast | None, list[WriteIssue]]:
            try:
                check()
                with ExitStack() as lifetime:
                    result = self._prepare_podcast(
                        request,
                        plan.additions[index],
                        tools,
                        lifetime,
                        lambda update: report(index, update),
                        check,
                    )
                    # Own successful captures before returning a Future. Progress
                    # failure/cancellation must also clean results never consumed.
                    with cleanup_lock:
                        resources.callback(lifetime.pop_all().close)
                    return result
            finally:
                with activity_lock:
                    active.pop(index, None)
                    activity_updated.set()

        limit = min(self._workers, _PODCAST_PREPARATION_WORKERS, len(plan.additions))
        with ThreadPoolExecutor(
            max_workers=limit, thread_name_prefix="sync-podcast"
        ) as pool:
            futures: dict[
                Future[tuple[_PreparedPodcast | None, list[WriteIssue]]], int
            ] = {}
            remaining = iter(range(len(plan.additions)))
            try:
                while True:
                    check()
                    # One whole Episode per worker bounds downloads and codec work
                    # together, without accumulating a separate prefetch backlog.
                    while len(futures) < limit:
                        check()
                        index = next(remaining, None)
                        if index is None:
                            break
                        futures[pool.submit(prepare, index)] = index
                    if not futures:
                        break
                    activity_updated.wait(timeout=0.1)
                    activity_updated.clear()
                    done = wait(futures, timeout=0, return_when=FIRST_COMPLETED).done
                    for future in done:
                        index = futures.pop(future)
                        result, issues = future.result()
                        failures[index] = issues
                        if result is not None:
                            ready[index] = result
                        completed += 1
                    publish()
            finally:
                stopped.set()
                for future in futures:
                    future.cancel()
                # The pool joins all workers before the outer resources can close.

        checkpoint()
        prepared: list[_PreparedPodcast] = []
        issues = [issue for index in sorted(failures) for issue in failures[index]]
        # Reserve paths in plan order on the owning thread, including Host paths
        # and replacements that must remain present until verified publication.
        with self._coordinator.sync_session(request.source) as session:
            allocator = MusicPathAllocator(
                request.source.profile.capabilities.database.music_directory_count,
                (
                    *(
                        track.metadata.location
                        for track in request.source.library.tracks
                    ),
                    *reserved,
                ),
                exists=session.exists,
            )
            allocation = CountedProgress(
                progress,
                "sync.podcast_prepare.allocate",
                "Reserving Podcast media locations…",
                unit="episodes",
            )
            for index in allocation.items(
                sorted(ready), lambda index: ready[index].item.name
            ):
                checkpoint()
                result = ready[index]
                try:
                    extension = result.song.source.media.file.relative_path.rsplit(
                        ".", 1
                    )[-1]
                    location = allocator.allocate(extension, checkpoint=checkpoint)
                    prepared.append(
                        replace(result, song=relocate_song(result.song, location))
                    )
                except (OSError, StorageError, ValueError) as error:
                    issues.append(
                        WriteIssue(
                            "sync.podcast_failed",
                            _podcast_add_failure_message(
                                result.item.name,
                                replacing=result.replaces_track_id is not None,
                            ),
                            detail=exception_text(error),
                            artifact=plan.additions[index].episode.enclosure_url,
                        )
                    )
        return prepared, issues

    def _prepare_podcast(
        self,
        request: SyncExecutionRequest,
        addition: PodcastEpisodeAddition,
        tools: MediaTools,
        resources: ExitStack,
        progress: Callable[[MediaPreparationProgress], None],
        checkpoint: Callable[[], None],
    ) -> tuple[_PreparedPodcast | None, list[WriteIssue]]:
        prepared: _PreparedPodcast | None = None
        issues: list[WriteIssue] = []
        episode = addition.episode
        item = _podcast_add_item(addition)

        def downloaded(size: int, total: int | None) -> None:
            progress(
                MediaPreparationProgress(
                    MediaPreparationPhase.READING,
                    source_text("Downloading {title}…", title=episode.title)
                    if episode.title
                    else source_text("Downloading Podcast Episode…"),
                    processed_bytes=size,
                    total_bytes=total,
                )
            )

        downloaded(0, None)
        try:
            with ExitStack() as lifetime:
                source = lifetime.enter_context(
                    download_episode(
                        addition,
                        checkpoint=checkpoint,
                        progress=downloaded,
                        access=self._podcast_access,
                    )
                )
                track = episode_track(addition)
                output = lifetime.enter_context(
                    self._transcoder.prepare(
                        source,
                        request.source.profile,
                        request.settings,
                        checkpoint=checkpoint,
                        spoken_word=True,
                        tools=tools,
                        metadata=track,
                        rockbox_metadata=request.options.rockbox_metadata,
                        normalize_tags=request.options.normalize_tags,
                        compute_sound_check=request.options.compute_sound_check,
                        progress=progress,
                    )
                )
                # Media kind follows inspected output, never the enclosure suffix.
                track = replace(
                    output.metadata or track,
                    media_types=(MediaType.VIDEO_PODCAST,)
                    if output.inspection.video_streams
                    else (MediaType.PODCAST,),
                )
                song = _song(request, track, replace(output, metadata=track))
                invalid = incoming_track_issues(song.track)
                if invalid:
                    issues.extend(
                        replace(
                            issue,
                            record_id=None,
                            artifact=episode.enclosure_url,
                        )
                        for issue in describe_track_issues(invalid, (song.track,))
                    )
                    issues.append(
                        WriteIssue(
                            "sync.podcast_failed",
                            _podcast_add_failure_message(
                                episode.title,
                                replacing=addition.replaces_track_id is not None,
                            ),
                            detail=source_text(
                                "Correct this Episode's metadata or exclude it from the next Sync."
                            ),
                            artifact=episode.enclosure_url,
                        )
                    )
                    return None, issues
                extension = song.source.media.file.relative_path.rsplit(".", 1)[-1]
                acoustic_fingerprint = ""
                progress(
                    MediaPreparationProgress(
                        MediaPreparationPhase.READING,
                        "Fingerprinting Podcast media…",
                    )
                )
                try:
                    # Pass-through captures have no extension. Use the
                    # verified output format, not the publisher's filename.
                    acoustic_fingerprint = FpcalcFingerprinter(
                        input_suffix=f".{extension}", find_tool=self._find_tool
                    ).fingerprint(output.source, checkpoint=checkpoint)
                except (
                    FpcalcError,
                    OSError,
                    StorageError,
                    ValueError,
                ) as error:
                    issues.append(
                        WriteIssue(
                            "sync.podcast_fingerprint_unavailable",
                            source_text(
                                "{title} could not be fingerprinted. The Episode can still be added, "
                                "but its acoustic matching evidence is unavailable.",
                                title=episode.title,
                            )
                            if episode.title
                            else source_text(
                                "Podcast Episode could not be fingerprinted. The Episode can still be added, "
                                "but its acoustic matching evidence is unavailable."
                            ),
                            severity=IssueSeverity.WARNING,
                            detail=exception_text(error),
                            artifact=episode.enclosure_url,
                        )
                    )
                resources.callback(lifetime.pop_all().close)
                prepared = _PreparedPodcast(
                    item,
                    song,
                    addition.replaces_track_id,
                    addition.subscription.subscription_id,
                    acoustic_fingerprint,
                    source,
                    episode=episode,
                )
                issues.extend(
                    WriteIssue(
                        "sync.podcast_media_warning",
                        warning,
                        severity=IssueSeverity.INFO,
                        artifact=episode.enclosure_url,
                    )
                    for warning in output.warnings
                )
        except PreparationCancelledError:
            raise
        except Exception as error:
            issues.append(
                WriteIssue(
                    "sync.podcast_failed",
                    _podcast_add_failure_message(
                        episode.title,
                        replacing=addition.replaces_track_id is not None,
                    ),
                    detail=exception_text(error),
                    artifact=episode.enclosure_url,
                )
            )
        return prepared, issues

    def _prepare_one(
        self,
        request: SyncExecutionRequest,
        item: SyncPlanItem,
        source: HostMediaSource,
        track: Track,
        tools: MediaTools,
        checkpoint: Callable[[], None],
        activity: Callable[[MediaPreparationProgress], None],
    ) -> _PreparedTrack:
        checkpoint()
        _validate_host_source(source)
        with ExitStack() as lifetime:
            result = lifetime.enter_context(
                self._transcoder.prepare(
                    source.path,
                    request.source.profile,
                    request.settings,
                    checkpoint=checkpoint,
                    spoken_word=track.media_kind
                    in (MediaKind.PODCAST, MediaKind.AUDIOBOOK),
                    tools=tools,
                    metadata=track,
                    rockbox_metadata=request.options.rockbox_metadata,
                    normalize_tags=request.options.normalize_tags,
                    compute_sound_check=request.options.compute_sound_check,
                    progress=activity,
                    stream_selection=item.stream_selection,
                )
            )
            if (
                result.original_fingerprint.size,
                result.original_fingerprint.modified_ns,
            ) != (source.size_bytes, source.modified_ns):
                raise ValueError(
                    "The Host file changed since its scan. Rescan before retrying."
                )
            song = _song(request, track, result)
            prior_sync = next(
                (
                    entry.sync
                    for entry in request.ipod.tracks
                    if entry.track_id == item.ipod_id
                ),
                None,
            )
            provenance = SyncedTrack(
                DevicePath(song.track.metadata.location),
                source.acoustic_fingerprint or "",
                SyncDetails(
                    Instant.now().to_fixed_offset().format_iso(unit="microsecond"),
                    str(source.path),
                    source.size_bytes,
                    source.modified_ns,
                    source.path.path.suffix.lstrip(".").casefold(),
                    result.encoding.value,
                    result.was_transcoded,
                    stream_selection_sha256=selection_digest(item.stream_selection),
                    host_artwork_sha256=prior_sync.host_artwork_sha256
                    if prior_sync is not None and not item.artwork_changed
                    else None,
                    file_tag_policy=rockbox_tag_policy(request.source.profile)
                    if request.options.rockbox_metadata
                    else None,
                ),
            )
            return _PreparedTrack(
                item,
                song,
                provenance,
                lifetime.pop_all(),
                result.warnings,
                result,
            )

    def _prepare_photos(
        self,
        request: SyncExecutionRequest,
        progress: Callable[[WriteProgress], None],
        checkpoint: Callable[[], None],
        resources: ExitStack,
    ) -> tuple[
        tuple[_PreparedPhoto, ...], tuple[WriteIssue, ...], ContentWorkspace | None
    ]:
        changes = tuple(
            item
            for item in request.plan.items
            if item.media_kind is SyncPlanMediaKind.PHOTO
            and item.action in (SyncPlanAction.ADD, SyncPlanAction.UPDATE)
        )
        if not changes:
            return (), (), None
        sources = {
            host_path_identity(str(source.path)): source
            for source in request.host.sources
        }
        library = request.source.library.photos
        originals = (
            {}
            if library is None
            else {photo.photo_id: photo for photo in library.photos}
        )
        used_ids = set(originals)
        if library is not None:
            used_ids.update(album.album_id for album in library.albums)
        next_id = max((100, *used_ids)) + 1
        formats = tuple(
            PhotoThumbnailFormat(
                item.format_id,
                item.width,
                item.height,
                item.row_bytes,
                PhotoPixelFormat(item.pixel_format.value),
            )
            for item in request.source.profile.capabilities.artwork.photo_formats
        )
        crop_format_ids = {
            item.format_id
            for item in request.source.profile.capabilities.artwork.photo_formats
            if item.usage is ArtworkUsage.PHOTO_THUMBNAIL
        }
        prepared: list[_PreparedPhoto] = []
        issues: list[WriteIssue] = []
        staging = resources.enter_context(
            content_workspace(memory_budget=_PHOTO_MEMORY_BUDGET, checkpoint=checkpoint)
        )
        progress(
            WriteProgress(
                "sync.photos",
                source_text(
                    "Preparing {count} selected Photos on the Host…",
                    count=f"{len(changes):,}",
                ),
                completed=0,
                total=len(changes),
                unit="Photos",
            )
        )
        # Decode one bounded image at a time; aggregate output can overflow to disk.
        for completed, item in enumerate(changes, 1):
            checkpoint()
            source = sources[host_path_identity(item.host_path or "")]
            try:
                _validate_host_source(source)
                progress(
                    WriteProgress(
                        "sync.photos",
                        "Reading and preparing this Photo…",
                        completed=completed - 1,
                        total=len(changes),
                        current_item=item.name,
                        unit="Photos",
                    )
                )
                observed = LocalHostFile.observe(source.path)
                converted = source.size_bytes > MAX_PHOTO_SOURCE_BYTES
                suffix = source.path.path.suffix.casefold()
                if converted:
                    with observed.open_read(checkpoint=checkpoint) as stream:
                        hasher = hashlib.sha256()
                        while chunk := stream.read(1024 * 1024):
                            hasher.update(chunk)
                        digest = hasher.hexdigest()
                        stream.seek(0)
                        data = photo_still_from_stream(stream)
                    suffix = ".png"
                else:
                    data = observed.read_bytes(
                        max_bytes=MAX_PHOTO_SOURCE_BYTES, checkpoint=checkpoint
                    )
                    digest = hashlib.sha256(data).hexdigest()
                    if max(photo_source_size(BytesIO(data))) > 0xFFFF:
                        # Original representation dimensions use u16 fields in
                        # PhotosDB. Keep the Host original, and use the existing
                        # viewing-copy path when only that format bound is hit.
                        data = photo_still_from_stream(BytesIO(data))
                        converted = True
                        suffix = ".png"
                if digest != source.content_sha256:
                    raise ValueError(
                        source_text(
                            "The Photo changed after scanning. Rescan this source before retrying."
                        )
                    )
                identity = (
                    item.ipod_id if item.action is SyncPlanAction.UPDATE else next_id
                )
                assert identity is not None
                if item.action is SyncPlanAction.ADD:
                    next_id += 1
                unique = uuid4()
                path = f"Photos/Full Resolution/iOpenPod/{unique.hex}{suffix}"
                asset = prepare_sync_photo(
                    data,
                    photo_id=identity,
                    original_relative_path=path,
                    thumbnail_shard=max(1, unique.int & 0xFFFFFFFF),
                    formats=formats,
                    rotate_tall_photos=request.options.rotate_tall_photos,
                    fit_thumbnails=request.options.fit_thumbnails,
                    crop_format_ids=crop_format_ids,
                    original=originals.get(identity),
                )
                # Check the retained album shape before this item can enter the batch.
                photo_library_with_asset(library, asset)
                asset = replace(
                    asset,
                    files=tuple(
                        replace(
                            file, data=staging.store_chunks(content_chunks(file.data))
                        )
                        for file in asset.files
                    ),
                )
                prepared.append(
                    _PreparedPhoto(
                        item,
                        asset,
                        SyncedImage(
                            DevicePath(path),
                            hashlib.sha256(data).hexdigest(),
                            SyncDetails(
                                Instant.now()
                                .to_fixed_offset()
                                .format_iso(unit="microsecond"),
                                str(source.path),
                                source.size_bytes,
                                source.modified_ns,
                                source.path.path.suffix.lstrip("."),
                                suffix.lstrip("."),
                                converted,
                                host_content_sha256=digest,
                            ),
                        ),
                    )
                )
                if converted:
                    issues.append(
                        WriteIssue(
                            "sync.photo_converted",
                            "Prepared a still PNG from the first image frame for the iPod Photo viewer. The Host original is unchanged.",
                            severity=IssueSeverity.INFO,
                            artifact=str(source.path),
                        )
                    )
            except PreparationCancelledError:
                raise
            except Exception as error:
                issues.append(
                    WriteIssue(
                        "sync.photo_failed",
                        source_text(
                            "{name} was skipped. Its existing Photo was preserved. "
                            "Correct the source or device format problem and retry.",
                            name=item.name,
                        )
                        if item.ipod_id is not None
                        else source_text(
                            "{name} was skipped. No Photo was added. "
                            "Correct the source or device format problem and retry.",
                            name=item.name,
                        ),
                        subject="photo",
                        record_id=item.ipod_id,
                        detail=exception_text(error),
                        artifact=item.host_path or "",
                    )
                )
            progress(
                WriteProgress(
                    "sync.photos",
                    source_text(
                        "Processed {completed} of {total} Photos; {messages} messages.",
                        completed=f"{completed:,}",
                        total=f"{len(changes):,}",
                        messages=f"{len(issues):,}",
                    ),
                    completed=completed,
                    total=len(changes),
                    current_item=item.name,
                    unit="Photos",
                )
            )
        return tuple(prepared), tuple(issues), staging


def _interrupted_execution(
    error: Exception, issues: list[WriteIssue], *, batched: bool = False
) -> SyncExecutionResult:
    if isinstance(error, SyncRecoveryRequiredError):
        return SyncExecutionResult(
            SyncExecutionStatus.RECOVERY_REQUIRED,
            issues=(
                *issues,
                WriteIssue(
                    "sync.recovery_required",
                    exception_text(error),
                    artifact=error.recovery_path,
                ),
            ),
            recovery_path=error.recovery_path,
        )
    if isinstance(error, PreparationCancelledError):
        return SyncExecutionResult(
            SyncExecutionStatus.CANCELLED,
            issues=(
                *issues,
                WriteIssue(
                    "sync.cancelled",
                    "Sync stopped before publishing this batch."
                    if batched
                    else "Sync was cancelled before publication. "
                    "Temporary Host files were removed; the iPod Library is unchanged.",
                    severity=IssueSeverity.WARNING,
                ),
            ),
        )
    return SyncExecutionResult(
        SyncExecutionStatus.FAILED,
        issues=(
            *issues,
            WriteIssue(
                "sync.failed",
                "Sync could not continue. Correct the reported problem and rescan before trying again.",
                detail=exception_text(error),
            ),
        ),
    )


def _committed_track_mapping(
    completed: list[SyncPlanItem], helper: IPodMediaLibrary
) -> dict[str, int]:
    """Map earlier successful Host paths to Track IDs in the committed Library."""
    selected = {
        host_path_identity(item.host_path)
        for item in completed
        if item.media_kind is SyncPlanMediaKind.TRACK
        and item.host_path
        and item.action in (SyncPlanAction.ADD, SyncPlanAction.UPDATE)
    }
    mapping: dict[str, int] = {}
    for track in helper.tracks:
        if track.sync is not None and track.sync.host_path_hint:
            path = host_path_identity(track.sync.host_path_hint)
            if path in selected:
                mapping[path] = track.track_id
    return mapping


class _MediaBatch(NamedTuple):
    items: tuple[SyncPlanItem, ...]
    staged_bytes: int
    fits: bool  # Only batches within their budget overlap a neighbour.


def _plain_copy(
    request: SyncExecutionRequest,
    item: SyncPlanItem,
    source: HostMediaSource,
    track: Track | None,
) -> bool:
    """Predict from scan facts that preparation only captures the file unchanged.

    Scan facts do not show the AAC profile: HE-AAC in M4A is re-encoded and can
    stage about 4-5 times its estimate (ADR-0307).
    """
    settings = request.settings
    rate = 0 if track is None else track.metadata.sample_rate_hz
    return (
        track is not None
        and source.kind is HostMediaFileKind.AUDIO
        and item.stream_selection is None
        and source.path.path.suffix.casefold().lstrip(".") in _LOSSY_COPY_SUFFIXES
        and 0 < track.bitrate_kbps <= _MAX_LOSSY_COPY_KBPS
        and 0 < rate <= request.source.profile.capabilities.audio.max_sample_rate_hz
        and (not settings.normalize_44100 or rate == 44100)
        and not settings.retranscode_lossy
        and not (
            settings.smart_spoken_word
            and track.media_kind in (MediaKind.PODCAST, MediaKind.AUDIOBOOK)
        )
        and not request.options.rockbox_metadata
    )


def _sized_media_batches(request: SyncExecutionRequest) -> list[_MediaBatch]:
    """Budget captured inputs and affected originals before admitting codec workers."""
    whole = [_MediaBatch(request.plan.items, 0, True)]
    if request.plan.change_count <= 1:
        return whole
    sources = {host_path_identity(str(s.path)): s for s in request.host.sources}
    tracks = {
        host_path_identity(t.metadata.location): t for t in request.host.snapshot.tracks
    }
    caps = request.source.profile.capabilities
    pcm_bps = (
        caps.audio.max_sample_rate_hz
        * caps.audio.max_channels
        * caps.audio.max_lossless_bits
    )
    ipod_sizes = {t.track_id: t.size_bytes for t in request.ipod.tracks}
    photo_sizes = {p.image_id: p.size_bytes for p in request.ipod.images}
    removals: list[tuple[SyncPlanItem, int]] = []
    photo_removals: list[tuple[SyncPlanItem, int]] = []
    writes: list[tuple[SyncPlanItem, int]] = []
    remaining: list[SyncPlanItem] = []
    for item in request.plan.items:
        if item.media_kind is not SyncPlanMediaKind.TRACK:
            if item.action is SyncPlanAction.REMOVE:
                photo_removals.append((item, photo_sizes.get(item.ipod_id or 0, 0)))
            else:
                remaining.append(item)
            continue
        original_bytes = ipod_sizes.get(item.ipod_id or 0, 0)
        if item.action is SyncPlanAction.REMOVE:
            removals.append((item, original_bytes))
            continue
        size = 0
        if _requires_media_preparation(item) and item.host_path:
            path = host_path_identity(item.host_path)
            source = sources.get(path)
            track = tracks.get(path)
            if source is not None and _plain_copy(request, item, source, track):
                # The private capture is the only staged file of a plain copy.
                size = source.size_bytes
            elif source is not None:
                # Very small compressed inputs can expand considerably. Budget
                # the device's video ceiling or full decoded PCM for the duration.
                rate = pcm_bps
                if source.kind is HostMediaFileKind.VIDEO:
                    streams = (
                        len(item.stream_selection.audio_streams)
                        if item.stream_selection
                        else 1
                    )
                    rate = 1000 * (
                        caps.video.max_bitrate_kbps
                        + streams * caps.video.max_audio_bitrate_kbps
                    )
                duration = 0 if track is None else track.length_ms
                size = max(source.size_bytes, duration * rate // 8000)
        if item.action is SyncPlanAction.UPDATE and (
            item.audio_payload_changed
            or request.options.rockbox_metadata
            or (request.include_lyrics and item.metadata_changed)
        ):
            size += original_bytes
        if size:
            writes.append((item, size))
        else:
            remaining.append(item)
    if not (removals or writes):
        return whole
    removals.extend(photo_removals)
    if len(removals) + len(writes) <= 1:
        return whole
    # Two batches stage at once (ADR-0307). Each still leaves room for
    # simultaneous source captures, expanding encodes, tag rewrites and verified
    # recovery copies. An individual large Track runs alone, without overlap.
    budget = min(_SYNC_BATCH_BYTES, staging_free_bytes() // 8)
    batches: list[_MediaBatch] = []
    batch: list[SyncPlanItem] = []
    size = 0
    for item, required in (*removals, *writes):
        if batch and size + required > budget:
            batches.append(_MediaBatch(tuple(batch), size, size <= budget))
            batch = []
            size = 0
        batch.append(item)
        size += required
    if not batches:
        return whole
    batches.append(_MediaBatch((*batch, *remaining), size, size <= budget))
    return batches


def _track_failure_issues(
    item: SyncPlanItem, track: Track, error: Exception
) -> tuple[WriteIssue, ...]:
    """Identify a skipped Host Track without assigning it a device record ID."""
    validation = (
        tuple(replace(issue, record_id=track.track_id) for issue in error.issues)
        if isinstance(error, TrackEditError)
        else ()
    )
    return (
        *(
            replace(issue, record_id=None, artifact=item.host_path or "")
            for issue in describe_track_issues(validation, (track,))
        ),
        WriteIssue(
            "sync.item_failed",
            source_text(
                "{name} was skipped. Its existing iPod copy was kept. "
                "Correct the source or encoder settings and retry.",
                name=item.name,
            )
            if item.ipod_id is not None
            else source_text(
                "{name} was skipped. No iPod copy was added. "
                "Correct the source or encoder settings and retry.",
                name=item.name,
            ),
            subject="track",
            detail=exception_text(error),
            artifact=item.host_path or "",
        ),
    )


def _podcast_add_failure_message(title: str, *, replacing: bool) -> str:
    if replacing:
        if title:
            return source_text(
                "{title} could not be added. The Episode awaiting replacement was kept. "
                "Refresh the Podcast and retry.",
                title=title,
            )
        return source_text(
            "Podcast Episode could not be added. The Episode awaiting replacement was kept. "
            "Refresh the Podcast and retry."
        )
    if title:
        return source_text(
            "{title} could not be added. Refresh the Podcast and retry.", title=title
        )
    return source_text(
        "Podcast Episode could not be added. Refresh the Podcast and retry."
    )


def _validate_plan(request: SyncExecutionRequest) -> SyncPlan:
    if request.plan.file_tag_policy is not None and (
        not request.options.rockbox_metadata
        or request.plan.file_tag_policy != rockbox_tag_policy(request.source.profile)
    ):
        raise ValueError(
            "Rockbox settings changed after Review; rebuild the Sync Plan."
        )
    comparison = resolve_sync_duplicates(
        prepare_sync_plan(
            request.host,
            request.ipod,
            request.source.library,
            file_tag_policy=request.plan.file_tag_policy,
            rating_conflict_policy=request.plan.rating_conflict_policy,
            include_lyrics=request.include_lyrics,
        ),
        request.plan.duplicate_resolutions,
    )
    if (
        request.plan.duplicate_resolutions
        and request.plan.duplicate_groups != comparison.duplicate_groups
    ):
        raise ValueError(
            source_text(
                "The duplicate choices no longer match the captured groups. Review a fresh plan."
            )
        )
    allowed = set(comparison.items)
    allowed.update(
        replace(
            item,
            action=SyncPlanAction.REMOVE,
            basis=SyncPlanBasis.USER_DESELECTED,
            host_size_changed=False,
            host_modified_changed=False,
            metadata_changed=False,
            artwork_changed=False,
            audio_payload_changed=False,
            file_tags_changed=False,
            applied_stream_selection_sha256=None,
            rating=None,
        )
        for item in comparison.items
        if item.ipod_id is not None
        and item.host_path is not None
        and item.action is not SyncPlanAction.ATTENTION
    )
    # Selection permits an explicit one-way Add when content matching is absent.
    allowed.update(
        replace(item, action=SyncPlanAction.ADD, basis=SyncPlanBasis.HOST_ONLY)
        for item in comparison.items
        if item.action is SyncPlanAction.ATTENTION
        and item.basis is SyncPlanBasis.MISSING_IDENTITY
        and item.media_kind is SyncPlanMediaKind.TRACK
        and item.host_path is not None
        and item.ipod_id is None
    )
    stream_candidates: dict[str, list[SyncPlanItem]] = {}
    for candidate in allowed:
        if (
            candidate.host_path is not None
            and candidate.media_kind is SyncPlanMediaKind.TRACK
            and candidate.action
            in {
                SyncPlanAction.ADD,
                SyncPlanAction.UPDATE,
                SyncPlanAction.UNCHANGED,
            }
        ):
            stream_candidates.setdefault(candidate.host_path, []).append(candidate)
    hosts: set[str] = set()
    devices: set[tuple[SyncPlanMediaKind, int]] = set()
    for item in request.plan.items:
        if item.stream_selection is not None or item.stream_selection_changed:
            valid = any(
                with_stream_selection(candidate, item.stream_selection) == item
                for candidate in stream_candidates.get(item.host_path or "", ())
            )
        else:
            valid = item in allowed
        if not valid:
            raise ValueError(
                "The selected Sync Plan no longer matches its scanned sources. Review a fresh plan."
            )
        if item.host_path is not None:
            key = host_path_identity(item.host_path)
            if key in hosts:
                raise ValueError("The selected Sync Plan repeats a Host source.")
            hosts.add(key)
        if item.ipod_id is not None:
            identity = (item.media_kind, item.ipod_id)
            if identity in devices:
                raise ValueError("The selected Sync Plan repeats an iPod identity.")
            devices.add(identity)
    return comparison


def _song(
    request: SyncExecutionRequest, host: Track, output: PreparedTranscode
) -> ImportedSong:
    host = output.metadata or host
    audio = next(iter(output.inspection.audio_streams), None)
    motion = next(iter(output.inspection.video_streams), None)
    extension, description = (
        audio_file_details(output.encoding, host.media_kind)
        if isinstance(output.encoding, AudioEncoding)
        else ("m4v", "MPEG-4 video file")
    )
    location = MusicPathAllocator(
        request.source.profile.capabilities.database.music_directory_count
    ).allocate(extension)
    duration = (
        (motion.duration_seconds if motion is not None else None)
        or (audio.duration_seconds if audio is not None else None)
        or output.inspection.duration_seconds
    )
    if not duration or (audio is not None and not audio.sample_rate_hz):
        raise ValueError("Prepared media has no verified duration or sample rate.")
    if audio is None and motion is None:
        raise ValueError("Prepared media has no verified audio or motion-video stream.")
    track = replace(
        host,
        track_id=0,
        artwork_id=0,
        ipod=None,
        length_ms=max(1, round(duration * 1000)),
        size_bytes=output.inspection.fingerprint.size,
        bitrate_kbps=round(
            (
                output.inspection.bitrate_bps
                or (audio.bitrate_bps if audio is not None else None)
                or (motion.bitrate_bps if motion is not None else None)
                or 0
            )
            / 1000
        ),
        metadata=replace(
            host.metadata,
            location=location,
            file_format=description,
            sample_rate_hz=(audio.sample_rate_hz or 0) if audio is not None else 0,
            variable_bitrate=(
                host.metadata.variable_bitrate
                if output.variable_bitrate is None
                else output.variable_bitrate
            ),
            pregap=0 if output.was_transcoded else host.metadata.pregap,
            sample_count=0 if output.was_transcoded else host.metadata.sample_count,
            postgap=0 if output.was_transcoded else host.metadata.postgap,
            gapless=False if output.was_transcoded else host.metadata.gapless,
            normalization_gain_db=(
                output.normalization_gain_db
                if request.options.compute_sound_check
                and output.normalization_gain_db is not None
                else host.metadata.normalization_gain_db
            ),
            date_added=Instant.now().timestamp(),
            artwork_count=0,
            lyrics=(host.metadata.lyrics if request.include_lyrics else ""),
            has_lyrics=False,
        ),
    )
    track = enforce_track_playback_policy(track)
    dependency = FileDependency(
        location, track.size_bytes, output.inspection.fingerprint.sha256
    )
    media = (
        prepared_audio(
            0,
            dependency,
            output.encoding,
            audiobook=track.media_kind is MediaKind.AUDIOBOOK,
        )
        if isinstance(output.encoding, AudioEncoding)
        else prepared_video(
            0, dependency, has_audio=bool(output.inspection.audio_streams)
        )
    )
    return ImportedSong(
        track,
        LibraryMediaSource(
            output.source,
            output.inspection.fingerprint,
            media,
            display_path=host.metadata.location,
        ),
    )


def _song_with_output(song: ImportedSong, output: PreparedTranscode) -> ImportedSong:
    """Refresh media evidence after optional Rockbox tagging."""

    fingerprint = output.inspection.fingerprint
    location = song.source.media.file.relative_path
    return replace(
        song,
        track=replace(song.track, size_bytes=fingerprint.size),
        source=replace(
            song.source,
            fingerprint=fingerprint,
            media=replace(
                song.source.media,
                file=FileDependency(location, fingerprint.size, fingerprint.sha256),
            ),
        ),
    )


def _genius_host_sources(request: SyncExecutionRequest) -> tuple[GeniusHostSource, ...]:
    """Use reviewed, unchanged audio correlations even before a first Sync commit."""
    if not (request.options.analyze_for_genius or request.options.compute_missing_bpm):
        return ()
    sources = {host_path_identity(str(s.path)): s for s in request.host.sources}
    records = {r.track_id: r for r in request.ipod.tracks}
    result: list[GeniusHostSource] = []
    for item in request.plan.items:
        if (
            item.media_kind is not SyncPlanMediaKind.TRACK
            or item.action not in {SyncPlanAction.UNCHANGED, SyncPlanAction.UPDATE}
            or item.audio_payload_changed
            or item.stream_selection is not None
            or item.applied_stream_selection_sha256 is not None
            or item.host_path is None
            or item.ipod_id is None
        ):
            continue
        host = sources.get(host_path_identity(item.host_path))
        record = records.get(item.ipod_id)
        if host is None or record is None:
            continue
        if record.sync is not None and record.sync.stream_selection_sha256 is not None:
            continue
        result.append(
            GeniusHostSource(record, host.path, host.size_bytes, host.modified_ns)
        )
    return tuple(result)


def _draft(
    request: SyncExecutionRequest,
    prepared: list[_PreparedTrack],
    issues: list[WriteIssue],
    prepared_photos: tuple[_PreparedPhoto, ...] = (),
    metadata_updates: list[_PreparedMetadataUpdate] | None = None,
    prepared_podcasts: tuple[_PreparedPodcast, ...] = (),
    podcast_removals: tuple[int, ...] = (),
    podcast_artwork_repairs: tuple[_PodcastArtworkRepair, ...] = (),
    *,
    comparison: SyncPlan | None = None,
    playlist_associations: list[PlaylistAssociation] | None = None,
    selection: SyncPlan | None = None,
    published: dict[str, int] | None = None,
    final: bool = True,
) -> tuple[LibraryPreparationRequest, tuple[SyncPlanItem, ...], bool]:
    """Build desired state, completed actions, and whether implicit changes exist."""
    original = request.source.library
    tracks = {track.track_id: track for track in original.tracks}
    playlist_request = (
        replace(request, plan=selection) if selection is not None else request
    )
    mapping = _retained_playlist_mapping(playlist_request, comparison=comparison)
    host_tracks = {
        host_path_identity(track.metadata.location): track.track_id
        for track in request.host.snapshot.tracks
    }
    host_tracks_by_path = {
        host_path_identity(track.metadata.location): track
        for track in request.host.snapshot.tracks
    }
    if published:
        mapping.update(
            (host_tracks[path], identity) for path, identity in published.items()
        )
    video_paths = {
        host_path_identity(str(source.path))
        for source in request.host.sources
        if source.kind is HostMediaFileKind.VIDEO
    }
    replaced: list[int] = []
    media: list[LibraryMediaSource] = []
    artwork: list[ArtworkAsset | TimedArtworkAsset] = []
    artwork_ids: dict[int, int] = {}
    metadata_updates = [] if metadata_updates is None else metadata_updates
    rockbox_media: list[RockboxMediaUpdate] = []
    lyrics_updates: list[int] = []

    def cover_identity(pixels: ArtworkPixels | None) -> int:
        if pixels is None:
            return 0
        identity = id(pixels)
        if identity not in artwork_ids:
            artwork_ids[identity] = -len(artwork) - 1
            artwork.append(ArtworkAsset(artwork_ids[identity], pixels))
        return artwork_ids[identity]

    completed: list[SyncPlanItem] = []
    removed_photos: set[int] = set()
    next_track_id = min((0, *tracks)) - 1
    for result in prepared:
        item, song = result.item, result.song
        cover_id = (
            cover_identity(song.artwork)
            if item.action is SyncPlanAction.ADD or item.artwork_changed
            else 0
        )
        if item.action is SyncPlanAction.UPDATE:
            assert item.ipod_id is not None
            identity = item.ipod_id
            old = tracks[identity]
            host_track = host_tracks_by_path[host_path_identity(item.host_path or "")]
            track = replace(
                song.track,
                track_id=identity,
                ipod=old.ipod,
                rating=item.rating.ipod_target
                if item.rating is not None
                else old.rating,
                play_count=old.play_count,
                artwork_id=(
                    (
                        cover_id or old.artwork_id
                        if host_track.artwork_id
                        or host_path_identity(item.host_path or "") in video_paths
                        else 0
                    )
                    if item.artwork_changed
                    else old.artwork_id
                ),
                metadata=replace(
                    song.track.metadata,
                    date_added=old.metadata.date_added,
                    last_played=old.metadata.last_played,
                    unscrobbled_play_count=old.metadata.unscrobbled_play_count,
                    checked=old.metadata.checked,
                    played=old.metadata.played,
                    skip_count=old.metadata.skip_count,
                    last_skipped=old.metadata.last_skipped,
                    bookmark_time_ms=old.metadata.bookmark_time_ms,
                    equalizer=old.metadata.equalizer,
                    artwork_count=old.metadata.artwork_count,
                    has_lyrics=old.metadata.has_lyrics,
                    normalization_gain_db=(
                        song.track.metadata.normalization_gain_db
                        if request.options.compute_sound_check
                        and song.track.metadata.normalization_gain_db is not None
                        else old.metadata.normalization_gain_db
                    ),
                ),
            )
            replaced.append(identity)
        else:
            identity = next_track_id
            next_track_id -= 1
            track = replace(song.track, track_id=identity, artwork_id=cover_id)
        tracks[identity] = track
        media.append(
            replace(song.source, media=replace(song.source.media, track_id=identity))
        )
        mapping[host_tracks[host_path_identity(item.host_path or "")]] = identity
        completed.append(item)
    for update in metadata_updates:
        item = update.item
        assert item.ipod_id is not None
        identity = item.ipod_id
        old = tracks[identity]
        host_track = host_tracks_by_path[host_path_identity(item.host_path or "")]
        if (
            request.include_lyrics
            and item.metadata_changed
            and (
                request.options.rockbox_metadata
                or old.metadata.has_lyrics
                or old.metadata.lyrics
                or host_track.metadata.lyrics
            )
        ):
            lyrics_updates.append(identity)
        cover_id = cover_identity(update.artwork) if item.artwork_changed else 0
        track = (
            apply_track_tags(
                old,
                host_track,
                include_lyrics=request.include_lyrics,
            )
            if item.metadata_changed
            else old
        )
        if item.artwork_changed:
            track = replace(
                track,
                artwork_id=(
                    cover_id or old.artwork_id
                    if host_track.artwork_id
                    or host_path_identity(item.host_path or "") in video_paths
                    else 0
                ),
            )
        if (
            request.options.compute_sound_check
            and host_track.metadata.normalization_gain_db is not None
        ):
            track = replace(
                track,
                metadata=replace(
                    track.metadata,
                    normalization_gain_db=host_track.metadata.normalization_gain_db,
                ),
            )
        if item.rating is not None:
            track = replace(track, rating=item.rating.ipod_target)
        tracks[identity] = track
        if (
            request.options.rockbox_metadata
            and item.basis is not SyncPlanBasis.RATING_BACK_SYNC
        ):
            embedded_artwork = (
                None
                if update.artwork is None
                else rockbox_artwork(request.source.profile, update.artwork)
            )
            rockbox_media.append(
                RockboxMediaUpdate(
                    identity,
                    embedded_artwork,
                    preserve_artwork=(
                        update.artwork is None
                        and (
                            not item.artwork_changed
                            or host_track.artwork_id != 0
                            or host_path_identity(item.host_path or "") in video_paths
                        )
                    ),
                )
            )
        mapping[host_tracks[host_path_identity(item.host_path or "")]] = identity
        completed.append(item)
    podcast_removed = set(podcast_removals)
    for podcast in prepared_podcasts:
        identity = next_track_id
        next_track_id -= 1
        song = podcast.song
        if podcast.chapter_artwork:
            timeline = {
                frame.display_time_ms: frame for frame in podcast.chapter_artwork
            }
            timeline.setdefault(
                0,
                TimedArtworkFrame(0, song.artwork or podcast.chapter_artwork[0].source),
            )
            artwork_id = -len(artwork) - 1
            artwork.append(
                TimedArtworkAsset(
                    artwork_id, tuple(timeline[time] for time in sorted(timeline))
                )
            )
        else:
            artwork_id = cover_identity(song.artwork)
        tracks[identity] = replace(song.track, track_id=identity, artwork_id=artwork_id)
        media.append(
            replace(song.source, media=replace(song.source.media, track_id=identity))
        )
        if podcast.replaces_track_id is not None:
            podcast_removed.add(podcast.replaces_track_id)
        completed.append(podcast.item)
    for identity in podcast_removed:
        track = tracks.pop(identity)
        completed.append(
            SyncPlanItem(
                SyncPlanAction.REMOVE,
                SyncPlanMediaKind.TRACK,
                SyncPlanBasis.IPOD_ONLY,
                track.title or "Podcast Episode",
                detail="Podcast Sync settings",
                ipod_path=track.metadata.location,
                ipod_id=identity,
            )
        )
    for item in request.plan.items:
        if (
            item.action is SyncPlanAction.UNCHANGED
            and item.media_kind is SyncPlanMediaKind.TRACK
        ):
            assert item.host_path is not None and item.ipod_id is not None
            mapping[host_tracks[host_path_identity(item.host_path)]] = item.ipod_id
        elif item.action is SyncPlanAction.REMOVE:
            assert item.ipod_id is not None
            if item.media_kind is SyncPlanMediaKind.TRACK:
                tracks.pop(item.ipod_id)
            else:
                removed_photos.add(item.ipod_id)
            completed.append(item)
    unresolved = tuple(
        item for item in request.plan.items if item.action is SyncPlanAction.ATTENTION
    )
    for repair in podcast_artwork_repairs:
        repair_track = tracks.get(repair.track_id)
        if repair_track is not None and repair_track.artwork_id == 0:
            tracks[repair_track.track_id] = replace(
                repair_track, artwork_id=cover_identity(repair.pixels)
            )
            if repair.item is not None:
                completed.append(repair.item)
    if unresolved:
        issues.append(
            WriteIssue(
                "sync.needs_attention",
                source_text(
                    "{count} unmatched items were left unchanged. Their matching details remain available in Review.",
                    count=f"{len(unresolved):,}",
                ),
                severity=IssueSeverity.INFO,
            )
        )
    playlists, reconciled = _playlists(
        playlist_request,
        mapping,
        frozenset(tracks),
        issues,
        associations=playlist_associations,
    )
    photos = original.photos
    removed_tracks = {track.track_id for track in original.tracks} - tracks.keys()
    for prepared_photo in prepared_photos:
        photos = photo_library_with_asset(photos, prepared_photo.asset)
        completed.append(prepared_photo.item)
    if photos is not None:
        photos = replace(
            photos,
            photos=tuple(
                photo for photo in photos.photos if photo.photo_id not in removed_photos
            ),
            albums=tuple(
                replace(
                    album,
                    photo_ids=tuple(
                        identity
                        for identity in album.photo_ids
                        if identity not in removed_photos
                    ),
                    music_track_id=album.music_track_id
                    if album.music_track_id not in removed_tracks
                    else None,
                    play_music=album.play_music
                    and album.music_track_id not in removed_tracks,
                )
                for album in photos.albums
            ),
        )
    desired = replace(
        original,
        tracks=_normalized_tracks(request, tuple(tracks.values()))
        if final and request.options.normalize_tags
        else tuple(tracks.values()),
        playlists=playlists,
        photos=photos,
    )
    normalized = enforce_library_playback_policy(desired) if final else desired
    draft = LibraryPreparationRequest(
        normalized,
        request.source,
        request.workspace_generation,
        request.workspace_revision,
        delete_omissions=bool(podcast_removed)
        or any(item.action is SyncPlanAction.REMOVE for item in completed),
        media=tuple(media),
        genius_host_sources=_genius_host_sources(request) if final else (),
        artwork=tuple(artwork),
        artwork_dependencies=tuple(
            repair.dependency
            for repair in podcast_artwork_repairs
            if repair.dependency is not None
        ),
        replace_media=tuple(replaced),
        lyrics_updates=tuple(lyrics_updates),
        rockbox_media=tuple(rockbox_media),
        rockbox_metadata=request.options.rockbox_metadata,
        compute_missing_bpm=final and request.options.compute_missing_bpm,
        photos=tuple(item.asset for item in prepared_photos),
        replace_photos=tuple(
            item.asset.photo.photo_id
            for item in prepared_photos
            if item.item.action is SyncPlanAction.UPDATE
        ),
        regenerate_sqlite=request.source.profile.capabilities.database.uses_sqlite_database,
        regenerate_genius=(
            final
            and request.options.analyze_for_genius
            and request.source.profile.capabilities.genius.playlists
            is FeatureSupport.SUPPORTED
        ),
        genius_analysis_skip=request.genius_analysis_skip,
        phase_analysis_skip=request.phase_analysis_skip,
        rotate_genius_mixes=(
            final
            and request.options.analyze_for_genius
            and supports_mix_creation(request.source.profile)
        ),
        repair_podcast_links=final,
        normalize_podcasts=final
        and any(
            t.media_kind is MediaKind.PODCAST or t.metadata.podcast
            for t in normalized.tracks
        ),
        rebuild_album_indexes=bool(request.source.library.tracks)
        and not request.source.profile.capabilities.database.uses_sqlite_database,
    )
    return draft, tuple(completed), reconciled or normalized != desired


def _podcast_add_item(addition: PodcastEpisodeAddition) -> SyncPlanItem:
    return SyncPlanItem(
        SyncPlanAction.ADD,
        SyncPlanMediaKind.TRACK,
        SyncPlanBasis.HOST_ONLY,
        addition.episode.title or "Podcast Episode",
        detail=addition.subscription.title,
        host_path=addition.episode.enclosure_url,
    )


def _normalized_tracks(
    request: SyncExecutionRequest,
    tracks: tuple[Track, ...],
    checkpoint: Callable[[], None] | None = None,
) -> tuple[Track, ...]:
    updates = _normalization_edits(request, tracks, checkpoint)
    return tuple(
        edit_track_metadata(track, updates[track.track_id])
        if track.track_id in updates
        else track
        for track in tracks
    )


def _normalization_edits(
    request: SyncExecutionRequest,
    tracks: tuple[Track, ...],
    checkpoint: Callable[[], None] | None = None,
) -> dict[int, tuple[TrackFieldEdit, ...]]:
    profile = request.source.profile
    suggestion = normalize_tags(
        tracks,
        tag_profile(
            profile.family,
            profile.generation,
            uses_sqlite=profile.capabilities.database.uses_sqlite_database,
        ),
        checkpoint=checkpoint,
    )
    return {update.track_id: update.edits for update in suggestion.updates}


def _committed_playlist_associations(
    associations: tuple[PlaylistAssociation, ...], review: LibraryReview
) -> tuple[PlaylistAssociation, ...]:
    assert review.result.prepared is not None
    identities = {
        item.draft_id: item.output_id
        for item in review.result.prepared.identities
        if item.subject == "playlist"
    }
    return tuple(
        replace(
            item,
            ipod_playlist_id=identities.get(
                item.ipod_playlist_id, item.ipod_playlist_id
            ),
        )
        for item in associations
    )


def _retained_playlist_mapping(
    request: SyncExecutionRequest, *, comparison: SyncPlan | None = None
) -> dict[int, int]:
    """Retain correlations when Review excludes an Update of an existing copy."""
    host_tracks = {
        host_path_identity(track.metadata.location): track.track_id
        for track in request.host.snapshot.tracks
    }
    included_paths = {
        host_path_identity(item.host_path)
        for item in request.plan.items
        if item.host_path is not None
    }
    mapping: dict[int, int] = {}
    if comparison is None:
        comparison = resolve_sync_duplicates(
            prepare_sync_plan(
                request.host,
                request.ipod,
                request.source.library,
                file_tag_policy=request.plan.file_tag_policy,
                rating_conflict_policy=request.plan.rating_conflict_policy,
                include_lyrics=request.include_lyrics,
            ),
            request.plan.duplicate_resolutions,
        )
    for item in comparison.items:
        if (
            item.host_path is not None
            and item.ipod_id is not None
            and item.media_kind is SyncPlanMediaKind.TRACK
            and item.action in (SyncPlanAction.UPDATE, SyncPlanAction.UNCHANGED)
            and host_path_identity(item.host_path) not in included_paths
        ):
            mapping[host_tracks[host_path_identity(item.host_path)]] = item.ipod_id
    for item in request.plan.items:
        if (
            item.action is SyncPlanAction.UNCHANGED
            and item.media_kind is SyncPlanMediaKind.TRACK
            and item.host_path is not None
            and item.ipod_id is not None
        ):
            mapping[host_tracks[host_path_identity(item.host_path)]] = item.ipod_id
    return mapping


def preview_playlist_sync(
    plan: SyncPlan,
    host: HostMediaLibrary,
    ipod: IPodMediaLibrary,
    source: ActiveIPod,
    choices: tuple[PlaylistSyncChoice, ...] = (),
) -> tuple[PlaylistSyncChange, ...]:
    """Describe Host reconciliation using the same pure rules as execution.

    Incoming selected Tracks receive hypothetical draft identities. Failed Tracks
    can later prevent a reviewed change; execution reports those skipped changes.
    Removing a Track always removes its references and is already reviewed as a
    media removal, so that automatic cleanup is excluded from this preview.
    """
    request = SyncExecutionRequest(
        plan, host, ipod, source, 0, 0, playlist_choices=choices
    )
    return _preview_playlist_sync(request)


def review_playlist_sync(
    plan: SyncPlan,
    host: HostMediaLibrary,
    ipod: IPodMediaLibrary,
    source: ActiveIPod,
    choices: tuple[PlaylistSyncChoice, ...] = (),
    *,
    comparison: SyncPlan | None = None,
) -> tuple[PlaylistSyncReviewItem, ...]:
    """Include unchanged matches and skipped reasons alongside proposed changes."""
    rows: list[PlaylistSyncReviewItem] = []
    request = SyncExecutionRequest(
        plan, host, ipod, source, 0, 0, playlist_choices=choices
    )
    _preview_playlist_sync(request, comparison=comparison, rows=rows)
    return tuple(rows)


def _preview_playlist_sync(
    request: SyncExecutionRequest,
    *,
    comparison: SyncPlan | None = None,
    rows: list[PlaylistSyncReviewItem] | None = None,
) -> tuple[PlaylistSyncChange, ...]:
    """Reuse execution's validated comparison while keeping preview drafts isolated."""
    mapping = _retained_playlist_mapping(request, comparison=comparison)
    host_tracks = {
        host_path_identity(track.metadata.location): track.track_id
        for track in request.host.snapshot.tracks
    }
    retained_ids = {track.track_id for track in request.source.library.tracks}
    next_track_id = min((0, *retained_ids)) - 1
    for item in request.plan.items:
        if item.media_kind is not SyncPlanMediaKind.TRACK:
            continue
        if item.action is SyncPlanAction.REMOVE:
            assert item.ipod_id is not None
            retained_ids.discard(item.ipod_id)
        elif item.action in (SyncPlanAction.ADD, SyncPlanAction.UPDATE):
            assert item.host_path is not None
            identity = item.ipod_id
            if item.action is SyncPlanAction.ADD:
                identity = next_track_id
                next_track_id -= 1
                retained_ids.add(identity)
            assert identity is not None
            mapping[host_tracks[host_path_identity(item.host_path)]] = identity
    retained = frozenset(retained_ids)
    playlists, _ = _playlists(request, mapping, retained, [], rows=rows)
    return _playlist_changes(_playlist_baseline(request, retained), playlists)


def _playlist_baseline(
    request: SyncExecutionRequest, retained_ids: frozenset[int]
) -> tuple[Playlist, ...]:
    removed_ids = {
        track.track_id for track in request.source.library.tracks
    } - retained_ids
    return tuple(
        replace(
            playlist,
            entries=tuple(
                entry for entry in playlist.entries if entry.track_id not in removed_ids
            ),
        )
        for playlist in request.source.library.playlists
    )


def _playlists(
    request: SyncExecutionRequest,
    mapping: dict[int, int],
    retained_ids: frozenset[int],
    issues: list[WriteIssue],
    *,
    rows: list[PlaylistSyncReviewItem] | None = None,
    associations: list[PlaylistAssociation] | None = None,
) -> tuple[tuple[Playlist, ...], bool]:
    """Reconcile unambiguous regular playlists, preserving failed memberships."""

    original = request.source.library.playlists
    playlists = {
        playlist.playlist_id: playlist
        for playlist in _playlist_baseline(request, retained_ids)
    }
    if not request.reconcile_playlists:
        result = tuple(playlists.values())
        return result, result != original
    host_tracks = {
        host_path_identity(track.metadata.location): track.track_id
        for track in request.host.snapshot.tracks
    }
    selected = {
        host_tracks[host_path_identity(item.host_path)]
        for item in request.plan.items
        if item.media_kind is SyncPlanMediaKind.TRACK
        and item.host_path is not None
        and item.action
        in (SyncPlanAction.ADD, SyncPlanAction.UPDATE, SyncPlanAction.UNCHANGED)
    }
    unresolved = {
        host_tracks[host_path_identity(item.host_path)]
        for item in request.plan.items
        if item.media_kind is SyncPlanMediaKind.TRACK
        and item.host_path is not None
        and item.action is SyncPlanAction.ATTENTION
    }
    removed_hosts = {
        host_tracks[host_path_identity(item.host_path)]
        for item in request.plan.items
        if item.media_kind is SyncPlanMediaKind.TRACK
        and item.host_path is not None
        and item.action is SyncPlanAction.REMOVE
    }
    # Skipping a duplicate is not permission to erase its Playlist occurrences.
    # Resolved groups expose optional Adds, so skipped copies may no longer have
    # Attention rows. Keep their original ambiguity until an explicit selected
    # Add or a chosen existing mapping can account for the Playlist reference.
    unresolved.update(
        host_tracks[host_path_identity(host.host_path)]
        for group in request.plan.duplicate_groups
        if group.media_kind is SyncPlanMediaKind.TRACK and group.requires_resolution
        for host in group.hosts
        if host_tracks[host_path_identity(host.host_path)] not in mapping
        and host_tracks[host_path_identity(host.host_path)] not in selected
        and host_tracks[host_path_identity(host.host_path)] not in removed_hosts
    )
    result, review, applied = reconcile_playlist_sync(
        request.host.snapshot.playlists,
        tuple(playlists.values()),
        mapping,
        selected=selected,
        unresolved=unresolved,
        incomplete=frozenset(request.host.incomplete_playlist_ids),
        associations=request.ipod.playlist_associations,
        choices=request.playlist_choices,
        source_paths={
            source.playlist_id: str(source.path)
            for source in request.host.sources
            if source.playlist_id is not None
        },
    )
    if rows is not None:
        rows.extend(review)
    if associations is not None:
        associations.extend(applied)
    issues.extend(
        WriteIssue(
            row.issue_code,
            source_text(
                "Playlist {name} was preserved. {detail}",
                name=row.name,
                detail=row.detail,
            ),
            severity=IssueSeverity.WARNING,
        )
        for row in review
        if row.choice.included and row.issue_code
    )
    return result, result != original


def _validate_device_sources(
    request: SyncExecutionRequest,
    session: FilesystemSession,
    checkpoint: Callable[[], None],
    *,
    progress: Callable[[WriteProgress], None] = lambda _: None,
    phase: str = "sync.validate.media",
) -> None:
    """Recheck consumed or matched media within the caller's bound session."""

    tracks = {item.track_id: item for item in request.ipod.tracks}
    images = {item.image_id: item for item in request.ipod.images}
    observed: dict[DevicePath, DeviceEntry] = {}
    validation = CountedProgress(
        progress, phase, "Checking selected iPod media…", unit="items"
    )
    for item in validation.items(request.plan.items, lambda item: item.name):
        checkpoint()
        if item.action is SyncPlanAction.ATTENTION:
            continue
        # Unchanged media is neither consumed nor mutated by this Sync, except
        # when its identity supports a newly accepted matching association.
        if (
            item.action is SyncPlanAction.UNCHANGED
            and item.basis is not SyncPlanBasis.USER_MATCH
        ):
            continue
        if item.ipod_id is not None:
            recorded = (
                tracks[item.ipod_id]
                if item.media_kind is SyncPlanMediaKind.TRACK
                else images[item.ipod_id]
            )
            actual = observed.get(recorded.path)
            if actual is None:
                actual = session.stat(recorded.path)
                observed[recorded.path] = actual
            if (
                actual.kind is not DeviceEntryKind.FILE
                or actual.size != recorded.size_bytes
                or not session.modified_time_matches(
                    actual.modified_ns, recorded.modified_ns
                )
            ):
                raise ValueError(
                    source_text(
                        "{name}: the iPod file changed after scanning. Rescan the iPod before Sync.",
                        name=item.name,
                    )
                )


def _validate_host_source(source: HostMediaSource) -> None:
    observed = LocalHostFile.observe(source.path)
    if not source.matches(observed):
        raise ValueError(
            source_text(
                "The Host source {name} changed after scanning. Rescan before Sync.",
                name=source.path.path.name,
            )
        )


def _requires_media_preparation(item: SyncPlanItem) -> bool:
    """Return whether a plan item needs a fresh prepared media payload."""

    return item.action is SyncPlanAction.ADD or (
        item.action is SyncPlanAction.UPDATE and item.audio_payload_changed
    )


def _validate_playlist_sources(
    request: SyncExecutionRequest,
    issues: list[WriteIssue],
    checkpoint: Callable[[], None],
    *,
    progress: Callable[[WriteProgress], None] = lambda _: None,
    published: dict[str, int] | None = None,
) -> frozenset[int]:
    """A changed source blocks only the selected Playlists that depend on it."""
    if not request.reconcile_playlists:
        return frozenset()
    choices = {item.host_playlist_id: item for item in request.playlist_choices}
    selected = {
        item.playlist_id: item
        for item in request.host.snapshot.playlists
        if choices.get(item.playlist_id, PlaylistSyncChoice(item.playlist_id)).included
    }
    known = {item.playlist_id for item in request.host.snapshot.playlists}
    tracks = {
        host_path_identity(item.metadata.location): item.track_id
        for item in request.host.snapshot.tracks
    }
    retained_paths = {
        host_path_identity(item.host_path)
        for item in request.plan.items
        if item.host_path is not None and item.action is SyncPlanAction.UNCHANGED
    }
    if published:
        retained_paths.update(published)
    invalid: set[int] = set()
    validation = CountedProgress(
        progress, "sync.playlists", "Checking Host Playlist sources…", unit="files"
    )
    for source in validation.items(
        request.host.sources, lambda source: str(source.path)
    ):
        if source.kind is HostMediaFileKind.PLAYLIST:
            identity = source.playlist_id
            # An unprojected source is conservative evidence for every selection.
            affected = (
                ({identity} & selected.keys()) if identity in known else set(selected)
            )
        elif host_path_identity(str(source.path)) in retained_paths:
            track_id = tracks.get(host_path_identity(str(source.path)))
            affected = {
                identity
                for identity, playlist in selected.items()
                if track_id in playlist.track_ids
            }
        else:
            continue
        if not affected:
            continue
        checkpoint()
        try:
            _validate_host_source(source)
        except (OSError, ValueError, StorageError) as error:
            invalid.update(affected)
            issues.append(
                WriteIssue(
                    "sync.playlist_source_changed",
                    "A Host Playlist or one of its retained sources changed or became unavailable after Review. "
                    "Affected Playlists were skipped; rescan before retrying.",
                    severity=IssueSeverity.WARNING,
                    detail=exception_text(error),
                )
            )
    return frozenset(invalid)


def _capture_artwork(
    request: SyncExecutionRequest,
    tracks: list[_PreparedTrack],
    metadata_updates: list[_PreparedMetadataUpdate],
    checkpoint: Callable[[], None],
    *,
    progress: Callable[[WriteProgress], None] = lambda _: None,
    find_tool: MediaToolFinder | None = None,
) -> tuple[WriteIssue, ...]:
    formats = application_artwork_formats(request.source.profile)
    target_px = max(max(item.width, item.height) for item in formats)
    sources = {item.artwork_id: item for item in request.host.artwork_sources}
    by_path = {
        host_path_identity(track.metadata.location): track
        for track in request.host.snapshot.tracks
    }
    media_sources = {
        host_path_identity(str(source.path)): source for source in request.host.sources
    }
    existing = {track.track_id: track for track in request.source.library.tracks}
    unavailable = {
        host_path_identity(path) for path in request.host.unavailable_artwork_paths
    }
    candidates: tuple[_PreparedTrack | _PreparedMetadataUpdate, ...] = (
        *(
            track
            for track in tracks
            if track.item.action is SyncPlanAction.ADD
            or track.item.artwork_changed
            or request.options.rockbox_metadata
        ),
        *(
            update
            for update in metadata_updates
            if update.item.artwork_changed or update.item.file_tags_changed
        ),
    )
    groups: dict[int, list[_PreparedTrack | _PreparedMetadataUpdate]] = {}
    for track in candidates:
        host_track = by_path[host_path_identity(track.item.host_path or "")]
        if host_track.artwork_id:
            groups.setdefault(host_track.artwork_id, []).append(track)
    issues: list[WriteIssue] = []
    artwork_progress = CountedProgress(
        progress, "sync.artwork", "Preparing shared artwork…", unit="covers"
    )
    for identity, group in artwork_progress.items(
        tuple(groups.items()), lambda item: item[1][0].item.name
    ):
        checkpoint()
        try:
            source = sources.get(identity)
            if source is None:
                raise ValueError(
                    "The scanned artwork source is missing. Rescan this album."
                )
            pixels = capture_sync_artwork(source, target_px, checkpoint=checkpoint)
        except PreparationCancelledError:
            raise
        except Exception as error:
            issues.append(
                WriteIssue(
                    "sync.artwork_skipped",
                    source_text(
                        "Artwork for {name} was skipped. "
                        "Media can still Sync; any existing iPod artwork was preserved.",
                        name=group[0].item.name,
                    ),
                    severity=IssueSeverity.WARNING,
                    detail=exception_text(error),
                )
            )
        else:
            for track in group:
                if isinstance(track, _PreparedTrack):
                    track.song = replace(track.song, artwork=pixels)
                else:
                    track.artwork = pixels
    failed_frames: set[str] = set()
    video_candidates: list[_PreparedTrack | _PreparedMetadataUpdate] = []
    for track in candidates:
        path_key = host_path_identity(track.item.host_path or "")
        host_track = by_path[path_key]
        media_source = media_sources[path_key]
        old_track = existing.get(track.item.ipod_id or 0)
        if (
            host_track.artwork_id
            or media_source.kind is not HostMediaFileKind.VIDEO
            or (
                track.item.action is not SyncPlanAction.ADD
                and not track.item.artwork_changed
            )
            or (
                path_key in unavailable
                and old_track is not None
                and old_track.artwork_id
            )
        ):
            continue
        video_candidates.append(track)
    frames_progress = CountedProgress(
        progress, "sync.artwork.video", "Preparing video artwork…", unit="Tracks"
    )
    for track in frames_progress.items(video_candidates, lambda track: track.item.name):
        path_key = host_path_identity(track.item.host_path or "")
        host_track = by_path[path_key]
        media_source = media_sources[path_key]
        checkpoint()
        try:
            pixels = capture_video_frame(
                track.song.source.source
                if isinstance(track, _PreparedTrack)
                else media_source.path,
                target_px,
                checkpoint=checkpoint,
                find_tool=find_tool,
                duration_seconds=(
                    float(track.output.inspection.duration_seconds)
                    if isinstance(track, _PreparedTrack)
                    and track.output is not None
                    and track.output.inspection.duration_seconds is not None
                    else host_track.length_ms / 1000 or None
                ),
            )
        except PreparationCancelledError:
            raise
        except Exception as error:
            failed_frames.add(path_key)
            issues.append(
                WriteIssue(
                    "sync.video_artwork_skipped",
                    source_text(
                        "A video frame for {name} could not be prepared. "
                        "Media can still Sync; any existing iPod artwork was preserved.",
                        name=track.item.name,
                    ),
                    severity=IssueSeverity.WARNING,
                    detail=exception_text(error),
                )
            )
        else:
            if isinstance(track, _PreparedTrack):
                track.song = replace(track.song, artwork=pixels)
            else:
                track.artwork = pixels
    previous = {track.track_id: track.sync for track in request.ipod.tracks}
    for track in candidates:
        path_key = host_path_identity(track.item.host_path or "")
        host_track = by_path[path_key]
        source = sources.get(host_track.artwork_id)
        artwork = (
            track.song.artwork if isinstance(track, _PreparedTrack) else track.artwork
        )
        digest = (
            ""
            if not host_track.artwork_id
            else source.content_sha256
            if source is not None and artwork is not None
            else None
        )
        frame_failed = path_key in failed_frames
        cover_unavailable = (
            path_key in unavailable and not host_track.artwork_id and artwork is None
        )
        if frame_failed or cover_unavailable:
            prior = previous.get(track.item.ipod_id or 0)
            digest = None if prior is None else prior.host_artwork_sha256
        if track.provenance.sync is not None:
            track.provenance = replace(
                track.provenance,
                sync=replace(
                    track.provenance.sync,
                    host_artwork_sha256=digest,
                    file_tag_policy=track.provenance.sync.file_tag_policy
                    if digest is not None and not frame_failed and not cover_unavailable
                    else None,
                ),
            )
    return tuple(issues)


def _pending_cover_provenance(
    request: SyncExecutionRequest, track: _PreparedTrack | _PreparedMetadataUpdate
) -> SyncedTrack:
    """Retain a removed Host cover baseline if its replacement frame was deferred."""
    pending = pending_cover_provenance(track.provenance)
    if pending.sync is None:
        return pending
    identity = host_path_identity(track.item.host_path or "")
    video = any(
        source.kind is HostMediaFileKind.VIDEO
        and host_path_identity(str(source.path)) == identity
        for source in request.host.sources
    )
    host = next(
        (
            item
            for item in request.host.snapshot.tracks
            if host_path_identity(item.metadata.location) == identity
        ),
        None,
    )
    if video and host is not None and not host.artwork_id:
        prior = next(
            (
                item.sync
                for item in request.ipod.tracks
                if item.track_id == track.item.ipod_id
            ),
            None,
        )
        return replace(
            pending,
            sync=replace(
                pending.sync,
                host_artwork_sha256=None
                if prior is None
                else prior.host_artwork_sha256,
            ),
        )
    return pending


def _capture_retained_podcast_artwork(
    request: SyncExecutionRequest,
    coordinator: DeviceCoordinator,
    prepared: list[_PreparedPodcast],
    existing: tuple[_PodcastArtworkRepair, ...],
    removed: tuple[int, ...],
    progress: Callable[[WriteProgress], None],
    checkpoint: Callable[[], None],
) -> tuple[tuple[_PodcastArtworkRepair, ...], tuple[WriteIssue, ...]]:
    """Fill missing native covers from retained media, bound to publication."""
    if request.source.profile.capabilities.database.uses_sqlite_database:
        return (), ()
    formats = application_artwork_formats(request.source.profile)
    if not formats:
        return (), ()
    unavailable = set(removed) | {r.track_id for r in existing}
    unavailable.update(
        p.replaces_track_id for p in prepared if p.replaces_track_id is not None
    )
    unavailable.update(
        i.ipod_id
        for i in request.plan.items
        if i.action in (SyncPlanAction.REMOVE, SyncPlanAction.UPDATE)
        and i.ipod_id is not None
    )
    candidates = [
        t
        for t in request.source.library.tracks
        if (t.media_kind is MediaKind.PODCAST or t.metadata.podcast)
        and not t.artwork_id
        and t.track_id not in unavailable
        and t.metadata.location
    ]
    if not candidates:
        return (), ()
    target_px = max(max(f.width, f.height) for f in formats)
    used = sum(len(r.pixels.rgb888) for r in existing)
    used += sum(
        len(p.song.artwork.rgb888) for p in prepared if p.song.artwork is not None
    )
    used += sum(
        len(f.source.rgb888)
        for p in prepared
        for f in p.chapter_artwork
        if isinstance(f.source, ArtworkPixels)
    )
    repairs: list[_PodcastArtworkRepair] = []
    issues: list[WriteIssue] = []
    with coordinator.sync_session(request.source) as session:
        retained_progress = CountedProgress(
            progress,
            "sync.podcast_artwork.retained",
            "Preparing retained Podcast artwork…",
            unit="episodes",
        )
        for track in retained_progress.items(candidates, lambda track: track.title):
            checkpoint()
            retained_progress.report(
                WriteProgress(
                    "sync.podcast_artwork",
                    source_text("Preparing artwork for {title}…", title=track.title),
                    current_item=track.title,
                )
            )
            try:
                path = DevicePath(track.metadata.location)
                with capture_device_file_with_fingerprint(
                    session, path, checkpoint=checkpoint
                ) as captured:
                    before = captured.source_fingerprint
                    pixels = capture_embedded_artwork(
                        captured.host_path, target_px, checkpoint=checkpoint
                    )
                # Capture validates the source while copying. The retained-file
                # dependency below is rechecked at the Library review boundary.
                if pixels is None:
                    continue
                if used + len(pixels.rgb888) > MAX_PODCAST_COVER_BYTES:
                    raise ValueError(
                        "Podcast covers exceed the 64 MiB preparation limit."
                    )
                used += len(pixels.rgb888)
                repairs.append(
                    _PodcastArtworkRepair(
                        track.track_id,
                        pixels,
                        dependency=FileDependency(
                            track.metadata.location, before.size, before.sha256
                        ),
                    )
                )
            except PreparationCancelledError:
                raise
            except (OSError, ValueError, StorageError) as error:
                issues.append(
                    WriteIssue(
                        "sync.podcast_retained_artwork_skipped",
                        source_text(
                            "Embedded artwork for {title} could not be prepared.",
                            title=track.title,
                        ),
                        severity=IssueSeverity.WARNING,
                        detail=exception_text(error),
                        record_id=track.track_id,
                        artifact=track.metadata.location,
                    )
                )
    return tuple(repairs), tuple(issues)


def _capture_podcast_artwork(
    request: SyncExecutionRequest,
    podcast_sync: PreparedPodcastSync,
    plan: PodcastSyncPlan,
    prepared: list[_PreparedPodcast],
    progress: Callable[[WriteProgress], None],
    checkpoint: Callable[[], None],
    *,
    find_tool: MediaToolFinder | None = None,
    access: PodcastAccess | None = None,
) -> tuple[
    list[_PreparedPodcast], tuple[_PodcastArtworkRepair, ...], tuple[WriteIssue, ...]
]:
    formats = application_artwork_formats(request.source.profile)
    target_px = max(max(item.width, item.height) for item in formats)
    artwork = PodcastArtworkPreparation(
        checkpoint=checkpoint, progress=progress, access=access
    )
    embedded: list[_PreparedPodcast] = []
    issues: list[WriteIssue] = []
    episode_progress = CountedProgress(
        progress,
        "sync.podcast_artwork.embedded",
        "Preparing Podcast episode artwork…",
        unit="episodes",
    )
    artwork.progress = episode_progress.report
    for podcast in episode_progress.items(
        prepared, lambda podcast: podcast.song.track.title
    ):
        checkpoint()
        episode_cover = None
        if podcast.episode is not None:
            episode_cover = artwork.episode_cover(
                podcast.episode,
                target_px,
                feed_url=podcast.song.track.metadata.podcast_rss_url,
            )
            if episode_cover is not None:
                podcast = replace(
                    podcast, song=replace(podcast.song, artwork=episode_cover)
                )
        if episode_cover is None and podcast.cover_source is not None:
            episode_progress.report(
                WriteProgress(
                    "sync.podcast_artwork",
                    source_text(
                        "Preparing artwork for {title}…", title=podcast.song.track.title
                    ),
                    current_item=podcast.song.track.title,
                )
            )
            try:
                pixels = capture_embedded_artwork(
                    podcast.cover_source, target_px, checkpoint=checkpoint
                )
                if pixels is not None:
                    if len(pixels.rgb888) > artwork.remaining_bytes:
                        raise ValueError(
                            "Podcast covers exceed the 64 MiB preparation limit; sync fewer Podcasts at once"
                        )
                    artwork.used_bytes += len(pixels.rgb888)
                    podcast = replace(
                        podcast, song=replace(podcast.song, artwork=pixels)
                    )
            except PreparationCancelledError:
                raise
            except Exception as error:
                issues.append(
                    WriteIssue(
                        "sync.podcast_embedded_artwork_skipped",
                        source_text(
                            "Embedded artwork for {title} could not be prepared. "
                            "The Episode can still sync with available publisher artwork.",
                            title=podcast.song.track.title,
                        ),
                        severity=IssueSeverity.WARNING,
                        detail=exception_text(error),
                        artifact=podcast.item.host_path or "",
                    )
                )
        embedded.append(podcast)
    shows = {
        item.subscription.subscription_id: item.subscription for item in plan.additions
    }
    incoming_covers: list[_PreparedPodcast] = []
    cover_progress = CountedProgress(
        progress,
        "sync.podcast_artwork.covers",
        "Preparing Podcast publisher covers…",
        unit="episodes",
    )
    artwork.progress = cover_progress.report
    for podcast in cover_progress.items(
        embedded, lambda podcast: podcast.song.track.title
    ):
        if podcast.song.artwork is None and podcast.episode is not None:
            cover = artwork.cover(
                shows[podcast.subscription_id], podcast.episode, target_px
            )
            podcast = replace(podcast, song=replace(podcast.song, artwork=cover))
        incoming_covers.append(podcast)

    unavailable = (
        {
            item.ipod_id
            for item in request.plan.items
            if item.media_kind is SyncPlanMediaKind.TRACK
            and item.action in (SyncPlanAction.REMOVE, SyncPlanAction.UPDATE)
        }
        | set(plan.removals)
        | {p.replaces_track_id for p in prepared if p.replaces_track_id is not None}
    )
    retained = {track.track_id: track for track in request.source.library.tracks}
    refreshed = frozenset(podcast_sync.refreshed_subscription_ids)
    repairs: list[_PodcastArtworkRepair] = []
    repair_candidates = tuple(
        (subscription, episode, track)
        for subscription in podcast_sync.state.snapshot.subscriptions
        if subscription.subscription_id in refreshed
        for episode in subscription.episodes
        if episode.track_id is not None
        and episode.track_id not in unavailable
        and (track := retained.get(episode.track_id)) is not None
        and not track.artwork_id
    )
    repair_progress = CountedProgress(
        progress,
        "sync.podcast_artwork.repair",
        "Preparing missing Podcast covers…",
        unit="episodes",
    )
    artwork.progress = repair_progress.report
    for subscription, episode, track in repair_progress.items(
        repair_candidates, lambda item: item[2].title
    ):
        identity = track.track_id
        pixels = artwork.cover(subscription, episode, target_px)
        if pixels is not None:
            repairs.append(
                _PodcastArtworkRepair(
                    identity,
                    pixels,
                    item=SyncPlanItem(
                        SyncPlanAction.UPDATE,
                        SyncPlanMediaKind.TRACK,
                        SyncPlanBasis.HOST_FACTS_CHANGED,
                        track.title or "Podcast Episode",
                        detail="Podcast artwork",
                        host_path=artwork.source_url(pixels),
                        ipod_path=track.metadata.location,
                        ipod_id=identity,
                    ),
                )
            )

    chapter_target_px = max(
        (
            target_px,
            *(
                max(f.width, f.height)
                for f in request.source.profile.capabilities.artwork.chapter_formats
            ),
        )
    )
    with_chapters: list[_PreparedPodcast] = []
    chapter_progress = CountedProgress(
        progress,
        "sync.podcast_artwork.chapters",
        "Preparing Podcast chapter artwork…",
        unit="episodes",
    )
    artwork.progress = chapter_progress.report
    for podcast in chapter_progress.items(
        incoming_covers, lambda podcast: podcast.song.track.title
    ):
        if podcast.cover_source is not None:
            try:
                captured = capture_embedded_chapter_artwork(
                    podcast.cover_source,
                    chapter_target_px,
                    frozenset(c.start_ms for c in podcast.song.track.metadata.chapters),
                    max_bytes=artwork.remaining_bytes,
                    checkpoint=checkpoint,
                )
                podcast = replace(podcast, chapter_artwork=captured.frames)
                artwork.used_bytes += sum(
                    len(frame.source.rgb888)
                    for frame in captured.frames
                    if isinstance(frame.source, ArtworkPixels)
                )
                if captured.skipped:
                    raise ValueError("; ".join(captured.skipped[:4]))
            except PreparationCancelledError:
                raise
            except Exception as error:
                issues.append(
                    WriteIssue(
                        "sync.podcast_chapter_artwork_skipped",
                        source_text(
                            "Embedded artwork for {title} could not be prepared. The Episode can still sync with available publisher artwork.",
                            title=podcast.song.track.title,
                        ),
                        severity=IssueSeverity.WARNING,
                        detail=exception_text(error),
                    )
                )
        if podcast.episode is not None:
            frames = artwork.chapter_images(
                podcast.episode,
                podcast.song.track.length_ms,
                chapter_target_px,
                podcast.chapter_artwork,
                feed_url=podcast.song.track.metadata.podcast_rss_url,
            )
            podcast = replace(podcast, chapter_artwork=frames)
        if (
            podcast.song.artwork is None
            and not podcast.chapter_artwork
            and podcast.song.source.media.content
            in (MediaContent.VIDEO, MediaContent.AUDIO_VIDEO)
        ):
            try:
                pixels = capture_video_frame(
                    podcast.song.source.source,
                    target_px,
                    checkpoint=checkpoint,
                    find_tool=find_tool,
                    duration_seconds=podcast.song.track.length_ms / 1000 or None,
                )
                if len(pixels.rgb888) > artwork.remaining_bytes:
                    raise ValueError(
                        "Podcast covers exceed the 64 MiB preparation limit."
                    )
                artwork.used_bytes += len(pixels.rgb888)
                podcast = replace(podcast, song=replace(podcast.song, artwork=pixels))
            except PreparationCancelledError:
                raise
            except Exception as error:
                issues.append(
                    WriteIssue(
                        "sync.video_artwork_skipped",
                        source_text(
                            "A video frame for {name} could not be prepared. "
                            "The Episode can still sync without artwork.",
                            name=podcast.song.track.title,
                        ),
                        severity=IssueSeverity.WARNING,
                        detail=exception_text(error),
                    )
                )
        with_chapters.append(podcast)
    return with_chapters, tuple(repairs), (*issues, *artwork.issues)


def _retained_metadata_updates(
    request: SyncExecutionRequest,
    committed: LibrarySnapshot,
    explicit: frozenset[int],
) -> tuple[SyncedTrack, ...]:
    """Record automatic metadata edits using established Host provenance.

    A dirty device baseline stays dirty; unrelated edits must still appear in
    Review. The Host baseline remains exactly what the preceding scan supplied.
    """
    original = {track.track_id: track for track in request.source.library.tracks}
    final = {track.track_id: track for track in committed.tracks}
    updates: list[SyncedTrack] = []
    for record in request.ipod.tracks:
        prior = original.get(record.track_id)
        current = final.get(record.track_id)
        if (
            record.track_id in explicit
            or prior is None
            or current is None
            or prior.metadata.location != current.metadata.location
            or track_tag_sha256(prior) == track_tag_sha256(current)
        ):
            continue
        baseline = record.sync
        clean = (
            baseline is not None
            and not baseline.ipod_baseline_pending
            and baseline.ipod_tag_sha256 == track_tag_sha256(prior)
        )
        if baseline is not None and request.options.rockbox_metadata:
            baseline = replace(
                baseline, file_tag_policy=rockbox_tag_policy(request.source.profile)
            )
        updates.append(
            SyncedTrack(
                record.path,
                record.acoustic_fingerprint,
                baseline,
                current.track_id,
                refresh_metadata_baseline=clean,
            )
        )
    return tuple(updates)


__all__ = [
    "PlaylistSyncChange",
    "SyncExecutionRequest",
    "SyncExecutionResult",
    "SyncExecutionStatus",
    "SyncExecutor",
    "SyncOptions",
    "preview_playlist_sync",
]
