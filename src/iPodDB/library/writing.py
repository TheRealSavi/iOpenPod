"""Immutable inputs and results for pure, source-bound Library preparation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from iPodDB.iTunesDB.shared.chunk_defs.mhbd import MhbdHeader
    from iPodDB.library.artwork import ArtworkPixels, CoverFormat
    from iPodDB.library.file_content import ContentBuffer, FileContentData
    from iPodDB.library.genius import GeniusUpdate
    from iPodDB.library.models import LibrarySnapshot
    from iPodDB.library.photos import Photo, PhotoThumbnailFormat
    from iPodDB.library.signing import Hash72Material
    from iPodDB.library.sqlite import SQLiteDatabaseSet, SQLiteSource
    from iPodDB.library.video import VideoPlaybackMetadata
    from iPodDB.shared.chunk import DatabaseDocument


class IssueSeverity(StrEnum):
    INFO = "info"
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class WriteIssue:
    code: str
    message: str
    severity: IssueSeverity = IssueSeverity.ERROR
    phase: str = "validation"
    subject: str = "library"
    record_id: int | None = None
    field: str = ""
    detail: str = ""
    chunk_path: tuple[int, ...] = ()
    offset: int | None = None
    artifact: str = ""


class WriteChecksum(StrEnum):
    NONE = "none"
    HASH58 = "hash58"
    HASH72 = "hash72"
    HASHAB = "hashab"


class WritePhase(StrEnum):
    """Pure preparation checkpoints. Entry does not imply successful completion."""

    VALIDATION = "validation"
    RESOURCES = "resources"
    RECONCILIATION = "reconciliation"
    ARTWORK = "artwork"
    SERIALIZATION = "serialization"
    SIGNING = "signing"
    VERIFICATION = "verification"


@dataclass(frozen=True, slots=True)
class WriteTarget:
    """Capabilities for these artifacts; supplied by the application, never inferred."""

    checksum: WriteChecksum = WriteChecksum.NONE
    # Selected Device Profile capability, not the retained MHBD version.
    database_version: int | None = field(default=None, kw_only=True)
    firewire_guid: bytes = b""
    max_database_bytes: int = 256 * 1024 * 1024
    compressed_database: bool = False
    sqlite_database: bool = False
    classic_genius_mixes: bool = field(default=False, kw_only=True)
    genius_mix_artwork_format: CoverFormat | None = field(default=None, kw_only=True)
    sqlite_checksum: WriteChecksum = WriteChecksum.NONE
    hash72_material: Hash72Material | None = None
    sqlite_postprocess_commands: tuple[str, ...] = ()
    cover_formats: tuple[CoverFormat, ...] = ()
    chapter_formats: tuple[CoverFormat, ...] = field(default=(), kw_only=True)
    max_artwork_file_bytes: int = 256 * 1024 * 1024
    # The meaning of this root field is not established across all models.
    # The application supplies the identified Device Profile's creation policy.
    # Retained ArtworkDB root values are never replaced with this seed.
    artwork_root_value: int | None = None
    # Creation policy shared by ArtworkDB/PhotosDB; never removes retained data.
    include_auxiliary_image_records: bool = field(default=True, kw_only=True)
    artwork_checksum: WriteChecksum = WriteChecksum.NONE
    supports_sparse_artwork: bool = True
    supports_lyrics: bool = field(default=True, kw_only=True)
    photo_formats: tuple[PhotoThumbnailFormat, ...] = ()
    photos_root_value: int | None = None
    max_photo_file_bytes: int = 256_000_000


@dataclass(frozen=True, slots=True)
class LibraryDraft:
    """Complete desired state; omitted source records require explicit deletion intent."""

    source_revision: str
    snapshot: LibrarySnapshot
    delete_omissions: bool = field(default=False, kw_only=True)
    # Existing Track identities whose file content is explicitly being replaced,
    # even if every projected value is unchanged. Resources alone are not intent.
    replace_media: tuple[int, ...] = field(default=(), kw_only=True)
    replace_photos: tuple[int, ...] = field(default=(), kw_only=True)
    # Incoming or retained files whose tags will be finalized. Require lyrics/file
    # evidence even when the text itself is unchanged, to derive the final size.
    retag_tracks: tuple[int, ...] = field(default=(), kw_only=True)
    # Explicit file-only lyrics edits, including clearing text not loaded in DB.
    lyrics_updates: tuple[int, ...] = field(default=(), kw_only=True)
    # Explicit firmware-projection refresh; retained binary artifacts stay
    # byte-exact when the desired Library itself is unchanged.
    regenerate_sqlite: bool = field(default=False, kw_only=True)
    # Explicit repair of retained type-4 browse indexes and their jump tables.
    rebuild_album_indexes: bool = field(default=False, kw_only=True)
    repair_podcast_links: bool = field(default=False, kw_only=True)
    # Explicit Sync authoring policy; ordinary no-op preparation stays lossless.
    normalize_podcasts: bool = field(default=False, kw_only=True)
    # Memberships already evaluated by the caller; reconcile all native copies,
    # including a stale counterpart when the canonical copy is already current.
    refresh_smart_playlists: tuple[int, ...] = field(default=(), kw_only=True)
    # Complete native graph/assignment/Mix replacement; None preserves state.
    genius_update: GeniusUpdate | None = field(default=None, kw_only=True)
    genius_mix_artwork: tuple[GeniusMixArtwork, ...] = field(default=(), kw_only=True)


@dataclass(frozen=True, slots=True)
class LibraryChange:
    subject: str
    record_id: int | None
    action: str
    name: str
    fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WriteEffect:
    """A generated consequence, tied to requested changes by their plan indexes."""

    code: str
    subject: str
    record_id: int | None
    reason: str
    causes: tuple[int, ...]
    fields: tuple[str, ...] = ()
    dataset: int | None = None


@dataclass(frozen=True, slots=True)
class LibraryResolution:
    """Observable resolved intent, never a second editable submission format.

    Native allocation and resource-dependent values are described by effects;
    their exact output identities and bytes arrive in the Prepared Library.
    """

    snapshot: LibrarySnapshot
    generated_changes: tuple[LibraryChange, ...]
    effects: tuple[WriteEffect, ...]
    preservation: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FileDependency:
    relative_path: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class SourceFile:
    """Captured content whose backing storage remains owned by the caller."""

    dependency: FileDependency
    data: FileContentData


class MediaContent(StrEnum):
    """Caller-observed content, independent of a Track's Library classification."""

    AUDIO = "audio"
    VIDEO = "video"
    AUDIO_VIDEO = "audio_video"
    DOCUMENT = "document"


@dataclass(frozen=True, slots=True)
class PreparedMedia:
    """Validated media facts from a caller-owned import/inspection workflow.

    The desired Track supplies semantic duration, size, bitrate, sample rate and
    gapless facts. This record supplies native codec facts and a captured file
    identity; neither implies that a file has been copied to the iPod.
    When PreparedLyrics is also supplied, its final file size supersedes the
    draft's pre-tagging size and both resources identify the same final bytes.
    Content describes the timed streams (excluding embedded cover images), or a
    document. The default retains the existing audio-input contract.
    """

    track_id: int
    file: FileDependency
    filetype: int
    mp3_flag: int
    audio_format_flag: int
    mpeg_audio_type: int
    gapless_audio_payload_size: int
    content: MediaContent = field(default=MediaContent.AUDIO, kw_only=True)


@dataclass(frozen=True, slots=True)
class ArtworkAsset:
    """Refresh the ordinary zero-time cover, preserving retained later groups."""

    artwork_id: int
    pixels: ArtworkPixels


@dataclass(frozen=True, slots=True)
class GeniusMixArtwork:
    """Explicit Mix-owned cover pixels, or removal of its reverse image link."""

    mix_id: int
    pixels: ArtworkPixels | None


@dataclass(frozen=True, slots=True)
class ArtworkGroupReference:
    """An exact retained ArtworkDB group, without loading or re-encoding pixels."""

    artwork_id: int
    display_time_ms: int

    def __post_init__(self) -> None:
        if self.artwork_id <= 0:
            raise ValueError("An artwork group reference requires a retained image ID")
        _validate_display_time(self.display_time_ms)


@dataclass(frozen=True, slots=True)
class TimedArtworkFrame:
    """One authored display time and either new pixels or a retained group."""

    display_time_ms: int
    source: ArtworkPixels | ArtworkGroupReference

    def __post_init__(self) -> None:
        _validate_display_time(self.display_time_ms)
        special = self.display_time_ms == 0xFFFFFFFF or (
            isinstance(self.source, ArtworkGroupReference)
            and self.source.display_time_ms == 0xFFFFFFFF
        )
        if special and not (
            isinstance(self.source, ArtworkGroupReference)
            and self.display_time_ms == self.source.display_time_ms == 0xFFFFFFFF
        ):
            raise ValueError("The special artwork time can only be retained unchanged")


@dataclass(frozen=True, slots=True)
class TimedArtworkAsset:
    """A complete desired sequence; preparation writes groups in ascending time."""

    artwork_id: int
    frames: tuple[TimedArtworkFrame, ...]

    def __post_init__(self) -> None:
        times = tuple(frame.display_time_ms for frame in self.frames)
        if 0 not in times or len(times) != len(set(times)):
            raise ValueError(
                "Timed artwork requires unique times and a zero-time cover"
            )


def _validate_display_time(value: object) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= 0xFFFFFFFF
    ):
        raise ValueError(
            "Artwork display time must be an unsigned 32-bit millisecond value"
        )


@dataclass(frozen=True, slots=True)
class PreparedPhoto:
    """A complete Photo with originals and possibly shared thumbnail files.

    Prefix dependencies authorize extension of captured shards. Their complete
    bytes must remain unchanged at the start of the corresponding output.
    """

    photo: Photo
    files: tuple[SourceFile, ...]
    file_prefixes: tuple[FileDependency, ...] = field(default=(), kw_only=True)


@dataclass(frozen=True, slots=True)
class PreparedLyrics:
    """Caller-verified embedded lyrics and the resulting media file identity.

    Tagging changes the file size, but retains the encoded media and codec facts.
    An explicit retag_tracks request also uses this evidence with unchanged text.
    The application owns reading, transforming, verifying and publishing the file.
    """

    track_id: int
    lyrics: str
    file: FileDependency


@dataclass(frozen=True, slots=True)
class PreparedVideoMetadata:
    """Observed descriptors bound to the exact final file, including retained media."""

    track_id: int
    file: FileDependency
    playback: VideoPlaybackMetadata


@dataclass(frozen=True, slots=True)
class WriteResources:
    """Evidence and optional caller-owned buffers for complete prepared outputs.

    A buffer factory lets callers bound retained memory using private storage.
    The caller keeps returned content readable until verification and publication
    finish. Omitting the factory uses ordinary in-memory bytes.
    """

    media: tuple[PreparedMedia, ...] = ()
    artwork: tuple[ArtworkAsset | TimedArtworkAsset, ...] = ()
    files: tuple[SourceFile, ...] = ()
    file_inventory: tuple[FileDependency, ...] | None = None
    # False means no unhandled positional sidecars remain: the caller captured
    # their absence or bound preservation/remapping/consumption to the transaction.
    # None means the caller has not checked.
    pending_playback_sidecars: bool | None = None
    lyrics: tuple[PreparedLyrics, ...] = field(default=(), kw_only=True)
    photos: tuple[PreparedPhoto, ...] = field(default=(), kw_only=True)
    create_file_buffer: Callable[[], ContentBuffer] | None = field(
        default=None, kw_only=True, repr=False, compare=False
    )
    # Observed paths unavailable for capture. These reserve names only and
    # supply neither file-content evidence nor overwrite authority.
    reserved_artwork_paths: tuple[str, ...] = field(default=(), kw_only=True)
    # Caller-captured UTC Unix seconds for affected Podcast playlist dates.
    # Zero supplies no clock evidence; iPodDB never reads the Host clock.
    playlist_timestamp: int = field(default=0, kw_only=True)
    sqlite_sources: tuple[SQLiteSource, ...] = field(default=(), kw_only=True)
    # Classic root Extras.itdb; late devices use the complete SQLite sources.
    genius_source: bytes | None = field(default=None, kw_only=True)
    video_metadata: tuple[PreparedVideoMetadata, ...] = field(default=(), kw_only=True)


@dataclass(frozen=True, slots=True)
class LibraryWritePlan:
    draft: LibraryDraft
    target: WriteTarget
    changes: tuple[LibraryChange, ...]
    issues: tuple[WriteIssue, ...]
    required_media: tuple[int, ...] = ()
    required_artwork: tuple[int, ...] = ()
    requires_artwork_inventory: bool = False
    requires_sidecar_inventory: bool = False
    resolution: LibraryResolution | None = field(default=None, kw_only=True)
    required_lyrics: tuple[int, ...] = field(default=(), kw_only=True)
    required_photos: tuple[int, ...] = field(default=(), kw_only=True)
    repair_artwork_geometry: bool = field(default=False, kw_only=True)
    artwork_geometry_paths: tuple[str, ...] = field(default=(), kw_only=True)

    @property
    def blocked(self) -> bool:
        return any(issue.severity is IssueSeverity.ERROR for issue in self.issues)

    @property
    def changes_photos(self) -> bool:
        return any(
            change.subject in {"photo", "photo_album", "photos"}
            for change in self.changes
        )

    @property
    def changes_itunes(self) -> bool:
        return any(
            change.subject
            not in {
                "photo",
                "photo_album",
                "photos",
                "artwork_database",
                "photos_database",
            }
            for change in self.changes
        )

    @property
    def changes_sqlite(self) -> bool:
        return self.target.sqlite_database and (
            self.changes_itunes or self.draft.regenerate_sqlite
        )


@dataclass(frozen=True, slots=True)
class PreparedFile:
    relative_path: str
    data: FileContentData


@dataclass(frozen=True, slots=True)
class RetainedArtworkFile:
    """Retained source ranges, including photos. A filename is binary metadata,
    not authorization to access a host path; the application validates it first.
    """

    file_name: str
    ranges: tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class IdentityMapping:
    subject: str
    draft_id: int
    output_id: int
    # Older iPods require one image record per Track even for shared pixels.
    track_id: int | None = None


@dataclass(frozen=True, slots=True)
class PreparedLibrary:
    itunes: bytes
    artwork: bytes | None
    artwork_files: tuple[PreparedFile, ...]
    retained_files: tuple[FileDependency, ...]
    snapshot: LibrarySnapshot
    identities: tuple[IdentityMapping, ...]
    source_revision: str
    retained_artwork: tuple[RetainedArtworkFile, ...] = ()
    photos: bytes | None = field(default=None, kw_only=True)
    sqlite: SQLiteDatabaseSet | None = field(default=None, kw_only=True)
    # Classic root Extras.itdb, prepared with its matching MHIT identities.
    genius: bytes | None = field(default=None, kw_only=True)
    # The immutable parse of `itunes` made while verifying it, so the Active iPod
    # source need not parse the same bytes again. Not part of the prepared value.
    itunes_document: DatabaseDocument[MhbdHeader] | None = field(
        default=None, kw_only=True, compare=False, repr=False
    )


@dataclass(frozen=True, slots=True)
class WriteMeasurement:
    """Elapsed worker time between stage entries, including a terminal stage.

    A duration records work performed, not successful completion of that stage.
    """

    phase: WritePhase
    elapsed_ms: float


@dataclass(frozen=True, slots=True)
class LibraryWriteResult:
    issues: tuple[WriteIssue, ...]
    prepared: PreparedLibrary | None = None
    measurements: tuple[WriteMeasurement, ...] = field(
        default=(), kw_only=True, compare=False
    )
