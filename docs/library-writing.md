# Preparing Library Drafts

The [2026-09-11 writing audit](library-writing-audit-2026-09-11.md) documents the
album-edit/Podcasts fixes, native browse metadata and relationship checks, expanded
DEBUG diagnostics, and differences from the Original iOpenPod baseline. Tests
cover the supported write paths; they do not establish compatibility with every
firmware or native layout.

`IPodLibrary` owns retained iTunesDB, optional ArtworkDB, and optional PhotosDB
documents. Its semantic writing API edits those documents through the existing
shared writers. It reads no files, imports no GUI or Storage implementation, and
does not change its source.
The architecture is recorded in
[ADR-0021](adr/0021-prepare-library-drafts-over-retained-documents.md).

## Application request and ownership

The editor does not construct binary records or maintain a list of writer commands.
It edits the Library Workspace, which produces a complete desired Library Snapshot.
The controller captures that snapshot once in an immutable
`LibraryPreparationRequest`. The request includes its loaded Active iPod, workspace
generation and edit revision, and `delete_omissions=False` by default.

The global **Draft all changes** setting defaults to off. The controller then
prepares and automatically accepts each current draft, including pending changes
when the setting is turned off. On retains manual Review Changes and Save to iPod.
Both modes use the same source-bound preparation and verified Storage Transaction.
Failures retain the draft and open diagnostics without an automatic retry loop.
See [ADR-0073](adr/0073-apply-library-changes-automatically-by-default.md).

```mermaid
flowchart TD
    Workspace[Library Workspace] --> Request[Library Preparation Request]
    Request --> Coordinator[iOpenPod coordinator]
    Registry[Device Registry capabilities] --> Coordinator
    Storage[Storage source fingerprints and resources] --> Coordinator
    Coordinator --> Draft[iPodDB source-bound Library Draft]
    Draft --> Plan[Requested edits, resolved consequences, and requirements]
    Plan --> Prepare[Reconcile retained documents and verify output]
    Prepare --> Review[Library Review]
    Review --> Inspect[Read-only developer inspection]
    Review --> Save[Accept automatically or Save to iPod]
    Save --> Commit[Storage recovery and verified replacement]
    Commit --> Adopt[Adopt a newly parsed source after success]
```

These identities have distinct meanings:

| Binding | What it guards |
| --- | --- |
| Captured Active iPod and its candidate Connection Generation | Preparation/save for another connection or loaded Library |
| Workspace generation and edit revision | Results arriving after edits, reloads, or a revert |
| Opaque iPodDB source revision | Applying semantic changes to different retained documents |
| Storage fingerprints | External file changes during preparation or before publication |

`iOpenPod.app.library_write` contains the request, result, progress, and service
contracts; it imports no Qt implementation. `LibraryWriteController` owns worker
lifetime, cancellation, stale-result rejection, and adoption. `DeviceCoordinator`
uses Device Registry capabilities and Storage evidence to supply iPodDB's inputs.
iPodDB keeps all document bindings and binary reconciliation private. Storage
continues to own physical mutations and recovery.

For a developer invoking the application service directly:

```python
import threading
from iOpenPod.app.library_write import LibraryPreparationRequest, WriteProgress

request = LibraryPreparationRequest(
    snapshot=workspace.desired_snapshot(),
    source=active_ipod,
    workspace_generation=workspace.generation,
    workspace_revision=workspace.revision,
    delete_omissions=workspace.delete_omissions,
    artwork=workspace.artwork_assets,
    media=workspace.media_sources,
)
progress: list[WriteProgress] = []
review = coordinator.prepare_library(request, progress.append, threading.Event())
```

The GUI uses the controller to run this off-thread. The direct call is synchronous.
The workspace opts into deletion after an explicit Remove from Library action;
the controller captures that choice. A Track missing from an ordinary request is
still protected by default. Request capture and preparation perform no physical
saving. Save requires the exact review issued for the current source and publishes
one recoverable transaction containing all required song, thumbnail, ArtworkDB,
PhotosDB, and iTunesDB changes. Ordinary Remove from Library actions delete obsolete
Track media permanently after that transaction commits and its recovery files are
cleaned up; other removals retain the transaction recovery policy (ADR-0128).

Preparation validates loaded databases early and the complete captured resource set
once when issuing the transaction. Device captures compute their source fingerprints
while copying. Save delegates database/file preconditions to Storage; its application
checkpoints retain signing, sidecar, cancellation, and Active iPod checks. Successful
Storage commits reuse their final verified observations without another complete
recovery inspection. Independent recovery still rechecks full content. See
[ADR-0129](adr/0129-validate-library-files-at-workflow-boundaries.md) for the validation
boundaries and read-count regressions. Rockbox tag edits still rewrite the media;
database-only metadata edits do not read or rewrite unchanged media.

## Requested edits and resolved consequences

The draft is the complete desired state of caller-owned choices. It also carries
unchanged projected diagnostics and derived fields. For example, edit lyrics text;
iPodDB derives the lyrics flag. Choose artwork; prepared assets establish its count.
Folders supply hierarchy, while their saved aggregate entries are generated.
iOpenPod applies Smart Playlist rules and saved matches together before submission.

`analyze()` returns direct `changes` with precise paths such as `metadata.podcast`.
Its optional `resolution` contains the effective common snapshot, `generated_changes`,
`effects`, and preservation constraints. Effects refer to requested changes by their
indexes in `plan.changes`. A podcast flag edit can therefore explain the generated
Podcasts Playlist before database output exists. The original draft stays unchanged.

```python
plan = source.analyze(source.begin_draft(desired), target)
if plan.resolution is not None:
    generated = plan.resolution.generated_changes
    consequences = plan.resolution.effects
result = source.prepare(plan, resources)
```

The private execution decisions include native identity assignments, affected
folders and datasets, playlist order, podcast groups, browse indexes, and artwork
ownership. Reconciliation consumes those decisions. Public plan summaries cannot
bypass validation: preparation derives them again from the source-bound draft.
Artwork layout comes from the identified Device Profile; file allocation needs a
captured inventory, which may be empty for the first cover;
the Prepared Library contains their exact resulting bytes and identities.
Profiles without native cover layouts use iOpenPod's application-only `F1060`
320x320 RGB565 representation for Host Sync, imports, and browsing. This does
not change the Device Registry's native capability claim or promise firmware
album-art support. See [ADR-0118](adr/0118-write-application-artwork-for-non-cover-devices.md).
When Rockbox Metadata Support is enabled, the same captured artwork is also
embedded in each prepared media file; non-cover profiles use a compact grayscale
JPEG fitting within 120x120 pixels, while native profiles retain color artwork.

The field policy in `iPodDB/library/_field_policy.py` owns semantic editability and
inverse-field bindings. Missing or duplicated model-field policies block analysis.
Native Chapter, Smart Rule, and diagnostic payload details retain their existing
specialized validation. No-op resolution has no generated effects and preserves
every retained database file exactly.

New chapter bodies use Original iOpenPod's MHOD type 17 layout: `sean` contains
the `chap` entries followed by a 28-byte `hedr`, and its field at `0x08` is `1`.
An explicit chapter edit also completes the recognized earlier iOpenPod shape
with zero-valued `sean` fields and no `hedr` or opaque atoms. No-op saves and
unrelated Track edits retain the existing chapter bytes. Merely upgrading or
repeating an unchanged Sync does not repair old chapter data. See the
[chapter compatibility investigation](research/chapter-data-issue-257.md) for
reference fixtures and the limits of the available device evidence.

## Inspect the draft and the write

Open **Review Changes → Inspect write…** to view a captured JSON report. Refresh
updates it from current application state; Copy report copies exactly that displayed
capture. Selecting an individual change in Review Changes shows its original,
desired, resolved, and prepared field values. Playlist entries include both occurrence and
Track identities, so duplicate membership can be inspected.

From a debugger, use `controller.request`, `controller.review`, `controller.trace`,
and `controller.inspection_json()`. The independent renderer is also available:

```python
from iOpenPod.app.library_write_inspection import inspect_library_write

report = inspect_library_write(request, review, state="ready")
```

The report includes:

- Captured connection, source fingerprint/revision, workspace revision, and omission policy.
- Changed fields with before/desired/resolved/prepared values and allocated output IDs.
- Generated records, native consequences, requested causes, and preservation constraints.
- Required media/artwork/inventories and the resource evidence supplied by the coordinator.
- Output sizes and SHA-256 hashes, retained file/range dependencies, and diagnostics.
- The controller's preparation/save stages and terminal state, when called through it.
- Worker-stage durations, separate from the controller's queued progress trace.

No prepared value exists after a blocked preparation. A prepared value can differ
from the desired value because of allocated native identities or reported format
quantization. Playlist occurrence IDs are scoped to a source revision; reparse can
assign new occurrence IDs while preserving native per-occurrence metadata.

Pure callers can observe `source.prepare(plan, resources, progress=callback)`.
The callback receives `WritePhase` values as stages are entered: validation,
resources, reconciliation, artwork, serialization, signing when required, and
verification. No-op preparation only validates and losslessly serializes retained
documents. The returned result establishes success; merely entering verification
does not. A callback exception propagates to the caller without becoming a binary
encoding issue. The coordinator uses this seam for cooperative cancellation between
stages; an individual large stage is still synchronous.

`WriteTarget.database_version` supplies the selected device's binary format
capability. New Tracks use that profile's MHIT layout; callers without a profile
retain the generic 624-byte creation default. An edited Track whose native fields
need more space may expand to the profile's header size; absent capabilities leave
unrepresentable non-date edits blocked. Date-only layout limits retain the prior
date and report a warning under [ADR-0240](adr/0240-treat-calendar-dates-as-best-effort-metadata.md).
Requirements include later artwork and browse
updates, including affected Tracks whose own metadata did not change. Composer
text remains available without its optional native ID on older layouts. Required
references in existing album/artist datasets must fit or preparation fails.
No-op and unrelated edits preserve the original extent and bytes, including
nonstandard layouts. The binary serializer does not expand headers itself. See
[ADR-0144](adr/0144-expand-track-headers-with-device-capabilities.md) for field
initialization, partial-field preservation, and independent verification, and
[ADR-0145](adr/0145-select-track-layouts-for-all-library-writes.md) for creation
and derived-field policy. Selected sizes are authoring policy, not firmware maximums.

`result.measurements` records elapsed worker time between stage entries, including
the terminal stage. Validation time includes semantic resolution. These measurements
are observational and excluded from result equality; they do not claim that a stage
succeeded. They complement functional large-library tests rather than imposing
machine-dependent performance assertions.

The controller retains the last 256 stage events for the latest attempt, including
cancellation, invalidation, and save outcomes. Elapsed times include queued delivery
to the GUI thread. A stale review remains inspectable, but its saveable result is
discarded. Beginning another preparation replaces the previous inspection context.

Reports are bounded by `InspectionLimits`: by default 200 changes, 50 items per
sequence, 512 characters per text value, 12 levels, and a 12,000-value traversal
budget. Omission markers and `truncated` disclose incomplete views. A selected
change gets a separate budget. Binary bytes appear as size/hash summaries; signing
GUIDs and private Chunk trees are not dumped. Library metadata does appear, so
reports are copied only on request and are not automatically logged.

The JSON schema is `iopenpod.library-write-inspection`, version 2. It is an
observational format, not a way to reload a draft or replay a save. The original
typed Python records remain the complete interface. Restoring a draft across source
reloads would need explicit identity rebinding and conflict handling; see
[ADR-0023](adr/0023-capture-write-requests-and-inspect-them-without-replay.md).

## Submit a complete desired snapshot

```python
from dataclasses import replace
from iPodDB.library import IPodLibrary, WriteResources, WriteTarget

source = IPodLibrary(itunes_bytes)
original = source.snapshot
desired = replace(
    original,
    playlists=(
        replace(original.playlists[0], name="Train journeys"),
        *original.playlists[1:],
    ),
)
draft = source.begin_draft(desired)
plan = source.analyze(draft, WriteTarget())  # unsigned target in this example
result = source.prepare(plan, WriteResources())
if result.prepared is not None:
    candidate_bytes = result.prepared.itunes
```

The application supplies actual artifact requirements in `WriteTarget`; a signed
source cannot silently become unsigned. A Library Draft from another adapter, even
one loaded from identical bytes, is rejected. `with_artwork` and `with_photos`
produce new source revisions. Analysis is immutable and preparation revalidates it,
so replacing a plan's diagnostics cannot bypass validation.

Omitting an existing visible Track, Playlist, Photo, or user Photo Album requests
deletion, which is blocked by default. Intentional deletions require an explicit
opt-in for that draft:

```python
draft = source.begin_draft(desired, delete_omissions=True)
```

With `delete_omissions=False` (the default), each omitted record produces a
`draft.deletion_not_enabled` error and no candidate is returned. Omitted records
are not silently restored: the snapshot remains a complete desired state.
The flag is keyword-only and belongs to the immutable draft; enabling it does not
affect later drafts. Preparation rechecks it even if the caller removes plan errors.
Callers must not enable the flag merely because analysis detects omissions; the
opt-in should come from an intentional deletion action. The current application
preparation request keeps the protected default.

The opt-in does not bypass dependency or resource validation. Remove dependent
Playlist entries and Photo Album occurrences as part of the same desired state.
Removing an entry from a retained Playlist or Photo Album is a membership edit, not
deletion of its Track or Photo, and needs no omission opt-in. Hidden Master
Playlists, firmware categories, artwork records, and unknown datasets are not
omitted records. A no-op without pending evidenced artwork repairs reproduces every
retained database file exactly. Bounded MHLI count repairs appear as explicit
ArtworkDB-only changes even when the desired snapshot is unchanged; see
[ADR-0133](adr/0133-recover-evidenced-artwork-without-clearing-unavailable-covers.md). The
source's snapshot and `serialize()` result remain unchanged after success or
failure.

## Photo edits

Photos participate in the same complete desired Library Snapshot, source revision,
analysis, review, preparation, and adoption contract as iTunesDB edits. The
Application Layer does not submit PhotosDB commands or binary records. A successful
photo-only preparation leaves iTunesDB and ArtworkDB byte-identical and returns a
reparsed, losslessly reserialized PhotosDB candidate.

The current writable surface is intentionally narrow:

- A retained Photo can change rating, original date, and taken date.
- A retained user Photo Album can change name, ordered Photo membership, slideshow
  booleans and durations, and its optional slideshow-music Track reference.
- A retained user Photo Album can be removed only when the draft carries explicit
  omission-deletion intent.
- An empty user Photo Album can be appended with a unique identity and the selected
  Device Profile's explicit non-master MHBA creation type.
- A retained Photo can be removed with explicit omission-deletion intent when every
  Photo Album occurrence is removed in the same desired state. The Master Photo
  Album admits only that exact membership consequence.
- Photo additions and replacements require a `PreparedPhoto` with one captured
  original and every thumbnail format declared by the Device Profile. The writer
  derives the corresponding Master Photo Album membership and format records.
- Direct arbitrary Master Photo Album editing or deletion remains blocked.

Photo Sync packs thumbnail frames into shared per-format iTHMB shards, including
across successive Syncs. The Application captures eligible retained shards through
Storage, preserves the complete existing byte prefix, and allocates a new shard
before another frame would exceed the configured limit (256,000,000 bytes by
default). Missing, unreadable, truncated, or otherwise ineligible shards reserve
their names and cause allocation into fresh files. Full-resolution originals stay
separate. Each representation carries its own byte offset and raster size; MHIF
continues to describe a format's frame size, never the total shard length.

Prepared Photos can share a single captured output file. Validation hashes each
shared object once, verifies individual ranges without overlap, and independently
checks any declared retained prefix. Storage binds extension to the old whole-file
fingerprint and publishes each shard once in the same recoverable transaction as
PhotosDB. Deletion preserves files referenced by any surviving Photo and reclaims
only wholly unreferenced supported files. Shards are not compacted. See
[ADR-0135](adr/0135-pack-photos-into-bounded-shared-shards.md).

The bounded image-list count recovery used for ArtworkDB also applies to PhotosDB
through its own parser definition. Recovered Photos enter the semantic snapshot;
`serialize()` retains the original bytes until an ordinary reviewed save publishes
the evidenced count correction. Repair-only output is compared against that exact
correction so unrelated writer changes cannot pass verification.

The writer resolves slideshow music from the common Track identity back to the
native persistent Track identity. It rebuilds only affected typed Photo records,
preserving unknown fields, unrelated children, and retained membership records when
possible. Final verification reparses PhotosDB, compares requested semantic values,
checks unchanged database artifacts, and rejects dangling Photo or Track references.
See [ADR-0053](adr/0053-project-photos-into-library-drafts.md) and
[ADR-0058](adr/0058-create-empty-photo-albums-through-library-drafts.md), and
[ADR-0059](adr/0059-delete-photos-through-library-drafts.md).

## Occurrences and field ownership

`PlaylistEntry(entry_id, track_id, position)` identifies an occurrence within its
Playlist and source revision. `position` is the optional value stored in the
entry's MHIP type-100 child: zero-based for ordinary entries; retained Podcasts
can carry values from older Episode row IDs. Move existing entries to reorder
duplicates. Keeping their source position values is valid; preparation derives
positions for membership edits and maintains matching Podcast positions across
datasets 2 and 3. Newly supplied positions must match the desired
order. The
`playlist_entries(track_ids, previous_entries)` helper retains matching occurrences
in order, allocates new identities for new occurrences, and assigns consecutive
positions. `order_playlist_entries(entries, tracks, sort_order)` applies a supported
stable Playlist Sort Order and refreshes those positions. `track_ids` is a derived
read convenience and is no longer a constructor argument. Folder entries are empty
in the public model; their native Track aggregation is computed recursively.

| Values | Ownership |
| --- | --- |
| Track text, rating, counts, playback preferences, dates, chapters | Editable semantic fields, validated before encoding |
| Duration, media types, size, bitrate, location, codec description, sample rate, gapless facts | Require `PreparedMedia` for additions or changes |
| `Track.ipod` | Read-only native diagnostics |
| Artwork count and lyrics-present flag | Derived from artwork and lyrics edits |
| Playlist name, description, parent, entries, Playlist Sort Order, supported rules | Editable; identities, positions, and dependencies are validated |
| Smart Playlist preview results | Pure previews do not mutate entries; applying changed rules in the application updates saved matches before preparation |
| Photo rating and dates | Editable retained metadata with bounded integer validation |
| Photo representations, source size, and file formats | Require complete `PreparedPhoto` evidence for additions or replacements |
| Photo Album name, membership, slideshow preferences, and music Track | Editable for retained user albums; Master album, role, and native diagnostics are read-only |

Dates are Unix seconds with zero meaning absent; the inverse conversion uses the
source device timezone and the unsigned iPod epoch range. Unknown native bits and
unchanged timestamp/string representations remain intact. Volume quantization
produces a warning and the actual stored value in the resulting snapshot.
Normalization gain is canonicalized to the actual stored value without a warning
because its native representation is expected to be quantized. Unsupported rule
representations survive untouched.

## Supply resources through typed inputs

### Embedded lyrics

Lyrics require both the iTunesDB presence flag and text embedded in the media file.
The existing type-10 MHOD projection remains for application compatibility; it is
not evidence that stock firmware can display the lyrics. See the
[libgpod/GTKpod research](research/itunesdb-lyrics.md) and
[ADR-0075](adr/0075-publish-lyrics-with-media-file-tags.md). Direct
[Classic firmware findings](research/lyrics-firmware-adoption.md) additionally
establish the low-bit flag and the native byte/decoder contracts.

Changing or clearing `metadata.lyrics`, or supplying new/replacement media with
known lyrics, adds the Track to `plan.required_lyrics`. Replacing a Track that
previously advertised lyrics also requires verification when the new text is
empty, so the old flag cannot outlive the lyrics it referred to. Preparation requires a
`PreparedLyrics(track_id, lyrics, file)` resource whose text matches the draft and
whose `FileDependency` describes the resulting tagged file. Removing requirements
from a public plan cannot bypass this check. File size and the retained secondary
size are reconciled from that resource without changing codec or gapless facts.
Ordinary media replacement still requires `PreparedMedia`; both resources must
identify the same final bytes when supplied together.

The Application Layer captures media through Storage, transforms private bytes,
and reparses the lyrics tag before creating a review. MP3/WAV/AIFF use ID3 `USLT`;
MP4 containers use `©lyr`. Only lyric frames/atoms are replaced, all prior `USLT`
variants are removed on clearing, and full Track metadata is not materialized.
Existing ID3v2.3/v2.4 versions are preserved; new tags follow Original iOpenPod's
ID3v2.3 UTF-16 policy. No new padding is added. This is independently required of
any optional full metadata policy for Rockbox compatibility.
Legacy ID3v2.2 edits are blocked because implicit conversion can discard unknown
frames; an already matching file is retained byte-for-byte.

For Classic Device Profiles, preparation additionally checks the final bytes
against the native lyrics representation. ID3 has a 10,240-byte frame-body cap
including its descriptor, while MP4 has a 10,240-byte UTF-8 text cap. The traced
v2.4 reader disagrees with standard synchsafe frame sizes beyond 127 bytes;
affected traversed frames prevent verification. Compatible small v2.4 layouts
remain supported. An equal-text encoding mismatch can be repaired without changing
the tag version, but preparation never silently truncates text or downgrades an
entire tag. This check also follows optional full metadata tagging. Review notes
that podcast/audiobook ExtraInfo prefers the description over lyrics. Other
families and the broader Host reader retain their existing policies. See
[ADR-0206](adr/0206-validate-native-lyrics-publication.md).

The issued Storage Transaction publishes captured media before the database and
retains originals for joint recovery. A changed or missing device file, unsafe
path, shared media path, unsupported format, failed tag verification, or insufficient
space prevents a database-only save. Incoming music retains the Host source and
reads its embedded lyrics into the draft. Lyrics media, captured artwork prefixes,
and generated artwork share a 2 GiB retained-memory budget. Complete overflow
content uses private Host disk storage without a warning; the budget
does not require truncation or splitting batches. Photo Sync uses the same policy
in its own workspace. iPodDB accepts caller-owned readable content and output
buffers, verifies hashes with bounded reads, and never opens paths itself. Staging
survives through publication and is cleaned when its owner finishes or retires.
Individual image and device-format limits still apply. See ADR-0117.

No-op drafts and unrelated edits neither read nor rewrite media tags. A retained
flag without database text remains untouched: an empty projected string alone is
not authorization to clear unobserved file-only lyrics. Loading those lyrics into
the Player or single-Track metadata editor reads only the selected Track's media
and does not create a draft.
Sync Add/Update preparation prefers nonempty lyrics in the captured Host file
over older reviewed text, then verifies matching media tags and iTunesDB text
when lyrics are written, regardless of Rockbox Metadata Support. Unchanged iPod
Tracks are not scanned for lyric differences. Automated payload and transaction
tests do not establish physical-firmware compatibility.

### Replace content with unchanged metadata

An existing Track's replacement file can have exactly the same projected metadata,
including location, size, and duration. Request that replacement explicitly:

```python
draft = source.begin_draft(desired, replace_media=(track_id,))
plan = source.analyze(draft, target)
result = source.prepare(plan, WriteResources(media=(prepared_media,)))
```

The keyword-only `replace_media` tuple belongs to this source-bound Library Draft.
Each ID must occur once and identify a source Track retained in `desired`; unknown,
added, omitted, or duplicate IDs block preparation. Media-owned field changes and
additions retain their existing resource requirements. An explicit replacement
combined with metadata changes still requires only one Prepared Media record.

Analysis reports subject `media`, action `replace`, and the Track ID in `changes`.
The corresponding `media.replacement` effect points to that requested change. It
does not claim that a projected Track field changed or trigger unrelated browse,
Playlist, or artwork consequences. Preparation recomputes these requirements from
the draft. Supplying media resources or editing public plan summaries cannot
request replacement by itself.

Even an equal snapshot follows resource validation, native codec reconciliation,
serialization, required signing, and independent verification. Keep submitted
native diagnostics unchanged; the Prepared Library's snapshot reports the resulting
native values. It returns the replacement file's captured dependency even if all
database bytes remain identical. Existing format/signature restrictions still
apply. Preparation does not access or publish files; application replacement
capture and saving remain future work. See
[ADR-0034](adr/0034-bind-media-replacement-intent-to-library-drafts.md).

### Captured media and source files

`PreparedMedia` supplies all native codec fields explicitly, plus a `FileDependency`
containing a validated device-relative name, size, and SHA-256. Semantic media facts
come from the desired Track. This input represents caller-owned media inspection;
it neither probes nor copies the media. Extra or contradictory resources are errors.

Manual import and Sync select `.m4b` destinations for AAC/ALAC Audiobooks after
classification. `prepared_audio(..., audiobook=True)` selects the M4B format code
for AAC; ALAC retains the M4A/zero-MPEG-type native lossless convention, keeping
SQLite's codec interpretation distinct from older AAC M4B records with zero MPEG
type. Codec flags remain encoding-derived. Other encodings keep their codec
extensions. This applies to
new and replacement media; unrelated edits do not rename retained files.
Preparation validates supplied resources even when the draft is unchanged. Valid
captured inventory and source-file context may accompany a no-op; unrequested media
facts, duplicate identities or paths, invalid inventory, and source bytes that do
not match their captured fingerprint block output. A valid no-op still returns the
original database bytes without reconciliation or signing.

Its keyword-only `content: MediaContent` describes the caller-observed content,
independently of `Track.media_types`. Existing callers default to `AUDIO`. Embedded
cover images do not make audio into `AUDIO_VIDEO`.

| Content | Playback duration | Audio sample rate |
| --- | --- | --- |
| `AUDIO`, `AUDIO_VIDEO` | Positive | Positive |
| `VIDEO` (no audio) | Positive | Zero |
| `DOCUMENT` | Zero | Zero |

Content without audio also requires zero sample count, pregap, postgap, gapless
flag, and audio payload size. These requirements apply to supplied media resources;
unrelated edits continue to preserve retained source facts. The content declaration
neither derives native codec flags nor establishes compatibility with a Device
Profile. Document records can be prepared, but iPodDB does not inspect PDF/EPUB bytes
or establish that a device displays them.

The application's `MediaInspector.inspect` now observes actual container and stream
facts through FFprobe over a Storage-captured temporary Host file. It preserves all
streams, embedded pictures, exact timing, chapters, and tags, including absent facts.
It does not infer Podcast/audiobook/movie intent or manufacture `PreparedMedia`.
`MusicImporter` uses these observations for bounded music compatibility, semantic
Tracks, native codec mapping, and incoming-file publication through the existing
review. Full-file verification where required, exact gapless analysis, conversion,
and application media replacement remain separate work. See
[ADR-0031](adr/0031-inspect-captured-host-media-before-planning-imports.md) and
[ADR-0032](adr/0032-add-inspected-music-through-library-reviews.md). The Sync engine
and transcoder remain future work.

`ArtworkAsset` associates a new opaque artwork ID with bounded `ArtworkPixels`
(RGB888, positive dimensions, at most 8192 on an axis and 32 Mi pixels). Set the
desired Track's artwork ID to that ID. Existing image IDs cannot be overwritten
with replacement pixels. Reusing a saved image requires inventory evidence for
its ranges; zero clears the association. Sharing one new asset between several
Tracks allocates one new image record where sparse artwork and Track headers
support direct references. Otherwise, each Track receives a distinct image record
and reverse Track link while sharing immutable thumbnail ranges. Per-Track artwork
mappings carry `IdentityMapping.track_id`.

`TimedArtworkAsset` supplies an explicit complete artwork sequence. Its
`TimedArtworkFrame` entries pair a millisecond display time with either fresh
`ArtworkPixels` or an `ArtworkGroupReference` to a retained image ID and source
time. References retain original image ranges and representation bytes; the GUI
does not need to load every image to preserve it. Authored sequences require
unique times and an initial zero-time entry. New pixels produce the union of
target cover and chapter formats at their time, and preparation writes groups in
ascending time order. Identical format IDs/layouts are encoded once. Retained
ordinary groups acquire missing target formats from the largest decodable captured
representation while preserving every existing wrapper and image range. The
special retained group is not augmented. `WriteTarget.chapter_formats` is supplied
separately from `cover_formats`; an empty chapter list retains the cover-only set.
An existing `0xFFFFFFFF` group can be retained and viewed, but its meaning is not
invented. New pixel entries cannot use that value, and references cannot be
retimed to or from it.

Ordinary `ArtworkAsset` cover replacement updates time zero while preserving later
retained groups. It also refreshes known chapter representations already present
at zero; a new ordinary cover does not acquire chapter formats. A shared cover
replacement rejects conflicting retained later
sequences; callers must supply an explicit complete sequence for that selection.
Explicit timeline edits control additions, removal, or retiming;
clearing the artwork relationship clears the whole sequence. Retained references
still require valid source inventory and cannot justify discarding missing image
bytes as though all groups had replacement pixels. Metadata Editor changes stay
in the Library Draft until the normal reviewed save succeeds. Playback support
depends on the iPod and firmware; these authoring rules do not establish universal
device compatibility. See [ADR-0138](adr/0138-edit-artwork-by-display-time.md) and
[ADR-0139](adr/0139-complete-timed-artwork-formats-and-counts.md).

Changed artwork relationships record MHIT `artwork_count` as the number of distinct
saved display-time groups, including a retained special group. A single cover
records one, two image times record two, and removal records zero, independently
of the number of device representations. Overflow of the native u16 field blocks
preparation. This is the selected authoring policy, not a verified universal
firmware requirement. Valid direct Track links take precedence over legacy reverse
ownership when projecting the Library.

`WriteResources.file_inventory` is a complete captured inventory for artwork file
allocation. `SourceFile` supplies exact bytes and their fingerprint for an existing
file being extended or used to generate missing timed representations. A full
shard can otherwise be retained without reading its bytes; a
partially full shard requires its verified prefix. A retained cover shard is extended only
while it is below `WriteTarget.append_shard_bytes` (32 MiB by default); larger
shards are neither captured nor rewritten and allocation moves to the next number.
A format with 64 shards stops adding files and extends its newest shard instead,
which is then captured whatever its size below `max_artwork_file_bytes`. One rule,
`appendable_shard_paths`, drives both allocation and capture
([ADR-0304](adr/0304-start-a-new-cover-shard-instead-of-rewriting-large-ones.md)).
Allocation uses only the
`F<format>_<shard>.ithmb` policy, checks case-insensitive collisions, and never
compacts, reuses holes, or deletes files. Changed file outputs include the complete
prefix plus zero-filled frame alignment and appended images. Reserved artwork paths
carry names only, preventing writes without claiming a readable file fingerprint.
When fresh assets replace every live owner of a damaged image, preparation can
regenerate its covers into usable or new shards while preserving old records and
surviving bytes. Missing, truncated and explicitly unreadable paths stay reserved;
healthy retained images still constrain layout selection. See
[ADR-0133](adr/0133-recover-evidenced-artwork-without-clearing-unavailable-covers.md).
Missing or duplicate
affected datasets and unverifiable MHIF image sizes block preparation. Consistent
retained MHNI images can establish a corrected MHIF size. For F1061, individually
validated 55-row and 56-row rasters may coexist, with bounds and overlap checks
covering their full allocations. New artwork follows a recognized retained MHIF
size present among those rasters, otherwise their most common size with the
Device Profile breaking ties. Retained bytes and image locations stay unchanged.
Packed RGB565 and RGB555 representations, including rotated RGB565, with an
explicit positive row stride may describe smaller visible dimensions within the
validated raster: each axis requires `0 <= padding < dimension <= raster dimension`,
without requiring the visible dimension or its sum with padding to fill the raster.
New artwork still fills the selected output layout, so retained 55-by-56 and
56-by-56 visible images do
not prevent writing new 56-by-56 artwork. Other codecs retain their existing
geometry rules.
The primary MHNI size describes the raster; a zero secondary size leaves the
allocation implicit, and a larger secondary size can preserve bounded padding.
See [ADR-0111](adr/0111-correct-evidenced-artwork-format-sizes-during-preparation.md)
and [ADR-0121](adr/0121-preserve-retained-f1061-raster-height.md), amended by
[ADR-0124](adr/0124-accept-validated-mixed-f1061-layouts.md) and
[ADR-0131](adr/0131-accept-bounded-visible-dimensions-in-packed-artwork.md).

Packed RGB565 and RGB555 variants, rectangular rotated RGB565, UYVY, tightly packed
I420, and JPEG use explicit codec layouts. I420 accepts the catalog's aggregate
row-byte value as well as a tightly packed luma stride. Resizing preserves aspect
ratio and centers the image on black. Packed row padding is zero-filled. Unsupported
padding and odd subsampled dimensions are rejected. ArtworkDB file allocation
requires a consistent size for newly encoded images per format; retained F1061
variants keep their own validated extents. Variable JPEG sizes cannot share one
MHIF entry. All catalog cover formats have fixed-size rasters.

Sync attempts evidenced repair and regeneration before handling unfulfillable
cover changes with an Application Layer retry: retain
existing cover associations, clear new cover assets and give incoming Tracks no
cover, then prepare and verify the remaining draft normally. Successful fallback
reports deferred artwork and keeps its Sync Details retryable. Direct Library
reviews keep their strict requested-result contract. See
[ADR-0125](adr/0125-defer-cover-failures-during-sync.md).

For a first ArtworkDB, the application supplies the known Device Profile's creation
value through `WriteTarget.artwork_root_value`; application-only `F1060` output
uses root policy `2` when the profile has no native cover layout. No existing artwork or additional
format files are needed. iPodDB starts image IDs at 100, creates all three datasets,
and includes every cover layout and the evidenced empty type-6 auxiliary body.
Retained roots keep their original value. See
[ADR-0033](adr/0033-create-artworkdb-from-catalog-capabilities.md) and
[ADR-0118](adr/0118-write-application-artwork-for-non-cover-devices).

Structural Track edits require captured playback-sidecar context.
`pending_playback_sidecars=False` means the caller established their absence or
captured their preservation/consumption in the Library transaction. `None` means
unchecked and `True` means unhandled data; both block structural edits. Loaded
playback deltas and OTG Playlists also require this context. Preparation projects
them into verified output without modifying the retained source. The Application
Layer runs this preparation and save immediately during device selection, archiving
consumed bytes and removing active inputs only with the successful Storage
Transaction. The Active iPod is published after that commit. See
[playback sidecars](playback-sidecars.md).

## Results, verification, and review

`LibraryWriteResult.issues` retains stable codes, severity, phase, record/field,
actionable messages, and optional Chunk path/offset. `prepared` is absent whenever
any error occurs. Warnings can accompany a Prepared Library containing:

- iTunesDB or iTunesCDB, optional SQLite companion set, optional ArtworkDB, and
  optional PhotosDB bytes;
- complete changed artwork-file bytes;
- captured media and retained-file fingerprints, plus retained artwork filename/range dependencies;
- the reparsed resulting snapshot and allocated Track, Playlist, and artwork mappings;
- the source revision to which this result belongs.

Retained artwork filenames are source metadata, not permission to open paths.
Their range manifest also identifies photo assets. A missing captured fingerprint
does not imply that an unmodified asset has been read or verified. Physical saving
must establish the required source dependencies before committing.

Preparation reparses its finalized bytes, checks lossless reserialization, desired
semantic values, newly dangling references, retained unknown datasets, Photo data,
and changed artwork ranges. For compressed targets it verifies the physical CDB
framing and signature after zlib level-1 compression. For SQLite targets it opens
all five generated databases, runs any device-supplied SysInfoExtended postprocess
command set in an isolated in-memory database group, creates and verifies
`Locations.itdb.cbk`, and returns all six artifacts as one generation. Artwork
verification also checks target layouts, both
image sizes, file-format records, allocation alignment, next image ID, native Track
flags, and required reverse links. HASH58 uses the supplied eight-byte FireWire GUID.
HASH72 uses the selected device's retained HashInfo IV and random bytes, or material
recovered from a verified retained database or Locations Checksum Book. HASHAB uses
the FireWire GUID and the clean-room `calcHashAB` WebAssembly implementation. Fixed
reference vectors cover HASH58, HASH72, and HASHAB; HASH72 also has round-trip and
corruption checks against its retained inputs. Signed ArtworkDB remains an explicit
blocker.

Device Registry describes the binary/CDB checksum separately from the SQLite CBK
checksum. Nano 5 uses HASH72 for iTunesCDB and the SQLite checksum book;
Nano 6 and 7 use HASHAB for both. Missing HashInfo or FireWire GUID evidence blocks
changed output when no valid retained signing source can supply the material.
Classic HASH58 output refreshes a valid retained HASH72 signature first. See
[ADR-0122](adr/0122-match-original-signing-behavior.md). iTunesCDB is the sole
readable Library authority: device selection
does not require or parse the SQLite files. Ordinary no-op serialization returns
the exact retained CDB and does not touch SQLite. Every CDB-changing save generates
and publishes all six SQLite artifacts from the independently reparsed candidate
snapshot as one transaction generation. Missing companions use the built-in schema;
valid stale companions retain their schema and unprojected firmware metadata while
CDB-owned values are refreshed. Unreadable or incompatible existing companions
block preparation before publication. The application captures those bytes through
Storage and supplies them through the public `iPodDB.library.SQLiteSource` contract
in `WriteResources.sqlite_sources`.
See [ADR-0150](adr/0150-retain-firmware-sqlite-metadata-and-dual-signatures.md).
A user-directed Sync explicitly requests SQLite regeneration even
without Library edits. That intent preserves unchanged CDB bytes, captures all six
companion preconditions and signing evidence, and publishes the regenerated set
through the same recoverable Storage Transaction. See
[ADR-0147](adr/0147-restore-late-ipod-firmware-write-compatibility.md).

SysInfo and SysInfoExtended are optional metadata sources (ADR-0115). Signing uses
connection-bound hardware evidence first, then either metadata file when hardware
lacks a transport identifier. Missing or unusable postprocess declarations use the
built-in SQLite projection on every supported profile, including Nano 5. Usable
commands remain supported and their exact source bytes become a publication
precondition; a failed command or invalid generated database still blocks output.
Metadata that supplies no commands is not a postprocessing dependency.

Native Track checks compare reparsed codec flags, payload size, and file-size
mirrors against supplied `PreparedMedia` or retained source fields. The secondary
sample rate is checked when its semantic dependency changes and otherwise retained.
Existing persistent identities and their mirrors must remain unchanged; new
identities must be nonzero, distinct, and unreserved by either source identity.
These checks do not use reconciliation's generated field values as expectations.
Unchanged noncanonical source values are preserved, and failures identify the
Track, native field, expected/actual values, and artifact offset.

Defined MHIT fields are also checked against retained source values or the exact
semantic dependency that permits them to change. Shared Chunk Definitions supply
field locations and defaults. These checks cover media-type bits, video/playback
flags, the full fixed-point sample rate, and known opaque fields that projection
does not expose. Unmodeled header gaps and future extension bytes are preserved;
their failure diagnostics contain ranges and hashes rather than raw header dumps.
Retained floating-point sample rates keep their exact encoding, including signed
zero and NaN payload bits.

New Tracks and explicit media-classification changes update both video flags when
the MHIT header contains the secondary field. Its extent comes from the shared
Chunk Definition. Short retained headers keep their original size and omit the
absent mirror; unrelated metadata edits preserve existing flag mismatches. Native
verification derives the same requirement from source layout and requested
classification, independently of the writer's output.

Changing a sort override updates only bit zero of its MHIT indicator byte. Other
bits, including retained collation flags, and the two trailing indicator bytes
remain unchanged. Final verification checks both the presence bit and preservation.

Artwork verification independently preserves existing image locations and source
sizes, rejects duplicate output paths, and checks complete retained thumbnail
prefixes against the captured inventory's sizes and hashes. Replacing an image
selection may append new image data; it must not relocate retained images or
silently overwrite uncaptured source thumbnail files.

Dataset 3 is authoritative for Playlist relationships. Every preparation makes
existing dataset 2 agree: missing rows are created, conflicts corrected, extra
rows removed, and order aligned. Matching records and surviving occurrence metadata
remain retained. Podcast Episodes are grouped in dataset 3 and flat in dataset 2.
Repairs appear in Review even without other edits; nested Smart references and
folder changes use the same policy. Output verification rejects any remaining
counterpart disagreement. Pure serialization retains the original bytes.
Whole-dataset creation keeps the existing target policy. See
[ADR-0223](adr/0223-reconcile-playlist-datasets-from-dataset3.md).
New Playlists carry native identity mirrors
and the Original writer's display preferences. Master membership, known browse
indexes, album/artist/composer links, folder child rules and aggregates, and podcast
groups are reconciled and checked independently after reparse.

Rebuilt alphabetical jump tables use letter code `0` (`U+0000`) for an empty
primary browse key, matching the captured empty Composer bucket. Numeric keys
and nonempty keys without a supported alphanumeric character retain the ASCII
`0` (`U+0030`) bucket. Independent verification checks this distinction.

Sort-4 Albums indexes keep each semantic Album contiguous before sorting its
Tracks. Normalized titles that compare equally (for example, `Nexus` and
`The Nexus`) are separated by effective Album Artist and exact Album identity.
Each group's first member in disc/Track-number order supplies its sort values;
Master occurrence order resolves ties. Index positions address that particular
Master's occurrences, and alphabetical jump ranges are rebuilt with the order.
Independent verification checks permutation completeness, Album contiguity, and
jump ranges. See [ADR-0148](adr/0148-keep-album-browse-groups-contiguous.md).

To repair existing bad Albums indexes in the application, load the iPod, open
**Sync with Host**, proceed to **Review Sync** with no media changes selected,
and choose **Refresh Library**. Disable Playlist reconciliation in the review if
only the database refresh is wanted. Non-SQLite iPods with Tracks, including
Classic models, rebuild their retained Albums indexes and any existing jump tables.
Normal Sync also requests this rebuild. SQLite iPods retain their existing complete SQLite
regeneration workflow. Refresh uses normal signing, source-fingerprint checks,
and a recoverable Storage Transaction; it does not require media reimport.

At the iPodDB boundary, callers can request the same repair explicitly:

```python
draft = source.begin_draft(rebuild_album_indexes=True)
plan = source.analyze(draft, target)
result = source.prepare(plan, resources)
```

`target` carries the device's usual signing and format requirements, and
`resources` carries the captured evidence needed by preparation. A successful
result still requires normal application review and Storage publication. The
intent is also available on `LibraryPreparationRequest`. Repair-only preparation
preserves Track metadata, native Album records, Master occurrences, unrelated
indexes, and Unknown Data. Each retained sort-4 index may have zero or one jump
table; refresh preserves an absent jump table. Duplicate indexes, duplicate or
orphan jump tables, or ambiguous Master membership block repair. See
[ADR-0194](adr/0194-allow-retained-album-indexes-without-jump-tables.md).
A source with neither record remains unchanged unless a structural edit independently
requires index creation. Loading,
`serialize()`, and default no-op drafts do not repair or normalize source bytes.

Retained sort-36 album indexes use a matching captured collation profile when group
order needs rebuilding. If none matches, preparation uses the explicit default
profile and reports a `library.album_index` warning that album browsing order may
change. This warning permits a Prepared Library; structural index errors still
block preparation. Unchanged group sort values retain their source order. See
[ADR-0137](adr/0137-warn-and-default-unrecognized-album-collation.md) and the
[sort-36 research](research/itunesdb-sort-36.md).

Within sort 36, wholly Podcast groups use descending publication date, with
missing dates last and retained order breaking ties. Other groups retain the
disc/track rule. This member order is independent of MHYP Playlist Sort Order;
sort-4 Album indexes keep their own ascending rule. Publication-date and Podcast
classification changes participate in sort-36 resolution and verification.

Album browse rows maintain title, artist, sort artist, Podcast RSS URL, and show
metadata. Shared optional values follow the Original writer: select the first
nonempty sort album artist in Library Track order, with sort artist as fallback,
and the first nonempty RSS URL. Relevant field edits and Track-order changes
refresh these values. Affected groups must resolve to native records with matching
metadata and valid representative membership; untouched source anomalies remain
preserved. See the [writing audit](library-writing-audit-2026-09-11.md) for remaining
grouping-policy differences from the Original writer.

Podcast grouping belongs only to dataset 3's special Podcasts playlist, including
its first episode. Episodes are grouped by album, with the resulting order retained
in the Prepared Library. Relevant podcast Track changes update special saved
membership and can create that Playlist when dataset 3 establishes target support.
Affected grouped rows receive increasing native row IDs in serialized order, with
each show before its Episodes. Ordered prefixes retain their IDs; insertions and
reorders renumber the affected suffix above all existing row IDs. Episode parent
references follow their show IDs. Matching occurrences in the flat counterpart
receive the same row IDs while keeping their separate persistent identities,
private metadata, and retained ordering. Positions also match across counterparts:
repair takes the flat position, falling back to the grouped value when absent,
then to the Episode row ID when neither exists. Row renumbering alone does not
replace a retained position. A newly created flat counterpart retains grouped
positions; membership edits derive consecutive positions for both. Explicit
`repair_podcast_links=True` also repairs non-increasing or missing row IDs and
missing or mismatched counterpart positions;
ordinary no-op preparation remains byte-exact. See
[ADR-0149](adr/0149-author-podcasts-from-finder-capture-evidence.md).
These routine membership and ordering changes do not produce informational
diagnostics. See [ADR-0146](adr/0146-remove-routine-podcast-and-reencoding-notices.md).

Explicit `normalize_podcasts=True` adopts the stronger Sync contract in
[ADR-0152](adr/0152-normalize-podcast-sync-to-baseline.md). It applies even without
Episode membership edits: one album per unambiguous show with a valid persistent
Track backlink, matching root secondary references, persistent show identities,
Release Date sort 24, baseline phase flags, and counterpart positions equal to row
IDs. On non-SQLite targets it also repairs retained wrong sort-36 traversal and
creates missing indexes.
Canonical identities and compatible Unknown Data survive duplicate album merges;
conflicting retained data blocks preparation. Application Sync opts in on both
SQLite and non-SQLite targets containing Podcasts.
The preceding preservation rules still describe ordinary drafts and standalone
link repair. This intent never changes lossless parsing or ordinary no-op output.

For SQLite targets, [ADR-0153](adr/0153-normalize-sqlite-podcast-sync.md) uses
ascending per-show stored publication dates and reversed Release Date UI order.
Missing native indexes and a missing flat counterpart remain optional. SQLite
albums use Podcast kind 3 and feed/show ownership independently of optional
Episode tags. Empty category templates remain native but are omitted from the
normalized SQLite projection; populated categories and user Playlists survive.
Partial bookmarks contribute to SQLite playback state without counting completed
plays or marking the semantic Episode listened. Captured schemas, versions,
supplemental metadata, and unrelated UI values retain ADR-0150's protection.

The semantic writer does not evaluate Smart Playlists or firmware category rules.
The Application Layer refreshes supported Smart Playlists with Live updating enabled
before submission. It supplies explicit refresh intent for retained live Smart
Playlists so iPodDB can update stale native counterparts even when the canonical
copy is already current. Dataset-2 definitions, metadata, and membership now
follow authoritative dataset 3 (ADR-0223). Each copy retains its own surviving
occurrence metadata. This extends
[ADR-0213](adr/0213-refresh-compatible-smart-playlist-counterparts.md). Dataset 5
retains its native category fields and metadata, including categories that carry a
Master flag. Ambiguous affected relationships block preparation; unrelated source
anomalies remain with warnings. See [ADR-0024](adr/0024-reconcile-and-verify-playlists-by-dataset.md).
Deleting a Track used for a Photo Album's slideshow music is blocked unless the
same draft clears or replaces that relationship.

The current GUI uses the Library Workspace's desired snapshot. Review Changes
runs through `DeviceCoordinator` and `LibraryWriteController` in the background,
checks source fingerprints before and after preparation, and rejects results after
edits, cancellation, disconnects, or session changes. Its grouped issues can navigate
to existing Track/Playlist pages. Unexpected exceptions are logged and shown as one
concise failure. Preparing leaves the workspace dirty. Save to iPod commits the
exact reviewed metadata, device-name, Playlist, Photo, artwork, and Track-removal candidate
in the background, holding workspace edits and device selection until the outcome
is known. Storage stages and verifies file writes, retains originals and a journal,
publishes thumbnail files followed by ArtworkDB, PhotosDB, and iTunesDB. Ordinary
Remove from Library saves delete obsolete Track media permanently after the transaction
commits and its recovery files are cleaned up. Files referenced by surviving Tracks
remain. Only success adopts a new source and clears the draft. Failed or stale
results cannot overwrite current draft state. Successful saves automatically clean
their committed recovery files. The review displays save diagnostics and a retained
recovery path only when recovery or cleanup is still needed. See
[ADR-0093](adr/0093-complete-terminal-transaction-cleanup-automatically.md).

The workspace retains artwork assets and explicit deletion intent in each captured
request. The Track metadata editor exposes artwork clearing, while shared context
menus expose Remove from Library as a reversible draft edit. Source thumbnail
inventories and eligible prefixes are captured through Storage. Ordinary Track
deletions capture cheap file identities without reading the media contents. Review
Changes labels permanent Track deletions with sizes and no content hash; recoverable
removals retain their hashes. Those descriptions cannot authorize saving a copied or
fabricated review.

Saving revalidates all retained database fingerprints, signing identity, captured file
preconditions, and any required positional sidecar inventory before publication.
The complete Library and optional Podcast transaction is validated once at review.
Host publication reuses original-copy fingerprints, performs its final staged-input
checks after the preparation callback, and retains immediate deletion and final
commit checks. Timestamp overrides are applied to private stages before output
verification. See [ADR-0181](adr/0181-bound-sync-reads-to-workflow-boundaries.md).
Host transaction copies hash the outgoing stream and defer individual destination
readbacks to the final batch verification. Each published output is read once
before commit, including timestamp-preserving writes and restoration. See
[ADR-0182](adr/0182-verify-host-transaction-outputs-once-before-commit.md).
Storage retains Library recovery copies on the Host through commit, with an
authoritative Host journal and a device mirror beneath `.iopenpod-recovery`,
independently of Backup Snapshots. `inspect_transaction` and `restore_transaction` verify the entire
observation and original files before restoration; unrelated later edits block it.
Terminal cleanup follows verified saves; Sync defers it until its Library Sync
Helper update has been attempted. Selection automatically cleans matching completed
transactions only after all active journals have been checked for unfinished
recovery. Interrupted publication requires the existing restore-or-keep choice,
while an actual cleanup failure preserves its reason and journal location.
Confirmed terminal cleanup reuses the recorded verification and durability without
rereading media; unconfirmed results need one fresh verification pass after a
successful flush. See [ADR-0180](adr/0180-reuse-confirmed-durability-during-host-recovery-cleanup.md).
Automatic Library saves open warning diagnostics while retaining the saved Library
and clean draft; reloading automatically retries cleanup. Sync and selection
failures expose Retry Cleanup for remaining recovery files. The Track metadata
editor can choose, orient, square-crop, replace, or clear artwork and submits its
bounded RGB888 asset in the same revision-checked batch as metadata. For mixed
artwork, it can also consolidate the selection onto one existing cover from a grid
of unique decoded images. Backend music import also extracts embedded covers. See
[ADR-0030](adr/0030-bind-library-file-transactions-to-issued-reviews.md).

## Backend music import

Music import is available to Application Layer callers for an Active iPod. There is
no Add Music button, music file picker, or import progress dialog in the GUI.
`MusicImportController.start` inspects supplied Host paths in the background and
applies the complete batch as one draft edit. Callers explicitly request review and
save through `LibraryWriteController`; inspection does not open Review Changes or
publish files. The existing review/save workflow publishes the reviewed transaction.
Removing a pending Track or discarding the draft drops its media and artwork
resources without copying the song. Cancellation, disconnect, or a changed draft
prevents a late inspection result from being applied.

`MusicImporter.inspect` reads FFprobe facts and Mutagen cover/VBR metadata from one
Storage-captured Host snapshot. It accepts one audio stream, no motion video, mono
or stereo, positive duration, and a sample rate no higher than 48 kHz. Supported
encodings are MP3, AAC LC in M4A with an observed bitrate at most 320 kb/s, 16-bit
ALAC when the Device Profile supports it, and 16-bit PCM WAV/AIFF. Content inspection
selects the encoding and output extension independently of the input filename.
Unsupported files need preparation outside this workflow. Exact gapless fields
remain unset; neither inspection nor this compatibility policy proves full-file
decoding or playback on every firmware.

`LibraryWorkspace.add_songs` assigns temporary Track/artwork identities and retains
the selected Host path, size, and SHA-256 in `LibraryMediaSource`. The request
captures these with the desired snapshot. iPodDB allocates persistent identities,
native codec fields, Master/browse relationships, and cover records. The importer
chooses a fresh path under the Device Profile's Music directories; the coordinator
checks destination absence and composes song writes before artwork and databases.
Storage reopens each Host source while staging and verifies its size/hash before
publishing any file; a changed source or occupied destination invalidates the save.
Original Host files are never modified.

This path has been exercised on an MB565 Classic with an existing ArtworkDB:
one ALAC song, HASH58 iTunesDB, ArtworkDB, and all four RGB565 thumbnail formats
were saved and read back. The copied song decoded completely, the native Master
membership/signature verified, and existing thumbnail prefixes were preserved.
Firmware playback still needs hardware observation. Creating a first ArtworkDB
requires evidenced root metadata and remains blocked when that evidence is absent.
See [ADR-0032](adr/0032-add-inspected-music-through-library-reviews.md).

## Smart Playlist editing

`validate_smart_playlist`, `smart_value_kind`, and `smart_operators` describe the
shared supported contract. The editor supports nested all/any groups, text and
numeric metadata, checked/compilation/artwork/purchased conditions, Playlist saved
membership, Media Kind and Location choices, absolute UTC dates, relative periods
with selectable time units, limits, and selection order. Ratings display stars
and retain the exact 0–100 semantic scale. Date input uses whole seconds; encoding
applies the source database timezone. Playlist Folder references include descendant
saved membership, and draft Playlist references use allocated native IDs. Known
fields without trustworthy common Track values remain read-only and byte-preserved.

Creating a Smart Playlist or applying changed rules updates that Playlist's saved
matching entries in one workspace edit, retaining surviving occurrence identities.
Name-only edits, moves, previews, and identical rule submissions preserve saved
membership. Evaluate now explicitly refreshes the selected supported Smart Playlist
from the current Library draft and applies changed saved membership as a reversible
edit. Before any Library save or full Sync, the Application Layer refreshes supported
Smart Playlists with Live updating enabled against the completed desired Tracks and
saved Playlist memberships, using one captured time. This also runs for a no-change
Sync. Live updating stores the iPod preference and gates this automatic refresh.
Playlists with Live updating disabled keep their saved membership. Unsupported
definitions and firmware-managed Playlists remain preserved. The semantic writer
never evaluates rules on its own. See
[ADR-0142](adr/0142-refresh-smart-playlists-before-library-publication.md).

Fixed nested/date/checkbox rule bytes from Original iOpenPod are retained in
`tests/fixtures/writing/original_smart_rules.json` with their generator's digest.
Matching is also exercised with 100,000 Tracks; the editor uses a bounded rule tree
rather than a widget per Track. Physical firmware verification remains necessary
for a target compatibility claim. See
[ADR-0035](adr/0035-author-evidence-backed-smart-playlist-choices.md).

## Metadata editing and normalization

Choose the iPod name in the sidebar to rename it. Apply, Return, or leaving the
field applies the name to the draft; Cancel or Escape discards it. This edits the
Master Playlist name, not the Host volume label.

Right-click selected Tracks or collection cards for Edit Metadata, Add to Queue,
Add to Playlist, ratings, flags, content advisory, volume adjustment, and Copy as
Text. A card acts on all its Tracks, independent of the Track table's search.
Ctrl+E opens the editor for the selection; the standard Copy shortcut copies Track
text. New Playlist creates and opens a Playlist containing the selected occurrences.
Regular Playlist tables also offer Remove from Playlist and Move Up/Down; moving
requires natural order without a filtered subset. Entry identities keep duplicate
occurrences distinct. No media-file removal or conversion is performed here.

The Playlist page and sidebar context menu offer Remove Playlist or Remove Folder.
The action is confirmed and staged in the same Library draft. Removing a folder
also removes every nested Playlist and folder. The iPod is unchanged until the
draft is reviewed and saved.

The metadata editor groups editable fields, supports search, and exposes native and
media-derived details read-only. Mixed values remain unchanged. Each field has an
explicit Apply checkbox and Reset action. Numeric, timing, chapter, date, and text
errors reject the entire selected batch. Dates accept ISO timestamps or Unix
seconds; a blank date clears it. Edits are staged until Review Changes and Save to
iPod. Editing does not rewrite media-file tags.

The Photo context menu and Ctrl+E open a smaller editor over the selected Photos.
It exposes only the supported rating, original-date, and taken-date fields while
keeping source size and representation facts read-only. Mixed values remain
unchanged until explicitly edited. Validation and stale-revision checks reject the
whole multi-Photo batch before the Library Workspace publishes one draft revision.
Dates use the same ISO timestamp or Unix-seconds input, with a blank value clearing
one displayed date and zero available to clear a mixed selection.

Normalize Tags under Maintenance scans the current desired Library in a worker.
Review the before/after table and profile warnings, optionally filter the preview,
then choose Apply. Filtering changes the preview, not the set of edits.
Closing cancels an in-progress scan. Any workspace edit, reload, or save lock makes
its result obsolete. Normalization follows the Original implementation's pass order
and is checked against captured fixtures in `tests/fixtures/normalization/`.

The application input contracts are `TrackUpdate` and `EditRevision`; their edits
use `TrackFieldEdit` from `iPodDB.library`. `edit_track_metadata` and
`metadata_edit_issues` share the writer's field ownership and validation. These
helpers produce common immutable records. The workspace still submits one complete
Library Snapshot to the existing preparation workflow.
