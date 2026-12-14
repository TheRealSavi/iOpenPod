"""Capture device dependencies and compose one reviewed Library transaction."""

from __future__ import annotations

import logging
import re
from contextlib import ExitStack
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from whenever import Instant

from iOpenPod.app.artwork_policy import rockbox_artwork
from iOpenPod.app.export_tagging import ExportMediaTagger
from iOpenPod.app.library_write import LibraryFileChange
from iOpenPod.app.media.lyrics import read_lyrics_stream, rewrite_lyrics_stream
from iOpenPod.app.services import volume_presentation
from iOpenPod.app.services.video_metadata import capture_video_metadata
from iOpenPod.app.sync_progress import CountedProgress
from iPodDB.library import (
    MAX_SIDECAR_BYTES,
    ArtworkAsset,
    ArtworkGroupReference,
    ArtworkPixels,
    FileContentData,
    FileDependency,
    IssueSeverity,
    MediaKind,
    PhotoRepresentationKind,
    PlaybackSidecar,
    PlaylistKind,
    PreparedLyrics,
    SourceFile,
    SQLiteSource,
    WriteIssue,
    WriteResources,
    appendable_shard_paths,
    content_sha256,
    is_playback_sidecar,
    remap_playback_sidecar,
)
from iPodDB.library.genius import (
    GeniusCollectionKind,
    genius_playlist_number,
    parse_genius_playlist,
    remap_genius_playlist,
)
from storage import (
    DeviceEntryKind,
    DevicePath,
    FileContent,
    FileIdentity,
    FilePrecondition,
    FilePreconditionError,
    HostPath,
    StorageError,
    StorageOperationError,
    StorageTransaction,
    TransactionRemoval,
    TransactionWrite,
)
from storage.content_workspace import ContentWorkspace, StagedContent, content_workspace
from storage.host_input import LocalHostFile
from storage.media_processing import media_workspace

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import BinaryIO

    from iOpenPod.app.library_write import LibraryPreparationRequest, WriteProgress
    from iPodDB.library import (
        LibraryWritePlan,
        PhotoRepresentation,
        PreparedLibrary,
        Track,
    )
    from storage import FilesystemSession

logger = logging.getLogger(__name__)
ITUNESDB = DevicePath("iPod_Control/iTunes/iTunesDB")
ITUNESCDB = DevicePath("iPod_Control/iTunes/iTunesCDB")
CLASSIC_GENIUS = DevicePath("iPod_Control/iTunes/Extras.itdb")
ARTWORKDB = DevicePath("iPod_Control/Artwork/ArtworkDB")
PHOTOSDB = DevicePath("Photos/Photo Database")
_ARTWORK = DevicePath("iPod_Control/Artwork")
_ITUNES = DevicePath("iPod_Control/iTunes")
_MUSIC = DevicePath("iPod_Control/Music")
_PHOTO_FULL_RESOLUTION = DevicePath("Photos/Full Resolution")
_PHOTO_THUMBNAILS = DevicePath("Photos/Thumbs")
_MAX_CAPTURE_BYTES = 2 * 1024 * 1024 * 1024
_SQLITE_DIRECTORY = "iPod_Control/iTunes/iTunes Library.itlp"
SQLITE_DATABASE_PATHS = tuple(
    DevicePath(f"{_SQLITE_DIRECTORY}/{name}")
    for name in (
        "Library.itdb",
        "Locations.itdb",
        "Dynamic.itdb",
        "Extras.itdb",
        "Genius.itdb",
        "Locations.itdb.cbk",
    )
)


@dataclass
class _FileTagPreparation:
    """Retain verified file-only text alongside a private stream transformation."""

    track: Track
    file_name: str
    artwork: ArtworkPixels | None
    full_metadata: bool
    preserve_artwork: bool
    preserve_lyrics: bool
    native_lyrics: bool

    def __call__(self, stream: BinaryIO) -> None:
        if self.preserve_lyrics:
            self.track = replace(
                self.track,
                metadata=replace(
                    self.track.metadata,
                    lyrics=read_lyrics_stream(stream, self.file_name),
                ),
            )
        if self.full_metadata:
            ExportMediaTagger().prepare_stream(
                stream,
                file_name=self.file_name,
                track=self.track,
                artwork=self.artwork,
                preserve_artwork=self.preserve_artwork,
            )
        if not self.full_metadata or self.native_lyrics:
            # Check final bytes even after the full tagger; it is another writer.
            rewrite_lyrics_stream(
                stream,
                self.file_name,
                self.track.metadata.lyrics,
                native_compatibility=self.native_lyrics,
            )


def database_path(database_name: str) -> DevicePath:
    if database_name == "iTunesDB":
        return ITUNESDB
    if database_name == "iTunesCDB":
        return ITUNESCDB
    raise ValueError(f"Unsupported Library database name: {database_name}")


def sqlite_database_path(artifact_name: str) -> DevicePath:
    """Map an iPodDB SQLite artifact name into the device namespace."""

    path = DevicePath(f"{_SQLITE_DIRECTORY}/{artifact_name}")
    if path not in SQLITE_DATABASE_PATHS:
        raise ValueError(f"Unsupported SQLite Library artifact: {artifact_name}")
    return path


@dataclass(frozen=True, slots=True)
class DiscardedTrackMedia:
    path: DevicePath
    identity: FileIdentity


@dataclass(frozen=True, slots=True)
class CapturedGeniusPlaylists:
    original_persistent_ids: tuple[int, ...]
    sidecars: tuple[PlaybackSidecar, ...]


@dataclass(frozen=True, slots=True)
class CapturedLibraryResources:
    resources: WriteResources
    files: tuple[FilePrecondition, ...]
    removals: tuple[TransactionRemoval, ...]
    media_writes: tuple[TransactionWrite, ...] = ()
    presentation_writes: tuple[TransactionWrite, ...] = ()
    issues: tuple[WriteIssue, ...] = ()
    discarded_track_media: tuple[DiscardedTrackMedia, ...] = ()
    genius_mix_write: TransactionWrite | None = None
    genius_playlists: CapturedGeniusPlaylists | None = None
    phase_writes: tuple[TransactionWrite, ...] = ()


def pending_sidecars(
    session: FilesystemSession, preserved: tuple[DevicePath, ...] = ()
) -> bool:
    return any(
        _is_pending_sidecar(entry.path) and entry.path not in preserved
        for entry in session.list_directory(_ITUNES)
    )


def _is_pending_sidecar(path: DevicePath) -> bool:
    return is_playback_sidecar(path.name)


def load_sidecars(
    session: FilesystemSession,
) -> tuple[tuple[PlaybackSidecar, ...], tuple[FilePrecondition, ...]]:
    """Capture a bounded firmware inventory alongside the source Library."""
    sidecars: list[PlaybackSidecar] = []
    files: list[FilePrecondition] = []
    total = 0
    for entry in session.list_directory(_ITUNES):
        if not _is_pending_sidecar(entry.path):
            continue
        if len(sidecars) >= 256:
            raise ValueError("Too many playback sidecar files to capture safely.")
        snapshot = session.read_snapshot(entry.path, max_bytes=MAX_SIDECAR_BYTES)
        total += len(snapshot.data)
        if total > 64 * 1024 * 1024:
            raise ValueError("Playback sidecars exceed the total capture limit.")
        sidecars.append(PlaybackSidecar(entry.path.name, snapshot.data))
        files.append(FilePrecondition(entry.path, snapshot.fingerprint))
    recheck(session, tuple(files))
    if pending_sidecars(session, tuple(file.path for file in files)):
        raise FilePreconditionError(
            "Playback sidecars changed while loading. Reload the iPod."
        )
    return tuple(sidecars), tuple(files)


def _capture_sidecars(
    session: FilesystemSession,
    request: LibraryPreparationRequest,
    checkpoint: Callable[[], None],
    consumed: tuple[PlaybackSidecar, ...],
    loaded: tuple[FilePrecondition, ...],
) -> tuple[
    tuple[FilePrecondition, ...],
    tuple[TransactionWrite, ...],
    tuple[TransactionRemoval, ...],
    tuple[PlaybackSidecar, ...],
]:
    original = tuple(t.track_id for t in request.source.library.tracks)
    desired = tuple(t.track_id for t in request.snapshot.tracks)
    files: list[FilePrecondition] = []
    writes: list[TransactionWrite] = []
    removals: list[TransactionRemoval] = []
    genius: list[PlaybackSidecar] = []
    expected = {item.name.casefold(): item for item in consumed}
    found: set[str] = set()
    loaded_paths = {file.path for file in loaded}
    selected_playlists = {
        identity
        for identity in request.remove_genius_collections
        if any(
            collection.collection_id == identity
            and collection.kind is GeniusCollectionKind.PLAYLIST
            for collection in request.source.genius.collections
        )
    }
    if request.delete_omissions:
        retained = {p.playlist_id for p in request.snapshot.playlists}
        selected_playlists.update(
            f"genius-playlist:{p.playlist_id:016x}"
            for p in request.source.library.playlists
            if p.kind is PlaylistKind.GENIUS and p.playlist_id not in retained
        )
    selected_found: set[str] = set()
    for entry in session.list_directory(_ITUNES):
        if not _is_pending_sidecar(entry.path):
            continue
        if consumed and entry.path not in loaded_paths:
            raise FilePreconditionError(
                "Playback sidecars appeared after loading; reload before reconciling them."
            )
        checkpoint()
        snapshot = session.read_snapshot(entry.path, max_bytes=16 * 1024 * 1024)
        name = entry.path.name.casefold()
        if selected_playlists and genius_playlist_number(name) is not None:
            selected_id = f"genius-playlist:{name}"
            try:
                saved = parse_genius_playlist(snapshot.data).playlist
                if saved is not None and saved.playlist_persistent_id is not None:
                    selected_id = f"genius-playlist:{saved.playlist_persistent_id:016x}"
            except ValueError:
                pass
            if selected_id in selected_playlists:
                files.append(FilePrecondition(entry.path, snapshot.fingerprint))
                removals.append(TransactionRemoval(entry.path, snapshot.fingerprint))
                selected_found.add(selected_id)
                continue
        if name in expected:
            if snapshot.data != expected[name].data:
                raise FilePreconditionError(
                    f"{entry.path.name} changed after loading; reload the iPod."
                )
            found.add(name)
            backup = DevicePath(f"{_ITUNES}/{entry.path.name}.bak")
            prior = session.fingerprint(backup) if session.exists(backup) else None
            files.extend(
                (
                    FilePrecondition(entry.path, snapshot.fingerprint),
                    FilePrecondition(backup, prior),
                )
            )
            writes.append(
                TransactionWrite(backup, snapshot.data, _content(snapshot.data), prior)
            )
            removals.append(TransactionRemoval(entry.path, snapshot.fingerprint))
            continue
        if genius_playlist_number(name) is not None:
            files.append(FilePrecondition(entry.path, snapshot.fingerprint))
            genius.append(PlaybackSidecar(entry.path.name, snapshot.data))
            continue
        if name == "play counts" or re.fullmatch(r"otgplaylistinfo(?:_[0-9]+)?", name):
            try:
                output = remap_playback_sidecar(snapshot.data, original, desired)
            except ValueError as error:
                raise ValueError(
                    f"Could not preserve {entry.path.name}: {error}"
                ) from error
        elif desired[: len(original)] == original:
            # Appending new Tracks leaves every existing positional reference intact.
            output = snapshot.data
        else:
            raise ValueError(
                f"{entry.path.name} has an unsupported playback format. Existing Track positions must be retained to preserve it."
            )
        files.append(FilePrecondition(entry.path, snapshot.fingerprint))
        if output != snapshot.data:
            writes.append(
                TransactionWrite(
                    entry.path, output, _content(output), snapshot.fingerprint
                )
            )
    if found != expected.keys():
        raise FilePreconditionError(
            "A loaded playback sidecar disappeared; reload the iPod."
        )
    canonical = {
        f"genius-playlist:{playlist.playlist_id:016x}"
        for playlist in request.source.library.playlists
        if playlist.kind is PlaylistKind.GENIUS
    }
    if selected_playlists - canonical - selected_found:
        raise FilePreconditionError(
            "A selected Genius Playlist sidecar disappeared. Reload the iPod."
        )
    return tuple(files), tuple(writes), tuple(removals), tuple(genius)


def recheck(session: FilesystemSession, files: tuple[FilePrecondition, ...]) -> None:
    for file in files:
        actual = session.fingerprint(file.path) if session.exists(file.path) else None
        if actual != file.fingerprint:
            raise FilePreconditionError(
                f"Captured Library resource changed: {file.path}"
            )


def recheck_discarded_track_media(
    session: FilesystemSession, files: tuple[DiscardedTrackMedia, ...]
) -> None:
    for file in files:
        if session.file_identity(file.path) != file.identity:
            raise FilePreconditionError(
                f"Track media changed before deletion: {file.path}"
            )


def capture(
    session: FilesystemSession,
    request: LibraryPreparationRequest,
    plan: LibraryWritePlan,
    checkpoint: Callable[[], None],
    *,
    temporary_files: ExitStack,
    source_artwork_display_times: Callable[[int], tuple[int, ...]],
    source_artwork_paths: Callable[[ArtworkGroupReference], tuple[str, ...]],
    progress: Callable[[WriteProgress], None] = lambda _: None,
    source_artwork_file_paths: Callable[[], tuple[str, ...]] | None = None,
    source_mix_artwork_paths: tuple[str, ...] = (),
    additional_preconditions: tuple[FilePrecondition, ...] = (),
    volume_presentation_enabled: bool = True,
    itunes_107_artwork: bool = False,
    consumed_sidecars: tuple[PlaybackSidecar, ...] = (),
    loaded_sidecars: tuple[FilePrecondition, ...] = (),
) -> CapturedLibraryResources:
    primary = database_path(request.source.database_name)
    files = [
        FilePrecondition(primary, request.source.database_fingerprint),
        FilePrecondition(ARTWORKDB, request.source.artwork_database_fingerprint),
        FilePrecondition(PHOTOSDB, request.source.photos_database_fingerprint),
        *additional_preconditions,
    ]
    retained_media = {t.metadata.location for t in request.source.library.tracks}
    for dependency in request.artwork_dependencies:
        checkpoint()
        if dependency.relative_path not in retained_media:
            raise ValueError(
                "Embedded artwork dependencies must belong to retained Tracks."
            )
        path = DevicePath(dependency.relative_path)
        fingerprint = session.fingerprint(path)
        if (fingerprint.size, fingerprint.sha256) != (
            dependency.size,
            dependency.sha256,
        ):
            raise FilePreconditionError(f"Embedded artwork source changed: {path}")
        files.append(FilePrecondition(path, fingerprint))
    genius_source: bytes | None = None
    desired_ids = {track.track_id for track in plan.draft.snapshot.tracks}
    if not plan.target.sqlite_database and (
        plan.draft.genius_update is not None
        or any(
            track.ipod is not None
            and track.ipod.genius_id
            and (
                track.track_id not in desired_ids
                or track.track_id in plan.draft.replace_media
            )
            for track in request.source.library.tracks
        )
    ):
        checkpoint()
        if primary != ITUNESDB:
            raise ValueError("Classic Genius data requires an iTunesDB Library.")
        if session.exists(CLASSIC_GENIUS):
            captured = session.read_snapshot(
                CLASSIC_GENIUS, max_bytes=_MAX_CAPTURE_BYTES
            )
            genius_source = captured.data
            files.append(FilePrecondition(CLASSIC_GENIUS, captured.fingerprint))
        else:
            files.append(FilePrecondition(CLASSIC_GENIUS, None))
    sqlite_sources: list[SQLiteSource] = []
    if plan.changes_sqlite or (
        plan.target.sqlite_database and plan.draft.genius_mix_artwork
    ):
        for path in SQLITE_DATABASE_PATHS:
            checkpoint()
            if session.exists(path) and path.name.endswith(".itdb"):
                captured = session.read_snapshot(path, max_bytes=_MAX_CAPTURE_BYTES)
                sqlite_sources.append(SQLiteSource(path.name, captured.data))
                files.append(FilePrecondition(path, captured.fingerprint))
            else:
                files.append(
                    FilePrecondition(
                        path,
                        session.fingerprint(path) if session.exists(path) else None,
                    )
                )
    if primary == ITUNESCDB and plan.changes_itunes:
        files.append(
            FilePrecondition(
                ITUNESDB,
                session.fingerprint(ITUNESDB) if session.exists(ITUNESDB) else None,
            )
        )
    inventory: list[FileDependency] = []
    staging = temporary_files.enter_context(
        content_workspace(memory_budget=_MAX_CAPTURE_BYTES, checkpoint=checkpoint)
    )
    sources: list[SourceFile] = []
    media_writes: list[TransactionWrite] = []
    sidecar_removals: tuple[TransactionRemoval, ...] = ()
    genius_playlists: CapturedGeniusPlaylists | None = None
    presentation_writes: tuple[TransactionWrite, ...] = ()
    if (
        volume_presentation_enabled
        and request.snapshot.device_name != request.source.library.device_name
    ):
        presentation = volume_presentation.capture(
            session,
            request.snapshot.device_name,
            request.source.profile.product_image,
            itunes_107=itunes_107_artwork,
        )
        files.extend(presentation.files)
        presentation_writes = presentation.writes
    playlist_removal = any(
        collection.collection_id in request.remove_genius_collections
        and collection.kind is GeniusCollectionKind.PLAYLIST
        for collection in request.source.genius.collections
    )
    if plan.requires_sidecar_inventory or playlist_removal:
        sidecar_files, sidecar_writes, sidecar_removals, genius_sidecars = (
            _capture_sidecars(
                session, request, checkpoint, consumed_sidecars, loaded_sidecars
            )
        )
        files.extend(sidecar_files)
        media_writes.extend(sidecar_writes)
        if genius_sidecars:
            original_pids = tuple(
                t.ipod.db_track_id
                for t in request.source.library.tracks
                if t.ipod is not None
            )
            if len(original_pids) != len(request.source.library.tracks):
                raise ValueError(
                    "Saved Genius Playlists require persistent Track identities."
                )
            genius_playlists = CapturedGeniusPlaylists(original_pids, genius_sidecars)
    if len({m.media.track_id for m in request.media}) != len(request.media):
        raise ValueError("Incoming media repeats a Track identity.")
    required_media = set(plan.required_media)
    for incoming in request.media:
        checkpoint()
        media_file = incoming.media.file
        path = DevicePath(media_file.relative_path)
        if incoming.media.track_id not in required_media or not path.is_relative_to(
            _MUSIC
        ):
            raise ValueError(
                "Incoming media is unrequested or outside iPod_Control/Music."
            )
        if (incoming.fingerprint.size, incoming.fingerprint.sha256) != (
            media_file.size,
            media_file.sha256,
        ):
            raise ValueError(
                "Incoming media facts differ from the captured source content."
            )
        if session.exists(path):
            raise ValueError(f"Incoming media destination already exists: {path}")
        # An absence precondition prevents a later file from being overwritten.
        files.append(FilePrecondition(path, None))
        media_writes.append(
            TransactionWrite(
                path, incoming.source, FileContent(media_file.size, media_file.sha256)
            )
        )
    if len({asset.photo.photo_id for asset in request.photos}) != len(request.photos):
        raise ValueError("Incoming Photos repeat a Photo identity.")
    required_photos = set(plan.required_photos)
    incoming_photo_files: dict[str, SourceFile] = {}
    incoming_photo_prefixes: dict[str, FileDependency | None] = {}
    photo_issues: list[WriteIssue] = []
    for asset in request.photos:
        if asset.photo.photo_id not in required_photos:
            raise ValueError("Incoming Photo was not requested by the Library draft.")
        prefixes = {
            prefix.relative_path.casefold(): prefix for prefix in asset.file_prefixes
        }
        for photo_file in asset.files:
            checkpoint()
            dependency = photo_file.dependency
            path = DevicePath(dependency.relative_path)
            if not path.is_relative_to(_PHOTO_FULL_RESOLUTION) and not (
                path.is_relative_to(_PHOTO_THUMBNAILS)
                and re.fullmatch(
                    r"F[1-9][0-9]*_[1-9][0-9]*\.ithmb", path.name, re.IGNORECASE
                )
            ):
                raise ValueError(
                    f"Incoming Photo is outside the supported Photo namespace: {path}"
                )
            normalized = str(path).casefold()
            prefix = prefixes.get(normalized)
            prior = incoming_photo_files.get(normalized)
            if prior is not None:
                if (
                    prior.dependency != dependency
                    or incoming_photo_prefixes[normalized] != prefix
                ):
                    raise ValueError(f"Shared Photo file evidence conflicts: {path}")
                if prior is not photo_file and _content(prior.data) != _content(
                    photo_file.data
                ):
                    raise ValueError(f"Shared Photo file content conflicts: {path}")
                continue
            expected = None
            if prefix is not None:
                if not path.is_relative_to(_PHOTO_THUMBNAILS):
                    raise ValueError("Only captured thumbnail shards can be extended.")
                expected = session.fingerprint(path) if session.exists(path) else None
                if expected is None or (expected.size, expected.sha256) != (
                    prefix.size,
                    prefix.sha256,
                ):
                    raise FilePreconditionError(f"Captured Photo shard changed: {path}")
                if (
                    not 0 < prefix.size < len(photo_file.data)
                    or content_sha256(photo_file.data, length=prefix.size)
                    != prefix.sha256
                ):
                    raise ValueError(
                        f"Extended Photo shard changed its retained prefix: {path}"
                    )
            elif session.exists(path):
                raise ValueError(f"Incoming Photo destination is not unused: {path}")
            content = _content(photo_file.data)
            if (content.size, content.sha256) != (dependency.size, dependency.sha256):
                raise ValueError(
                    "Incoming Photo bytes do not match the captured content."
                )
            incoming_photo_files[normalized] = photo_file
            incoming_photo_prefixes[normalized] = prefix
            files.append(FilePrecondition(path, expected))
            media_writes.append(
                TransactionWrite(
                    path, _transaction_source(photo_file.data), content, expected
                )
            )
    cover_prefixes = tuple(
        f"f{f.format_id}_"
        for f in (*plan.target.cover_formats, *plan.target.chapter_formats)
    )
    replacement_assets = {
        asset.artwork_id
        for asset in request.artwork
        if isinstance(asset, ArtworkAsset)
        or all(isinstance(frame.source, ArtworkPixels) for frame in asset.frames)
    }
    originals = {
        track.artwork_id for track in request.source.library.tracks if track.artwork_id
    }
    desired_tracks = {track.track_id: track for track in request.snapshot.tracks}
    assets_by_id = {asset.artwork_id: asset for asset in request.artwork}
    retained_cover_groups = tuple(
        ArtworkGroupReference(track.artwork_id, time)
        for track in request.source.library.tracks
        if track.artwork_id
        and track.track_id in desired_tracks
        and isinstance(
            assets_by_id.get(desired_tracks[track.track_id].artwork_id), ArtworkAsset
        )
        for time in source_artwork_display_times(track.artwork_id)
        if time != 0
    )
    retains_timed_source = bool(retained_cover_groups)
    referenced_groups = (
        *retained_cover_groups,
        *(
            frame.source
            for asset in request.artwork
            if not isinstance(asset, ArtworkAsset)
            for frame in asset.frames
            if isinstance(frame.source, ArtworkGroupReference)
        ),
    )
    # Filling a missing layout may decode a retained group from a full shard.
    # Ordinary cover edits implicitly retain nonzero groups, including sentinels.
    # Capture only required groups, not unrelated full shards.
    retained_source_paths = {
        str(path).casefold(): path
        for reference in referenced_groups
        for name in source_artwork_paths(reference)
        for path in (_artwork_source_path(name),)
    }
    regenerate_all = (
        bool(replacement_assets)
        and not retains_timed_source
        and not (originals & {track.artwork_id for track in request.snapshot.tracks})
        and all(
            track.track_id not in desired_tracks
            or desired_tracks[track.track_id].artwork_id in replacement_assets
            for track in request.source.library.tracks
            if track.artwork_id
        )
    )
    reserved_artwork: list[str] = []
    artwork_issues: list[WriteIssue] = []
    geometry_paths = {p.casefold() for p in plan.artwork_geometry_paths}
    mix_paths = {
        str(_artwork_source_path(p)).casefold() for p in source_mix_artwork_paths
    }
    if plan.requires_artwork_inventory and session.exists(_ARTWORK):
        entries = list(session.list_directory(_ARTWORK))
        listed_paths = {str(entry.path).casefold() for entry in entries}
        known_source_paths = {
            str(path).casefold(): path
            for name in (
                source_artwork_file_paths()
                if source_artwork_file_paths is not None
                else ()
            )
            if not DevicePath(name).name.startswith("._")
            for path in (_artwork_source_path(name),)
        }
        known_source_paths.update(retained_source_paths)
        # Retained metadata also needs fingerprint-only evidence, including paths
        # for unchanged Tracks and typed records absent from display projection.
        # Storage validates every component, rejects links and revalidates the
        # session; unrelated subdirectories are never recursively scanned.
        for key, path in known_source_paths.items():
            if key not in listed_paths:
                checkpoint()
                if key not in retained_source_paths and not session.exists(path):
                    # Missing metadata-only resources stay unavailable evidence;
                    # iPodDB decides whether an explicit regeneration can replace
                    # their last owner. A required frame must still fail below.
                    continue
                entries.append(session.stat(path))
        appendable = appendable_shard_paths(
            {str(e.path): e.size for e in entries}, plan.target
        )
        for entry in entries:
            if entry.path.name.startswith(
                "._"
            ) or not entry.path.name.casefold().endswith(".ithmb"):
                # AppleDouble companions belong to the host filesystem. macOS
                # may replace them when we publish their corresponding artwork.
                # They are neither thumbnail payloads nor Library dependencies.
                continue
            checkpoint()
            if entry.kind is not DeviceEntryKind.FILE:
                raise ValueError(
                    f"Artwork resource is not a regular file: {entry.path}"
                )
            # Capture appendable prefixes and any full source shards needed to
            # decode a retained frame for a missing representation.
            if (
                (str(entry.path).casefold() in mix_paths)
                or str(entry.path).casefold() in geometry_paths
                or (
                    request.artwork
                    and (
                        str(entry.path).casefold() in retained_source_paths
                        or (
                            entry.path.parent == _ARTWORK
                            and entry.path.name.casefold().startswith(cover_prefixes)
                            and str(entry.path).casefold() in appendable
                        )
                    )
                )
            ):
                try:
                    data, fingerprint = staging.capture_device_snapshot(
                        session, entry.path
                    )
                except StorageError as error:
                    if (
                        regenerate_all
                        and session.is_active
                        and isinstance(error, StorageOperationError)
                    ):
                        reserved_artwork.append(str(entry.path))
                        artwork_issues.append(
                            WriteIssue(
                                "artwork.unreadable_source_regeneration",
                                "Unreadable thumbnail data will be kept while replacement covers are written to fresh files.",
                                severity=IssueSeverity.WARNING,
                                artifact=str(entry.path),
                                detail=str(error),
                            )
                        )
                        continue
                    raise StorageError(
                        f"Could not capture artwork file {entry.path}: {error}"
                    ) from error
                except OSError as error:
                    if regenerate_all and session.is_active:
                        reserved_artwork.append(str(entry.path))
                        artwork_issues.append(
                            WriteIssue(
                                "artwork.unreadable_source_regeneration",
                                "Unreadable thumbnail data will be kept while replacement covers are written to fresh files.",
                                severity=IssueSeverity.WARNING,
                                artifact=str(entry.path),
                                detail=str(error),
                            )
                        )
                        continue
                    raise OSError(
                        f"Could not capture artwork file {entry.path}: {error}"
                    ) from error
                dependency = FileDependency(
                    str(entry.path), fingerprint.size, fingerprint.sha256
                )
                sources.append(SourceFile(dependency, data))
            else:
                try:
                    fingerprint = session.fingerprint(entry.path)
                except (StorageOperationError, OSError) as error:
                    if not (regenerate_all and session.is_active):
                        raise
                    reserved_artwork.append(str(entry.path))
                    artwork_issues.append(
                        WriteIssue(
                            "artwork.unreadable_source_regeneration",
                            "Unreadable thumbnail data will be kept while replacement covers are written to fresh files.",
                            severity=IssueSeverity.WARNING,
                            artifact=str(entry.path),
                            detail=str(error),
                        )
                    )
                    continue
                dependency = FileDependency(
                    str(entry.path), fingerprint.size, fingerprint.sha256
                )
            files.append(FilePrecondition(entry.path, fingerprint))
            inventory.append(dependency)
    lyrics, lyric_writes, lyric_issues = _capture_file_tags(
        session,
        request,
        plan,
        checkpoint,
        temporary_files,
        staging=staging,
        file_preconditions=files,
        progress=progress,
    )
    tagged = {item.track_id: item for item in lyrics}
    media = tuple(
        replace(m.media, file=tagged[m.media.track_id].file)
        if m.media.track_id in tagged
        else m.media
        for m in request.media
    )
    tagged_paths = {write.path for write in lyric_writes}
    media_writes = [write for write in media_writes if write.path not in tagged_paths]
    media_writes.extend(lyric_writes)
    files.extend(
        FilePrecondition(w.path, w.expected)
        for w in lyric_writes
        if w.expected is not None
    )
    video_metadata, video_files, video_issues = capture_video_metadata(
        session, request, plan, tuple(media_writes), tuple(sqlite_sources), checkpoint
    )
    captured_paths = {str(item.path).casefold(): item for item in files}
    for item in video_files:
        key = str(item.path).casefold()
        previous = captured_paths.get(key)
        if previous is not None and previous.fingerprint != item.fingerprint:
            raise FilePreconditionError(
                f"Video metadata and other captured dependencies disagree: {item.path}"
            )
        if previous is None:
            files.append(item)
            captured_paths[key] = item
    retained = {
        t.metadata.location.casefold()
        for t in request.snapshot.tracks
        if t.metadata.location
    }
    desired_ids = {t.track_id for t in request.snapshot.tracks}
    replaced_media = set(request.replace_media)
    removed_paths: set[str] = set()
    removals: list[TransactionRemoval] = list(sidecar_removals)
    discarded_track_media: list[DiscardedTrackMedia] = []
    for track in request.source.library.tracks:
        location = track.metadata.location
        if (
            (track.track_id in desired_ids and track.track_id not in replaced_media)
            or not location
            or location.casefold() in retained
            or location.casefold() in removed_paths
        ):
            continue
        checkpoint()
        path = DevicePath(location)
        if not path.is_relative_to(_MUSIC):
            raise ValueError(f"Removed media is outside iPod_Control/Music: {path}")
        if request.discard_removed_track_media and track.track_id not in desired_ids:
            if session.exists(path):
                discarded_track_media.append(
                    DiscardedTrackMedia(path, session.file_identity(path))
                )
            else:
                files.append(FilePrecondition(path, None))
        else:
            media_fingerprint = (
                session.fingerprint(path) if session.exists(path) else None
            )
            files.append(FilePrecondition(path, media_fingerprint))
            if media_fingerprint is not None:
                removals.append(TransactionRemoval(path, media_fingerprint))
        removed_paths.add(location.casefold())
    source_photos = request.source.library.photos
    desired_photos = request.snapshot.photos
    if source_photos is not None and desired_photos is not None:
        desired_photo_ids = {photo.photo_id for photo in desired_photos.photos}
        replaced_photos = set(request.replace_photos)
        regenerated_photo_paths = {
            representation.relative_path.casefold()
            for photo in source_photos.photos
            if photo.photo_id in replaced_photos
            for representation in photo.representations
        }
        retained_photo_paths = {
            representation.relative_path.casefold()
            for photo in desired_photos.photos
            for representation in photo.representations
            if representation.relative_path
        }
        removed_photo_paths: set[str] = set()
        for photo in source_photos.photos:
            if (
                photo.photo_id in desired_photo_ids
                and photo.photo_id not in replaced_photos
            ):
                continue
            for representation in photo.representations:
                if not representation.relative_path:
                    continue
                normalized = representation.relative_path.casefold()
                if (
                    normalized in retained_photo_paths
                    or normalized in removed_photo_paths
                ):
                    continue
                checkpoint()
                try:
                    path = _removed_photo_path(representation)
                except ValueError as error:
                    if normalized not in regenerated_photo_paths:
                        raise
                    photo_issues.append(
                        WriteIssue(
                            "photos.unrecognized_source_regeneration",
                            "An unrecognized old Photo file reference will be left untouched while replacement files are published.",
                            severity=IssueSeverity.WARNING,
                            subject="photo",
                            record_id=photo.photo_id,
                            artifact=representation.relative_path,
                            detail=str(error),
                        )
                    )
                    removed_photo_paths.add(normalized)
                    continue
                try:
                    photo_fingerprint = (
                        session.fingerprint(path) if session.exists(path) else None
                    )
                except (StorageOperationError, OSError) as error:
                    if (
                        not session.is_active
                        or representation.kind is not PhotoRepresentationKind.THUMBNAIL
                        or normalized not in regenerated_photo_paths
                    ):
                        raise
                    checkpoint()
                    photo_issues.append(
                        WriteIssue(
                            "photos.unreadable_source_regeneration",
                            "An unreadable old Photo thumbnail file will be kept while replacement thumbnails are published.",
                            severity=IssueSeverity.WARNING,
                            subject="photo",
                            record_id=photo.photo_id,
                            artifact=str(path),
                            detail=str(error),
                        )
                    )
                    removed_photo_paths.add(normalized)
                    continue
                files.append(FilePrecondition(path, photo_fingerprint))
                if photo_fingerprint is not None:
                    removals.append(TransactionRemoval(path, photo_fingerprint))
                removed_photo_paths.add(normalized)
    # Captures pin individual source contents. The coordinator validates the
    # complete set once after preparation, when issuing the reviewed transaction.
    resources = WriteResources(
        media=media,
        lyrics=lyrics,
        artwork=request.artwork,
        photos=request.photos,
        files=tuple(sources),
        file_inventory=tuple(inventory) if plan.requires_artwork_inventory else None,
        pending_playback_sidecars=False if plan.requires_sidecar_inventory else None,
        create_file_buffer=staging.new_buffer,
        reserved_artwork_paths=tuple(reserved_artwork),
        playlist_timestamp=Instant.now().timestamp(),
        sqlite_sources=tuple(sqlite_sources),
        genius_source=genius_source,
        video_metadata=video_metadata,
    )
    logger.debug(
        "Captured Library resources files=%d artwork_bytes=%d removals=%d",
        len(files),
        sum(len(source.data) for source in sources if isinstance(source.data, bytes)),
        len(removals),
    )
    return CapturedLibraryResources(
        resources,
        tuple(files),
        tuple(removals),
        tuple(media_writes),
        presentation_writes,
        (*lyric_issues, *artwork_issues, *photo_issues, *video_issues),
        tuple(discarded_track_media),
        genius_playlists=genius_playlists,
    )


def _artwork_source_path(value: str) -> DevicePath:
    """Validate an explicit retained source without deriving its format from its name."""
    path = DevicePath(value)
    if (
        not path.is_relative_to(_ARTWORK)
        or len(path.parts) <= len(_ARTWORK.parts)
        or path.name.startswith("._")
        or not path.name.casefold().endswith(".ithmb")
    ):
        raise ValueError(
            f"Retained artwork source is outside the supported namespace: {path}"
        )
    return path


def _removed_photo_path(representation: PhotoRepresentation) -> DevicePath:
    path = DevicePath(representation.relative_path)
    allowed_root = (
        _PHOTO_FULL_RESOLUTION
        if representation.kind is PhotoRepresentationKind.FULL_RESOLUTION
        else _PHOTO_THUMBNAILS
    )
    if len(path.parts) <= len(allowed_root.parts) or tuple(
        part.casefold() for part in path.parts[: len(allowed_root.parts)]
    ) != tuple(part.casefold() for part in allowed_root.parts):
        raise ValueError(
            f"Removed Photo representation is outside its allowed namespace: {path}"
        )
    if representation.kind is PhotoRepresentationKind.THUMBNAIL and not re.fullmatch(
        r"F[1-9][0-9]*_[1-9][0-9]*\.ithmb", path.name, re.IGNORECASE
    ):
        raise ValueError(
            f"Removed thumbnail does not use an expected iTHMB filename: {path}"
        )
    return path


def _capture_file_tags(
    session: FilesystemSession,
    request: LibraryPreparationRequest,
    plan: LibraryWritePlan,
    checkpoint: Callable[[], None],
    temporary_files: ExitStack,
    *,
    staging: ContentWorkspace,
    file_preconditions: list[FilePrecondition],
    progress: Callable[[WriteProgress], None],
) -> tuple[
    tuple[PreparedLyrics, ...], tuple[TransactionWrite, ...], tuple[WriteIssue, ...]
]:
    if plan.blocked or not plan.required_lyrics:
        return (), (), ()
    desired = {t.track_id: t for t in request.snapshot.tracks}
    original = {t.track_id: t for t in request.source.library.tracks}
    incoming = {m.media.track_id: m for m in request.media}
    owners_by_path: dict[str, set[int]] = {}
    for track in (*request.source.library.tracks, *request.snapshot.tracks):
        owners_by_path.setdefault(track.metadata.location.casefold(), set()).add(
            track.track_id
        )
    rockbox = {update.track_id: update for update in request.rockbox_media}
    if len(rockbox) != len(request.rockbox_media) or not rockbox.keys() <= set(
        plan.required_lyrics
    ):
        raise ValueError(
            "Rockbox tag updates must be unique and requested by the Library plan."
        )
    lyrics: list[PreparedLyrics] = []
    writes: list[TransactionWrite] = []
    issues: list[WriteIssue] = []
    covers: dict[int, ArtworkPixels] = {}
    dependencies = {file.path: file.fingerprint for file in file_preconditions}
    tagging = CountedProgress(
        progress, "resources.capture.tags", "Preparing media file tags.", unit="Tracks"
    )
    for identity in tagging.items(
        plan.required_lyrics,
        lambda key: desired[key].title or desired[key].metadata.location,
    ):
        checkpoint()
        track = desired[identity]
        path = DevicePath(track.metadata.location)
        if not path.is_relative_to(_MUSIC) or len(path.parts) <= len(_MUSIC.parts):
            raise ValueError(f"Lyrics media is outside iPod_Control/Music: {path}")
        if owners_by_path.get(str(path).casefold()) != {identity}:
            raise ValueError(
                f"Lyrics cannot change a media file shared by multiple Tracks: {path}"
            )
        selected = incoming.get(identity)
        expected = None
        remaining = staging.remaining_bytes
        source_name = (
            selected.display_path or str(selected.source)
            if selected is not None
            else str(path)
        )
        try:
            with ExitStack() as owned:
                workspace = owned.enter_context(media_workspace(checkpoint=checkpoint))
                if selected is not None:
                    captured = workspace.capture(
                        selected.source, expected=selected.fingerprint
                    )
                    private_source = captured.snapshot
                    before = selected.fingerprint
                else:
                    prior = original.get(identity)
                    if (
                        prior is None
                        or prior.metadata.location != track.metadata.location
                    ):
                        raise ValueError(
                            "Lyrics require captured media at the retained Track location."
                        )
                    private_source = workspace.output_path(".media")
                    copied = session.copy_to_host(
                        path, private_source, progress=lambda _copied: checkpoint()
                    )
                    expected = copied.source_fingerprint
                    before = expected
                update = rockbox.get(identity)
                artwork = update.artwork if update is not None else None
                if update is not None and update.artwork_read is not None:
                    if track.artwork_id not in covers:
                        read = update.artwork_read
                        cover_path = DevicePath(read.relative_path)
                        if (
                            not cover_path.is_relative_to(_ARTWORK)
                            or not 0 < read.length <= 32 * 1024 * 1024
                        ):
                            raise ValueError(
                                "The selected artwork declares an unsafe file range."
                            )
                        if cover_path not in dependencies:
                            fingerprint = session.fingerprint(cover_path)
                            dependencies[cover_path] = fingerprint
                            file_preconditions.append(
                                FilePrecondition(cover_path, fingerprint)
                            )
                        pixels = read.decode(
                            session.read_range(
                                cover_path, offset=read.offset, length=read.length
                            )
                        )
                        covers[track.artwork_id] = rockbox_artwork(
                            request.source.profile, pixels
                        )
                    artwork = covers[track.artwork_id]
                native_lyrics = request.source.profile.family == "iPod Classic"
                transform = _FileTagPreparation(
                    track,
                    str(path),
                    artwork,
                    full_metadata=update is not None,
                    preserve_artwork=update.preserve_artwork if update else False,
                    preserve_lyrics=(
                        update is not None
                        and identity not in request.lyrics_updates
                        and not track.metadata.lyrics
                    ),
                    native_lyrics=native_lyrics,
                )
                output = workspace.transform_stream(private_source, transform)
                track = transform.track
                content = FileContent.from_fingerprint(output.fingerprint)
                if content == FileContent.from_fingerprint(before):
                    # The original incoming write or retained device dependency
                    # already supplies these exact bytes. Release the private copy.
                    if expected is not None:
                        if path not in dependencies:
                            dependencies[path] = expected
                            file_preconditions.append(FilePrecondition(path, expected))
                        elif dependencies[path] != expected:
                            raise FilePreconditionError(
                                f"Track media changed during capture: {path}"
                            )
                elif content.size <= remaining:
                    payload = LocalHostFile.observe(output.snapshot).read_bytes(
                        max_bytes=remaining, checkpoint=checkpoint
                    )
                    retained = staging.store(payload)
                    writes.append(
                        TransactionWrite(
                            path, _transaction_source(retained), content, expected
                        )
                    )
                else:
                    writes.append(
                        TransactionWrite(path, output.snapshot, content, expected)
                    )
                    temporary_files.enter_context(owned.pop_all())
        except StorageError as error:
            raise StorageError(
                f'Could not prepare lyrics for "{source_name}" (iPod file: {path}): {error}'
            ) from error
        except (ValueError, OSError) as error:
            raise ValueError(
                f'Could not prepare lyrics for "{source_name}" (iPod file: {path}): {error}'
            ) from error
        lyrics.append(
            PreparedLyrics(
                identity,
                track.metadata.lyrics,
                FileDependency(str(path), content.size, content.sha256),
            )
        )
        if (
            native_lyrics
            and track.metadata.lyrics
            and track.media_kind in (MediaKind.PODCAST, MediaKind.AUDIOBOOK)
        ):
            issues.append(
                WriteIssue(
                    "lyrics.description_precedence",
                    "iPod Classic displays the description before embedded lyrics for podcasts and audiobooks. The full lyrics are retained in the media file.",
                    severity=IssueSeverity.WARNING,
                    record_id=identity,
                    field="lyrics",
                    artifact=str(path),
                )
            )
    return tuple(lyrics), tuple(writes), tuple(issues)


def transaction(
    session: FilesystemSession,
    captured: CapturedLibraryResources,
    prepared: PreparedLibrary,
    original_itunes: bytes,
    original_artwork: bytes | None,
    original_photos: bytes | None,
    *,
    primary_database: DevicePath = ITUNESDB,
    allow_unchanged: bool = False,
) -> StorageTransaction | None:
    """Compose Library changes; the caller validates the complete transaction."""
    before = {f.path: f.fingerprint for f in captured.files}
    writes: list[TransactionWrite] = list(captured.media_writes)
    removals = list(captured.removals)
    if captured.genius_playlists is not None:
        desired_pids = tuple(
            t.ipod.db_track_id for t in prepared.snapshot.tracks if t.ipod is not None
        )
        if len(desired_pids) != len(prepared.snapshot.tracks):
            raise ValueError("Prepared Genius Tracks lack persistent identities.")
        canonical_seeds = {
            p.playlist_id: p.genius_seed_persistent_id
            for p in prepared.snapshot.playlists
            if p.kind is PlaylistKind.GENIUS
        }
        for sidecar in captured.genius_playlists.sidecars:
            path = DevicePath(f"{_ITUNES}/{sidecar.name}")
            expected = before[path]
            if expected is None:
                raise ValueError(
                    "A saved Genius Playlist requires captured source bytes."
                )
            original_pids = captured.genius_playlists.original_persistent_ids
            output: bytes | None
            if desired_pids[: len(original_pids)] == original_pids:
                # Unchanged and append-only order requires no interpretation.
                output = sidecar.data
            else:
                saved = parse_genius_playlist(sidecar.data).playlist
                output = remap_genius_playlist(
                    sidecar.data,
                    original_pids,
                    desired_pids,
                    replacement_seed=(
                        canonical_seeds.get(saved.playlist_persistent_id)
                        if saved is not None
                        and saved.playlist_persistent_id is not None
                        else None
                    ),
                )
            if output is None:
                removals.append(TransactionRemoval(path, expected))
            elif output != sidecar.data:
                writes.append(
                    TransactionWrite(path, output, _content(output), expected)
                )
    for file in prepared.artwork_files:
        path = DevicePath(file.relative_path)
        if not path.is_relative_to(_ARTWORK) or not path.name.casefold().endswith(
            ".ithmb"
        ):
            raise ValueError(
                f"Prepared artwork is outside its allowed namespace: {path}"
            )
        writes.append(
            TransactionWrite(
                path,
                _transaction_source(file.data),
                _content(file.data),
                before.get(path),
            )
        )
    if prepared.artwork != original_artwork:
        if prepared.artwork is None:
            raise ValueError("A Library save cannot discard the retained ArtworkDB")
        writes.append(
            TransactionWrite(
                ARTWORKDB,
                prepared.artwork,
                _content(prepared.artwork),
                before[ARTWORKDB],
            )
        )
    if prepared.photos != original_photos:
        if prepared.photos is None:
            raise ValueError("A Library save cannot discard the retained PhotosDB")
        writes.append(
            TransactionWrite(
                PHOTOSDB,
                prepared.photos,
                _content(prepared.photos),
                before[PHOTOSDB],
            )
        )
    if prepared.itunes != original_itunes:
        writes.append(
            TransactionWrite(
                primary_database,
                prepared.itunes,
                _content(prepared.itunes),
                before[primary_database],
            )
        )
        if primary_database == ITUNESCDB:
            writes.append(
                TransactionWrite(ITUNESDB, b"", _content(b""), before[ITUNESDB])
            )
    if prepared.sqlite is not None:
        for artifact_name, data in prepared.sqlite.artifacts():
            path = sqlite_database_path(artifact_name)
            writes.append(TransactionWrite(path, data, _content(data), before[path]))
    if prepared.genius is not None or captured.resources.genius_source is not None:
        if primary_database != ITUNESDB or prepared.sqlite is not None:
            raise ValueError("Classic Genius data cannot accompany a SQLite Library.")
        if CLASSIC_GENIUS not in before:
            raise ValueError("Classic Genius data requires a captured precondition.")
        if prepared.genius != captured.resources.genius_source:
            if prepared.genius is None:
                raise ValueError("A Library save cannot discard retained Genius data.")
            writes.append(
                TransactionWrite(
                    CLASSIC_GENIUS,
                    prepared.genius,
                    _content(prepared.genius),
                    before[CLASSIC_GENIUS],
                )
            )
    # Names follow the Library's publication, with icons before their text references.
    writes.extend(captured.presentation_writes)
    if captured.genius_mix_write is not None:
        writes.append(captured.genius_mix_write)
    writes.extend(captured.phase_writes)
    changed = {w.path for w in writes} | {r.path for r in removals}
    if changed & {file.path for file in captured.discarded_track_media}:
        raise ValueError("A Track media file cannot be written and deleted together.")
    # Prepared dependencies are content assertions, never authority to open a new path.
    incoming_by_path = {write.path: write for write in captured.media_writes}
    for dependency in prepared.retained_files:
        path = DevicePath(dependency.relative_path)
        incoming = incoming_by_path.get(path)
        if incoming is not None:
            if (incoming.content.size, incoming.content.sha256) != (
                dependency.size,
                dependency.sha256,
            ):
                raise ValueError(
                    f"Prepared media differs from the captured transaction: {path}"
                )
            continue
        fingerprint = before.get(path)
        if fingerprint is None or (fingerprint.size, fingerprint.sha256) != (
            dependency.size,
            dependency.sha256,
        ):
            raise ValueError(f"Prepared dependency was not captured: {path}")
    if (
        allow_unchanged
        and not writes
        and not removals
        and not captured.discarded_track_media
    ):
        # Sync may establish an association without changing Library bytes. Keep
        # dependency verification, but never invent an empty Storage transaction.
        return None
    return StorageTransaction(
        tuple(writes),
        tuple(removals),
        tuple(f for f in captured.files if f.path not in changed),
        stage_one_at_a_time=bool(captured.media_writes),
        host_recovery=session.supports_host_transaction_recovery,
    )


def preparation_issues(
    captured: CapturedLibraryResources, prepared: PreparedLibrary | None
) -> tuple[WriteIssue, ...]:
    return captured.issues


def _content(data: FileContentData) -> FileContent:
    return FileContent(len(data), content_sha256(data))


def _transaction_source(data: FileContentData) -> bytes | HostPath:
    if isinstance(data, bytes):
        return data
    if isinstance(data, StagedContent):
        return data.path
    raise ValueError("Prepared content must belong to a Storage workspace.")


def describe(
    plan: StorageTransaction,
    discarded_track_media: tuple[DiscardedTrackMedia, ...] = (),
) -> tuple[LibraryFileChange, ...]:
    return (
        *(
            LibraryFileChange(str(w.path), "write", w.content.size, w.content.sha256)
            for w in plan.writes
        ),
        *(
            LibraryFileChange(str(r.path), "remove", r.expected.size, r.expected.sha256)
            for r in plan.removals
        ),
        *(
            LibraryFileChange(str(r.path), "delete", r.identity.size, None)
            for r in discarded_track_media
        ),
    )
