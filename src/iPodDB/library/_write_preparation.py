"""Atomic candidate preparation, resource checks, and independent reparse verification."""

from __future__ import annotations

import hashlib
import logging
from contextlib import suppress
from dataclasses import dataclass, fields, replace
from time import perf_counter
from typing import TYPE_CHECKING, cast

from iPodDB.ArtworkDB.parser.parse_ArtworkDB import parse_ArtworkDB
from iPodDB.ArtworkDB.parser.repair_ArtworkDB import repair_ArtworkDB
from iPodDB.ArtworkDB.shared.artwork_index import (
    EMPTY_ARTWORK_INDEX,
    build_artwork_index,
)
from iPodDB.ArtworkDB.shared.chunk_defs.mhba import MhbaHeader
from iPodDB.ArtworkDB.shared.chunk_defs.mhii import MhiiHeader as ArtworkImageHeader
from iPodDB.ArtworkDB.writer.write_ArtworkDB import write_ArtworkDB
from iPodDB.iTunesDB.cdb import (
    ITunesCDB,
    compress_iTunesCDB,
    decompress_iTunesCDB,
    is_iTunesCDB,
)
from iPodDB.iTunesDB.parser.parse_iTunesDB import parse_iTunesDB
from iPodDB.iTunesDB.shared.chunk_defs.mhit import MhitHeader
from iPodDB.iTunesDB.shared.chunk_defs.mhyp import MhypHeader
from iPodDB.iTunesDB.writer.signature import (
    extract_hash72_material,
    has_hash72_signature,
    sign_hash58,
    sign_hash72,
    sign_hashab,
    verify_hash58,
    verify_hash72,
    verify_hashab,
)
from iPodDB.iTunesDB.writer.write_iTunesDB import write_iTunesDB
from iPodDB.library._artwork_geometry import repair_geometry
from iPodDB.library._artwork_verification import verify_artwork
from iPodDB.library._artwork_writing import reconcile_artwork, validated_path
from iPodDB.library._classic_genius_mixes import (
    project_classic_mixes,
    reconcile_classic_mixes,
)
from iPodDB.library._genius_mix_artwork import reconcile_mix_artwork, verify_mix_artwork
from iPodDB.library._genius_writing import (
    bootstrap_classic_genius,
    mapped_update,
    prepare_classic_genius,
    reconcile_genius_tracks,
)
from iPodDB.library._group_verification import verify_browse_groups
from iPodDB.library._lyrics_resources import validate_lyrics
from iPodDB.library._photo_projection import project_photos
from iPodDB.library._photo_resources import validate_photos
from iPodDB.library._photo_writing import reconcile_photos
from iPodDB.library._playlist_projection import project_playlists
from iPodDB.library._playlist_verification import verify_playlists
from iPodDB.library._podcast_verification import verify_normalized_podcasts
from iPodDB.library._projection import link_artwork, project_tracks
from iPodDB.library._reconcile import reconcile
from iPodDB.library._sqlite_projection import project_sqlite_metadata
from iPodDB.library._track_verification import verify_native_tracks
from iPodDB.library._video_resources import validate_video_metadata
from iPodDB.library._write_logging import log_resources, log_result
from iPodDB.library._write_verification import retained_artwork, verify_relationships
from iPodDB.library.file_content import content_sha256
from iPodDB.library.models import LibrarySnapshot
from iPodDB.library.writing import (
    IssueSeverity,
    LibraryWritePlan,
    LibraryWriteResult,
    MediaContent,
    PreparedFile,
    PreparedLibrary,
    WriteChecksum,
    WriteIssue,
    WriteMeasurement,
    WritePhase,
    WriteResources,
    WriteTarget,
)
from iPodDB.PhotosDB.parser.parse_PhotosDB import parse_PhotosDB
from iPodDB.PhotosDB.parser.repair_PhotosDB import repair_PhotosDB
from iPodDB.PhotosDB.shared.chunk_defs.mhii import MhiiHeader as PhotoHeader
from iPodDB.PhotosDB.writer.write_PhotosDB import write_PhotosDB
from iPodDB.shared.errors import iPodDBWriteError
from iPodDB.SQLiteDB.database import build_sqlite_databases
from iPodDB.SQLiteDB.genius_projection import genius_mix_ids
from iPodDB.SQLiteDB.inputs import SQLiteSource

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Callable

    from iPodDB.ArtworkDB.shared.artwork_index import ArtworkIndex
    from iPodDB.ArtworkDB.shared.chunk_defs.mhfd import MhfdHeader
    from iPodDB.iTunesDB.shared.chunk_defs.mhbd import MhbdHeader
    from iPodDB.library._resolved_write import ResolvedWrite
    from iPodDB.library.database import IPodLibrary
    from iPodDB.library.photos import PhotoAlbum
    from iPodDB.library.writing import (
        FileDependency,
        IdentityMapping,
        LibraryDraft,
        PreparedLyrics,
        PreparedMedia,
        PreparedVideoMetadata,
    )
    from iPodDB.PhotosDB.shared.chunk_defs.mhfd import MhfdHeader as PhotosMhfdHeader
    from iPodDB.shared.chunk import ChunkHeader, DatabaseDocument, ParsedChunk
    from iPodDB.SQLiteDB.artifacts import SQLiteDatabaseSet


def _blocked(issues: list[WriteIssue]) -> bool:
    return any(i.severity is IssueSeverity.ERROR for i in issues)


def _finalize_itunes(
    logical: bytes,
    target: WriteTarget,
    framing: ITunesCDB | None = None,
    retained: bytes | None = None,
) -> bytes:
    if (
        not target.compressed_database
        and framing is not None
        and (framing.stream_trailing_data or framing.file_trailing_data)
    ):
        raise ValueError("Converting iTunesCDB framing would discard Unknown Data.")
    data = (
        compress_iTunesCDB(logical, framing=framing)
        if target.compressed_database
        else logical
    )
    if target.checksum is WriteChecksum.HASH58:
        retained_hash72: tuple[bytes, bytes] | None = None
        if retained is not None and has_hash72_signature(retained):
            with suppress(ValueError):
                retained_hash72 = extract_hash72_material(retained)
            if retained_hash72 is not None:
                iv, random_part = retained_hash72
                data = sign_hash72(data, iv, random_part, hashing_scheme=1)
        data = sign_hash58(data, target.firewire_guid)
        valid = verify_hash58(data, target.firewire_guid)
        if retained_hash72 is not None:
            iv, random_part = retained_hash72
            valid = valid and verify_hash72(data, iv, random_part, hashing_scheme=1)
    elif target.checksum is WriteChecksum.HASH72:
        material = target.hash72_material
        if material is None:
            raise ValueError("HASH72 output requires retained signing material")
        data = sign_hash72(data, material.iv, material.random_part, hashing_scheme=1)
        data = sign_hash58(data, target.firewire_guid)
        valid = verify_hash58(data, target.firewire_guid) and verify_hash72(
            data, material.iv, material.random_part, hashing_scheme=1
        )
    elif target.checksum is WriteChecksum.HASHAB:
        data = sign_hashab(data, target.firewire_guid)
        valid = verify_hashab(data, target.firewire_guid)
    elif target.checksum is WriteChecksum.NONE:
        valid = True
    else:
        raise ValueError(f"Unsupported checksum target: {target.checksum}")
    if not valid:
        raise ValueError("Prepared database signature failed verification.")
    return data


def _record_context(
    document: ParsedChunk[ChunkHeader], path: tuple[int, ...], artifact: str
) -> tuple[str, int | None]:
    context: tuple[str, int | None] = ("library", None)
    chunk = document
    for index in (*path, -1):
        header = chunk.header
        if artifact == "PhotosDB" and isinstance(header, PhotoHeader):
            context = ("photo", header.image_id)
        elif artifact == "PhotosDB" and isinstance(header, MhbaHeader):
            context = ("photo_album", header.album_id)
        elif isinstance(header, MhitHeader):
            context = ("track", header.track_id)
        elif isinstance(header, MhypHeader):
            context = ("playlist", header.playlist_id)
        elif isinstance(header, ArtworkImageHeader):
            context = ("artwork", header.image_id)
        if index < 0 or index >= len(chunk.children):
            break
        chunk = chunk.children[index]
    return context


class _ObserverError(Exception):
    def __init__(self, error: Exception) -> None:
        self.error = error


def prepare(
    source: IPodLibrary,
    document: DatabaseDocument[MhbdHeader],
    artwork: DatabaseDocument[MhfdHeader] | None,
    artwork_index: ArtworkIndex,
    photos: DatabaseDocument[PhotosMhfdHeader] | None,
    requested_plan: LibraryWritePlan,
    resources: WriteResources,
    *,
    resolve: Callable[[LibraryDraft, WriteTarget], ResolvedWrite],
    source_revision: str,
    cdb_framing: ITunesCDB | None = None,
    progress: Callable[[WritePhase], None] | None = None,
) -> LibraryWriteResult:
    measurements: list[WriteMeasurement] = []
    entered: WritePhase | None = None
    started = perf_counter()
    log_resources(source_revision, resources)

    def notify(phase: WritePhase) -> None:
        nonlocal entered, started
        now = perf_counter()
        if entered is not None:
            measurements.append(WriteMeasurement(entered, (now - started) * 1000))
        entered, started = phase, now
        logger.debug("Library stage entered source=%s phase=%s", source_revision, phase)
        if progress is not None:
            try:
                progress(phase)
            except Exception as error:
                # Caller cancellation/observer failures are not encoding errors.
                raise _ObserverError(error) from error

    try:
        result = _prepare(
            source,
            document,
            artwork,
            artwork_index,
            photos,
            requested_plan,
            resources,
            notify,
            resolve=resolve,
            source_revision=source_revision,
            cdb_framing=cdb_framing,
        )
        if entered is not None:
            measurements.append(
                WriteMeasurement(entered, (perf_counter() - started) * 1000)
            )
        result = replace(result, measurements=tuple(measurements))
        log_result(source_revision, result)
        return result
    except _ObserverError as error:
        logger.debug(
            "Library preparation interrupted source=%s phase=%s reason=%r",
            source_revision,
            entered,
            error.error,
        )
        raise error.error from None


def _prepare_sqlite(
    source: IPodLibrary,
    checked: LibrarySnapshot,
    checked_document: DatabaseDocument[MhbdHeader],
    plan: LibraryWritePlan,
    resources: WriteResources,
    mappings: tuple[IdentityMapping, ...],
) -> SQLiteDatabaseSet | None:
    """Project checked native state with the explicit supplemental-data invalidations."""
    if not plan.changes_sqlite:
        return None
    native_ids = {
        mapping.draft_id: mapping.output_id
        for mapping in mappings
        if mapping.subject == "track"
    }
    lyrics = {
        native_ids.get(item.track_id, item.track_id): item.lyrics
        for item in resources.lyrics
    }
    # Extras.itdb has a real lyrics table. Populate it only from verified media,
    # while keeping the binary Library Snapshot free of a fabricated text cache.
    checked = replace(
        checked,
        tracks=tuple(
            replace(
                track, metadata=replace(track.metadata, lyrics=lyrics[track.track_id])
            )
            if track.track_id in lyrics
            else track
            for track in checked.tracks
        ),
    )
    hash72_material = plan.target.hash72_material
    previous_tracks = {t.track_id: t for t in source.snapshot.tracks}
    replaced_pids = frozenset(
        t.ipod.db_track_id if t.ipod else t.track_id
        for t in checked.tracks
        if t.track_id in plan.draft.replace_media
    )
    cleared_lyrics = frozenset(
        t.ipod.db_track_id if t.ipod else t.track_id
        for t in checked.tracks
        if (old := previous_tracks.get(t.track_id)) is not None
        and (
            t.track_id in lyrics
            or old.metadata.lyrics != t.metadata.lyrics
            or old.metadata.has_lyrics != t.metadata.has_lyrics
        )
    )
    cleared_chapters = frozenset(
        t.ipod.db_track_id if t.ipod else t.track_id
        for t in checked.tracks
        if (old := previous_tracks.get(t.track_id)) is not None
        and old.metadata.chapters != t.metadata.chapters
    )
    return build_sqlite_databases(
        checked,
        database_id=checked_document.header.db_id,
        checksum=plan.target.sqlite_checksum,
        firewire_guid=plan.target.firewire_guid,
        hash72_iv=hash72_material.iv if hash72_material is not None else b"",
        hash72_random=hash72_material.random_part
        if hash72_material is not None
        else b"",
        postprocess_commands=plan.target.sqlite_postprocess_commands,
        native=project_sqlite_metadata(
            checked_document,
            checked,
            source.device_time,
            normalize_podcasts=plan.draft.normalize_podcasts,
        ),
        retained=resources.sqlite_sources,
        cleared_lyrics=cleared_lyrics | replaced_pids,
        cleared_chapters=cleared_chapters | replaced_pids,
        replaced_tracks=replaced_pids,
        genius_update=mapped_update(plan.draft.genius_update, mappings),
        video_metadata={
            next(
                (
                    m.output_id
                    for m in mappings
                    if m.subject == "track" and m.draft_id == item.track_id
                ),
                item.track_id,
            ): item.playback
            for item in resources.video_metadata
        },
    )


@dataclass(frozen=True, slots=True)
class _ResourceFacts:
    dependencies: tuple[FileDependency, ...]
    known_artwork: frozenset[int]


def _validate_resources(
    original: LibrarySnapshot,
    artwork: DatabaseDocument[MhfdHeader] | None,
    artwork_index: ArtworkIndex,
    resolved: ResolvedWrite,
    resources: WriteResources,
    issues: list[WriteIssue],
) -> _ResourceFacts:
    """Collect independent evidence errors and retain captured dependencies."""

    plan = resolved.plan
    media = {m.track_id: m for m in resources.media}
    lyrics = {item.track_id: item for item in resources.lyrics}
    issues.extend(validate_lyrics(plan, resources))
    issues.extend(validate_video_metadata(plan, resources))
    issues.extend(validate_photos(plan, resources, original.photos))
    assets = {a.artwork_id: a for a in resources.artwork}
    if len(media) != len(resources.media) or len(assets) != len(resources.artwork):
        issues.append(
            WriteIssue(
                "resources.duplicate_identity",
                "Prepared resources contain duplicate identities.",
            )
        )
    desired = resolved.desired
    tracks = {t.track_id: t for t in desired.tracks}
    deleted_owners = {
        t.ipod.db_track_id: t.track_id
        for t in original.tracks
        if t.ipod and t.track_id not in tracks
    }
    if artwork is not None:
        issues.extend(
            WriteIssue(
                "artwork.photo_music_dependency",
                "A retained photo album references this Track for slideshow music. Keep the Track until that photo relationship can be edited explicitly.",
                subject="track",
                record_id=deleted_owners[selection.chunk.header.db_track_id_ref],
                field="ipod.db_track_id",
                offset=selection.chunk.offset,
                artifact="ArtworkDB",
            )
            for selection in artwork.find_chunks(MhbaHeader)
            if selection.chunk.header.db_track_id_ref
            and selection.chunk.header.db_track_id_ref in deleted_owners
        )
    issues.extend(
        WriteIssue(
            "resources.unrequested_media",
            "Media facts were supplied for a Track without a media change.",
            subject="track",
            record_id=identity,
        )
        for identity in media
        if identity not in plan.required_media
    )
    inventory_paths = [
        f.relative_path.casefold() for f in resources.file_inventory or ()
    ]
    dependencies = {
        f.relative_path.casefold(): f for f in resources.file_inventory or ()
    }
    for asset in resources.photos:
        for photo_file in asset.files:
            key = photo_file.dependency.relative_path.casefold()
            if key in dependencies and dependencies[key] != photo_file.dependency:
                issues.append(
                    WriteIssue(
                        "resources.file_collision",
                        "Shared Photo files have conflicting captured content.",
                        subject="photo",
                        record_id=asset.photo.photo_id,
                    )
                )
            else:
                dependencies[key] = photo_file.dependency
    captured_media: tuple[
        PreparedMedia | PreparedLyrics | PreparedVideoMetadata, ...
    ] = (
        *resources.media,
        *resources.lyrics,
        *resources.video_metadata,
    )
    for prepared_media in captured_media:
        key = prepared_media.file.relative_path.casefold()
        existing = dependencies.get(key)
        if existing is not None and (
            existing.size != prepared_media.file.size
            or existing.sha256.lower() != prepared_media.file.sha256.lower()
        ):
            issues.append(
                WriteIssue(
                    "resources.conflicting_file",
                    "Captured identities disagree for the same media file. Refresh its prepared facts and inventory together.",
                    subject="track",
                    record_id=prepared_media.track_id,
                    detail=prepared_media.file.relative_path,
                )
            )
        else:
            dependencies.setdefault(key, prepared_media.file)
    source_paths = [f.dependency.relative_path.casefold() for f in resources.files]
    if len(set(inventory_paths)) != len(inventory_paths) or len(
        set(source_paths)
    ) != len(source_paths):
        issues.append(
            WriteIssue(
                "resources.file_collision",
                "Captured resource paths contain duplicate or case-insensitive file collisions.",
            )
        )
    for dependency in resources.file_inventory or ():
        try:
            validated_path(dependency.relative_path)
            if (
                dependency.size < 0
                or len(dependency.sha256) != 64
                or len(bytes.fromhex(dependency.sha256)) != 32
            ):
                raise ValueError(
                    "Captured files require a nonnegative size and SHA-256 fingerprint."
                )
        except ValueError as error:
            issues.append(
                WriteIssue(
                    "resources.invalid_inventory",
                    str(error),
                    detail=dependency.relative_path,
                )
            )
    if (
        plan.requires_sidecar_inventory
        and resources.pending_playback_sidecars is not False
    ):
        issues.append(
            WriteIssue(
                "resources.playback_sidecars",
                "This Library write requires a captured inventory with no pending positional playback sidecars. Preserve or reconcile them before preparing output.",
            )
        )
    for track_id in plan.required_media:
        item = media.get(track_id)
        if item is None:
            issues.append(
                WriteIssue(
                    "resources.missing_media",
                    "Supply prepared media facts and a captured file identity for this Track.",
                    subject="track",
                    record_id=track_id,
                )
            )
            continue
        track = tracks[track_id]
        try:
            validated_path(item.file.relative_path)
            if item.file.relative_path != track.metadata.location or item.file.size != (
                lyrics[track_id].file.size if track_id in lyrics else track.size_bytes
            ):
                raise ValueError(
                    "Prepared media identity does not match the Track location and size."
                )
            if (
                item.file.size <= 0
                or len(item.file.sha256) != 64
                or len(bytes.fromhex(item.file.sha256)) != 32
            ):
                raise ValueError(
                    "Prepared media requires a nonempty file and a SHA-256 fingerprint."
                )
            if not isinstance(cast("object", item.content), MediaContent):
                raise ValueError(
                    "Prepared media requires an explicit supported content kind."
                )
            if item.content is MediaContent.DOCUMENT:
                if track.length_ms != 0:
                    raise ValueError(
                        "Prepared documents require zero playback duration."
                    )
            elif track.length_ms <= 0:
                raise ValueError("Prepared audio/video requires a positive duration.")
            if item.content in (MediaContent.AUDIO, MediaContent.AUDIO_VIDEO):
                if track.metadata.sample_rate_hz <= 0:
                    raise ValueError("Prepared audio requires a positive sample rate.")
            elif any(
                (
                    track.metadata.sample_rate_hz,
                    track.metadata.sample_count,
                    track.metadata.pregap,
                    track.metadata.postgap,
                    track.metadata.gapless,
                    item.gapless_audio_payload_size,
                )
            ):
                raise ValueError(
                    "Prepared content without audio requires zero audio timing and gapless facts."
                )
        except ValueError as error:
            issues.append(
                WriteIssue(
                    "resources.invalid_media",
                    str(error),
                    subject="track",
                    record_id=track_id,
                )
            )
    known_artwork: set[int] = (
        set() if artwork is None else {item.image_id for item in artwork_index.items}
    )
    issues.extend(
        WriteIssue(
            "resources.artwork_identity",
            "Replacement pixels require a new artwork identity referenced by a changed Track.",
            subject="artwork",
            record_id=artwork_id,
        )
        for artwork_id in assets
        if artwork_id in known_artwork
        or artwork_id not in plan.required_artwork
        or artwork_id == 0
    )
    issues.extend(
        WriteIssue(
            "resources.missing_artwork",
            f"Supply RGB888 pixels for artwork {artwork_id}.",
            subject="artwork",
            record_id=artwork_id,
        )
        for artwork_id in plan.required_artwork
        if artwork_id not in known_artwork and artwork_id not in assets
    )
    for source_file in resources.files:
        try:
            validated_path(source_file.dependency.relative_path)
            if (
                len(source_file.data) != source_file.dependency.size
                or content_sha256(source_file.data) != source_file.dependency.sha256
            ):
                raise ValueError("Source bytes do not match the captured fingerprint.")
        except ValueError as error:
            issues.append(
                WriteIssue(
                    "resources.changed_file",
                    str(error),
                    detail=source_file.dependency.relative_path,
                )
            )
    return _ResourceFacts(tuple(dependencies.values()), frozenset(known_artwork))


def _verify_desired_snapshot(
    original: LibrarySnapshot,
    checked: LibrarySnapshot,
    resolved: ResolvedWrite,
    mappings: tuple[IdentityMapping, ...],
    art_mappings: tuple[IdentityMapping, ...],
    resources: WriteResources,
    *,
    had_artwork: bool,
    has_artwork: bool,
    checked_index: ArtworkIndex,
    issues: list[WriteIssue],
) -> None:
    """Compare the reparsed semantic result with the resolved desired values."""

    desired = resolved.desired
    lyrics = {item.track_id: item for item in resources.lyrics}
    identity_maps = {
        kind: {
            m.draft_id: m.output_id
            for m in mappings
            if m.subject == kind and m.track_id is None
        }
        for kind in ("track", "playlist", "artwork")
    }
    actual_tracks = {t.track_id: t for t in checked.tracks}
    track_artwork = {
        m.track_id: m.output_id for m in art_mappings if m.track_id is not None
    }
    original_tracks = {t.track_id: t for t in original.tracks}
    for wanted in desired.tracks:
        native_id = identity_maps["track"].get(wanted.track_id, wanted.track_id)
        actual = actual_tracks.get(native_id)
        if actual is None:
            issues.append(
                WriteIssue(
                    "verification.missing_track",
                    "Prepared output omitted a desired Track.",
                    phase="verification",
                    subject="track",
                    record_id=wanted.track_id,
                )
            )
            continue
        expected = replace(
            wanted,
            size_bytes=lyrics[wanted.track_id].file.size
            if wanted.track_id in lyrics
            else wanted.size_bytes,
            track_id=native_id,
            ipod=actual.ipod,
            artwork_id=track_artwork.get(
                wanted.track_id,
                identity_maps["artwork"].get(wanted.artwork_id, wanted.artwork_id),
            ),
        )
        # File-only text is verified by PreparedLyrics, not the binary database.
        metadata = replace(expected.metadata, lyrics="")
        prior = original_tracks.get(wanted.track_id)
        if (
            not had_artwork
            and has_artwork
            and prior is not None
            and prior.artwork_id
            and prior.artwork_id == wanted.artwork_id
            and checked_index.item_for_image_id(prior.artwork_id) is None
        ):
            # Attaching the first index resolves previously unverified IDs.
            # Keep the native field; an absent image remains unavailable.
            expected = replace(expected, artwork_id=0)
            issues.append(
                WriteIssue(
                    "artwork.unresolved_reference",
                    "This Track's retained artwork reference has no image in the new ArtworkDB and remains unavailable.",
                    severity=IssueSeverity.WARNING,
                    phase="verification",
                    subject="track",
                    record_id=wanted.track_id,
                    field="artwork_id",
                )
            )
        if prior is None or prior.artwork_id != wanted.artwork_id:
            artwork_item = checked_index.item_for_image_id(expected.artwork_id)
            metadata = replace(
                metadata,
                artwork_count=len(artwork_item.display_times)
                if artwork_item is not None
                else 0,
            )
        expected = replace(expected, metadata=metadata)
        if actual != expected:
            differing = ", ".join(
                f.name
                for f in fields(actual)
                if getattr(actual, f.name) != getattr(expected, f.name)
            )
            issues.append(
                WriteIssue(
                    "verification.track_mismatch",
                    "Prepared Track does not match the desired values.",
                    phase="verification",
                    subject="track",
                    record_id=wanted.track_id,
                    field=differing,
                )
            )
    if len(actual_tracks) != len(desired.tracks):
        issues.append(
            WriteIssue(
                "verification.track_count",
                "Prepared output has unexpected Track records.",
                phase="verification",
            )
        )
    actual_playlists = {p.playlist_id: p for p in checked.playlists}
    for wanted_playlist in desired.playlists:
        native_id = identity_maps["playlist"].get(
            wanted_playlist.playlist_id, wanted_playlist.playlist_id
        )
        actual_playlist = actual_playlists.get(native_id)
        expected_playlist = replace(
            wanted_playlist,
            playlist_id=native_id,
            parent_id=identity_maps["playlist"].get(
                wanted_playlist.parent_id, wanted_playlist.parent_id
            )
            if wanted_playlist.parent_id is not None
            else None,
        )
        expected_track_ids = tuple(
            identity_maps["track"].get(t, t) for t in wanted_playlist.track_ids
        )
        if (
            actual_playlist is None
            or replace(actual_playlist, entries=())
            != replace(expected_playlist, entries=())
            or actual_playlist.track_ids != expected_track_ids
        ):
            issues.append(
                WriteIssue(
                    "verification.playlist_mismatch",
                    "Prepared Playlist does not match its desired values or occurrences.",
                    phase="verification",
                    subject="playlist",
                    record_id=wanted_playlist.playlist_id,
                )
            )
    if (
        len(actual_playlists) != len(desired.playlists)
        or checked.device_name != desired.device_name
    ):
        issues.append(
            WriteIssue(
                "verification.library_mismatch",
                "Prepared Library does not match the desired Playlists or device name.",
                phase="verification",
            )
        )
    expected_photos = desired.photos
    if expected_photos is not None:
        source_albums = (
            {}
            if original.photos is None
            else {album.album_id: album for album in original.photos.albums}
        )
        expected_albums: list[PhotoAlbum] = []
        persistent_ids = dict(resolved.persistent_ids)
        for album in expected_photos.albums:
            source_album = source_albums.get(album.album_id)
            ipod = album.ipod
            if ipod is not None and (
                source_album is None
                or album.music_track_id != source_album.music_track_id
            ):
                ipod = replace(
                    ipod,
                    music_db_track_id=(
                        persistent_ids[album.music_track_id]
                        if album.music_track_id is not None
                        else 0
                    ),
                )
            expected_albums.append(
                replace(
                    album,
                    music_track_id=(
                        identity_maps["track"].get(
                            album.music_track_id,
                            album.music_track_id,
                        )
                        if album.music_track_id is not None
                        else None
                    ),
                    ipod=ipod,
                )
            )
        expected_photos = replace(
            expected_photos,
            albums=tuple(expected_albums),
        )
    if checked.photos != expected_photos:
        issues.append(
            WriteIssue(
                "verification.photos_mismatch",
                "Prepared Photos do not match the desired Photo Library.",
                phase="verification",
                subject="photos",
                artifact="PhotosDB",
            )
        )


def _prepare(
    source: IPodLibrary,
    document: DatabaseDocument[MhbdHeader],
    artwork: DatabaseDocument[MhfdHeader] | None,
    artwork_index: ArtworkIndex,
    photos: DatabaseDocument[PhotosMhfdHeader] | None,
    requested_plan: LibraryWritePlan,
    resources: WriteResources,
    notify: Callable[[WritePhase], None],
    *,
    resolve: Callable[[LibraryDraft, WriteTarget], ResolvedWrite],
    source_revision: str,
    cdb_framing: ITunesCDB | None,
) -> LibraryWriteResult:
    # Revalidate public immutable plans: callers cannot bypass validation by
    # constructing a plan or replacing its issues/requirements themselves.
    notify(WritePhase.VALIDATION)
    resolved = resolve(requested_plan.draft, requested_plan.target)
    plan = resolved.plan
    issues = list(plan.issues)
    # A blocked draft cannot prepare resources. Report its actionable errors
    # before diagnosing evidence the caller intentionally has not produced.
    if plan.blocked:
        return LibraryWriteResult(tuple(issues))
    notify(WritePhase.RESOURCES)
    resource_facts = _validate_resources(
        source.snapshot, artwork, artwork_index, resolved, resources, issues
    )
    desired, generated_podcasts = resolved.desired, resolved.generated_podcasts
    verified_lyrics = {item.track_id: item.lyrics for item in resources.lyrics}
    if verified_lyrics:
        desired = replace(
            desired,
            tracks=tuple(
                replace(
                    track,
                    metadata=replace(
                        track.metadata,
                        lyrics=verified_lyrics[track.track_id],
                        has_lyrics=plan.target.supports_lyrics
                        and bool(verified_lyrics[track.track_id]),
                    ),
                )
                if track.track_id in verified_lyrics
                else track
                for track in desired.tracks
            ),
        )
        resolved = replace(resolved, desired=desired)
    # An unchanged draft still validates supplied evidence. Returning retained
    # bytes needs no reconciliation or signing, even for unsupported signatures.
    if not plan.changes and not plan.changes_sqlite:
        if _blocked(issues):
            return LibraryWriteResult(tuple(issues))
        try:
            notify(WritePhase.SERIALIZATION)
            output = source.serialize()
        except iPodDBWriteError as error:
            return LibraryWriteResult(
                (
                    *issues,
                    WriteIssue(
                        error.code,
                        "The retained source could not be serialized losslessly.",
                        phase="serialization",
                        field=error.field,
                        detail=str(error),
                        chunk_path=error.chunk_path,
                        offset=error.offset,
                    ),
                )
            )
        return LibraryWriteResult(
            tuple(issues),
            PreparedLibrary(
                output.itunes,
                output.artwork,
                (),
                (),
                source.snapshot,
                (),
                plan.draft.source_revision,
                retained_artwork(artwork_index),
                photos=output.photos,
                genius=resources.genius_source
                if not plan.target.sqlite_database
                else None,
            ),
        )
    expected_schemes = {
        WriteChecksum.NONE: (0,),
        WriteChecksum.HASH58: (0, 1),
        WriteChecksum.HASH72: (0, 1, 2),
        WriteChecksum.HASHAB: (0, 3, 4),
    }
    if (
        plan.changes_itunes
        and document.header.hashing_scheme not in expected_schemes[plan.target.checksum]
    ):
        logger.warning(
            "Ignoring source iTunesDB hashing scheme %d; using write target checksum %s",
            document.header.hashing_scheme,
            plan.target.checksum.value,
        )
    if _blocked(issues):
        return LibraryWriteResult(tuple(issues))
    phase = "reconciliation"
    artifact = "iTunesDB"
    binary_document: ParsedChunk[ChunkHeader] = document
    mappings: tuple[IdentityMapping, ...] = ()
    try:
        notify(WritePhase.RECONCILIATION)
        candidate = document
        candidate_artwork = artwork
        artwork_files: tuple[PreparedFile, ...] = ()
        art_mappings: tuple[IdentityMapping, ...] = ()
        if plan.changes_itunes:
            candidate, mappings = reconcile(
                document,
                resolved,
                resources,
                issues,
                source.device_time,
            )
            if _blocked(issues):
                return LibraryWriteResult(tuple(issues))
            phase = "artwork"
            notify(WritePhase.ARTWORK)
            (
                candidate,
                candidate_artwork,
                artwork_files,
                art_mappings,
            ) = reconcile_artwork(
                candidate,
                artwork,
                resolved,
                mappings,
                plan.target,
                resources,
            )
            mappings = (*mappings, *art_mappings)
        genius_update = mapped_update(plan.draft.genius_update, mappings)
        replaced_ids = frozenset(
            next(
                (
                    m.output_id
                    for m in mappings
                    if m.subject == "track" and m.draft_id == identity
                ),
                identity,
            )
            for identity in plan.draft.replace_media
        )
        candidate = reconcile_genius_tracks(candidate, genius_update, replaced_ids)
        genius_cuid = None
        classic_mix_changes: frozenset[int] = frozenset()
        if not plan.target.sqlite_database:
            candidate, genius_cuid = bootstrap_classic_genius(
                candidate, genius_update, plan.draft.source_revision
            )
            candidate, classic_mix_changes = reconcile_classic_mixes(
                document,
                candidate,
                genius_update,
                replaced_ids,
                authoring=plan.target.classic_genius_mixes,
            )
        candidate_photos = photos
        if plan.changes_photos:
            if resolved.desired.photos is None:
                raise ValueError(
                    "Photo edits require one retained and projected Photo Database."
                )
            candidate_photos = reconcile_photos(
                photos,
                source.snapshot.photos,
                resolved.desired.photos,
                dict(resolved.persistent_ids),
                plan.target,
                source.device_time,
            )
        phase = "serialization"
        notify(WritePhase.SERIALIZATION)
        if plan.changes_itunes and plan.target.checksum is WriteChecksum.NONE:
            # The selected device's write policy owns the output scheme. Keep
            # retained signature bytes as Unknown Data on unsigned targets.
            candidate = replace(
                candidate, header=replace(candidate.header, hashing_scheme=0)
            )
        binary_document = candidate
        logical_itunes = write_iTunesDB(candidate)
        retained_output = source.serialize()
        if plan.changes_itunes and plan.target.checksum is not WriteChecksum.NONE:
            phase = "signing"
            artifact = "iTunesCDB" if plan.target.compressed_database else "iTunesDB"
            notify(WritePhase.SIGNING)
        itunes = (
            _finalize_itunes(
                logical_itunes, plan.target, cdb_framing, retained_output.itunes
            )
            if plan.changes_itunes
            else retained_output.itunes
        )
        artwork_bytes = None
        if candidate_artwork is not None:
            artifact = "ArtworkDB"
            binary_document = candidate_artwork
            artwork_bytes = write_ArtworkDB(candidate_artwork)
        photos_bytes = None
        if candidate_photos is not None:
            artifact = "PhotosDB"
            binary_document = candidate_photos
            photos_bytes = write_PhotosDB(candidate_photos)
        if (
            len(itunes) > plan.target.max_database_bytes
            or (
                artwork_bytes is not None
                and len(artwork_bytes) > plan.target.max_database_bytes
            )
            or (
                photos_bytes is not None
                and len(photos_bytes) > plan.target.max_database_bytes
            )
        ):
            limit_mb = plan.target.max_database_bytes / (1024 * 1024)
            raise ValueError(
                f"Your iPod's hardware can only support up to {limit_mb:g} MB "
                "in its database. Reduce the library size before saving again."
            )
        phase = "verification"
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "Library candidate source=%s iTunesDB_bytes=%d iTunesDB_sha256=%s ArtworkDB_bytes=%s ArtworkDB_sha256=%s PhotosDB_bytes=%s PhotosDB_sha256=%s artwork_files=%d checksum=%s",
                source_revision,
                len(itunes),
                hashlib.sha256(itunes).hexdigest(),
                None if artwork_bytes is None else len(artwork_bytes),
                None
                if artwork_bytes is None
                else hashlib.sha256(artwork_bytes).hexdigest(),
                None if photos_bytes is None else len(photos_bytes),
                None
                if photos_bytes is None
                else hashlib.sha256(photos_bytes).hexdigest(),
                len(artwork_files),
                plan.target.checksum,
            )
        notify(WritePhase.VERIFICATION)
        checked_logical_bytes = (
            decompress_iTunesCDB(itunes).logical_bytes
            if is_iTunesCDB(itunes)
            else itunes
        )
        checked_document = parse_iTunesDB(checked_logical_bytes)
        if classic_mix_changes:
            expected_mixes = project_classic_mixes(candidate)
            checked_mixes = project_classic_mixes(checked_document)
            if expected_mixes.issues or checked_mixes != expected_mixes:
                raise ValueError(
                    "Prepared Classic Genius Mix records failed verification"
                )
        checked_artwork = (
            parse_ArtworkDB(artwork_bytes) if artwork_bytes is not None else None
        )
        checked_photos = (
            parse_PhotosDB(photos_bytes) if photos_bytes is not None else None
        )
        checked_index = (
            build_artwork_index(checked_artwork)
            if checked_artwork is not None
            else EMPTY_ARTWORK_INDEX
        )
        checked_tracks = project_tracks(checked_document, source.device_time)
        if checked_artwork is not None:
            checked_tracks = link_artwork(checked_tracks, checked_index)
        checked_playlists, checked_name = project_playlists(
            checked_document,
            frozenset(t.track_id for t in checked_tracks),
            source.device_time,
        )
        checked_photo_library = (
            project_photos(
                checked_photos,
                {
                    track.ipod.db_track_id: track.track_id
                    for track in checked_tracks
                    if track.ipod is not None and track.ipod.db_track_id
                },
                source.device_time,
            )
            if checked_photos is not None
            else None
        )
        checked = LibrarySnapshot(
            checked_tracks,
            checked_playlists,
            checked_name,
            checked_photo_library,
        )
        # The selection is companion-file intent, never inferred from MHYP +0x52.
        phase_ids = {
            mapping.output_id
            for mapping in mappings
            if mapping.subject == "playlist"
            and any(
                p.is_phase and p.playlist_id == mapping.draft_id
                for p in desired.playlists
            )
        } | {
            p.playlist_id for p in desired.playlists if p.is_phase and p.playlist_id > 0
        }
        checked = replace(
            checked,
            playlists=tuple(
                replace(p, is_phase=p.playlist_id in phase_ids)
                for p in checked.playlists
            ),
        )
        checked_logical = write_iTunesDB(checked_document)
        if (
            (
                _finalize_itunes(
                    checked_logical, plan.target, cdb_framing, retained_output.itunes
                )
                if plan.changes_itunes
                else retained_output.itunes
            )
            != itunes
            or (
                write_ArtworkDB(checked_artwork)
                if checked_artwork is not None
                else None
            )
            != artwork_bytes
            or (write_PhotosDB(checked_photos) if checked_photos is not None else None)
            != photos_bytes
        ):
            raise ValueError("Prepared databases failed lossless reparse verification.")
        original_bytes = retained_output
        original_logical = write_iTunesDB(document)
        issues.extend(
            verify_native_tracks(
                document,
                checked_document,
                source.snapshot,
                desired,
                mappings,
                resources,
                source.device_time,
                database_version=plan.target.database_version,
                artwork_tracks=resolved.artwork_tracks,
                normalize_podcasts=plan.draft.normalize_podcasts,
                genius_update=plan.draft.genius_update,
                replaced_tracks=plan.draft.replace_media,
                playback_dates=resolved.playback_dates,
            )
        )
        issues.extend(
            verify_browse_groups(
                document,
                checked_document,
                source.snapshot,
                desired,
                mappings,
                database_version=plan.target.database_version,
                normalize_podcasts=plan.draft.normalize_podcasts,
            )
        )
        expected_retained_artwork = (
            repair_ArtworkDB(original_bytes.artwork).data
            if source.artwork_repairs and original_bytes.artwork is not None
            else original_bytes.artwork
        )
        if plan.draft.normalize_podcasts:
            issues.extend(
                verify_normalized_podcasts(
                    document, checked_document, sqlite=plan.target.sqlite_database
                )
            )
        if (
            not resolved.artwork_tracks
            and not resolved.deleted_tracks
            and not plan.draft.genius_mix_artwork
            and (artwork_bytes != expected_retained_artwork or artwork_files)
        ):
            issues.append(
                WriteIssue(
                    "verification.unrequested_artwork",
                    "Prepared output changed artwork without an artwork selection or ownership change.",
                    phase="verification",
                    artifact="ArtworkDB",
                )
            )
        expected_retained_photos = (
            repair_PhotosDB(original_bytes.photos).data
            if source.photos_repairs and original_bytes.photos is not None
            else original_bytes.photos
        )
        if not plan.changes_photos and photos_bytes != expected_retained_photos:
            issues.append(
                WriteIssue(
                    "verification.unrequested_photos",
                    "Prepared output changed PhotosDB without a Photo edit.",
                    phase="verification",
                    subject="photos",
                    artifact="PhotosDB",
                )
            )
        issues.extend(
            verify_playlists(
                document,
                checked_document,
                source.snapshot,
                desired,
                mappings,
                original_logical,
                checked_logical,
                generated_podcasts,
                source.device_time,
                rebuild_album_indexes=plan.draft.rebuild_album_indexes,
                podcast_playlists=resolved.podcast_playlists,
                playlist_timestamp=resources.playlist_timestamp,
                normalize_podcasts=plan.draft.normalize_podcasts
                and not plan.target.sqlite_database,
                sqlite=plan.target.sqlite_database,
                refreshed_smart_playlists=resolved.refreshed_smart_playlists,
                classic_mix_changes=classic_mix_changes,
            )
        )
        if _blocked(issues):
            return LibraryWriteResult(tuple(issues))
        sqlite = _prepare_sqlite(
            source, checked, checked_document, plan, resources, mappings
        )
        sqlite_mix_ids = None
        if plan.target.sqlite_database and plan.draft.genius_mix_artwork:
            sqlite_mix_ids = (
                genius_mix_ids(resources.sqlite_sources, None),
                genius_mix_ids(
                    (SQLiteSource("Library.itdb", sqlite.library),)
                    if sqlite is not None
                    else resources.sqlite_sources,
                    None,
                ),
            )
        candidate_artwork, artwork_files, mix_artwork_ids = reconcile_mix_artwork(
            document,
            checked_document,
            checked_artwork,
            plan.draft.genius_mix_artwork,
            plan.target,
            resources,
            artwork_files,
            sqlite_mix_ids=sqlite_mix_ids,
        )
        if plan.draft.genius_mix_artwork and candidate_artwork is not None:
            artwork_bytes = write_ArtworkDB(candidate_artwork)
            if len(artwork_bytes) > plan.target.max_database_bytes:
                raise ValueError("Mix artwork exceeds the database size limit")
            checked_artwork = parse_ArtworkDB(artwork_bytes)
            if write_ArtworkDB(checked_artwork) != artwork_bytes:
                raise ValueError("Mix ArtworkDB round trip changed bytes")
            checked_index = build_artwork_index(checked_artwork)
        verify_relationships(
            document,
            checked_document,
            original_logical,
            checked_logical,
            artwork,
            checked_artwork,
            original_bytes.artwork,
            artwork_bytes,
            artwork_index,
            checked_index,
            artwork_files,
            resources,
            {m.output_id for m in art_mappings}
            | mix_artwork_ids
            | {i for i in plan.required_artwork if i in resource_facts.known_artwork},
            genius_cuid=genius_cuid,
        )
        verify_artwork(
            artwork,
            checked_artwork,
            checked_document,
            document,
            resolved,
            mappings,
            resources,
            artwork_files,
            original_bytes.artwork,
            artwork_bytes,
        )
        verify_mix_artwork(
            checked_document,
            checked_artwork,
            plan.draft.genius_mix_artwork,
            resources,
            artwork_files,
            plan.target.genius_mix_artwork_format,
            sqlite_mix_ids=sqlite_mix_ids[1] if sqlite_mix_ids is not None else None,
        )
        _verify_desired_snapshot(
            source.snapshot,
            checked,
            resolved,
            mappings,
            art_mappings,
            resources,
            had_artwork=artwork is not None,
            has_artwork=checked_artwork is not None,
            checked_index=checked_index,
            issues=issues,
        )
        if _blocked(issues):
            return LibraryWriteResult(tuple(issues))
        genius = (
            None
            if plan.target.sqlite_database
            else prepare_classic_genius(
                source.snapshot, checked, resources.genius_source, genius_update
            )
        )
        if genius_update is not None and genius_update.data is not None:
            expected_genius = {t.track_id: t.genius_id for t in genius_update.tracks}
            if any(
                t.ipod is None or t.ipod.genius_id != expected_genius.get(t.track_id, 0)
                for t in checked.tracks
            ):
                raise ValueError("Prepared MHIT Genius identities failed verification")
        if plan.repair_artwork_geometry:
            phase = "artwork"
            artwork_bytes, artwork_files, geometry_issues = repair_geometry(
                artwork_bytes, artwork_files, plan.target, resources
            )
            issues.extend(geometry_issues)
            if artwork_bytes is not None:
                checked_index = build_artwork_index(parse_ArtworkDB(artwork_bytes))
        return LibraryWriteResult(
            tuple(issues),
            PreparedLibrary(
                itunes,
                artwork_bytes,
                artwork_files,
                resource_facts.dependencies,
                checked,
                mappings,
                plan.draft.source_revision,
                retained_artwork(checked_index),
                photos=photos_bytes,
                sqlite=sqlite,
                genius=genius,
                itunes_document=checked_document,
            ),
        )
    except iPodDBWriteError as error:
        subject, record_id = _record_context(
            binary_document, error.chunk_path, artifact
        )
        record_id = next(
            (
                mapping.draft_id
                for mapping in mappings
                if mapping.subject == subject and mapping.output_id == record_id
            ),
            record_id,
        )
        issues.append(
            WriteIssue(
                error.code,
                "A database field or structure cannot be encoded without data loss.",
                phase=phase,
                subject=subject,
                record_id=record_id,
                field=error.field,
                detail=str(error),
                chunk_path=error.chunk_path,
                offset=error.offset,
                artifact=artifact,
            )
        )
    except (ValueError, OverflowError, RecursionError) as error:
        issues.append(
            WriteIssue(
                "verification.failed"
                if phase == "verification"
                else "preparation.cannot_encode",
                str(error),
                phase=phase,
            )
        )
    return LibraryWriteResult(tuple(issues))
