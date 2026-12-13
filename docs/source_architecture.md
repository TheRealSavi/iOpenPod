# Source Architecture

This document describes the high-level responsibilities and internal structure of the four primary source modules:

```text
src/
├── device_registry/
├── iOpenPod/
├── iPodDB/
└── storage/
```

Brief Summary:

- **Storage** knows about USB devices, volumes, filesystems, paths, safe device I/O,
  platform differences, transactions, and removable-media lifecycle.
- **Device Registry** identifies and describes supported iPod models and their
  hardware and software capabilities. It receives discovery evidence from Storage;
  it does not query host devices itself.
- **iPodDB** knows how to parse, model, and write iPod-specific database formats,
  including iTunesDB, ArtworkDB, and PhotosDB, and the flat firmware Preferences
  and binary iTunesPrefs artifacts, named Nano settings and read-only Firmware DST
  Rules. Its preferences codecs consume bytes and return typed settings plus
  retained Unknown Data. Pure inspectors return non-authorizing saved-field
  observations and bounded issues; model identity and file publication remain
  outside this boundary. The Application Layer supplies a captured Device Time
  Context; iPodDB owns field-specific epoch conversion using Whenever with the
  supplied IANA key or effective fixed offset. Native words and semantic Unix
  seconds retain integer contracts; the context does not snapshot a tzdb version.
  Calendar metadata is best effort: iPodDB preserves native evidence, resolves
  approximate dates before verification, and never blocks a Library workflow solely
  for a date. Preferences evidence is not a Library publication precondition.
  See [ADR-0240](adr/0240-treat-calendar-dates-as-best-effort-metadata.md).
  Host calendar parsing/display and persistence also use Whenever, while elapsed
  clocks and required plistlib/WinRT adapters retain their separate roles. See
  [ADR-0243](adr/0243-use-whenever-for-calendar-interpretation.md) and the
  [datetime engineering guide](datetime-engineering.md).
  Explicit firmware profiles own DST framing and nominal selectors; application
  identity qualification stays separate. Optional saved rules never alter historical
  date policy or become save dependencies. See
  [ADR-0241](adr/0241-inspect-firmware-dst-rules-as-optional-evidence.md).
  Latest Classic Calendar Targets use independent updater-family/retail-release
  qualification, strongest evidence authority and exact Preferences framing;
  see [ADR-0242](adr/0242-qualify-the-latest-classic-calendar-targets.md).
  See [the Preferences contract](ipod-preferences.md) and [time contract](ipod-time.md).
- **iOpenPod** is the application. Its Application Layer coordinates Device Registry,
  iPodDB, Storage, application state, and the GUI.

Device Registry describes Extras availability and qualifies Clock Alarm layouts
using firmware evidence, with an explicit Nano 1-compatible Clock policy for
Nano 2 1.1.3 by user direction (ADR-0261).
`iPodDB.calendar` retains and edits Calendar bytes, and `iPodDB.alarms` owns
qualified Mini settings, per-city Clock records and dated Alarm collections.
The Application Layer owns background capture,
connection/revision checks and Storage Transactions. GUI pages only submit typed
intents. Sleep Timer has no qualified mounted-file control protocol. See
[ADR-0247](adr/0247-manage-extras-through-qualified-lossless-file-edits.md).
Video's Preferences alarm word is a Clock Alarm Projection; the qualified editor
changes its separate per-city `Device/clock` artifact. Its native city catalog
owns 204 region/ordinal identities. Adding or removing a city creates or removes
its embedded daily Alarm; manual DST edits change the retained city flag.
Classic and Nano 3–5 support native-default creation and exact record removal,
plus date/time, repeat, label-index, enable, tone and Playlist edits.
`IPodLibrary.alarm_playlists` projects native Mini/Nano 1/Video/Classic/Nano 3/4
sound arrays from retained database records. Nano 5 instead projects captured
SQLite Library/Dynamic companions. Source import, native collation and native
selector numbering remain iPodDB concerns. Sound and Mini enable intents bind to captured source
identities. Library saves leave Alarm bytes unchanged and do not depend on Alarm
files, even when Playlists move or disappear (ADR-0262).
Tone catalogs bind native names and saved language to Storage captures. See
[ADR-0260](adr/0260-bind-alarm-sounds-to-native-sources-and-preserve-playlist-identities.md).
Nano 6/7 Countdown Timer support is removed under
[ADR-0267](adr/0267-remove-nano-countdown-timer-support.md); native Sleep Timer
availability does not make the Alarms route available.
This distinction does not restrict Video Calendar editing or Library workflows.

Classic and Nano 3–5 expose a separate Tones page and a single-Track conversion
action. `iPodDB.alarms` authors native frequency/duration sequences; the Extras
workflow publishes explicit new files through source-checked Storage Transactions.
`ToneConversionController` owns a cancellable read reservation and delegates
bounded local audio analysis to `tone_conversion`. Ordered phrase recurrence,
harmonic salience and a continuous pitch path produce an immutable arrangement.
The GUI previews the generated notes and submits a typed `CreateTone` only after
Save. Temporary audio never becomes Library media, and saved Alarm selections
remain unchanged. See [ADR-0265](adr/0265-author-alarm-tones-from-local-melody-arrangements.md).

Calendar uses model-level availability and one format implementation in iPodDB.
The codec owns the supported recurrence selectors, exception lists, Calendar
zone binding and saved reminder evaluation. The GUI displays projected day spans
and submits edits to the source series. A Calendar write uses the current
Filesystem Session and source fingerprints. Clock Alarm writes still recheck
their own firmware evidence. Nano 2 follows the shared Calendar policy by user
direction, and Nano 6/7 remain unavailable. See
[ADR-0251](adr/0251-use-shared-calendar-behavior-by-model.md) and the
[lab-wide Calendar matrix](research/calendar-firmware-coverage-2026-11-08.md).

Firmware Preferences uses a separate capture and explicit Apply/Revert workflow.
Device Registry qualifies the exact firmware target through one shared resolver
for Preferences, Extras and captured clock evidence. Each workflow retains its
own capability subset. iPodDB owns saved-field
inspection, authorable domains and lossless coupled edits. Binary inspection
requires exact profile/version/extent, including readable reset-request files
whose edits remain disabled. Named inspection selects an exact profile and store.
Raw values, partial meanings and bounded Unknown Data summaries are retained;
interpretation issues do not create Library dependencies. The Application Layer
merges qualified edit descriptors into observations by logical key and publishes
through Storage against the captured source and current identity. The GUI groups
and searches the resulting display model without receiving bytes or writer access.

Preferences framing and native edit definitions live separately from edit
execution. Named inspection, scalar editing and clock evidence share a bounded
XML parser while retaining independent interpretation and authoring rules.
Alarm codecs reuse Preferences framing; application date policy does not repeat
native sizes or version words. See the [source ownership map](ipod-preferences.md#source-ownership).

Nano 5/6/7 named settings use a separate lossless `iPodSettings.xml` document and
source precondition. Their optional legacy binary blob does not authorize or block
XML edits. Nano 4's extensionless `iPodSettings` is independently captured as a
read-only store in the Preferences workflow. Nano 6's `iPodTimerSettings.xml` is
not captured. Timer fields in the shared named store retain generic Unknown Data
handling without dedicated interpretation or editors. Saved bytes and live firmware adoption
remain distinct. See
[ADR-0248](adr/0248-edit-qualified-firmware-preferences.md).

The four packages ship together as one iOpenPod application and one distribution.
They are separate to keep responsibilities and dependencies clear, not because they
are independently released products. Branded names retain their established
capitalization: iOpenPod, iPodDB, iTunesDB, ArtworkDB, and iPod. Generic Python
package and module names use lowercase conventions.

The Original iOpenPod is the behavioral and research baseline. iOpenPod 2.0 is built
incrementally until it reaches and then surpasses that behavior; there is no reduced
MVP that permanently narrows the target product.

---

## Device Registry

### Device Registry Purpose

Device Registry is the canonical source of knowledge about supported iPod models.

It answers questions such as:

- What model is this device?
- Which iPod generation does it belong to?
- What hardware capabilities does it have?
- Which database or artwork formats does it support?
- What screen resolution does it use?
- Which media formats can it play?
- Which firmware/device identifiers correspond to this model?
- Does this model require special handling?

Device Registry should focus on **device identity and capabilities**, not filesystem
operations.

It should not directly mount devices, manipulate files, write databases, or contain GUI code.

### Suggested Responsibilities

```text
device_registry/
├── registry
├── models
├── identifiers
├── capabilities
└── data
```

#### Registry

The registry provides the primary lookup API.

Example:

```python
result = registry.identify(evidence)
```

`DeviceEvidence` contains typed identifiers with provenance and evidence authority.
`IdentificationResult` is immutable and reports exact, ambiguous, conflicting,
recovery-mode, or unknown identification. It contains a Device Profile only for an
exact result; other recognized results expose bounded candidate profiles. The result
describes identity but does not authorize filesystem access or mutation.

Current Host hardware evidence outranks device metadata, which outranks derived
evidence. Equally authoritative exact identifiers that disagree must produce a
conflicting result rather than a guess. Product serials and USB or FireWire transport
serials remain distinct. A USB identifier is a Vendor ID and Product ID pair;
normal-mode identifiers are generally coarse constraints, and recovery-mode
identifiers never produce a normal exact result.

The built-in metadata adapters accept bytes or text already obtained by an
authorized caller. They do not accept paths or probe the Host. Storage and the
Application Layer gather and combine the evidence before asking the registry to
identify it.

The Registry boundary also owns a pure SysInfo reconciliation function. It accepts
ranked Device Evidence, one exact Device Profile, and already-read SysInfo,
SysInfoExtended, and iOpenPodSysInfoAuthority bytes. It returns desired bytes and a
change plan; it never accepts a path or performs I/O. The version-1 authority format
remains compatible with Original iOpenPod and adds explicit evidence-authority names
without treating persisted provenance as a new hardware observation.

SysInfo and SysInfoExtended are optional metadata caches. Known capabilities come
from Device Registry, and signing can consume current hardware Device Evidence
without first persisting it in either file. SQLite generation owns a built-in
projection for every supported profile; usable device postprocess commands may
supplement it but are never required. See ADR-0115.

#### Models

Defines immutable or mostly immutable device metadata objects.

Examples:

```python
DeviceProfile
DeviceIdentifier
DisplayCapabilities
AudioCapabilities
ArtworkCapabilities
DatabaseCapabilities
```

A device profile could contain information such as:

```text
model
generation
family
capacity
screen size
screen resolution
storage type
supported codecs
artwork formats
database format/version
special device flags
```

#### Identifiers

Contains logic and data for identifiers associated with iPod hardware.

Examples include:

- model numbers
- product identifiers
- USB vendor/product IDs
- serial-number families
- hardware strings
- firmware identifiers

The registry should normalize these identifiers before attempting lookup.

#### Capabilities

Defines reusable capability models instead of scattering model-specific booleans throughout the application.

For example:

```python
AudioCapabilities(
    supports_aac=True,
    supports_alac=True,
    supports_flac=False,
)

DisplayCapabilities(
    width=320,
    height=240,
    color=True,
)
```

This lets application code ask about capabilities instead of hard-coding individual models.

The implemented Genius group distinguishes native Playlist and Mix support with
supported, unsupported, and unknown states. Classic 7G Mixes require RetailOS 2.0.3;
exact identification refines an immutable profile using ranked release evidence.
Missing or conflicting release evidence stays unknown. FireWire/SCSI revisions
are separate transport evidence, never release versions. Firmware capability does
not imply that the application can generate or preserve Genius data. See
[the capability matrix](genius-capabilities.md) and ADR-0175.

#### Data

Contains the actual device definitions.

This can be represented using:

- Python data structures
- JSON
- YAML
- TOML
- generated data

The rest of the application should access this information through the registry API rather than reading these files directly.

### Dependency Rules

Device Registry may depend on generic utility code, but should ideally not depend on:

```text
iOpenPod
iPodDB
GUI
Storage
```

USB and storage device discovery occurs in Storage. iOpenPod passes the resulting
identifiers to Device Registry, which answers:

> What known iPod profile matches these identifiers?

That produces a clean separation:

```text
Storage
    "A removable device appeared with these identifiers."

Device Registry
    "Those identifiers correspond to this iPod model."

iOpenPod
    "Open that device and construct the appropriate application state."
```

---

## `src/storage`

### Storage Purpose

`Storage` is the generic low-level subsystem responsible for safe interaction with host filesystem and removable storage.

It should not know anything about iPods, iTunesDB, artwork databases, tracks, playlists, or the GUI.

Its job is to provide a consistent abstraction over:

```text
Windows
macOS
Linux
```

and protect application code from dangerous direct filesystem operations.

### Core Responsibilities

`Storage` should own:

- removable-device discovery
- physical-device identity
- volume identity
- mount-point discovery
- filesystem capabilities
- root-bound filesystem sessions
- safe reads and writes
- atomic replacement
- copying and moving
- safe deletion/trash semantics
- storage transactions
- operation journals
- free-space checks
- disconnect detection
- safe eject/removal
- platform-specific storage APIs

A possible internal structure is:

```text
storage/
├── __init__.py
├── models.py
├── paths.py
├── errors.py
├── capabilities.py
├── session.py
├── filesystem.py
├── transaction.py
├── journal.py
└── platform/
    ├── base.py
    ├── windows.py
    ├── macos.py
    └── linux.py
```

### Models (Storage)

Defines generic storage concepts.

Examples:

```python
PhysicalDevice
DeviceId
Volume
VolumeId
MountedVolume
MountPoint
StorageCapabilities
HardwareProbeObservation
HardwareProbeResult
```

These should distinguish:

```text
physical device
    ↓
volume
    ↓
mount point
    ↓
filesystem session
```

A mount path such as:

```text
E:\
/Volumes/IPOD
/run/media/user/IPOD
```

must never be treated as the permanent identity of a device.

### Paths

Defines safe path abstractions.

Read-only Host and device access pins each ancestor without following links. On
Linux, ancestor handles require search access rather than directory-listing access;
the file or directory being read still requires its ordinary read permission.
Final identity checks and Connection Generation validation remain required. See
ADR-0192 for the descriptor contract and native permission tests.

For device-relative access, use a dedicated type such as:

```python
DevicePath
```

instead of passing arbitrary host `Path` objects through device APIs.

A `DevicePath` should:

- always be relative
- reject `..`
- reject absolute paths
- reject paths that escape the device root
- normalize separators
- avoid unsafe symlink/reparse traversal

Example:

```python
DevicePath("iPod_Control/iTunes/iTunesDB")
```

The application should not be able to accidentally pass:

```text
C:\Users\...
/home/...
../../...
```

to a device mutation API.

### Filesystem Sessions

A filesystem session represents authorized access to a specific mounted volume.

Example concept:

```python
DeviceFilesystemSession
```

It should be bound to:

```text
device identity
volume identity
mount point
connection generation
read/write capabilities
```

Once a device is disconnected, that session becomes permanently invalid.

A reconnect creates a new session.

This prevents a stale mount path from accidentally referring to another removable drive.

If the Active iPod disappears during an operation, Storage rejects further work for
that session and reports the loss to iOpenPod. iOpenPod stops the workflow and tells
the user that the operation may be incomplete. No software can finish verification
or guarantee rollback while the Volume is physically absent; recovery resumes only
after reconnection creates a new Connection Generation.

### Filesystem API

Application code should use controlled operations such as:

```python
fs.read(...)
fs.read_range(...)
fs.exists(...)
fs.stat(...)

fs.atomic_write(...)
fs.copy_from(...)
fs.move(...)
fs.trash(...)
```

Direct device-facing mutation calls such as these should be isolated inside Storage:

```python
Path.unlink()
os.remove()
shutil.rmtree()
Path.replace()
open(..., "wb")
```

This rule is primarily about authorized device roots. iOpenPod owns the meaning and
policy of ordinary application data such as settings, logs, caches, Backup
Snapshots, and temporary files. The narrow exception established by ADR-0014 is
global settings: Storage resolves the conventional Host configuration location and
atomically reads or replaces the file bytes, while iOpenPod owns its schema and JSON
encoding. Storage must not become a generic wrapper around every file iOpenPod uses.

`FilesystemSession.remove_empty_directory` removes one validated empty directory,
without traversing its children or removing its parents. Application workflows may
use it after recoverable file removal to prune their captured directories. A
nonempty directory or link fails rather than authorizing recursive deletion.

The implemented foundation uses this public flow:

```text
Storage.discover() / Storage.inspect()
    ↓
MountedVolume
    ↓
Storage.open_session()
    ↓
FilesystemSession
    ↓
DevicePath operations
```

`Storage` is a deep module: platform selection, connection-generation tracking,
native identity reinspection, Host-side writer leases, containment checks, staging,
durability calls, and content verification remain behind those two public objects.
The only second adapter is `VirtualStoragePlatform`, which provides a real
filesystem-backed Volume for deterministic tests.

The initial `FilesystemSession` supports directory inspection, bounded reads,
fingerprints, create-only writes, fingerprint-checked replacement, explicit
Host/device copies, moves, recoverable trash and restore, free-space inspection, and
filesystem flushing. It intentionally exposes neither unconditional overwrite nor
permanent deletion.

Filesystem Sessions also expose native volume-label updates and custom-volume-icon
activation under the same writer lease and connection revalidation. These generic
operations apply filesystem constraints and verify the native result. The
Application Layer owns the name and icon policy; Storage knows nothing about the
Master Playlist or Device Profile.

### Transactions

Large or destructive operations should be planned and executed as transactions.

Typical lifecycle:

```text
ANALYZE
   ↓
PLAN
   ↓
VALIDATE
   ↓
EXECUTE
   ↓
VERIFY
   ↓
COMMIT
   ↓
CLEANUP
```

A transaction should support:

- dry-run
- validation
- progress reporting
- rollback where possible
- operation journaling
- interruption recovery

Deletion should generally occur after successful writes and verification.

Read-only transaction status distinguishes the recorded journal state from whether
its Physical Device and Volume identities match the current session. A valid
committed or restored journal with an outdated Host identity does not imply an
interrupted operation. It remains untouched without offering cleanup. Recovery and
cleanup still require exact identity validation; malformed or nonterminal journals
continue to block selection for recovery attention. See ADR-0089.

A Backup Snapshot is not a transaction phase for another feature. The implemented
backup and restore workflow is standalone and is not invoked by Sync, Library save,
or any other device workflow. Those workflows retain their own Storage validation,
verification, and recovery requirements.

`BackupRepository` owns Backup Archive format v4, which continues the Original
iOpenPod v2 and v3 format sequence. Its manifests use
exact Device Path components, immutable content identities, serial-first Backup
Identifiers, checksummed catalogs, and a shared content-addressed object store. A
product serial is preferred, a transport serial is used when no product serial is
known, and hashed Volume Identity is retained as the best-effort fallback. When both
sides know a serial, only a serial match associates them; otherwise the Volume
fallback is used. Raw serials, Original archive device keys, and Host volume
identifiers are not persisted in v4 manifests or directory names.
The separate Legacy Backup Import reads and validates Original iOpenPod version-2 and
version-3 manifests and blobs, then publishes v4 snapshots without modifying the
source archive. When an Original archive key matches one of the Active iPod's current
product- or transport-serial claims, import assigns that snapshot the complete native
Backup Identifier and Archive Key while retaining hashed Original-source provenance.
This also lets a repeated import consolidate snapshots previously converted into a
separate legacy archive. Unmatched imports retain their legacy identity and restore
confirmation rules, and explicitly unstable imports are never promoted. Every
converted Original snapshot is classified as Import rather than inheriting the
Original capture reason; retained `legacy_source` provenance gives already-converted
catalogs the same classification. Invalid catalogs remain visible for diagnosis but
fail closed for
export, deletion, restore, retention, and object collection. Every archive read or
mutation holds a Host-side cross-process repository lease, and interrupted capture is
reconciled without publishing or collecting unreferenced content.

`BackupService` is the device-orchestration seam. Snapshot capture and restore receive
only an identity-bound Filesystem Session from `DeviceCoordinator`; the repository
never receives a Mount Point. Capture streams and hashes each new or changed file once,
verifies the staged Host object, and ends with a metadata-only tree rescan. Ordinary
captures reuse a latest-snapshot object when its path, size, modified time, and safe
Host shape still match; forced restore-safety captures copy every file. Restore and
export perform deep object verification before consuming a snapshot. This avoids an
unbounded second Device read while retaining full SHA-256 content identities. Restore
requires the selected archive's serial-first Backup Identifier to match the Active
iPod, using its Volume fallback when either side has no serial. It verifies all needed
blobs, creates a forced pre-restore safety checkpoint, performs fingerprint-checked
writes and recoverable removals through
Storage as one bounded transaction, verifies every restored hash and modification
time, and flushes the Volume. Its durable Operation Journal refers to the forced Host
safety snapshot for recovery bytes and stages at most one replacement file on-device.
Cancellation is available only until device mutation begins. An unresolved restore
pins its safety checkpoint, appears as a persistent Restore Recovery action, and
blocks further restore mutations. Recovery verifies and finalizes an already
committed target or restores and verifies the safety snapshot; it never guesses from
the Host record alone. Unpinned automatic pre-restore safety checkpoints remain
outside normal retention and are bounded to the newest five.

`BackupController` serializes long-running archive work outside the GUI thread. The
Backups page renders immutable inventory and catalog projections and sends user
intents back to that controller; it never reads archive manifests or device paths.
Typed terminal outcomes distinguish cancellation, pre-mutation failure, incomplete
publication, durability pending, a verified already-current no-write result, and
verified completion, and carry actionable recovery guidance to the GUI.
Export materializes a snapshot beneath a new uniquely named Host folder and never
overwrites existing user files. See ADR-0039, ADR-0040, and ADR-0062.

`FilesystemSession` now accepts immutable `StorageTransaction` plans with ordered
writes, recoverable removals, and unchanged file dependencies. Read-only validation
checks expected file fingerprints and staging/recovery capacity. Execution holds
one Volume writer lease, streams Host files through bounded buffers, retains
replaced originals, and verifies every staged file before publishing any target.
Library transactions use persistent Host recovery, bound to Physical Device and
Volume identities. All originals and replacement sources verify before publication.
The complete Operation Journal is persisted on the Host before its device mirror.
Storage reclaims reviewed replacements and removals, then publishes each verified
replacement in order. Capacity validation requires net growth plus directory and
journal reserves. Recovery is independent of Backup Snapshots and requires the
computer retaining those originals. Read-only discovery also finds Host journals
when the removable journal is lost. See ADR-0167. Other Storage callers retain the
original policies, including device originals and one-at-a-time staging (ADR-0166).
Writes are individually atomic; the whole transaction is not an instantaneous
filesystem-wide swap. Device-retained transactions remove files after verifying all
writes; Host recovery permits earlier removal only after verifying Host originals.

Versioned Operation Journals retain intent and distinguish staging, prepared,
publishing, committed, restoring, and restored states. `inspect_transaction` captures
the journal and every target/dependency fingerprint. `restore_transaction` rechecks
that exact observation, every required original, and available restoration space
before changing any target. A later unrelated edit blocks the entire restoration.
Recovery can resume with a new Filesystem Session after reconnecting to the same
Physical Device and Volume. Generic transaction recovery content remains retained
until the owning Application Layer workflow requests terminal cleanup. Successful
Library saves do this automatically after commit; Sync defers it until its Library
Sync Helper update has been attempted. Backup restore finalizes only its exact
terminal transaction namespace after verifying either the selected target or the
Host safety snapshot. Rolling an interrupted publication forward is not implemented.
See ADR-0029, ADR-0039, and ADR-0093.

Host recovery terminal cleanup reuses recorded content durability, with no media
or dependency rereads for confirmed committed or restored transactions. It captures
the journal observation directly rather than performing restoration inspection.
Unconfirmed results receive one fresh verification pass after a successful flush.
Device namespace deletion is flushed before Host originals are removed; Host
cleanup flushes its own directory. Identity, journal, lease, path, and restoration
checks remain required. See ADR-0134 and ADR-0180.

Private Host media, content overflow, and chaptered-Album workspaces share one
process ownership lease per resolved staging root. Each workspace keeps its own
cleanup lifetime and a versioned marker referencing that owner. Ownership handles
remain bounded independently of retained Track count. Startup cleanup requires an
unlocked, validated owner and preserves malformed or missing ownership evidence;
legacy markers retain their original locking rules. Creation and removal stay
serialized with cleanup, and failed removal retains evidence for retry. See
ADR-0212.

Library preparation and Storage each validate at their workflow boundaries rather
than repeating the same scan across adjacent layers. Capturing a Device file also
returns its source fingerprint. A committed transaction returns its final verified
observations without an additional recovery inspection; independent restoration
continues to recheck complete content. Sync execution scopes media validation to
selected changes and explicit associations. See ADR-0129.
Host publication uses the original-copy fingerprint as its initial source check,
then verifies Host recovery material, incoming content, and the complete device
preconditions after the final preparation callback. Immediate deletion checks and
final transaction verification remain. ADR-0303 makes the post-callback check of
copied originals, each deletion check, and review validation compare file identity.
It verifies incoming content there only when originals are reclaimed. Unchanged
dependencies that their caller hashed in the same session, such as untouched
artwork shards, are also checked by identity. Recovery still reads them in full. Requested timestamps are applied to the
private stage and verified by the existing output read. Podcast state is composed
before the single review validation, and retained Podcast covers reuse the source
fingerprint computed by capture. See ADR-0181 for measured read budgets. ADR-0182
reduces Host transaction output verification to one destination read before commit.
Copying checks the outgoing stream's hash; individual readbacks are deferred to the
final transaction verification, which supplies the verified fingerprints. A failed
check leaves the transaction nonterminal and its Host originals available.

The application captures artwork inventories/prefixes and privately binds the
Storage Transaction to the exact issued Library Review. It publishes thumbnail
files, ArtworkDB, PhotosDB, and iTunesDB. For ordinary Remove from Library actions,
Storage permanently deletes obsolete Track media only after the verified transaction
and recovery cleanup. Sync and other removal workflows retain transaction recovery.
Shared media remains; newly pending positional sidecars block structural changes.
Review file descriptions are read-only information. See ADR-0030 and ADR-0128.
Incoming-media transaction composition and general Sync remain unfinished. iOpenPod must
not reproduce these transactions with raw filesystem mutations outside Storage.

### Platform Backends

#### Windows

The Windows backend handles:

- physical disk/device identity
- volume GUIDs
- drive-letter/mount-point resolution
- USB/removable-device lifecycle
- safe removal by matching the retained physical disk number to a present disk
  device interface and calling Configuration Manager
- filesystem capability inspection

Drive letters should be treated as temporary mount locations, not persistent device identity.

#### macOS

The macOS backend should handle:

- mounted volumes
- BSD whole-disk to USB hardware correlation through IOKit
- Disk Arbitration integration
- mount/unmount lifecycle
- device disappearance
- eject
- filesystem information

#### Linux

The Linux backend should preferably integrate with desktop storage infrastructure such as UDisks2 rather than assuming fixed mount paths.

It should handle:

- drive/block/partition/filesystem relationships
- mount points
- disconnect events
- eject/power-off behavior
- filesystem capabilities

The initial adapter reads the kernel mount table and non-privileged udev properties,
so it does not assume a desktop-specific mount directory. UDisks2 lifecycle events
remain the preferred next integration for event-driven discovery. User-directed
eject already resolves the selected block object through UDisks2, unmounts every
mounted filesystem on its Drive without force, and requires confirmed Drive power-off.
Sibling checks enumerate the documented UDisks Drive subtree through standard
D-Bus introspection, including on releases before `Manager.GetDrives` was added in
UDisks 2.11. Incomplete inventories fail before unmount; see
[the safe-removal research](research/safe-native-eject.md).

Host-path separation compares live backing relationships independently of persisted
Device Identity. Linux follows partition parents, all device-mapper/MD RAID backing
edges, bind aliases, and eCryptfs backing directories. Both paths use one mount-table
snapshot; repeated backing observations and a final mount-table check reject observed
changes. Shared physical leaves are rejected even when udev identity formats differ.
For Btrfs, a read-only filesystem query binds the mounted filesystem identity and
device count to its complete sysfs membership. Every member then follows the same
block-device graph. An open directory's kernel mount ID binds subvolumes and bind
mounts to the captured mount table even when filesystem device numbers differ.
Missing, cyclic, incomplete, and
unsupported graphs fail closed. Loop images, unknown virtual devices, Btrfs seed
layouts, and unresolved filesystem backing remain unsupported. Btrfs membership
changes and active storage reconfiguration also reject validation.
Persisted Device Identity and recovery journal keys are unchanged. Host recovery
validation remains mandatory during discovery; its failures identify the Host
location. See ADR-0190, ADR-0191, and ADR-0193.

All native safe-removal paths revalidate the retained Connection Generation before
calling the Host. Windows preserves Plug and Play veto details; macOS separately
checks whole-disk unmount and eject; Linux preserves UDisks2 busy and authorization
errors. A refusal before unmount keeps the generation available for a re-opened
read-only session. An unmounted-but-unconfirmed partial result expires it. See
ADR-0060.

All three native adapters implement the same generic SCSI VPD probe seam. Windows
uses SCSI pass-through against the selected Volume, macOS uses an IOKit SCSITask
anchored by current USB identifiers, and Linux uses SG_IO when permissions allow and
always exposes non-privileged udev properties. Storage returns standard inquiry
identity, page-0x80 unit serial, concatenated vendor data-page bytes, and opaque Host
properties. It neither parses an iPod plist nor assigns product-serial semantics.

Linux packages also ship an Application-owned, least-privilege udev rule. The rule
asks root-time `scsi_id` to read only VPD page 0x80 and publishes the result as an
opaque property; it does not grant raw-disk access. The Application Layer recognizes
that property for an Apple iPod and asks the user to install or refresh the rule when
needed.

### Dependency Rules (Storage)

`Storage` should not import:

```text
device_registry
iPodDB
iOpenPod
```

It is deliberately generic.

A useful test is:

> Could `Storage` safely manipulate an ordinary USB flash drive without knowing what an iPod is?

The answer should be yes.

---

## `src/iPodDB`

### Purpose (iPodDB)

`iPodDB` contains the iPod-specific database and binary-format layer.

It knows how to:

- parse iPod database bytes or streams
- represent their structures in Python
- validate records
- serialize records
- write compatible binary output
- translate database records into the common immutable Library contract

It should not contain application GUI logic.

iPodDB does not use Storage and does not know about iOpenPod. It accepts bytes or
generic binary streams and returns structured database data or serialized bytes.
iOpenPod decides when to read or persist those bytes through Storage.

The `ic_info` codec follows this boundary for Game Authorization Stores. It
authenticates envelopes, transforms device-bound values, reconciles account
sessions, and merges records in memory. Its cryptographic constants are small
packaged data resources; firmware execution is confined to the research lab.
The Application Layer owns the bundled source store and GUID, qualifies the
Active iPod, and coordinates recoverable Storage publication through the Games
workflow. See [ADR-0208](adr/0208-prepare-game-authorizations-with-a-standalone-codec.md).
Unverified family/firmware evidence requires a user-confirmed attempt rather than
disabling the action. The Application Layer selects a representative codec from
the identified model when family evidence cannot select one, preserves reported
identity, and rechecks captured values during authorization and installation.
See [ADR-0219](adr/0219-confirm-unverified-game-compatibility.md).

The Games Application Layer downloads and verifies the pinned preservation
release, then extracts its complete collection into persistent Host storage.
Install Games opens the bundled catalog only after that collection and authorization
preparation are ready. Subsequent clicks reuse the extracted files; Add validates
selected contents and publishes them through a Storage Transaction. Game payloads
are excluded from application assets and release sources. See
[ADR-0211](adr/0211-download-the-game-collection-on-demand.md).

The public `iPodDB.games` contract also owns Phase Library index and gameplay
analysis codecs. The Application Layer decodes verified audio and uses librosa
to generate typed events, with content-checked reuse (ADR-0210). Full-mix pitched
and percussive attacks remain available for native difficulty selection. An
optional six-source provider adds estimated vocal/guitar and other Phase Parts,
with recurring Phase Hooks guiding melodic preferences (ADR-0215, ADR-0217).
An explicit Settings setup can install an isolated optional Python runtime in
Host user data. Its child worker consumes temporary PCM and returns validated
Phase Parts, without device access. Optional failures retry on CPU or retain
acoustic analysis; provenance records the actual producer after analysis.
Cancellation and Storage failures still stop preparation. See ADR-0225.
One preparation retains its isolated worker and loaded model until completion or
failure; standalone calls still release their worker after one request. Storage
owns the process and its stdin lifetime pipe, which also ends a worker after
parent-process loss. CUDA inference can overlap one bounded CPU feature block,
while CPU and MPS remain serial. See ADR-0226.
One preparation-owned reader captures up to five upcoming compressed inputs on
the Host while the current Track is analyzed. Count and retained-byte limits bound
staging; oversized inputs and Host capacity failures retain direct device reads.
The capture supplies the initial source fingerprint. Persisted Phase metadata
receipts bind content provenance to source/chart paths and filesystem identities.
Library writes gate Phase preparation on changes to the selected Playlist or its
member audio inputs; unrelated writes retain the Phase selection precondition
without evaluating caches or discovering runtimes. Chart compatibility ignores
CPU/CUDA/MPS placement and matching wheel build suffixes, including legacy
provenance, while preserving the actual producer record. Request-scoped Skip
actions stop unfinished work and continue publication with only fully verified
completed charts and cache hits. Unfinished Tracks stay in the Playlist but are
omitted from the Phase Library until a later relevant edit. See ADR-0239.
Matching receipts exclude retained inputs from audio reads, analysis and transaction
content dependencies. Membership or ordering changes rebuild only the companion
index; fresh analysis retains full source hashes and transaction preconditions.
Legacy or damaged receipts fall back to content verification. Device reads stay
serialized and caller callbacks stay on the coordinator. See ADR-0227 and ADR-0232.
Whole-mix measurement can run concurrently with confirmed CUDA source analysis
for the same Track. Immutable compact evidence meets source Parts only in final
chart selection. CPU/PCM bounds retain serial execution on constrained inputs;
managed capability comes from validated live responses, not installation receipts.
Only the preparation caller invokes application callbacks or changes fallback
identity. Cancellation joins all mix work. See ADR-0228.
Phase activity and audio-duration ETA snapshots follow the preparation caller
through Library write progress to shared status controls. Optional request-scoped
worker telemetry identifies the live backend without granting scheduling or
publication authority. The estimate covers this preparation stage only. See ADR-0229.
Audible percussion anchors competing attacks and receives a bounded magnitude
preference; melodic evidence remains available through drum breaks (ADR-0222).
Pulse tracking and full-mix energy remain independent of those preferences.
Detection novelty stays separate from encoded spectral magnitudes. Shipped
frequency ranges and one shared amplitude scale preserve the band ordering that
seeds native lane choices (ADR-0221).
A Phase designation is part of the semantic Playlist; the
Application Layer enforces one selection and prepares companions using final
database identities. The normal Library Storage Transaction publishes those files
with the databases. Installed-game discovery is shared by Games and the Playlist
editor. See [ADR-0209](adr/0209-publish-phase-companions-with-the-library.md).

### Common Library interface

`iPodDB.library` provides the source-independent `LibrarySnapshot`, Track, Playlist,
and optional `PhotoLibrary` records. They are ordinary frozen dataclasses with
semantic enums, boolean flags, and explicit units. Other Library Sources can
construct the same records without database documents or Qt objects. Optional
source-specific detail records preserve diagnostics without weakening the common
contract.

`IPodLibrary` is the iPod source adapter. It parses caller-supplied iTunesDB or
iTunesCDB bytes, translates the known metadata, links artwork, and privately retains
the lossless documents and physical source artifacts. iTunesCDB is the sole Library
read authority on late devices; firmware-facing SQLite artifacts are never merged
back into the semantic snapshot.
The adapter's `snapshot` is the editable Library data published in Active iPod state;
the adapter itself stays in the private device connection. `artwork_read` and
`photo_read` return typed relative byte-range plans and decoders for caller-supplied
bytes. The Application Layer supplies Device Registry capabilities and performs
validated Storage reads. The source adapter knows neither dependency.

Database reads accept up to 1 GiB per artifact so existing oversized Libraries can
still be inspected. Device Registry's database size capability limits prepared
writes independently: 64 MiB for larger-memory models and 32 MiB for the remaining
models. Oversized writes report the selected iPod's hardware limit before publication.

Application and GUI consumers import the public contract, never the binary-format
packages. Preferences inspection separately consumes the public `iPodDB.preferences`
contract and `iPodDB.device_time` evidence types (ADR-0097 and ADR-0098); their
implementation submodules remain private. Genius generation and browsing consume
the public `iPodDB.library.genius` contract (ADR-0176–0178), rather than its payload
codecs or SQLite implementation. Snapshot construction and edits do not change the
retained databases.
Sync captures the effective Analyze for Genius setting at start. On supported
iPods, the enabled setting requests audio profiling, graph regeneration, and
automatic Mix rotation; the disabled setting leaves ordinary Library preparation
to retain and reconcile existing Genius data (ADR-0199).
The progress view can skip unfinished audio analysis for the current Sync through
a request-scoped signal. Completed profiles remain cached and participate in
ranking; remaining Tracks use metadata candidates (ADR-0200).
Source-bound Library Drafts now provide semantic preparation over the existing
lossless writer path. Analysis returns changes and required resources; preparation
reconciles retained records and verifies finalized output without opening paths.
Caller-owned readable content and output buffers allow bounded hashing and range
reads while Storage manages private Host files for overflow beyond preparation
memory budgets. Small resources and the default iPodDB buffers remain in memory.
See [ADR-0117](adr/0117-spill-prepared-library-content-to-host-storage.md).
Dataset 3 is authoritative for Playlist relationships. Library preparation makes
dataset 2 agree before and after requested edits, preserving flat Podcast Episodes
there. Repairs appear in Review even without semantic edits; reparsed output must
match before publication (ADR-0223).
The Application Layer exposes background Review Changes with revision checks,
grouped diagnostics, and cancellation. Physical Sync remains separate. See
[Library contract](library-contract.md), [Library writing](library-writing.md),
ADR-0019, and ADR-0021.

Firmware sidecar records, readers, and positional remapping live in the separate
`iPodDB.sidecars` package. It depends on neither Library types nor filesystem or
application code. `library._sidecar_projection` converts its results into Tracks
and Playlists; the Library interface re-exports the captured-input type and
capture/preservation helpers needed by application workflows. Raw document types
and format readers belong to the sidecar package. See ADR-0100.

Native Genius payload codecs live in `iPodDB.genius`; typed SQLite table documents
and firmware Mix retention live in `SQLiteDB`. `library.genius` exposes explicit
Genius update intent outside the semantic Snapshot. Preparation coordinates MHIT
IDs with Classic Extras or the complete SQLite set; unchanged bytes and Unknown
Data remain retained. Saved Genius Playlists use the sidecar package without
automatic import or consumption. See ADR-0176 and [Genius data](ipod-genius.md).
ADR-0177 adds separate immutable Genius Browse state beside that Snapshot.
Canonical Genius Playlists, saved sidecars, and Classic binary or SQLite Mixes can be displayed
without becoming a second editable Library. The application captures optional
sources through Storage; the GUI receives collection and Track identities only.

ADR-0178 adds an Application Layer generator for all music in the completed Sync
Library. Device Registry gates the explicit regeneration intent; iPodDB receives
typed graph data and preserves existing Mixes when no replacement set is supplied.
The application captures Classic root Extras with source preconditions and includes
its prepared output in the same Storage Transaction as iTunesDB. Ordinary affected
Track removals and replacements capture this companion for pruning as well.
Default no-op serialization and ordinary metadata edits retain their existing
preservation behavior. The graph generator creates no collections itself.
ADR-0184 adds Application Layer genre Mix proposals and explicit manual/automatic
ownership. Manual additions use Library Workspace intent; Sync applies Count and
Expiry to automatic Mixes. Selective iPodDB Mix edits preserve unmentioned native
records. Ownership and age records publish with the Library through Storage.
Creation requires confirmed native Mix support and a supported Classic or SQLite target;
saved Genius Playlist creation remains separate.
ADR-0289 adds Classic MHYP Mix authoring with explicit target permission, mirrored
binary records, candidate pruning, initialized result thresholds, and twelve total
slots. Classic uses root Extras.itdb and never a Nano SQLite Library directory.
ADR-0291 adds independent Mix artwork qualification and explicit `GeniusMixArtwork`
Library Draft intent. Application composition injects a byte-only renderer that
generates covers on demand from the Add Mixes painter for owned Mixes; no generated
PNG assets or pixel cache are retained. iPodDB reconciles reverse image identities and
native image formats after final binary/SQLite Mix reconciliation; Storage
publishes covers with the native data and ownership. Track artwork stays separate.
ADR-0187 adds fixed Focus, Love, Energy, and Relax Mix proposals. Library preparation
reuses the source-bound Genius Audio Profiles already computed for candidate ranking;
unavailable profiles supply no mood seeds. The GUI marks mood availability as
pending analysis, and final preparation enforces the ten-seed minimum. Love also
requires an explicit title or album cue. Native playback may leave the seed set.
ADR-0290 replaces those mood rules with rhythm, dynamics and texture evidence and
requires sparse-vocal evidence for Focus. Optional inference reuses one installed
instrument-analysis worker per preparation on bounded, distributed calm-candidate
samples. Version-2 source-bound Host profiles retain only compact measurements and
provider identity. Unknown vocals do not qualify for Focus. The ranker balances
feature families and excludes gain-sensitive MFCC0; native graph reachability and
ownership remain unchanged.
ADR-0185 adds explicit collection removal intent to the Library Workspace. A
canonical Genius Playlist is omitted from the reviewed Library draft; a matching
saved sidecar is recoverably removed through Storage. Selected native Mixes use
selective native removal, with matching ownership removed in the same transaction.
ADR-0186 reconciles Track deletion across these representations. iPodDB performs
bounded canonical membership and seed repair; saved sidecars are transformed from
captured bytes against the prepared Library's final persistent identities and
Track order. Storage publishes those changes with the database and any ownership
cleanup. Collections emptied by deletion are removed; surviving order, duplicates,
native identities, and Unknown Data remain retained.

ADR-0179 extends candidate generation with Elephant-Ear-style Genius Audio Profiles.
The Application Layer analyzes prepared Host media or retained device media through
Storage's pinned read-only inputs. A bounded, disposable Host cache retains compact
successful profiles with analysis version and source facts. Audio vectors stay
outside iPodDB and outside Synesthesia's runtime-only Track Analysis contract.
ADR-0292 lets retained Tracks with uncached profiles use a verified Host counterpart
from committed Sync Details or the current reviewed comparison. Both file
observations remain publication dependencies. Original Host profiles use separate
cache identities; correlations grant no media-write authority. Missing/stale Host
sources fall back to device audio, and optional decode failures rejoin bounded
device admission. Prepared incoming media keeps priority.
Cache lookup precedes worker admission, so only uncached Tracks enter audio-analysis
progress. After commit, matching published size and SHA-256 associate prepared Host
profiles with final iPod identities using Storage's verified output fingerprints.
This adds no device media read, and a cache failure cannot undo a committed Library.
A continuously refilled pool of two to six workers decodes and profiles Tracks
(ADR-0271). At most two device Tracks are in flight, and only one reads from the
device at a time while the other is profiled (ADR-0274). Staged Host captures may
use every worker. Result collection, progress, and cache writes stay on the
preparation thread. Per-Track source validation and cancellation still apply
before any profile is accepted.
The pure generator compares body features and outro-to-intro transitions, retains
metadata fallback, and supplies stable artist/album keys with native spacing rules.
Device analysis identities are rechecked before staging and publication; cache
evidence never authorizes mutation. The application composition owns decoder and
cache dependencies. No new dependency or runtime Elephant-Ear package is required.

The Application supplies the selected Device Profile's binary database version to
`WriteTarget`. Library reconciliation may expand a short Track header only to
represent requested fields within that capability. The shared MHIT definition owns
the size policy for creation and expansion; the low-level writer continues to
preserve retained extents. New Library Tracks use the supplied profile's layout,
with the generic creation default reserved for callers without a profile. Later
artwork and browse fields participate in the expansion decision before Track
editing. Optional native IDs have explicit older-layout policies; required semantic
values and existing dataset relationships cannot be silently omitted.
Unknown bytes and unchanged records remain intact, and missing capabilities block
unrepresentable edits instead of dropping playback evidence. See ADR-0144 and
ADR-0145. These sizes are authoring policy, not universal firmware limits.
Mini 2G and full-size iPod 5G/5.5G select the standard 624-byte layout through
database baseline `0x30`, following maintainer-supplied compatibility evidence
(ADR-0171). Mini 1G and other older profiles retain their existing baselines.

### Lossless round-trip requirement

When a selected, exactly identified iPod has no Library database, the Application
Layer can request `iPodDB.library.create_empty_library` with explicit Device
Capabilities. It builds through the shared definitions and ordinary Library
preparation, including signatures and any CDB/SQLite artifacts. Storage publishes
the complete set with create-only preconditions and retained transaction recovery,
before activation. Discovery never writes; existing databases are not inputs to
initialization or replaced by it. See ADR-0173 for directory creation and recovery.

Unknown Data is expected in real iPod databases. If a database is parsed and then
serialized without an application edit, the output must reproduce the original
bytes exactly. This includes unknown fields, unknown Chunks, flags, ordering,
padding, and any other retained bytes.

iPodDB therefore preserves the original encoding needed for lossless serialization
alongside the values it understands. Merely encountering Unknown Data is not a parse
error and must not cause normalization or cleanup. Structurally malformed or
truncated data is a separate condition and may produce a typed parse error.

Each database family's shared Chunk Definitions are the single source of truth for
known fields. A `ChunkDefinition[HeaderType]` owns its Header Marker, purpose,
versioned header sizes, extent convention, body kind, ordered child groups, field
offsets, binary data types, sizes, defaults, requirements, and converters. Every
known Chunk must have a complete definition. Each family has exactly one
`DatabaseDefinition[RootHeaderType]` that aggregates the root Chunk, all known Chunk
Definitions, and all MHSD dataset definitions for both parsing and writing. Parser
definitions add MHOD decoding behavior without creating a second structural
registry, header map, policy flag, or compatibility path.

The shared reader follows one definition-driven structural path for iTunesDB,
ArtworkDB, and PhotosDB. Unregistered Header Markers follow one explicit Unknown Data path: a
structurally valid, length-delimited opaque Chunk. The shared writer owns the inverse
recursive structure, including validation and length and child-count repair. Format
writers vary only where their MHOD payload encodings genuinely differ. Shared binary
structure machinery owns field reflection, parsing, writing, retained-short-header
behavior, and exact floating-point retention so reader and writer implementations do
not depend on each other. Parsed Chunks retain their raw header, body, original
decoded payload references, and source suffix so centralization does not weaken
lossless round trips.

iTunesCDB is framing around that single iTunesDB path, not a second Chunk parser:
the root header remains physical, the child extent is one bounded zlib stream, and
the framing is restored before physical signing. `iPodDB.SQLiteDB` owns generation
and validation of the five late-iPod SQLite projections and the Locations checksum
book from a checked Library Snapshot and typed native metadata from the same checked
CDB. The latter carries firmware categories, native container preferences and rule
bodies, dates, and chapter bodies without exposing them as editable user Playlists.
Generation supplies Original-compatible schemas for missing artifacts, browse ranks,
and group aggregates before optional device postprocessing. For existing artifacts,
typed captured bytes retain firmware schemas, version rows, and metadata absent
from the CDB while its checked projection updates owned fields. Integrity and
relationship checks cover the complete artifact set before signing; see ADR-0141
and ADR-0150. Its Interface returns
artifact names with bytes; it knows neither device paths nor persistence. Device
Registry chooses required artifacts and per-artifact checksums. iOpenPod maps those
artifacts to device-relative paths and publishes them through Storage. It captures
existing companions with their Review-bound fingerprints but never projects them
into the editable Library Snapshot.
Browse-group IDs follow Original's positive sequential allocation while Track and
user Playlist persistent identities retain their native meaning. A Sync may request
SQLite regeneration without a CDB edit; this explicit Library Draft intent still
captures all companion-file preconditions and publishes one complete verified set
through Storage. Unchanged CDB bytes remain retained. See ADR-0147.
During preparation, iOpenPod may inspect a retained Locations Checksum Book and
its Locations file as device-bound signing evidence when `HashInfo` is absent.
Those reads do not project SQLite Library state. See ADR-0122.

HASHAB CDB signing includes the published scheme 3 in its normalized digest.
Verification recovers the stored envelope's random bytes rather than comparing
against a new fixed-random signature. The same envelope verification supports
Locations Checksum Books over their aggregate digest. It does not change ordinary
no-op preservation or introduce device repair during reads. See ADR-0169.

Each public parser returns a `DatabaseDocument[RootHeaderType]`, which is the parsed
root `ParsedChunk` rather than a wrapper or a second writer model. A consumer finds a
`ChunkSelection[RootHeaderType, SelectedHeaderType]`, applies an immutable typed
header, prefix, payload, or child edit, and replaces that selection in the Database
Document. The matching writer accepts that same document type directly. Selections
remain anchored to the root even when found within another selection, so callers do
not recursively rebuild ancestors. A selection becomes stale after its selected
branch is replaced and must then be reacquired explicitly.

Every understood MHOD payload representation has one corresponding inverse encoder.
An unchanged representation uses retained source bytes; an edited representation
must pass its registered typed encoder. Context-dependent MHOD meanings are resolved
and validated before unchanged-byte preservation, so moving a Chunk cannot bypass
its new parent contract. Writers own derived binary values such as extents, child
counts, string lengths, and payload entry counts.

Suggested structure:

```text
iPodDB/
├── library/
│   ├── models.py
│   ├── database.py
│   ├── artwork.py
│   ├── photos.py
│   ├── _photo_projection.py
│   ├── _photo_analysis.py
│   ├── _photo_writing.py
│   ├── _sidecar_projection.py
│   └── _projection.py
├── sidecars/
│   ├── __init__.py
│   ├── models.py
│   ├── codec.py
│   └── remapping.py
├── Shared/
├── ArtworkDB/
│   ├── Builder/
│   ├── ithmb.py
│   ├── Parser/
│   ├── Shared/
│   └── Writer/
├── PhotosDB/
│   ├── Builder/
│   ├── Parser/
│   ├── Shared/
│   └── Writer/
└── iTunesDB/
    ├── Builder/
    ├── Parser/
    ├── Shared/
    └── Writer/
```

---

### `iPodDB/Shared`

Contains code shared between multiple iPod database formats.

This may include:

- binary readers
- binary writers
- endian helpers
- string encoding utilities
- binary field definitions
- common record types
- validation helpers
- common exceptions
- shared constants
- generic parser utilities

Examples:

```python
BinaryReader
BinaryWriter
RecordHeader
ParseError
WriteError
ValidationError
```

This layer should remain database-format-oriented rather than application-oriented.

---

### `iPodDB/ArtworkDB`

Contains support for iPod artwork-related databases and associated structures.

```text
ArtworkDB/
├── Builder/
├── Parser/
├── Shared/
├── Writer/
└── ithmb.py
```

#### `ArtworkDB/Shared`

Contains common artwork database definitions shared by parsing and writing.

Potential contents:

- artwork record models
- image format descriptors
- pixel-format definitions
- artwork IDs
- image dimensions
- thumbnail metadata
- database constants
- record tags
- format/version definitions

The parser and writer should both depend on these shared structures.

Example conceptual models:

```python
ArtworkDatabase
ArtworkRecord
ArtworkFormat
ArtworkImage
ThumbnailRecord
```

The shared package should contain **representation**, not I/O orchestration.

The immutable Artwork Index is an internal source projection over the lossless
Database Document. It resolves image and Track database IDs to format IDs and exact
iTHMB byte ranges in constant time. The adjacent iTHMB decoder consumes one
already-bounded byte payload plus an explicit layout and returns owned RGB pixels.
Neither component accepts a path, reads a filesystem, selects a Device Profile, or
constructs a Qt object.

Only type-2 thumbnail containers provide display locations and Artwork Display
Times. Pixel reads use the primary MHNI byte count, independently of allocation.
Reverse Track relationships must be unambiguous; direct image IDs remain separate.
The Library source resolves explicit names through one bounded Artwork path
contract shared with preparation and capture. It preserves supported nested paths
and never invents a filename. `IPodLibrary.artwork_file_paths` separately exposes
known metadata references for write-time inventory, including locations omitted
from display projection; the Application Layer owns their Storage capture.
Generated allocations receive independent prefix,
overlap, size and native thumbnail-count checks. See
[ADR-0203](adr/0203-validate-artwork-file-references-and-allocations.md).

#### `ArtworkDB/Parser`

Responsible only for turning artwork database bytes or streams into structured
Python objects.

Conceptually:

```text
bytes
  ↓
ArtworkDB Parser
  ↓
ArtworkDatabase
```

Responsibilities include:

- reading headers
- decoding record structures
- validating lengths
- handling database versions
- resolving references
- reporting malformed data
- preserving unknown fields and Chunks exactly

The parser has no device file access.

Its output should be reusable independently of the GUI.

Example:

```python
database = ArtworkDBParser.parse(data)
```

or:

```python
database = ArtworkDBParser.parse_stream(stream)
```

#### `ArtworkDB/Builder`

Responsible for constructing new writable Chunks and Database Documents through the
same registered definitions used by the parser and writer. Construction does not
belong in a writer module. iTunesDB follows the same Builder/Parser/Shared/Writer
package pattern.

Known Device Profiles supply the first ArtworkDB's creation policy through the
Application Layer's write target. iPodDB creates the standard datasets and declared
native or application-only cover representations without existing artwork files,
while retained documents keep their original variants and Unknown Data. Profiles
without native cover support use iOpenPod's fixed `F1060` representation only for
application browsing; Device Registry capability claims remain unchanged. Older
Track layouts use reverse ArtworkDB links. Persistence still uses the reviewed
Storage Transaction. Nano 6 creation uses the verified Original root value 2 and
omits newly generated auxiliary image records; existing root values and auxiliary
records remain retained. Device Registry supplies that explicit creation policy
for both cover and Photo records. See
[ADR-0033](adr/0033-create-artworkdb-from-catalog-capabilities.md),
[ADR-0118](adr/0118-write-application-artwork-for-non-cover-devices.md), and
[ADR-0147](adr/0147-restore-late-ipod-firmware-write-compatibility.md). When
Rockbox Metadata Support is enabled, Sync and ordinary Library saves separately
embed changed metadata and covers in prepared media; non-cover profiles use a
120x120 grayscale JPEG. Ordinary saves capture the preference in their immutable
request and publish tag edits with the Library transaction. Metadata-only edits
preserve embedded covers; clearing artwork also removes its file-tag copy.

Artwork Display Times group an image's representations by playback position.
The public read contract can list times and select one exact group without
exposing Chunks. Explicit timed assets retain references to existing groups and
emit authored groups in ascending time order. Device Registry supplies separate
chapter layouts; timed preparation completes the union of cover and chapter
representations while retaining existing bytes. Native Chapter sets are
F1028/F1029 for Video 5/5.5, F1055/F1029 for Classic and nano 3, F1071 for nano 4,
and F1073 for nano 5. Overlapping cover and Chapter layouts share pixels; nano 3's
F1029 representation is added during explicit timeline preparation. These sets
enable the existing Chapter flag coordination, including CDB and Extras on
nano 5. MHIT artwork count reflects the
distinct saved image times for changed relationships. Ordinary cover refresh preserves
later groups. The Metadata Editor previews groups lazily and applies one complete
sequence through its existing Library Draft. Its artwork selector uses current
Chapter titles instead of a free-form timestamp input, and the Chapters table
shows visible-row thumbnails. Chapter edits preserve unmatched image groups;
mixed selections require explicit shared artwork intent. Host playback selects
the latest ordinary time key reached by playback or seeking, while the Chapter
index requests exact Chapter groups. Provider invalidation and Track changes
discard the previous selection. A draft-aware application loader publishes an
immutable artwork snapshot before updated Tracks reach views, resolves negative
draft identities on the existing worker pool, and delegates retained group reads
to the device loader. Draft replacement, reset, and disconnect invalidate caches;
unrelated metadata edits leave them intact. Device identities remain positive, and
preview does not write device files. Native playback support remains dependent on
device and firmware evidence. See
[ADR-0138](adr/0138-edit-artwork-by-display-time.md) and
[ADR-0139](adr/0139-complete-timed-artwork-formats-and-counts.md), with Chapter UI
and Host preview policy in
[ADR-0204](adr/0204-edit-and-preview-artwork-through-chapters.md).

The raw MHNI key is named `image_time_key`; firmware cursor transforms never enter
the serialized value. iPod Track Details expose a separate Native Chapter Index
without changing editable Chapter metadata. Explicit timed artwork on targets
with chapter representations coordinates known Chapter flags only when a
recognized named Chapter structure exists. Unknown flags and opaque structures
remain retained, and index/time mismatches produce diagnostics. Direct artwork
lookup is exclusive for a nonzero stored reference, even when unresolved; only
zero selects the reverse Track relationship. See
[ADR-0202](adr/0202-adopt-native-artwork-and-chapter-semantics.md).

During cover preparation, iPodDB automatically reconciles conflicting MHIF image
sizes when the fixed-size encoding, individually validated retained MHNI
representations, and captured thumbnail ranges establish a supported layout.
Native F1061 targets author 55-by-55 visible pixels with 112-byte rows, independently
of retained MHIF sizes. Normal saves and Sync correct evidenced legacy geometry
through a separately verified iPodDB repair pass: genuine 56-pixel content is
resampled into fresh shards, while correct 55-pixel content can retain a larger
allocation. Source dependencies and untouched file prefixes stay protected.
Missing or ambiguous sources remain unchanged with diagnostics; the same-time
primary representations can supply replacement pixels. See
[ADR-0218](adr/0218-author-and-repair-native-f1061-geometry.md).
Packed RGB formats with an explicit row
stride may have visible dimensions smaller than the validated raster without
requiring full or exactly centered content; new images still fill the selected
output layout. Other codecs retain their existing geometry rules. Preparation
corrects affected MHIF fields, and the native F1061 pass may also relocate corrected
representations without changing old file bytes. Publication uses the existing
Storage Transaction without a separate confirmation. Parsing and serialization
remain lossless; preparation records the automatic repair separately from user
metadata edits. Other unverifiable authoring layouts still block preparation. See
[ADR-0111](adr/0111-correct-evidenced-artwork-format-sizes-during-preparation.md),
[ADR-0124](adr/0124-accept-validated-mixed-f1061-layouts.md), and
[ADR-0131](adr/0131-accept-bounded-visible-dimensions-in-packed-artwork.md).

#### `ArtworkDB/Writer`

Responsible for serializing structured artwork data back into the iPod format.

Conceptually:

```text
ArtworkDatabase
      ↓
ArtworkDB Writer
      ↓
bytes
```

Responsibilities include:

- calculating offsets
- calculating record sizes
- encoding fields
- writing headers
- generating compatible binary output
- validating output before commit

The writer should produce bytes or write to a generic binary stream.

Actual safe persistence to a device belongs to Storage under iOpenPod coordination.

Example:

```python
data = ArtworkDBWriter.serialize(database)
```

iOpenPod can then give those bytes to Storage as part of a reviewed Storage
Transaction. This keeps the format writer independent from host filesystem details.

---

### `iPodDB/PhotosDB`

Contains the lossless parser, writer, builder, and definitions for the on-device
`Photos/Photo Database` artifact.

```text
PhotosDB/
├── Builder/
├── Parser/
├── Shared/
└── Writer/
```

PhotosDB uses the same evidenced nested MHFD-family Chunk and MHOD layouts as
ArtworkDB, so shared Header and payload representations remain one source of binary
field knowledge. PhotosDB owns a distinct root Header type, Database Definition,
Chunk-definition graph, parser context, and public parser/writer seam. This keeps
the two artifact types statically and dynamically distinct without duplicating all
known field offsets.

The parser and writer accept and return data only. The common Library adapter
projects PhotosDB into immutable semantic Photo records and reconciles its supported
draft edits over the retained document. Device Profile format selection, iTHMB or
full-resolution image I/O, allocation, and safe publication remain Application
Layer and Storage concerns. See ADR-0052 and ADR-0053.

---

## `src/iOpenPod`

### Purpose (iOpenPod)

`iOpenPod` is the main application.

It is distributed as one application. Device Registry, iPodDB, and Storage are
internal packages with enforced dependency direction, not separately installed or
versioned products.

It owns:

- application startup
- application state
- user-facing workflows
- domain services
- Qt models
- GUI composition
- theming
- internationalization
- application assets

### Active iPod and Sync behavior

Storage may discover several connected iPods, but the GUI presents them through the
Device Picker and the user selects one Active iPod. iOpenPod loads and operates on at
most one Active iPod at a time. Selecting a different iPod cancels safe-to-cancel
work, invalidates the previous Filesystem Session, clears device-scoped state, and
opens a new session for the selected iPod.

After selection succeeds, the Application Layer stores the selected Volume Identity
in global settings. When a later discovery finds no Active iPod, it automatically
runs the ordinary selection workflow only if exactly one ready Device Candidate has
that Volume Identity. Device Candidate IDs remain scoped to a Connection Generation
and are never persisted. A missing, unready, or duplicate match leaves no Active
iPod; there is no visible setting for this restoration behavior.

Sync is primarily Host-to-iPod. It compares a Host Media Library with the Active
iPod's iPod Library, presents a Sync Review, and applies the selected additions,
removals, conversions, metadata updates, and artwork changes. Supported iPod-to-Host
behavior includes Back Sync of ratings and related metadata, exporting iPod-only
Tracks, and exporting images. These reverse-direction operations do not make Sync a
general two-way conflict-free replication system.

The implemented pre-Sync entry point begins with Host Media Scan. Sync with Host
first opens a modal media-folder dialog. Accepting it persists the staged choices,
starts one background scan of the selected folders, and opens the full-window Sync
Workspace for progress, selection, and Review. The scanner covers the enabled audio,
video, Photo, and Playlist types. macOS AppleDouble `._` metadata companions and
`.AppleDouble` directory contents are excluded before inspection or cache reuse,
including explicit selections; Playlist references cannot add them. Both ordinary
and linked-folder traversal skip those metadata directories. Other dot-prefixed media files and folders
remain eligible. The scanner enumerates a
canonical file catalog before reading metadata, reuses a checksummed application
cache entry only when path, media kind, size, and modification time still match, and
then repeats the metadata-only enumeration. New or changed audio and video files also
receive a cancellable, bounded raw Chromaprint algorithm-2 fingerprint from `fpcalc`;
new and changed files are inspected by a bounded pool of at most eight workers so
independent metadata reads and fingerprint processes can overlap without moving
progress publication, cache mutation, or final validation off the owning scan worker.
The bounded queue replenishes as files finish, so a slow file does not block later
work behind a batch boundary. Cancellation stops queued work and reaches running
inspections through cooperative checkpoints. The fingerprint is retained in the
Host source adapter and its versioned cache for
later Sync matching. A changed catalog becomes a scan diagnostic and the best-effort
snapshot remains available for Review; Sync execution revalidates current source
facts before any device write. This preserves the metadata-first reuse pattern
without making cloud-backed folders fail on ordinary source churn. The cache is not
source authority. Completed inspections checkpoint at least 30 seconds apart and on inspection
exit, including cancellation. The next scan enumerates fresh file facts before reusing
those hints; cancellation never publishes a Library Snapshot. See ADR-0082 and ADR-0168.

Within each enumeration pass, folder-artwork discovery reuses Storage's directory
entry observations from media discovery. Artwork lookup retains only plausible cover entries;
an empty listing is also reusable. The final pass always obtains fresh observations.
Explicit file selections without a folder listing retain their separate artwork
lookup. Scan logs report enumeration, artwork, and inspection timings and cache use
to distinguish slow filesystem metadata from repeated media reads. See
[Host Media Scan performance](research/host-media-scan-performance.md).

Directory traversal uses at most four workers with bounded pending work.
Explicitly selected Host paths resolve through symbolic links once at scan setup.
Each folder also offers Follow symbolic links, disabled by default. Opt-in graph
traversal carries each selection's media types, recursion, and link permission
together, reuses filtered listings when scopes overlap, and detects cycles using
observed directory identities. Canonical target paths and regular-file identities
prevent duplicate media inspection. Indirect Playlist links, unsupported reparse
points, and Device Path links retain their restrictions. Scan issues remain visible
beside Select Media and Review. See ADR-0132.
Ordinary Windows UNC shares and mapped network drives are supported Host media
sources, as are network filesystems mounted at ordinary POSIX paths. Storage media
operations opt into these filesystem paths while installation helpers retain their
local-only defaults. Native extended UNC targets returned by authorized symbolic
links are normalized to ordinary UNC spelling; explicit device or extended-length
namespace inputs remain rejected. Users do not need to copy their entire Host
Media Library locally, although existing per-file capture and preparation can
still use temporary Host disk space. Source identity checks, pinned reads,
cancellation, and failure handling remain in force. See ADR-0136.
Overlapping folder selections share one listing
per directory per pass, with the union of the media types and recursion settings
that apply at that path. Explicit files reuse an existing observation when possible.
Storage can filter unneeded filenames before requesting metadata while retaining
required directories and cover candidates; filesystem type information may still
require a lookup on some mounts. Directory identity and no-link checks remain in
force. Discovery and final enumeration publish provisional folder/file counts and
the current path at most ten times per second, plus a final count. Their progress
stays indeterminate until the total is known, and the messages retain translation
templates for live language changes.

External Host file drops on the main Library browser provide another entry to the
same workflow. A visible drop zone accepts supported filesystem folders and files
only while an Active iPod is available and the workspace is unlocked. Each folder opens
the same recursion and media-type settings as Choose Media Folders; canceling
abandons the drop. The dropped selection is temporary
and does not change the saved folder configuration. Explicit files are observed
through Storage and retained in the scan scope for later revalidation, without
enumerating sibling media. Playlist references outside that scope still require
the existing explicit review. Other application pages and the Sync Workspace do
not accept external media drops; internal Library drags retain their behavior.

Optional acoustic analysis does not gate explicit incoming Adds. Previously proven
Sync paths match before missing acoustic evidence is classified. Helper v7 permits
an empty fingerprint only alongside committed Sync Details and continues reading
v1 through v4. Converted Photos retain separate Host and iPod content digests; oversized
image containers are streamed into bounded PNG stills (ADR-0086). Photo originals
use Pillow's own pixel limits, while generated thumbnails retain their device-format
bounds. Shared Application Layer decoding reduces working images before orientation
and RGB copies; full-resolution preview shares publication's 64 MiB encoded-size bound. Sources
whose dimensions cannot fit PhotosDB use the same bounded PNG conversion (ADR-0130).
FFmpeg/FFprobe preflight applies only to incoming Tracks; fpcalc is a matching
aid. Storage's explicit best-effort Host enumeration retains independent readable
entries while checking directory identity. Inspection progress follows completion
order, and preparation reports reading, inspecting, converting, and verifying.
Artwork extraction streams the enclosing media, and FFprobe diagnostics alone do
not reject successful structured output. Captured Media Inspection retries once
with recognized container tag aliases if FFprobe stdout exceeds its limit. Stream
and Chapter observations, the deadline, and output bounds still apply. See ADR-0084.
FFmpeg runs strictly first; only an undecodable source packet earns a lenient
second pass whose skipped packets become a Track warning. Converted output must
match the source duration, copied audio (including stream-copy remuxes) must decode
for its reported length, and iOpenPod's own encoder output is always verified strictly.

Host path validation applies trailing-period, trailing-space, and reserved-name
restrictions only on Windows. POSIX album folders such as `Kendrick Lamar/DAMN.`
retain their exact spelling through selection, enumeration, Playlist resolution,
and source capture. Device Path validation is separate and unchanged.
Media preparation respects Host-native path spelling, selects a marked-default or
first-probe-order motion-video and audio stream when a container carries multiple
choices, and scopes FFmpeg options to the selected encoder. Removing extra streams
forces a prepared output and reports the selected streams as warnings. See ADR-0083.

Select Media also offers an explicit Media Stream Selection for each Host Track.
Its cancellable background inspection uses Storage's pinned metadata reads without
whole-file captures. Selected stream facts and indices travel with the reviewed
Sync Plan and are checked against the captured source during preparation. Explicit
choices request media preparation when different from the committed choice,
without changing removal authority. The chooser supports one motion-video stream,
primary audio and optional alternate audio for video, optional silence, and
supported separate subtitle and caption tracks. Audio-only selection retains one
audio stream. Common text subtitles can convert to dimensioned iPod text;
mixed text/caption output retains `tx3g` and `c608` sample entries. Durable Host
preferences survive comparison resets. Library Sync Helper v7 records the applied
choice digest after commit; older helpers remain readable. Metadata-only updates
retain that digest. Matching audio suggests a video candidate for explicit Review;
established Host paths retain their association. Changed video or selected-stream
source facts require preparation even with equal bounded audio fingerprints. See
ADR-0157, ADR-0158, ADR-0205, and [Choose streams for Sync](media-streams.md).

Text subtitle preparation lives in `app/media/subtitles/`. Pure per-format
converters recover words from demuxed packets; shared timing combines overlapping
cues and stages literal UTF-8 text through Storage. Automatic and explicit
preparation both convert supported text streams, retaining explicit exclusions.
The output is checked for actual text and timing, not just stream headers.
Unrecoverable text blocks that item's preparation with a visible explanation;
recoverable styling and timing losses are reported. See ADR-0160.

Storage owns Host directory enumeration, file observations, and read-only stream
lifetimes for metadata, Photos, and artwork. Media parsers receive seekable streams
or captured bytes instead of filenames. Storage pins the observed file and its path
components, checks for replacement or modification, and closes streams on failure
or cancellation. This permits metadata inspection without copying every selected
media file or loading it entirely into memory. Storage also launches fingerprint
processes against validated inputs and owns temporary device-scan captures.

Host scanning, music import, and Sync enrichment share `app/media/tags.py` for native
tag interpretation and common Track projection. Cache v16 retains recognized tag
values, including classification, TV/Podcast details, sorting, and lyrics. Videos
without useful native tags or timing can use bounded FFprobe metadata inspection
through a pinned, seekable Storage input without a whole-file capture. Successful
metadata is reused when optional fingerprint analysis must be retried. Unchanged
decoded caches remain in memory under a Storage file-revision hint, and unchanged
catalogs are not rewritten. Embedded artwork availability is separate from absence;
failed observations cannot request cover removal. See ADR-0099, ADR-0123, ADR-0133, and
[Host tag coverage](host-media-tags.md).

Per-Track EQ is owned by explicit Library edits. The pure `iPodDB.library` interface
maps typed built-in IDs to canonical MHOD7 text, while the Library model retains
raw text for lossless preservation. The Track editor and table share translated
labels; unknown and mixed values remain untouched unless explicitly replaced.
Host metadata comparison/merge and media replacement preserve the retained EQ.
The existing v1 Sync digest format remains compatible, and EQ-only edits do not
schedule embedded media-tag writes. See
[ADR-0246](adr/0246-edit-track-eq-with-canonical-presets-and-preserve-it-during-sync.md).

The Host Library Source projects scanned Tracks, Photos, and Playlists into the same
immutable `iPodDB.library.LibrarySnapshot` records used by the iPod source. Absolute
Host access paths remain in source-specific `HostMediaSource` records or descriptive
common locations; they do not grant device access. Playlist references outside the
selected media catalog (including excluded media types and subfolders) pause the
worker at a review dialog. Available entries can be accepted
or denied individually or in bulk. Only accepted supported files are inspected and
made available to Playlist membership. M3U/M3U8, PLS, XSPF, WPL, and ASX/WAX/WVX
parsing consumes bounded Storage reads. Ordinary Windows UNC and mapped-drive
filesystem references are supported, including Windows UNC file URLs and relative
references from network Playlists. Remote file authorities remain rejected on
POSIX Hosts, where network media uses mounted filesystem paths. Storage rejects
non-file URLs, device namespace syntax, indirect links, reparse points, and special
files. Approved external audio/video files are inspected through private Storage captures tied to
the reviewed file identity. Approval never recurses into another Playlist or carries
over through the cache to a later scan. See ADR-0074 and ADR-0136. Track inspection
prefers bounded embedded artwork and otherwise records a deterministic common
folder-level cover for lazy,
source-validated Host presentation. The Sync Workspace shows scan progress and, on
completion, presents a dedicated, read-only Host browser. It is made from the same
page and model classes as the iPod browser but is
not a source choice in the normal sidebar. Its Library Workspace, Playlist tree,
Track models, and Photo loader are source-isolated, so the Active iPod Library Draft
remains loaded. Host Photo reads
run through the shared asynchronous, byte-bounded presentation pipeline and reject a
file whose observed size or modification time changed after the scan. See ADR-0063
and ADR-0064 through ADR-0067.

In Select Media, the shared Album and collection pages use a full-page detail mode.
An ordinary card click opens artwork, metadata, bulk Sync Selection actions, and the
existing Track table with standalone search. The browser has no lower Track pane or
vertical splitter. Back retains the browser instance and its query, sort, grouping,
view mode, and position. Card checkbox and modified selection gestures remain in the
browser, and selection regrouping does not change an open detail page. See ADR-0072.

The iPod Library View Mode setting defaults to iTunes 11 style. Whole Page Table
uses that same detail page for iPod Albums, Artists, Genres, TV Shows, and Music
Videos, including Albums opened from Artist and Genre list views. Layout changes
reuse the existing browser and Track table, preserving their models and iPod
actions. Sync Selection controls remain exclusive to Select Media, whose layout
does not follow this setting. iTunes 11 style inserts an album-colored Track list
below the selected Album's grid row and pushes subsequent rows down. It displays
Track number, title, rating, and duration with artwork on the right. Artists and
Genres instead use list-only browsing and `CollectionAlbumList`: a collection
heading, counts, playback/queue intents, and lazily materialized Album sections.
The sections reuse `InlineAlbumPanel` Track selection, activation, and drag behavior
with two columns, no rating, a title and year, and artwork on the left. Genres add
an Album Artist byline and use smaller artwork. Existing Track actions bind to each
materialized section. Only Tracks matching the selected collection enter the rows
and header actions. See ADR-0235.
TV Shows uses single-cover cards and detail artwork from the first Track with
artwork in the show. Its iTunes 11 `InlineTVShowPanel` specializes the shared Album
panel with Season tabs, Season-specific cover/colors, and virtualized episode
rows. Rows place number, release date, and duration beside title and a two-line
elided description. Season changes preserve the expanded grid row and scope its
playback/queue actions to the displayed episodes. Other layouts retain all show
Tracks. Host browsing and Select Media retain their existing layout policy.
See ADR-0238.
Music Videos reuses `LibraryPage` and its Album grid, single-cover artwork,
sorting, search, and inline/detail layouts. Its `AlbumListModel` has an explicit
Music Video scope, also used by the page's Track filter. Album actions and drags
resolve the summary's Track identities so matching audio Album names cannot cross
that scope. Host browsing and Select Media share these Album components while
retaining their own presentation and selection policy. See ADR-0237.
Movies opts into `TrackPage`'s grid/list toggle, defaulting to artwork/title cards
in `TrackGridView`. Its existing table and grid share a filtered Track model and
search, retaining selection when switching. Single clicks only select cards;
explicit actions use the shared Track action and drag bindings. This presentation
is independent of the Library View Mode setting. See ADR-0236.
The choice uses the existing Host settings and individual
iPod overrides, and applies immediately. See ADR-0126 for setting precedence.

When an Active iPod is available, the pre-Sync workflow then runs an iPod Media Scan.
The Application Layer loads the versioned, checksummed
`iPod_Control/iOpenPod/library-sync-helper.json` through the Active connection and
indexes it by persistent database Track ID and Photo ID. An entry is reusable only
while its Device Path, size, and filesystem-aware modification time still match.
Only missing or stale Track entries require bounded Chromaprint calculation.
Native fpcalc reads pinned, seekable device inputs through Storage without a
whole-file capture. Device decodes are serialized, and connection and source checks
remain mandatory. Host-only analysis adapters retain the bounded capture fallback.
Cached entries need one current stat; content analysis also rechecks facts after
the read. Confirmed absence of audio is reusable under the same file-fact gates;
other failures remain retryable. See ADR-0156.
Full-resolution Photo files use
Storage-calculated SHA-256 fingerprints; Photos with only packed iTHMB
representations report that exact correlation is unavailable.

The helper retains optional Sync Details—last successful Sync time, Host path hint,
Host size and modification time, source and device formats, and conversion status.
Scanning existing media never invents those facts. The current Library database is
fingerprint-checked before helper publication, and publication uses an atomic,
generation-checked Storage write. Invalid helpers remain untouched for explicit
recovery. A separate iPod Analysis Cache in Host storage retains completed analysis
for repeated pre-Review scans, including on read-only devices. It is bound to device
and Volume identities, validates current file facts, checkpoints on cancellation,
and contains no Sync Details. Host Photo records carry matching SHA-256 evidence in
Host Media Scan Cache v17. Versions 9 through 16 migrate while retaining reusable
Acoustic Fingerprints and Photo records. Track metadata is refreshed once to
recover previously unread native ratings. Pre-v14 Playlist interpretations are discarded so even
unchanged Playlists are reparsed once and previously excluded network references
and valid POSIX names become available without editing the source. See ADR-0083 and
ADR-0136. Older no-cover records
are reinspected once to distinguish absent artwork from previously unrecorded
decoding failures. Long Acoustic Fingerprints use a lossless bounded binary
encoding in Host cache v16 and helper v7; readers retain prior decimal support.
Host cache v16 and iPod Analysis Cache v2 also retain confirmed no-audio results,
independent of metadata completion and without inventing matching evidence.
Host cache v16 records Playlist metadata completion explicitly. Failed reads are
retried; successful parsing with rejected references remains reusable. Older
warning-bearing Playlist entries are reparsed once because they do not distinguish
read failures from parser diagnostics. An absent Photo digest represents incomplete
analysis to retry without invalidating other cached media. Photo and cover images
over Pillow's pixel limit become individual scan issues; cover selection tries
readable alternatives and preserves unavailable-artwork evidence. See ADR-0168.
The Host Media Scan Cache, iPod Analysis Cache, and Library Sync Helper have no
aggregate encoded-byte or decoded-fingerprint-byte ceiling. Their checksums,
record-count limits, and individual fingerprint validation remain enforced. These
application catalogs are separate from the model-specific limits on prepared
firmware database writes, even when the helper is stored on the iPod. See ADR-0143.
An iPod Media Scan upgrades a v3 Library Sync Helper in
memory by reusing unchanged device records without recapturing media. Because v3
does not contain a committed iPod Track tag or artwork baseline, migration does not
stamp the current Track as that baseline; until a successful Sync records v4
provenance, Sync conservatively compares current Host and iPod Track semantics.
The next writable helper publication writes v7, retaining existing v4 provenance.
None of these caches is part of the common Library Snapshot or grants
permission to mutate a device. See ADR-0065 and ADR-0123.

After both scans complete, the Application Layer prepares one immutable Sync Plan.
It first uses the proven Host path hints in Sync Details so changed content remains
associated with the iPod item produced by the previous successful Sync. Remaining
Tracks correlate through unique Acoustic Fingerprints; remaining full-resolution
Photos correlate through unique Image Content Fingerprints. Missing, conflicting,
or non-unique evidence produces Needs attention rather than a guessed action.

Sync Duplicate Groups retain matching candidates on either or both sides and their
established pairs. A user resolution explicitly names one-to-one pairs, separate
Host Adds, and independent iPod Removes. It cannot claim an established pair,
reuse an identity, or silently pair leftover candidates. Unmentioned ambiguous
Host candidates are skipped and unmentioned iPod candidates are retained, allowing
unrelated selected work to continue. Playlists containing skipped ambiguous Host
candidates retain their current membership, including after an explicit skip
resolution; excluding a paired metadata Update still retains its chosen Playlist
mapping. Separate files with matching audio remain
independent selection candidates, including different Album entries. Normalized
Host-path deduplication applies only to repeated discovery of the same source;
Playlist occurrences keep their distinct identities and order.

Sync Review automatically opens duplicate choices when selected Host candidates
still have ambiguous relationships. Those groups and their selected Host files
appear before optional duplicate cleanup. Cancelling the dialog preserves the
pending selection; the execution action returns to these choices until the user
applies a match, separate Add, or Skip. Unselected ambiguous groups do not prevent
unrelated Sync work. This also prevents automatic Podcast work from making a Sync
appear to honor selected songs that would otherwise be silently skipped.

Duplicate Review distinguishes established matches from unresolved choices. It
compares Host and iPod copies by Album, follows the selected Host file's existing
match, and explains Match, Add, and Skip beside the choice. File paths and removal
controls expand separately; playback and Playlist history remain available before
an explicit removal. Narrow windows stack the comparison vertically.

An explicit pair derives a user-confirmed Update so successful execution publishes
durable Sync Details even when metadata is unchanged. Matching Acoustic Fingerprints
retain Track payloads; independent tag and artwork policy still applies. Existing
Track identity and playback state remain attached to that Track. Explicit removals
use the ordinary Library and Storage removal contract, including removal of that
Track's Playlist occurrences, without redirecting them or merging playback history,
ratings, or positions. Resolution choices are tied to the comparison generation and
are revalidated before execution. If the verified prepared artifacts contain no file
changes, an explicitly enabled unchanged review revalidates its captured source and
dependencies without a Storage Transaction. Atomic helper publication then commits
the association; failure reports an uncommitted association. See ADR-0127.

Host-only items are Add, and iPod-only items are Remove. For a correlated item with
Sync Details, the current Host size and modification time are compared with the Host
facts recorded by that successful Sync. For Tracks with unchanged Host file facts,
current iPod semantic tags are compared with the fingerprint committed in Sync
Details. If the iPod has changed, a background worker rereads that Host Track before
finalizing an Update. Migrated v3 helpers without a committed baseline compare
current Host and iPod tags conservatively; other older helpers retain the
Host-fact gate. Changed Host facts compare scanned Host tags with current iPod tags.
Artwork is compared independently using the Host cover digest and the previously
committed iPod artwork identity, so a folder-cover change can also produce Update.
Existing Acoustic Fingerprints independently determine whether a Track requires
new media preparation. Different fingerprints request replacement; equal fingerprints
retain the media even if its container facts changed. This intentionally accepts
re-encodings, changes after the bounded analysis window, and video-only changes.
If either fingerprint is unavailable, changed Host file facts request replacement.
Migration reuses existing fingerprint evidence without introducing a new baseline. Tags/artwork-only
updates retain media locations and payloads; lyrics and optional Rockbox tags share
one verified file rewrite, whose final size is reflected in iTunesDB.
Native lyrics display capability or Rockbox Metadata Support enables automatic
Sync lyrics work. Explicit Library lyrics edits remain independent of that
capability and carry clearing intent even when the binary projection has no text.
MHOD 10 is retained unidentified text, never a lyrics cache. Lyrics remain in
media tags, with lazy reads for display; unrelated full-tag edits preserve them.
SQLite Extras lyrics rows use verified media evidence. See ADR-0270.
Classic-incompatible ID3v2.4 lyrics layouts automatically convert to ID3v2.3 in
Storage-owned staging and pass full-text and native-layout verification again.
Version-specific metadata may be lost on the iPod copy; Host sources and encoded
audio remain unchanged. No setting or confirmation is required (ADR-0206).
Unchanged iTHMB artwork is retained. Separate Host and committed iPod tag fingerprints prevent
repeat Updates after device normalization. An applied Rockbox policy records whether
embedded tags and the device-specific cover representation need refreshing.
See ADR-0120. Photos retain
the file-fact Update rule. A unique content match without Sync Details is also In sync
for the current comparison without inventing provenance. A mutable Sync Selection
then captures desired iPod membership without changing the comparison or Host Library
Snapshot. Correlated Host items start selected, Host-only items start unselected, and
iPod-only removal candidates start unchecked in Review. The final selected Sync Plan
is presented in collapsible Track and Photo action groups with virtualized detail
tables, search, and action/media filters. Final Review exclusions belong to Sync
Selection and skip actions without changing desired Host membership. Group
checkboxes select matching items, while Select All and Select None apply across
filters. Needs attention and In sync remain non-actionable. Changing the Active
iPod clears the comparison. Sync Selected reserves the clean Library Workspace,
captures transcoder and Sync settings, revalidates the selected plan and source
facts, and prepares media concurrently on the Host. Independent preparation
failures retain existing device media while other selected changes may proceed.
Incoming Tracks pass iPodDB's per-Track metadata validation before entering the
shared Library Draft. Metadata-only Updates validate changed fields and current
Host source facts independently. Sync validates classification with the same
retained audio/video family choices as the metadata editor (ADR-0088), separately
from ordinary editable fields. Compatible classification changes retain media;
incompatible changes and invalid metadata still fail per item.
Invalid items retain their Host path, readable
Track context and validation reasons in the result; failed replacements retain
their device media and successful Sync Details. Cancellation, disconnected
Filesystem Sessions, shared Library validation and publication failures still
follow the existing stop/recovery contract.
The optional Calculate missing BPM setting consumes tempo from the existing
Genius audio-analysis pass after media preparation. Both options share decoding,
profiles, caching, cancellation, and skip control. BPM also works independently
of native Genius support. The pass covers new and retained music in the final
Library; only zero BPM is filled. Host BPM takes priority and existing iPod BPM
survives an absent Host tag. Smart Playlists are evaluated after enrichment.
The ordinary tag writer finalizes optional Rockbox tags for both incoming and
retained files before database serialization. Verified tag-only rewrites retain
their acoustic profiles under the published file identity. The normal Sync helper
publication records final iPod metadata while preserving raw Host baselines and
any unrelated unsynced device edits. Refresh Library reads established history
without running another acoustic scan.
Large reviewed Track selections use successive verified batches sized against
available Host staging space. Each commit releases its preparations. Earlier
commits survive cancellation or recovery of a later batch. The final batch
reconciles Host Playlists using the complete selection and the committed Track
identities. See [ADR-0293](adr/0293-bound-host-track-staging-during-sync.md).
An isolated Library Draft carries successful media, Photo, artwork, and Playlist
changes into the existing issued Library Review and ordered Storage Transaction.
The Library Sync Helper is updated only after verified publication. Device writes
remain sequential; the USB bus is not used for parallel transcoding. See ADR-0066,
ADR-0067, ADR-0070, ADR-0076, and ADR-0119.

Ordinary Library saves that remove Tracks also prune an existing Library Sync Helper
after verified commit, preserving valid surviving evidence and Sync Details without
creating new history. A missing helper stays absent; a helper refresh failure
reports a warning about the saved Library. When the same save retags retained media,
pruning accompanies the existing transactional helper update so its recovery
fingerprint remains valid. Preparation and cancellation before publication leave the
helper unchanged.

Playlist Review exposes individual selections, iPod targets, name changes,
membership counts, ordering changes and skipped reasons. The pure Playlist Sync
planner uses successful associations before unique case-insensitive names; explicit
choices can select a supported existing target or create a new Playlist. Competing
selected claims cannot update the same target. Track selection remains independent.
Changed sources block only affected selected Playlists. Library Sync Helper v7 adds
one-to-one pairs of path-derived Host Playlist IDs and persistent iPod Playlist IDs,
while retaining v1–v6 readability. Verified writer identity mappings resolve new
Playlist IDs before helper publication. Unchanged accepted matches use the existing
verified no-op Library path. Failed and skipped changes do not advance matches.
See ADR-0159.

During execution, the progress page exposes safe cancellation. Finite Sync work
reports processed counts, totals, units, and the current item through `WriteProgress`,
including source validation, metadata updates, artwork preparation, Podcast feed
refreshes, media location allocation, Photo packing, and Host rating Back Sync.
Handled skips count as processed; interrupted work is never reported as complete.
Nested Podcast artwork activity retains its enclosing counts. Rapid sequential
updates are throttled while preserving the first and final counts. Each phase has
its own total; device flushing and other operations without a measurable total
remain indeterminate. Draft and resource work belongs to the Library build step,
including retries, without moving back to media preparation. Completion replaces
the progress steps with a dedicated result screen showing the actual Sync outcome,
saved change counts, and messages grouped as errors, warnings, and information.
Warnings alone do not change a successful outcome. Technical details retain diagnostic
codes and every affected item reference. Restore Previous Library, Retry Cleanup,
and Keep Current Contents remain available when the result requires them.
**Save Sync report** exports the complete displayed outcome and diagnostics as
UTF-8 text through Storage's atomic Host-file writer, including all references
hidden by compact message previews. Cancelling export or failing to save the
report leaves the Sync outcome intact. Pending recovery survives
restarts in device journals, with no Host setting. Discovery lists affected iPods
without preventing selection of other devices. Selecting an affected iPod requires
a restore-or-keep choice before metadata repair or Library loading. Recovery can
restore an unreadable Library through a freshly validated Storage session. Keeping
current contents retires the journal through Storage after explicit confirmation,
retains recovery copies, and reloads without metadata repair. An unreadable current
Library is reported separately from recovery. Cleanup accepts only terminal
transactions and preserves current contents. Selection first classifies all active
journals, then automatically cleans matching committed or restored transactions
only when no malformed or unfinished journal requires recovery attention. Discovery
remains read-only, and foreign or declined journals remain untouched. An actual
cleanup failure reports its cause and journal location with Retry Cleanup;
successful cleanup needs no reminder. See ADR-0089 and ADR-0093.

Device selection captures playback sidecars through Storage. iPodDB projects
understood playback records and On-The-Go Playlists over its retained database
snapshot; repeated projection never accumulates deltas. Selection immediately runs
Library preparation and saving before exposing the Active iPod, independently of
Draft mode or later Sync. The Application Layer archives
consumed sidecars as inactive `.bak` companions before recoverably removing their
active inputs in the same Storage Transaction. Loaded fingerprints and inventory
changes gate publication. Recovery restores the database, sidecars, and previous
backups together. Parse or commit failures stop selection; verified commits with
cleanup or flush warnings remain successful. Explicit recovery reloads show the
actual restored or kept database without consuming its sidecars again. Unconsumed
positional files retain ADR-0085's conservative
remapping rules. See ADR-0100 and [the sidecar contract](playback-sidecars.md).

Select Media and Review share a storage bar above their content. It combines the
Active iPod's last observed Volume capacity with the selected Sync Plan and captured
media file sizes; changing a selection performs no filesystem I/O. Incoming Tracks
use the current transcoding settings, scanned duration and format, and Device Profile
limits to estimate output bytes when a conversion can be inferred. Compatible copies
and sources without enough facts retain their Host size; full-resolution Photos use
Host size. Variable-rate encoding, lossless compression, and video CRF output can
deviate from these estimates. Metadata-only Track Updates do not count as media
replacements. Removals and replaced files use scanned iPod sizes, and shared files are
credited only once after their last scanned reference is removed. The bar explicitly
labels this a provisional iPod storage estimate, identifies unresolved items excluded from the
projection, and reports provisional over-capacity values.
Artwork, packed Photo representations, database growth, and temporary transaction
space are not estimated. This preview is not a capacity validation or a guarantee
that Sync execution will fit. Storage validates actual prepared transaction space
before publication. Changing the Active iPod clears the estimate.

Long-running discovery, parsing, comparison, transcoding, copying, backup, and Sync
work must not block the GUI thread. iOpenPod owns progress, safe cancellation, and
stale-result rejection. Low-level work must expose enough state for iOpenPod to stop
at a safe point rather than killing a write arbitrarily.

Backup capture reserves the current Active iPod against connection changes and
Application Layer device writes without marking all device activity busy. Its
read-only Backup Session retains the identity-bound Filesystem Session but not the
Device Coordinator state lock, so browsing, artwork, Host export, Library
preparation, and playback range reads can continue. Restore and Restore Recovery
remain exclusive. See ADR-0041.

Suggested structure:

```text
iOpenPod/
├── app/
│   ├── device_controller.py
│   ├── photo_controller.py
│   ├── playback_controller.py
│   ├── core/
│   ├── models/
│   ├── playback/
│   └── services/
│
├── assets/
│   ├── fonts/
│   ├── glyphs/
│   └── images/
│
└── GUI/
    ├── delegates/
    ├── dialogs/
    ├── pages/
    ├── widgets/
    └── presentation/
        ├── i18n/
        └── theme/
```

---

### `iOpenPod/app`

Experimental Firmware Mod planning and pure composition live in `app/firmware`.
The mod panel and device-load registry capture are disconnected from the active
workflow. Device Summary shows observed firmware identity and conditionally offers
bootloader setup or Universal Classic Firmware installation. Current versions hide
their actions; existing releases offer updates labelled with the target version.
Both use bundled assets and perform no firmware network requests. The Apple
catalog controller, stock offers and package downloader have been removed.
`app/firmware/paths` owns the persistent Host location for prepared images and
installation records. Device mutations stay in Storage and remain independent
of Library Sync. The fixed-size mod composer and generated C registry are
separate from the universal release installer. See
[ADR-0283](adr/0283-bundle-universal-classic-firmware-and-remove-stock-offers.md)
and [Firmware mods](firmware-mods.md).

`app/firmware/classic_update` is an offline qualification experiment for the
original Classic family-33 2.0.1 IPSW. It checks exact package and payload digests,
manifest identity, observed update parameters and the padded image's partition
bound, then describes the vendor transfer bytes. It performs no device I/O and
provides no execution or retry authority. Its wire encoding is distinct from a
qualified installation workflow. `app/firmware/classic_upload` validates retained
recovery material and journals intent and acknowledgement around each command.
It never retries, resumes an existing journal, or reboots on completion/failure.
A temporary lab RAM helper has verified the complete proposed write preimage and
all 93,515,776 bytes after a successful stock reinstall. Physical interruption
recovery remains outstanding.
Storage owns a separate SCSI Session for bounded, serialized
native commands. Its Windows adapter holds the retained Volume GUID handle under
an exclusive volume lock, verifies disk and SCSI identity, respects adapter
alignment and transfer limits, and invalidates access on ambiguous completion.
An initial Windows access denial can authorize a bundled native helper to open
that USB Volume and duplicate its handle into the normal-user process. The helper
contains no firmware protocol; identity checks, locking and commands remain in
the existing channel. See [ADR-0297](adr/0297-authorize-windows-volume-opens-with-a-native-helper.md).
macOS retains the selected IOKit SCSI interface across a non-forced partition
unmount and obtains exclusive access. Linux retains an exclusive whole-disk
handle alongside its SCSI generic handle. Cleanup releases these handles.
Existing Filesystem Sessions must close
before exclusive access; the Application Layer owns any installation protocol
and persistent progress journal. Standard reads through this transport have been
qualified on the family-33 Classic. Its first vendor upload also completed, booted
stock 2.0.1 and passed independent full-span firmware and library comparisons.
That success does not qualify other models or interrupted-upload recovery. See
[ADR-0276](adr/0276-own-exclusive-scsi-sessions-in-storage.md) and
[Classic update research](research/classic-stock-update-source-path-2026-11-17.md).

BootROM DFU has no Mounted Volume. Storage therefore also owns a USB Control
Session over retained native interface handles, with bounded immutable setup
requests, serialized transfers, cancellation-safe buffer lifetime and connection
invalidation. The Windows adapter retains the complete Apple driver interface
path, including any mux suffix. A Host writer lease coordinates Storage clients;
Apple's driver permits a second native open despite share mode zero, so this is
not the exclusive-volume guarantee of the SCSI Session. Exact-device checks,
boot-image selection and persistent handoff records now belong to
`app/firmware/bootloader_install`. A separate Device Summary action guides the
qualified Classic through DFU, installation, readback and normal-mode return.
`bootloader_controller` owns the background worker and device reservation;
the GUI cannot close a live writer. The filesystem session is retired before
DFU and normal-mode return requires fresh discovery. All three Hosts use bundled
libusb. Windows falls back to the installed Apple driver only before protocol
transfers, with ambiguity and connection checks. macOS retains the libusb context
for process lifetime. Linux keeps sysfs identity and a wrapped descriptor; a
one-time polkit helper can install a narrowly scoped udev rule when needed.
The app opens devices and transfers as its ordinary user. Each native open
rechecks the observed USB connection before transfers. Physical qualification
of the new libusb paths and Linux permissions remains pending. See ADR-0296.
The application bundles a
pinned loader delta, a parameterized RAM writer and a non-secret identity record;
no runtime dependency on lab tools or a user's retained image exists.
Unfinished handoffs retain the selected updater family and expose read-only
result checks without a Mounted Volume. Exact Classic source targets 24/1.1.2,
33/2.0.1, 35/2.0.4 and 38/2.0.5 migrate to one common bootloader body through
`shared_bootloader`. Its source deltas and RAM writer are pinned together.
Setup selection uses model/serial independently of OS reports; overlapping 35/38
models remain unresolved until SysCfg inspection. Device Summary identifies historical
loader receipts and hardware families as last verified in DFU through tooltips. The Bootloader
Report mod measures plaintext NOR before Apple's OS entry and publishes the
retained marker, complete executable hash and SysCfg identity through native
SysInfo VPD XML. The Application Layer's `bootloader_report` parser accepts only
current transport bytes, binds identity and qualifies both marker and hash.
Discovery replaces this report on refresh; saved SysInfo files cannot provide it.
The UI tooltip identifies it as Reported by firmware, not cryptographic attestation. A current
negative report overrides old receipts; only absent reports allow the legacy
receipt path. See ADR-0284 and ADR-0287.

The shared Classic layout now gives OSOS a 16 MiB disk slot and linked mods a
4 MiB Mod Memory Region. The Application Layer owns these shared bounds and
pure image composition; Storage retains exclusive device-write ownership.
The builder relocates the intact AUPD/hash tail within the existing partition
and reserves only actual linked RAM use from Apple's heap. Bootloader 2.1.0 is
the expanded release's installation prerequisite; old installation journals
retain their release-specific lengths. See ADR-0285.
The offline builder's optional appearance mod adds native Settings resources,
qualified rendering hooks and embedded reversible bitmap changes. The firmware
owns its independent appearance preference; the desktop application's device
mutation boundary remains Storage. Default Light and failed-save behavior are
defined in [ADR-0286](adr/0286-switch-classic-appearance-through-native-settings.md).
Hardware identity is checked separately from retail model names and the common
OS's compatibility identity. Previous custom loaders are upgrade sources; only
the current shared body produces an already-installed result. The shared loader
has now booted the existing 2.0.1 and common 2.0.5 OS on one physical family-33
MB565. The writer verified NOR and unchanged bytes outside its boot span; normal
USB installation of the common firmware preserved library databases and visible
disk layout. The user confirmed About, menus/clickwheel and headphone playback.
Other families remain physically untested and power-loss recovery unqualified;
all four are enabled by project-owner direction under ADR-0282. See
[ADR-0279](adr/0279-guide-classic-bootloader-unlock-through-device-summary.md) and
[ADR-0281](adr/0281-share-classic-os-and-bootloader-artifacts.md).
See [ADR-0277](adr/0277-own-retained-usb-control-sessions-in-storage.md).

The Classic loader extension accepts an explicit unsigned OS container with
target, length, read-count and unkeyed CRC checks. The initial loader installation
still requires BootROM authentication; subsequent custom OS builds require no
device signing. FirmwareFS's padded virtual file size is distinct from the body
length used for allocation and reads. Schema 2 uses a common `CLSC` target and
2.0.5 OS bound; schema 1 remains readable for migration. After successful shared
OS validation, the loader adapts two words in the copied SysInfo handoff without
changing native driver identity or SysCfg. `classic_shared` owns pure common OS
framing and complete 2.0.5 firmware composition. `scripts/firmware/build_classic`
ports the independent About row into that base offline. `shared_release` unpacks
the complete bundled image, including OS and resources, with bounded decompression.
It checks the complete release hash and retains the result in Host application
data. Preparation works offline with an empty cache and has no download fallback.
`shared_install` owns the normal-USB plan and durable command-intent receipts
through Storage. `shared_controller` reserves the selected
device, retires its Filesystem Session and runs the worker; Device Summary opens
the separate guided Install universal 2.0.5 dialog. A qualified current Bootloader
Report enables installation without a same-Host receipt. Legacy firmware with no
report requires that receipt. The retained SCSI Session repeats this decision
against fresh device bytes before any write. Cancellation ends at the first update command;
uncertain commands are never retried. An acknowledged upload and finalizer
complete the workflow after the restart request, including a missing restart
reply. Legacy fully uploaded receipts are completed locally when reopened.
The completion dialog offers Close while the iPod restarts. The
common OS's observed 38/2.0.5 selects Device Registry's 2.0.5 contracts without
changing its physical generation. See ADR-0282,
[ADR-0278](adr/0278-allow-host-built-unsigned-custom-firmware.md) and the
[native boot-path evidence](research/classic33-unsigned-boot-path-2026-11-17.md).

`app/services/media_tools` selects native installation channels from Storage's Host
observations. `MediaToolsController` performs background executable checks and
asynchronous package-manager invocations; `GUI/dialogs/media_tools_setup` presents
the opt-in setup and bounded logs. Storage owns shared executable discovery,
including standard package locations outside a GUI process's PATH. No device
session participates in setup. See [Media-tool setup](media-tools.md) and ADR-0103.

Host-only settings retain separate executable path overrides for FFmpeg, FFprobe,
and fpcalc. Application composition supplies one configured lookup to tool checks,
Host and iPod media inspection/fingerprinting, Sync, Album conversion, and
Synesthesia. Workers read immutable path choices rather than the settings store.
An explicit choice precedes automatic Storage discovery and remains selected when
execution fails; clearing it restores discovery. Existing per-operation tool
captures remain valid for that operation, while subsequent lookups see saved edits.
See ADR-0140 for override precedence and failure behavior.

`app/scrobbling` owns typed service clients, native credential-vault access, durable
account-scoped capture/delivery state, and the background controller shared by
Maintenance and Sync. It consumes committed Library Snapshots through a
connection-checked Device Coordinator interface. Storage persists the Host queue
and serializes its writers; lower boundaries have no network-service knowledge.
Last.fm date adjustment is delivery state, persisted before submission separately
from original playback evidence. See [Scrobbling](scrobbling.md), ADR-0101, and ADR-0102.

Optional Rating Feedback shares that queue and workflow but has independent
observations and receipts for each service/account. One default-off Scrobble Ratings
setting controls Last.fm Love/Unlove and ListenBrainz Recording Feedback. Capture
coalesces the latest committed music rating before Sync removals, even without new
plays. Last.fm sends artist/title directly. For ListenBrainz, bounded read-only
media access supplies embedded recording IDs; the service client resolves missing
IDs. Resolved identities and acknowledgements are persisted separately from listens
in queue version 4, retaining older queue history. The setting is independent of
Host-file rating Back Sync. See ADR-0268 and ADR-0269.

Contains the non-visual application layer.

```text
app/
├── core/
├── models/
├── playback/
├── podcasts/
└── services/
```

#### `app/core`

Contains foundational application infrastructure.

Potential contents:

- application bootstrap
- application context
- configuration
- settings
- logging
- dependency wiring
- application paths
- global enums
- shared application exceptions
- task/executor setup

Application infrastructure chooses policy for settings, logs, caches, Backup
Snapshots, and temporary files according to the standard conventions of Windows,
macOS, and Linux. Global settings use Storage's generic Host configuration-file
boundary for platform path resolution and atomic byte replacement. They are not
device-facing operations and do not use a Filesystem Session. Other application
file categories remain separate decisions.

Portable iPod settings use an application-owned document captured during device
selection. SettingsService resolves individual overrides over Host values and
typed defaults; the Settings editor reads its chosen scope independently of the
effective runtime values. DeviceController reserves and saves changes in a worker,
and DeviceCoordinator binds publication to the Active iPod Filesystem Session.
Storage verifies atomic replacement against the captured file revision. Selection
and disconnect propagate effective-value changes; only confirmed saves update the
device layer. See ADR-0126 for eligible settings, inheritance, and error handling.

`ApplicationStatus` is the process-wide seam for user-visible statuses. Callers set
the default text or publish and clear source-owned statuses containing text, optional
determinate or indeterminate progress, and an optional named action. Action requests
are emitted by source and key; callers handle them without passing callbacks or
widgets through the status model. Immutable active-status snapshots retain arrival
order. The visible status rotates every four seconds when several sources are active.
Statuses may carry a safety warning, rendered prominently beside progress. While
warnings exist, only those sources rotate; other statuses remain in the popup.
New eligible sources appear immediately; updates preserve the rotation position and cadence.
Clearing or expiring the visible source advances to the next, and the default returns
when none remain. `MainWindow` adapts the current text to the shared `QStatusBar`.
Shared status controls render its progress and action, while the corner button opens
a live, scrollable popup with the same controls for every active status. Closing the
popup does not clear statuses. Pages do not create local status strips or receive a
status-bar widget.

Application updates use that shared status interface. The Application Layer
selects an Update Backend from evidenced Install Channel and embedded standalone
identity, authenticates release policy, and coordinates the Library Draft/work
guard. Generic exact-file replacement and installation-use locks belong to
Storage's Host boundary, independently of Filesystem Sessions. Portable helpers
own replacement after acknowledged shutdown and commit health before device work
resumes. Sparkle owns macOS bundle installation through a typed native bridge.
Installed Python packages select compatible PyPI wheels from bounded index metadata.
A separate Python helper waits for authorized shutdown, takes exclusive installation
ownership and delegates the exact wheel to a package manager targeting the same
interpreter. It verifies the installed version and device-free runtime before
relaunch. Standard UV tool installs use UV's tool upgrade with their receipt-bound
directories. Editable checkouts and unsupported managed environments cannot
authorize replacement. Package-manager failure retains diagnostics, without claiming the
transactional rollback provided by standalone helpers. See ADR-0113.
No updater may mirror a user's installation directory or infer ownership of
adjacent files. See [Application updates](app-updates.md) and ADR-0109.

Examples:

```python
AppContext
AppSettings
ApplicationPaths
ApplicationStatus
```

This is where the application's major services and models can be constructed and wired together.

Example dependency composition:

```text
Storage
DeviceRegistry
DeviceCoordinator
DeviceController
IPodLibrary
SyncService
PlaybackController
PlaybackBackend
Qt Models
ThemeManager
I18nManager
       ↓
   AppContext
```

The GUI can receive this application context or selected dependencies rather than importing global singletons.

The desktop entry point paints a loading window before importing the context and
main window. Each composition stage runs on the GUI thread. Storage reclaims stale
Host staging workspaces on a worker. The main window owns the update health
handshake and constructs Settings on demand. See
[ADR-0299](adr/0299-show-launch-progress-before-desktop-composition.md).

#### `app/models`

Contains application-facing models.

These may include:

- Qt item models
- application state models
- view-facing models
- queue models
- device models
- track models
- album models
- playlist models
- sync-plan models

Examples:

```python
TrackModel
AlbumModel
PlaylistModel
DeviceCandidate
DeviceDiscovery
ActiveIPod
LibrarySnapshot
SyncPlanModel
```

For Qt views, this is where implementations such as these belong:

```python
QAbstractListModel
QAbstractTableModel
QAbstractItemModel
QSortFilterProxyModel
```

Models should expose data and state.

`LibraryWorkspace` owns metadata, device-name, Playlist, Photo, artwork,
song-addition, and Track-removal drafts, supported Smart Playlist matching, and
atomic application of changed rules with their saved entries. The source-neutral
Playlist contract remains in `iPodDB.library`, where
the iPod adapter projects dataset selection, master naming, hierarchy, and smart
conditions. `PlaylistTreeModel` presents the hierarchy and validates scoped drag
data; GUI pages send editing intents to the workspace. Neither path edits retained
Database Documents or persists device files. The global Draft all changes setting
defaults to off. `LibraryWriteController` automatically prepares and accepts the
current draft after edit observers finish; enabling the setting retains manual
Review Changes and Save to iPod. The sidebar hides Review Changes while off.
Both modes use `DeviceCoordinator` for background preparation and a verified,
recoverable file transaction through Storage. Failed attempts retain the draft,
open diagnostics, and wait for correction or an explicit retry. See ADR-0073.
The shared preparation path refreshes supported Smart Playlists with Live updating
enabled against the completed desired Library before database preparation. Full
Sync and quick or manual Library saves publish those entries in the same transaction.
Playlists with Live updating disabled retain saved membership. Each pass uses one
time and the input draft's saved Playlist memberships; unsupported rules and firmware-managed Playlists remain
preserved. No-change Sync also reaches this step. See ADR-0142.
The request identifies evaluated retained live Smart Playlists. iPodDB reconciles
their matching native counterparts even when only a noncanonical copy has stale
membership, preserving per-copy occurrence metadata (ADR-0213). Dataset-2
definition conflicts follow dataset 3 under ADR-0223. Pure serialization remains
byte-exact; preparation reports and reconciles counterpart differences.
Sync also carries an explicit database refresh intent. SQLite targets regenerate
their companion artifacts under ADR-0147; non-SQLite targets with Tracks rebuild
retained sort-4 Albums indexes under ADR-0148 and ADR-0194. A retained index may
omit its jump table; refresh preserves that layout while validating any existing
table and rejecting duplicate or orphan records. The GUI exposes **Refresh Library**
when no changes are selected. iPodDB derives contiguous Album groups and verifies
their indexes; the Application Layer and Storage retain ordinary review, signing,
source validation, and recoverable publication. Default no-op drafts and ordinary
serialization remain byte-exact.
Successful saves automatically clean their committed transaction's recovery files.
A cleanup failure reports the retained journal and underlying reason while keeping
the Library saved. Automatic saves open warning diagnostics, and reloading the iPod
automatically retries cleanup without reapplying the draft. See ADR-0093.
The exact issued review binds captured resources and dependencies to song,
thumbnail, ArtworkDB, PhotosDB,
iTunesDB/iTunesCDB, and SQLite companion publication followed by obsolete-media
removal. `MusicImporter` inspects compatible
audio and embedded covers from one Storage-captured Host snapshot. It supplies
semantic Tracks and source content evidence; `iPodDB.library.media` owns native
codec mapping. `MusicImportController` applies a complete inspected batch only to
its captured workspace revision and Active iPod. Music import remains an
Application Layer capability with no GUI entry point, file picker, or progress
dialog. Imported drafts follow the same automatic or manual save policy.
Source paths are streamed again at save and must match the captured content hash
before publication. No conversion or Sync engine is involved. See ADR-0026,
ADR-0030, ADR-0031, and ADR-0032.
The separate Chaptered Track conversion copies a complete saved Music Album through
Storage to temporary Host files, encodes and verifies one replacement, then stages
its Prepared Media and source omissions in one Library Draft revision. The existing
Library save transaction publishes the new media and database before recoverably
removing the source files. See ADR-0095.
The controller captures one immutable Library Preparation Request with desired
state, source, and workspace revisions. Request/result contracts live independently
of Qt in `iOpenPod.app.library_write`. Entered writer stages support progress and
cooperative cancellation. Read-only inspection reports expose captured changes,
resource evidence, output hashes, and diagnostics; they cannot replay a write or
restore a saveable stale result. See ADR-0023 and `docs/library-writing.md`.

Library preparation and save progress retain typed stage counts through the
controller to the status bar and Review Changes. Known totals show stage progress;
unknown totals show activity without an estimated percentage. During saving,
“Do not disconnect your iPod” stays visible through verification and cleanup until
the controller reports its terminal outcome. See ADR-0164.

They should not perform arbitrary filesystem writes or contain widget logic.

Large-library models should support at least 10,000 Tracks without creating one
Python or QWidget presentation object per visible cell. Prefer immutable snapshots,
stable identifiers, cached normalized search values, derived aggregate models, and
proxy models over page-local copies. A whole-snapshot replacement should use one
model reset. Incremental workflows should emit proportionate model signals and
restore selection through stable identifiers rather than rebuilding widgets.

Views should be able to display the natural source order without an eager startup
sort. Expensive filtering, sorting, or aggregation must be measured at the target
library size, and long-running parsing or service work remains outside the GUI
thread.

#### `app/podcasts`

Private feed access uses one application-owned `PodcastAccess` shared with the
Controller, Sync executor and artwork workers. Credentials are transient inputs or
native Host vault entries keyed by canonical feed URL, never catalog fields. The
shared HTTP adapter validates each redirect and permits Basic credentials only on
the owning feed's exact HTTPS origin. Resource requests carry that feed context
explicitly. Public requests work without a credential store; typed failures retain
the existing failed-feed and failed-replacement safety rules. See ADR-0266.

Contains the device-aware Podcast Catalog and its external adapters. It exposes one
immutable Podcast Snapshot composed from explicit Podcast Subscriptions, refreshed
RSS/Atom metadata, independent Listening History, and Podcast Tracks projected from
the current Active iPod. Podcast Episodes and current device membership are runtime
projections and are never serialized in the subscription document.

The module owns normalized Podcast and Episode identities, deterministic document
encoding, bounded RSS/Atom and directory clients, and catalog reconciliation. The
Podcast Controller is the Qt-facing asynchronous adapter: it rejects stale work and
publishes typed snapshots but does not expose device paths or feed-parser objects.
Navigation refreshes reuse each Subscription's saved last-successful-refresh time
for 15 minutes. All Podcasts applies that cutoff per show; manual refresh bypasses
it, and failed attempts do not advance it. This does not persist Episode catalogs
or schedule background polling.
The GUI may project every subscription's Episodes into one newest-first All Podcasts
view, but each row retains its source Subscription and Episode identities so edits
remain ordinary catalog operations rather than synthetic persisted feed state.
Remote Podcast covers use a separate byte-bounded asynchronous artwork controller;
the GUI consumes owned RGB pixels and never performs network I/O. Device-recovered
Artwork IDs remain an ephemeral projection and reuse the existing iPod artwork
pipeline instead of being written into the subscription document.
Discovery uses that controller to resolve publisher covers from visible results'
feed URLs without subscribing or retaining Apple directory promotional images.
Episode rows carry their source show's cover URL and prefer Episode RSS images,
then device artwork, then show artwork while browsing. See ADR-0155.
The Device Coordinator performs fingerprint-checked writes through Storage to the
two independent versioned documents under
`iPod_Control/iOpenPod/Podcasts/`. Existing malformed or future-version documents
are preserved and make Podcast state read-only. See ADR-0037.

Podcast media download, retention, and device publication do not belong to this
module's document writer. Typed Podcast Sync intent now enters the common Sync
executor, Library Draft, review, and Storage Transaction workflow before changing
iPod media or iTunesDB. Normal Sync includes all subscriptions' saved settings;
dedicated all-show, per-show, and selected-Episode actions use the same reservation,
cancellation, result, and recovery lifecycle. The worker refreshes scoped feeds,
reconciles membership, and persists observed Listening History before publication.
Failed feeds cannot authorize retention changes. Storage owns bounded temporary
downloads, and the common media pipeline prepares audio or video Podcast Tracks for
the Device Profile. Imported chapter positions are sorted before entering Track
metadata. Each incoming Episode is checked against its prepared media duration
before joining the shared Library Draft; an invalid Episode is skipped while its
paired existing Track is retained. Complete Library validation remains mandatory.
Diagnostics identify the Episode and show, retain the source URL, and count each
affected record once across cover retries. Blocked semantic plans return their
primary errors before validating resources deliberately left unprepared.
The worker prefers each incoming Episode's RSS image, then reads an embedded cover
from the original Storage-owned download retained through media preparation, then
uses the show's publisher cover. These sources share the retained cover budget and
submit owned pixels to the same ArtworkDB and thumbnail preparation as Host media.
Bounded ID3 CHAP/APIC images from the same original become timed Artwork Assets,
sharing the cover memory budget. Chapter metadata contains titles and positions;
ArtworkDB owns the separate image timeline. Publisher JSON and inline Podlove image
sources also supply validated Artwork Display Times; their chapter titles/navigation
are not imported. Embedded pictures win at equal times, and chapter images preserve
aspect ratio. Episode authors and show copyright map to supported native fields.
Multiple show categories, show type, Episode type, websites, and show-note links
remain typed catalog data displayed by the Podcast browser. See ADR-0149 and ADR-0154.
Successfully refreshed subscriptions can also fill missing covers on retained
Episodes without downloading their media. Existing covers survive, and cover
failures produce warnings rather than dropping otherwise valid Episodes.

The shared Application Layer playback policy enables Remember position and Skip
when shuffling for all Podcast, Audiobook, and video Tracks during import, editing, and Library
Draft preparation. Sync repairs retained Tracks with those flags off even when
their media remains unchanged. Audio and video Podcasts also require the Podcast
Now Playing marker; enabling it uses the existing native `0x01` mapping, while
already-enabled retained native values remain untouched. Raw iPodDB reads and
unchanged round-trips preserve
the original flags. See ADR-0092, ADR-0149, and ADR-0151. Audio Podcasts use media
mask 4 and preserve supplied or retained disc numbers, including an unset zero. Podcast GUIDs
occupy MHOD 15 independently of enclosure URLs; publication
year, modification time, subtitle, advisory, Episode number, and season number
are supplied by the application. Sync explicitly repairs missing show links while
unchanged iPodDB round-trips preserve them. Checked CDB Podcast metadata also
supplies SQLite GUIDs, container kind/masks, and short/full descriptions.

For targets containing Podcasts, Sync submits explicit
`normalize_podcasts` intent to iPodDB. It reconciles retained and newly added
Episodes to one album per unambiguous show, valid representative and root database
references, persistent show identities, Release Date Playlist settings, matching
row-ID positions, and target-specific traversal. Non-SQLite targets use
newest-first sort-36 traversal and create missing indexes. SQLite targets store
ascending publication dates with reversed Release Date UI order, unify Podcast
SQLite albums, and keep missing native indexes and flat counterparts optional.
Independent verification checks the serialized result. This scope
supersedes ADR-0149's preservation policy for these known relationships during
Sync; ordinary lossless preparation remains unchanged. Missing native covers can
also be decoded from Storage captures of retained media. Their fingerprints become
transaction preconditions, so changed source media cannot publish stale pixels.
See ADR-0152 and ADR-0153.

Episode slots limit automatic filling, not manual additions or retained membership.
The choices are 0–50 and All, persisted as `-1`. All fills every eligible Episode
without a count limit and preserves ordering, automatic-clear exclusions, and
clearing rules. The shared dialog also offers All for Host defaults.
Zero disables that Subscription's automatic Sync feed refresh,
filling, clearing, replacements, and retained-cover repair; explicit Episode
additions and removals remain available. Observed Listening History still reconciles.
Both fill modes clear by listened state or time on the iPod. Newest fills vacancies
or replaces clear-eligible Episodes with newer publications; durable chronology of
automatic clears prevents later older backfill. Next starts after the furthest
listened publication, or with the oldest available Episode when no listened
publication is known. Automatically cleared identities are skipped without marking
them listened or advancing that position. Explicit additions bypass those
exclusions. Remove clears eligible Episodes independently; Replace retains them
until a successful one-for-one replacement, even above the slot target.

Listening History retains publication dates, episode numbers, and automatic-clear
exclusions. New exclusions are staged only for actual automatic removals in the final
Library Draft and publish in the same verified Storage Transaction as media and
Library changes. Failed replacements and interrupted publication cannot leave an
exclusion without its removal. Subscriptions encode version 3 at their existing
filename and read versions 1 and 2, preserving version-2 retention settings.
Listening History retains version 2 and version-1 reads. Episode catalogs remain
runtime projections. See ADR-0091 and ADR-0154.

#### `app/synesthesia`

Contains the independent whole-file musical-understanding boundary used by
Synesthesia presentation. `MusicAnalysisBackend` accepts a private temporary
audio-file path, an immutable `AnalysisRequest`, cancellation checkpoints, and
typed progress reporting. It returns one immutable, runtime-only `TrackAnalysis`;
it does not receive transport position, an Active iPod, Playback Controller, or
presentation policy.

`TrackAnalysis` is organized into energy, rhythm, spectrum, timbre, harmony,
spatial, layer, and structure domains. Its `AnalysisTimeline` provides calibrated
and Track-relative energy, seven fixed frequency-band levels, power balance and
flux, onset and pulse evidence, confidence-gated tempo and pitch, stereo space, and
spectral and timbral motion. Complete-Track Sections carry acoustic summaries and
recurrence-derived motif labels. Typed events represent onsets, beats, downbeats,
Section boundaries, and Source activity. Each continuous signal fixes its timing,
unit, validity, and independent confidence.

The deterministic analyzer is always usable. It exposes harmonic and percussive
acoustic families but does not claim literal instrument identity. In `ENRICHED`
mode, optional HTDemucs separation may replace them with vocals, drums, bass, and
other Sources. Provider absence or failure becomes a typed issue rather than Job
failure. `STANDARD` is the explicit deterministic-only compute budget. Additional
learned analysis uses the `AnalysisEnricher` seam and may contribute only typed
Sources, events, and provenance; it cannot replace calibrated core evidence or
prescribe visual behavior.

FFmpeg decodes the temporary encoded copy directly into bounded memory once per
Job. Track-derived PCM, separated waveforms, and Track Analyses are never written
by this module and no cache lookup exists. Installed model weights are static
application resources and may remain in their model-provider stores. See ADR-0042,
ADR-0046, and ADR-0051.

`SynesthesiaController` is the Qt-facing asynchronous adapter that consumes this
boundary. It runs one Job at a time, provides cooperative cancellation, rejects
stale completion, and publishes the current runtime-only result. While the page is
active, it also prepares one upcoming Playback Entry behind the current Job and
retains that result in memory. Matching occurrence identity, Track, and analysis
request allow a completed result or unfinished Job to become current without
starting over. Queue changes invalidate obsolete preparation; leaving the page
releases both current and prepared state. For each requested Track,
its worker opens an independent, identity-bound `PlaybackSource`, materializes the
encoded bytes in an application-owned temporary Host file, and removes that file on
every exit path. It owns no audio output or transport and does not receive the
Playback Controller. Playback position and Transport Epoch remain GUI integration
concerns and do not enter the analysis backend. See ADR-0078.

#### `app/playback`

Contains the replaceable media-output boundary. `PlaybackBackend` accepts transport
commands and reports playing state, position, completion, and structured failure
events. Every start and reported event carries a monotonic runtime Playback Attempt
identity; `PlaybackController` discards events that do not belong to its active
attempt. Track identity is not a sufficient correlation key because duplicate Track
occurrences are valid and a decoder can deliver events queued by an earlier source.
The backend does not own Playback Queue, Playback History, or Player presentation.
`QtPlaybackBackend` is the production adapter and privately owns `QMediaPlayer`,
`QAudioOutput`, the `QIODevice` bridge required by Qt Multimedia, and the QObject
relay that translates Qt signals into attempt-tagged backend events.

The composition root also exposes the optional `PlaybackVideoOutput` presentation
interface. A GUI-owned `QVideoWidget` attaches to the same backend only while its
page is shown; hiding it detaches the output without changing transport or source.
This narrow Qt presentation attachment stays outside `PlaybackBackend` and
`PlaybackController`. The window selects video or audio Now Playing using the
shared semantic `is_video_track` classification and follows mixed queues while a
viewer is open. The video page uses ordinary controller intents and shows playback
failures locally while the status bar is hidden. See ADR-0245.

That presentation interface also exposes immutable embedded subtitle choices,
the active stream index, change notifications and a selection intent. Qt's track
metadata and decoder remain private to the adapter. `VideoPlayerPage` observes
these choices through a blocked-signal combo refresh and sends explicit selections
back to the adapter. Qt renders subtitle cues; sink changes transfer current text
alongside the frame, and source disposal clears both. Selection belongs only to the
current Playback Entry and is independent of Sync's Media Stream Selection.

The backend starts a Track from a seekable Playback Source supplied by the
Application Layer; it never receives an Active iPod, Filesystem Session, Mount
Point, or absolute Host path. An iPod Playback Source translates Qt's random-access
reads into bounded Storage range reads through the current Filesystem Session and
verifies the source file identity. This allows another decoder/output backend to
replace Qt without changing Player widgets, Queue models, History models, or device
access policy.

`PlaybackController` sits above this boundary. It owns Queue and History policy,
chooses the current Track, delegates play, pause, seek, stop, and volume commands,
and treats backend state and position events as authoritative. A backend completion
event advances History or consumes the next queued occurrence. A source or backend
failure leaves the failed Track current and exposes a recoverable Application Layer
error to the GUI. Its read-only `next_entry` exposes the upcoming Track occurrence:
forward History first, then the head of the Playback Queue.

Chapter navigation consumes the existing semantic `TrackMetadata.chapters`
projection of iTunesDB. Shared read-only timing helpers order reachable starts,
retain the first chapter at a duplicate timestamp, and omit negative positions or
positions at or beyond the Track duration for playback only. The Library metadata
and retained database bytes remain unchanged. Next seeks the next chapter before
advancing Tracks. Previous restarts the current chapter only when strictly more
than ten seconds past its start; otherwise it seeks the preceding chapter. An
unnamed introduction before the first chapter remains reachable at time zero, and
Previous near the Track's start retains History traversal. Chapter seeks preserve
the Playback Entry, Queue, History, and playing/paused state and use the ordinary
explicit seek path. Decoder completion advances Tracks directly, even if its final
position event is delayed. The Player renders thin scrubber markers and appends the
current chapter title to the Track title, including during scrubbing. Hovering a
marker shows its title and full timestamp with milliseconds; marker geometry and
hit testing share the styled slider's handle endpoints and layout direction.

For any Track with reachable chapters, the Player shows a book action above the
rating that opens a screen-bounded chapter index. Non-Audiobook Tracks retain the
Synesthesia action beside it. Audiobooks show only the book action, including when
they have no chapters.
The popup lists the same reachable chapters, highlights the current chapter, and
routes selection through the ordinary Player seek intent. It owns no transport or
Library mutation. Selection, Escape, an outside click, or a current-Track change
dismisses it; a chapterless Audiobook shows an empty state.
The chapter index and statuses popup share one clipped, critically damped spring:
a 320 ms entrance settling budget and a 220 ms exit budget. The chapter index
reveals downward from the Player, reversing direction when screen space requires
opening above it. Interrupted transitions retain the current position and velocity;
Hosts that disable widget animation show or hide the panel immediately. Replacing
the current Track dismisses its chapter index immediately.

`LyricsController` observes the current Track without controlling playback. It
publishes known semantic lyrics immediately and honors explicit Library Draft
edits. When the Lyrics tab is visible, a single worker
reads native lyric tags through an independent Playback Source. Mutagen receives a
read-only seekable adapter with byte and operation limits rather than a Host path
or complete media copy. Request tokens and cancellation prevent an old result
from replacing the current Track's lyrics. Nonempty file text wins for display;
missing or unreadable tags fall back to iTunesDB. Loaded text remains
presentation state; it does not edit the Library Snapshot or device. The pane
preserves plain text, provides translated empty/loading/failure states, and
permits selection and copying.

Host Now Playing surfaces and dedicated media controls sit beside the Playback
Backend boundary. `SystemMediaBridge` publishes immutable controller-owned state to
an optional System Media Session and routes typed Host transport intents back
through `PlaybackController`. A native session never calls the backend, receives a
Playback Source, or owns Queue and History policy. macOS uses MediaPlayer Now
Playing and remote-command APIs, Windows uses System Media Transport Controls, and
Linux uses MPRIS on the desktop session bus. Missing or failed native integration is
non-fatal and falls back to a null session. Album artwork is requested lazily through
`ArtworkController` and crosses this boundary as bounded immutable RGB888 bytes;
each native adapter owns and caches its Host-specific conversion. See ADR-0018.

#### `app/services`

Contains application use cases and orchestration.

Examples:

```python
DeviceCoordinator
SyncService
BackupService
PodcastService
ArtworkService
TranscodingService
```

Services coordinate lower-level modules.

The device-loading seam is `DeviceCoordinator`. It translates Storage discovery into
path-free Device Candidates only after a read-only check confirms the
`iPod_Control` marker, gathers current hardware and on-device metadata as Device
Evidence, asks Device Registry for an Identification Result, and owns the one Active
iPod Filesystem Session. Ordinary removable media remains visible only to Storage.
Discovery is read-only. Selection repeats identity and database checks and, for an
exact profile on a write-safe Volume, may run the narrow Device Metadata
Reconciliation workflow before opening the retained read-only session and reading a
fingerprinted database snapshot. `IPodLibrary` accepts bytes rather than paths,
preserving the rule that only Storage accesses device filesystems. Its common
Library Snapshot enters application state; retained database documents remain
private to the source adapter.

Device Metadata Reconciliation is deliberately idempotent and authority-last. The
Registry produces desired bytes; the Application asks Storage to atomically publish
changed SysInfo and SysInfoExtended files, then publishes
`iOpenPodSysInfoAuthority`, reads all three back, and flushes the Volume. Authority
hashes make an interrupted prefix untrusted on the next pass, so the workflow can be
replanned safely. A read-only Volume remains loadable and reports that repair was
skipped. This bounded cache repair does not substitute for a Storage Transaction and
does not authorize Sync, deletion, or database mutation.

Firmware releases are cached in both SysInfo files with provenance in SysInfo
Authority. The current authority version and matching hashes still protect
metadata reconciliation, but no longer suppress live capture on a new connection,
app discovery or explicit refresh. Only unchanged automatic polling reuses its
connection's observation. Failed capture leaves cached values visibly historical;
a live response supersedes cached firmware identity even when it omits a field.
The OS installer requires current reported firmware and OS updater family,
then compares both with another live read before upload. A changed OS identity
retires previously loaded contracts for remembered-device reload. Transport
revisions never substitute for firmware releases. See ADR-0284, which supersedes
ADR-0220's cross-connection probe reuse.

`DeviceController` is the thin Qt adapter around that non-visual service. It runs
discovery, device reads, and parsing through an owned single-worker `QThreadPool`,
then applies immutable results to Qt models through queued signals on the GUI
thread. It also persists the Volume Identity after a successful selection and chains
an exact remembered match from startup discovery into the same background selection path.
Widgets depend on this adapter and never receive a Mount Point or Filesystem Session.

When global settings contain a previously selected Volume Identity, startup runs one
background discovery pass and attempts the ordinary selection workflow for an exact,
ready match. Later connections, including reconnections after ejection, require
the user to choose a Device Candidate. Opening the picker, polling, and manual
Refresh only update discovery results (ADR-0300).

Device Picker visibility owns automatic discovery on all three operating systems.
Opening the picker starts a pass; the controller schedules the next pass two seconds
after completion and defers while device operations hold a reservation. Closing the
picker stops scheduling, allowing an in-flight read to finish. Automatic passes reuse
ready candidates only while their complete mounted observations are unchanged and
retry unready candidates. They preserve the current Active iPod object and publish
changed discovery results only. When native enumeration reports issues, Storage
reinspects omitted retained Volumes before expiring their Connection Generations.
Only newly verified observations survive; failed reinspection still invalidates
the affected sessions. Manual Refresh repeats metadata inspection. Search
feedback and retry details remain inside the picker. This polling loop does not
replace native lifecycle subscriptions or authorize additional device writes. See
ADR-0069.

For playback and analysis, `DeviceCoordinator` supplies a requested Track's opaque Playback
Source. It resolves the Track's Device Path from the authoritative Active iPod
Library, checks that it remains beneath `iPod_Control`, captures its file identity,
and services bounded range reads through Storage. It does not decode media or own
transport policy.

Artwork presentation follows the same composition. Selection gives already-read
ArtworkDB bytes to `IPodLibrary`, which privately builds the Artwork Index and links
Track projections by their source identities. A visible request asks
`DeviceCoordinator` to supply the Active iPod's typed cover capabilities to the
source adapter, then Storage reads only the returned byte range. `ArtworkController`
deduplicates and decodes requests through a small worker pool, rejects obsolete
Connection Generation results, and bounds retained RGB bytes by memory rather than
item count. The GUI owns the final QImage and QPixmap conversion.

Track-table artwork remains part of that model/view flow. `TrackColumn.ARTWORK` is a
real logical column, while its GUI delegate reads only typed artwork ID and
placeholder-seed roles. The delegate requests a reduced thumbnail during visible
cell painting; it does not inject cells, allocate row widgets, or inspect ArtworkDB.

Artwork editing remains semantic and source-bound. Storage captures an explicitly
selected ordinary Host image into a stable, bounded snapshot; a background
Application Layer worker applies encoded orientation and returns owned RGB888 pixels.
The Track metadata editor stages a square crop rather than a temporary file or a
database record. Multi-Track selections receive one shared artwork relationship. A
mixed selection can instead retain one of its existing artwork identities through a
grid that combines byte-identical decoded images. Metadata and the explicit
replace, clear, or retained-cover artwork intent enter `LibraryWorkspace` through
one revision-checked operation, so the draft publishes at most once and validation
cannot leave a partial metadata edit or orphan asset. The GUI never chooses
ArtworkDB or iTHMB formats; iPodDB derives those device-specific representations
during the existing reviewed save workflow.

Photos use the same boundary composition without sharing ArtworkDB identity.
Selection supplies optional PhotosDB bytes to `IPodLibrary`, which publishes an
optional semantic `PhotoLibrary` and retains the document privately. A UI request
uses `DeviceCoordinator.load_photo`; the coordinator supplies the selected Device
Profile's Photo formats, validates the chosen relative path beneath `Photos/`, and
reads only that range through Storage. The UI receives immutable RGB888 pixels and
never receives a PhotosDB Chunk tree, Mount Point, or Filesystem Session. Supported
Photo and Photo Album edits use the existing source-bound Library Draft and reviewed
Storage Transaction. `PhotoController` performs generation-scoped asynchronous
loading and bounds retained RGB bytes; `PhotoPixmapProvider` performs GUI-thread Qt
conversion. The Photos page composes one three-pane horizontal splitter: a semantic
Photo Album list, an `EqualizedGridView`-based virtualized Photo grid, and a read-only
inspector. Its exact format buttons extend the typed Photo Request rather than
opening device paths, and its grouped metadata comes only from `PhotoLibrary`. A
Photo with a retained full-resolution reference also exposes a Full res chip. The
Application Layer validates and reads that ordinary image through the active
Filesystem Session, applies its encoded orientation, and downsamples it to the
physical-pixel request before it enters the byte-bounded RGB cache.
The selected-Photo context menu opens one user Photo Album membership dialog. Its
`EqualizedGridView` collection cards request at most four retained member Photos
through that same provider and paint an overlaid circular check control. The rendered
card is the control's activation target and does not become selected. Each toggle uses
`LibraryWorkspace` to stage a validated membership change; the Master Photo Album is
absent, and a changed Workspace generation closes the dialog. Bulk selection uses
checked, unchecked, and mixed states without changing unrelated membership order.
The same context menu and Ctrl+E open a Photo metadata editor for the supported
rating, original-date, and taken-date fields. Multi-Photo mixed values remain
unchanged unless explicitly edited, and `LibraryWorkspace` validates and publishes
the complete selected batch as one revision-checked Library Draft edit. Source size
and retained representation facts remain read-only in the dialog.
The Photo Albums sidebar heading owns one quiet **+** glyph action at its right
edge, matching the Genius Mixes Add control. It replaces the page-header placement
originally described in ADR-0058. It collects a name and stages an empty user Photo
Album through the revision-checked Library Workspace. The Device Registry supplies
the non-master MHBA type required by the selected iPod;
iPodDB validates that creation policy and appends one typed album Chunk without
rebuilding retained albums. The action is unavailable without a readable Photo
Database or while the Workspace is locked, and creation never writes directly to
the device.
The selected-Photo context menu also confirms deletion of one or many Photos. One
revision-checked `LibraryWorkspace` operation omits the Photos and every occurrence
from all Photo Albums, including the Master Photo Album, and records explicit
omission intent. iPodDB removes the corresponding MHII and MHIA records while
preserving the relative order and retained bytes of every survivor. The Application
Layer captures unshared full-resolution files beneath `Photos/Full Resolution` and
wholly unreferenced supported thumbnail files beneath `Photos/Thumbs`; the reviewed
Storage Transaction publishes PhotosDB before moving obsolete files into recovery.
Shards referenced by surviving Photos remain intact and are not compacted. Photo
Sync packs frames into shared per-format shards, extending only fully captured
prefixes whose retained allocations fit the file. Each new frame must fit within
the configured shard limit, otherwise allocation advances to another unused name.
Storage publishes each changed shard once and binds it to the captured fingerprint
or an absence precondition. See ADR-0076 and ADR-0135.
Selected Photos and complete Photo Albums share the serialized Host-export controller
used by Tracks and Playlists. `DeviceCoordinator` resolves and pins a readable
full-resolution file beneath `Photos/`, then Storage streams it to a create-only Host
destination. It also supplies every exact retained iTHMB representation supported by
the current Device Profile as RGB888, and the Application Layer encodes each as an
ordinary JPEG. Every Photo export creates a uniquely named per-Photo folder; Photo
Album export places those folders beneath a uniquely named collection folder.
Existing Host files and folders are never overwritten. The GUI receives semantic
Photos and progress rather than device paths. See ADR-0053, ADR-0054, ADR-0055,
ADR-0056, ADR-0057, ADR-0058, and ADR-0059.

Playlist export can reference the mounted iPod, copy its Tracks beside the
Playlist, or reference existing files in the configured Host Media Library
folders. The Host option reads committed Sync Details for the requested Tracks
from the Library Sync Helper and checks the recorded paths through Storage.
It preserves the order and duplicates of matched occurrences. It publishes a
Playlist even when every occurrence is skipped and reports the skipped count
after publication.

For example:

```text
SyncService
    ↓
Device Registry
    determines device capabilities

iPodDB
    builds/updates database structures

Storage
    performs safe writes/copies/deletions
```

A service is the appropriate place to express workflows such as:

```text
scan device
load database
compare library
build sync plan
show review
execute transaction
verify
commit
eject
```

The GUI should call services rather than directly manipulating databases or filesystems.

---

The Application Layer derives desktop presentation from the saved Master Playlist
name and the Device Profile's packaged image when the global **Manage iPod drive
appearance** setting is enabled (the default). Off skips companion capture and all
appearance mutations, preserving user customizations. The Device Controller applies
the persisted setting before startup selection and forwards changes to the
coordinator. Policy changes invalidate pending Library preparation and review
authority; an executing operation completes under its original policy. Selection
provisions portable volume companions after the Library loads, and name edits include
their changed bytes in the reviewed Library Storage Transaction. Discovery and unsaved
drafts do not write
presentation. Native labels and the macOS icon flag follow verified publication as
repeatable derived metadata; failures produce diagnostics and retry on selection.
See ADR-0090 and `docs/volume-presentation.md` for the platform contract.

### `iOpenPod/assets`

Contains static application resources.

```text
assets/
├── fonts/
├── glyphs/
├── images/
└── ipod_images/
```

### `iOpenPod/GUI`

Contains all QWidget-based presentation code.

```text
GUI/
├── delegates/
├── dialogs/
├── pages/
├── synesthesia/
├── widgets/
└── presentation/
    ├── artwork_provider.py
    ├── photo_provider.py
    ├── device_images.py
    ├── display.py
    ├── i18n/
    └── theme/
```

The GUI should remain a consumer of application state and services rather than the owner of application logic.

`StartPage` is the initial route without an Active iPod and the return route when
the Active iPod is cleared. Its primary **Choose Device** action emits the same
Device Picker intent as the navigation surfaces. Once a selection is accepted,
the page shows the Device Candidate's name and product image with an indeterminate
progress bar, including while an in-flight discovery pass finishes. A remembered
selection uses the same presentation. Loading an iPod while this page is current
opens Albums. A failed load restores the welcome action. Discovery alone leaves
the action available. Settings and other explicit navigation remain available,
and Sync recovery retains its workspace.

The Host-only Library setting **Navigation style** switches immediately between
`Sidebar` and `CompactTopBar`, retaining the current page and selected Playlist.
`CompactTopBar` is the default; saved navigation preferences remain authoritative.
Both consume the same routes, Device Capabilities, action availability, and Library
Workspace. The compact strip centers Audio, Video, Playlists, Photos, and Games;
its left side opens Device actions and starts Sync with Host, followed by Review
Changes when Draft all changes is enabled. Maintenance and Settings sit on the
right. Unsupported media entries follow the same visibility
policy as the sidebar. `HoverDropdown` and `HoverDropdownGroup` own the same popup
surface, positioning, hover timing, exclusivity, dismissal, focus return, and
keyboard policy for Device, Audio, Video, Playlists, and Maintenance. Content
supplies action rows and an optional native tree view. Device Summary is the first
Device action; the image opens its menu like every other heading.

Tab focuses headings without opening them. Click, Enter, Space, or Down opens the
first enabled item; Up opens the last. Up/Down and Home/End move the active highlight;
Enter/Space activate. Left/Right switch headings unless navigating a folder or
submenu. Escape returns focus to the heading, and Tab/Shift+Tab close and continue
through the main window's controls. Hover opens without activation and permits a
short grace period on departure. Keyboard-open menus remain open with the pointer
elsewhere. Nested menus stay usable, while outside clicks, deactivation, movement,
and context changes dismiss the complete dropdown. Open headings, hover, keyboard
focus, and pressed state have separate theme rules. Current destinations have a
checkmark, distinct from the active item highlight. See ADR-0234.

The compact `PlaylistTree` uses activation-only selection: moving the current index
with the pointer or keyboard does not emit a Library navigation intent. Clicking
or activating a row commits the selection. The Sidebar keeps its existing behavior.

The Playlists popup reuses `PlaylistTree`, including nested Playlist Folders,
creation, editing, reordering, and membership drops. A valid Track drag opens the
popup after hovering over Playlists, then existing hover expansion reveals nested
drop targets. Drag acceptance retains the same workspace generation and revision
checks. Navigation widgets emit application intents; changing the shell style
does not create a second Library Workspace or grant device access. See ADR-0233.

Library Drafts are an internal application concept. Editors use ordinary editing
labels. The Draft all changes setting explains its manual-review and immediate-save
choices; other labels, tooltips, confirmations, and status messages omit draft-only
explanations. Review Changes and Save to iPod remain available when the setting is
on. Automatic application is the default when it is off. See ADR-0073.

`SynesthesiaPage` is an internal graphics-only route with no Sidebar entry. The
Player exposes its sole entry action above the current Track rating. Activating that
action opens the page and starts a Musical Analysis Job for the current Playback
Entry without sending any transport command. While active, the page observes
`PlaybackController` position, playing state, current-entry changes, and explicit
seeks. It also prepares `next_entry`, coalescing Queue and History changes until the
current-entry transition has settled. A successor promotes matching preparation
or starts a replacement Job; same-entry metadata reconciliation does not restart
current analysis. Preparation progress and failures stay quiet. Leaving the page
cancels both Jobs and releases their analysis state without changing audio playback.

While the page is visible, F or F11 toggles fullscreen. Fullscreen hides the Player,
Sidebar or Compact top bar, Queue/History/Lyrics pane, and status bar so the renderer fills the display.
F, F11, or Escape restores the previous window geometry and chrome visibility.
The existing renderer and playback remain active throughout this presentation
change; leaving the page or closing the window also restores the normal shell.

The page contains only `SynesthesiaRenderer`. Analysis progress and failure may use
the application-wide status surface, but file selection, source labels, transport
controls, timelines, Section annotations, and analysis readouts do not overlay the
graphics. It starts a Synesthesia Preview from the current Track identity
and Player clock immediately, without decoding audio. On successful analysis, it
installs `TrackAnalysis`, aligns the running clock with the Player's latest
timestamp, and blends analyzed forcing and Scene direction into the live field.
The Coupled Field, GPU state, feedback, and Transport Epoch remain continuous.
See ADR-0051, ADR-0068, and ADR-0078.

`GUI/synesthesia` is the visual-instrument boundary. `FieldConductor` samples the
typed Track Analysis, applies reliability once, owns force-specific attack and
release, and emits renderer-neutral `FieldForcing`. Energy, low-frequency mass,
fine excitation, harmonic coherence, chroma-derived palette, spectral brightness
and flux, timbral noise, stereo width and pan, beat phase, Source activity, and
Section development remain separately addressable controls. It crosses an impact
at most once in a Transport Epoch, skips event backlog when a seek starts a new
epoch, and permits an intentional recross in that new epoch. A deterministic
whole-Track salience plan admits onset and rhythmic display events independently of
renderer sample cadence, suppressing micro-clusters before they can become a
permanent overlay.

`SceneDirector` is a second frontend presentation component. It derives a
presentation-only Mood Signature from interval summaries, upper-transient evidence,
and local event density, follows Section boundaries after a two-second minimum
hold, groups shorter Sections, divides longer spans into at most 22-second cues,
chooses among the procedural Scene vocabulary, and owns deterministic diversity and
crossfade policy. Tolerance-valid Section bounds are normalized into an exact,
contiguous cue partition. Every
residence also carries typed Scene Motion: a normalized direction, travel and orbit
rates, depth velocity, waveform gain, parallax, and world scale. Inside the
residence, the same component privately composes bounded Camera Shots with an
editorial kind, identity, position, target, roll, and field of view. It may move an
interior edit only within a bounded window to trustworthy musical punctuation. It
may not add Scene, mood, palette, motion, camera, or renderer controls to the
analysis backend. A Mood Signature is an artistic control vector, not inferred
listener emotion or genre.

`SynesthesiaRenderer` is both the QRhi Rendering Adapter and the deep live
`CoupledField` implementation. Stable CPU state contains the experience seed, a few
force-pole identities, transport context, an idempotent impact ledger, and integrated
visual motion phases. The renderer advances those phases with unpaused field time,
so changes in musical or Scene rates affect future movement without rescaling
previous travel. The phases survive seeks, analysis handoff, and GPU resource
rebuilds, and reset with a new field. Four phase vectors extend the shared uniform
contract to 140 floats.
High-volume particles and evolving field buffers remain GPU-resident. Compute
passes update particles through attractor/repulsor forces, curl-like turbulence,
pressure waves, charge, and organization. Spectral, spatial, Source, and Section
controls modulate those shared dynamics. A procedural Scene pass establishes the
current composition using one of twelve grammars: Magnetosphere, Ribbon Cascade,
Warp Tunnel, Mirror Wave, Prismatic Veil, Lattice Cathedral, Solar Bloom, Star
Chamber, Contour Drift, Crystal Shoal, Braided Current, or Signal Rain. Selection
keeps at least six mood-ranked alternatives before excluding the three most recent
Scenes, extending Solar Bloom's exclusion to five residences, and separating
consecutive radial compositions. Cumulative usage balances the eligible pool.
Subsequent graphics passes expose ambient matter, velocity-aligned comets,
electrical filaments, and typed transient phenomena for onsets, downbeats, Section
boundaries, and Source entrances. Scene-specific gains may fully suppress a shared
projection so the silhouettes do not collapse back into one effect stack. The
particle pass reveals a stable, activity-dependent subset of the simulation, and
comet visibility ramps up gradually, preserving visual headroom at moderate
activity. Scene residence timing and particle restraint follow ADR-0077. The
transient pass uses retained Field Impulse identity, while every impulse also
perturbs the particle simulation. Dense onsets are admitted through a salience and
refractory policy, while rare strong beats may become restrained laser accents when
downbeat evidence is unavailable. Scene Motion drives the procedural Scene's world
coordinate system; a renderer-ready Camera Pose comes only from the Scene Director.
The dominant Scene reconstructs a camera ray and samples target-focused,
camera-facing slices at bounded offsets from the subject distance, so it shares
perspective and parallax with the Coupled Field without placing a nominal layer
behind an oblique camera. The QRhi NDC orientation is explicit in the uniform
contract so the same Camera Pose remains upright across graphics backends. A
musical deformation curve assembled from rhythm phase, rhythmic pulse, onset
strength, energy, spectrum, layers, and timbral flux bends Scene geometry;
directional feedback advection makes retained light reveal rather than obscure the
path of travel, and bounded camera motion reduces retention before an old viewpoint
can smear across a new framing.

The renderer uses ping-pong storage buffers, instanced camera-facing quads,
offscreen render targets, restrained temporal feedback, and portable QShader
packages. QRhi uses Direct3D 11 on Windows, Metal on macOS, and OpenGL on Linux.
Quality tiers may change particle count, field resolution, or postprocessing cost,
but not the coupled-field architecture. Resource loss reconstructs disposable
detail from stable genesis behind a fade; exact particle identity and retained
pixels are not application semantics.

The visual acceptance run spans a complete Track. It must demonstrate materially
different silhouettes and motion languages whose selection remains connected to
local musical evidence. Scenes are procedural and transitions are directed; there
is no authored video, asset progression, literal narrative, or clock-driven preset
shuffle. Pause freezes simulation; seeking preserves live field state while
clearing view-dependent feedback and reanchoring musical evidence without event
backlog. The renderer receives no NumPy
arrays, mutable analysis dictionaries, or device access; its only analysis model is
the typed, immutable Track Analysis. See
[Synesthesia visual direction](synesthesia_visual_direction.md), ADR-0045,
ADR-0047, ADR-0048, ADR-0049, ADR-0050, and ADR-0051.

---

#### `GUI/delegates`

Contains Qt item-view delegates.

Delegates customize rendering and editing inside:

```text
QTableView
QListView
QTreeView
```

Delegates may request already-indexed presentation artwork through the shared
provider while painting visible items. They must not decode artwork, inspect an
ArtworkDB, or create a persistent widget per model row.

They should generally subclass:

```python
QStyledItemDelegate
```

Examples:

```python
RatingDelegate
ArtworkDelegate
ProgressDelegate
BadgeDelegate
```

Typical responsibilities:

- custom cell painting
- rating stars
- artwork thumbnails
- progress indicators
- specialized editors
- custom formatting

Delegates should be used instead of embedding large numbers of persistent child widgets inside item views.

Use the native capabilities of `QHeaderView` for ordinary column movement, resizing,
sorting, keyboard use, and accessibility before introducing a custom table header.
Any custom item painting must be limited to the viewport and must not allocate
persistent widgets as the collection grows.

---

#### `GUI/dialogs`

Contains modal or transient UI workflows.

Examples:

```python
TrackEditorDialog
SyncReviewDialog
MediaFoldersDialog
PreferencesDialog
DeviceInfoDialog
```

Dialogs may coordinate with application services but should not implement the underlying business logic.

For example:

```text
SyncReviewDialog
    displays SyncPlan

SyncService
    creates and executes SyncPlan
```

The dialog owns presentation and interaction.

The service owns the operation.

---

#### `GUI/pages`

Contains primary application screens shown inside the main navigation/page stack.

Examples:

```python
AlbumsPage
ArtistsPage
PhotoPage
TracksPage
PlaylistsPage
PodcastsPage
DeviceSummaryPage
BackupPage
SettingsPage
```

Pages should primarily compose reusable widgets and connect them to application models/services.

`NowPlayingPage` is an alternate root presentation of the existing Playback
Controller. A shell-level stack retains the normal Library or Sync workspace,
including navigation, selections and Player position, while Now Playing fills the
window's content area. Native window chrome remains. Closing it restores the shell
and status bar; neither transition issues a transport command. The shared
`PageFade` crossfades one outgoing client-area snapshot over 320 ms, including
the status bar. Navigation and focus commit immediately, and interrupted fades
continue from the current blend. The page shares
the pending `PlaybackQueueView` and chapter-aware `SeekSlider` with the regular
Player presentation. It observes current Track, playing state, position and exact
Artwork Display Time through existing controller and provider interfaces.

Its top-right Queue toggle owns only page-local visibility. The Queue slides
through the right window edge while the playback controls move between their
left column and the center. Both positions follow one interruptible shared spring;
the existing Queue view stays attached to its live model. Resizing or leaving the
page settles the requested state, and disabled Host widget animation applies it
immediately. Reopening the page retains that visibility choice.

For a semantic video Track, the same shell stack selects `VideoPlayerPage` instead.
It presents aspect-preserving native video with controller-owned transport, volume,
Chapter navigation and error retry. Close and Escape restore the shell without
interrupting playback. An open viewer follows audio/video transitions, and clearing
the current Track closes it. Video transitions bypass the snapshot fade; see
ADR-0245 for the optional presentation attachment and lifecycle.

Its backdrop is a zoomed, heavily blurred copy of the current
artwork, processed at a bounded 96-by-96 resolution only when the displayed image
or theme changes. Saturation is boosted after blurring so the color fields remain
vivid. The theme owns a uniform scrim that keeps primary and secondary
text readable. `NowPlayingBackdrop` deforms this tiny raster with slow spatial
waves at 30 fps; resizing only stretches the result. Artwork changes crossfade
over 1.2 seconds from the last displayed frame, including interrupted transitions.
The bounded timeline retains one target, one transition snapshot and the current
frame, without decoding or blurring on animation frames. Hidden and minimized
windows stop its timer; resuming preserves the motion phase. Hosts that disable
widget animation show a static backdrop. Missing artwork fades to the theme canvas;
provider invalidation discards the backdrop immediately. Theme changes also apply
immediately so the scrim always matches the text. All image loading remains with
the shared Artwork provider.

`DeviceSummaryPage` projects the Active iPod's profile, committed Library Snapshot,
captured firmware, updater family ID and product serial, and Volume capacity
without device I/O. These fields prefer current hardware evidence and withhold equally
authoritative conflicts or missing observations. The sidebar device information
opens it while its existing buttons retain their actions. A pencil beside the name
opens an inline editor using the revision-bound Library Workspace rename action
and existing automatic or manual save policy. Enter or Apply commits the edit;
Escape or Cancel discards input. Device changes and unavailable editing cancel
pending input. A shared storage widget
presents typed Application Layer category estimates, keeps unclassified usage in
Other, and falls back to used/free capacity when metadata is inconsistent. Photo
estimates count stored representation ranges rather than source sizes. Games uses
the regular-file sizes captured through Storage at selection from Games_RO,
GameData_RW, and GameStats_WO; missing folders are empty and failed measurements
leave usage in Other. Album artwork similarly counts the entire Artwork folder,
including its database and unused thumbnail bytes. Games uses pink and Album
artwork uses cyan through shared theme tokens. No file-content reads or
page-triggered scans occur. The page
uses the shared theme and device artwork. The summary includes Mod Platform Version,
hardware family ID and bootloader version. The Firmware section offers bootloader
setup only when the loader is not current, then firmware installation only when
the loader is current and the mod release differs from the bundled version.
Updates name their target versions. When both are current, the section shows
“Bootloader and firmware are up to date.” Both workflows use included assets;
normal-USB installation completes after upload. No Apple catalog check or stock
firmware download is offered. See
ADR-0230, ADR-0282 and ADR-0283.

Avoid rebuilding the same visual patterns independently on every page.

---

#### `GUI/widgets`

Contains reusable QWidget components.

Examples:

```python
AppButton
IconButton
SearchField
Card
AlbumCard
DeviceCard
Sidebar
SidebarItem
SettingRow
SettingGroup
SegmentedControl
StatusBadge
ArtworkView
PhotoInspector
CollapsibleSection
TrackTable
```

Widgets should encode reusable application UI concepts.

Prefer semantic variants such as:

```text
primary
secondary
danger
warning
selected
```

instead of appearance-specific component names such as:

```text
BlueButton
RedButton
DarkCard
```

Reusable widgets should draw from the global theme/palette rather than hard-coding colors.

---

#### `GUI/presentation`

Contains application-wide presentation infrastructure.

`motion` owns interruptible springs on Qt's animation clock, the fade curve, and
the common Host widget-animation preference check. Semantic `MOTION` tokens live
beside the theme's `LAYOUT` tokens. Selectors, switches, popups, the Playback Pane,
Player height, inline Albums, and collapsible sections share a critically damped
trajectory. An explicit cancellation discards momentum; retargeting a live
trajectory preserves it. Fades and Calendar page snapshots use bounded timing
curves and retain their current composition on interruption. Navigation and
selection state commit immediately. See
[ADR-0298](adr/0298-share-interruptible-presentation-motion.md).

`scrolling.install_scrolling` owns the shared wheel and middle-button input policy
for existing and newly shown Qt scroll areas. The Album grid's bounded easing is
shared across pages and dialogs. Item views render pixel motion; tables target one
visible row per wheel notch, while trackpad input remains immediate. Widgets do not
install separate wheel animation handlers. Other item views cap wheel lines at
32 pixels so tall Podcast and Playback Queue rows do not inflate wheel travel. See
[ADR-0244](adr/0244-share-smooth-wheel-and-middle-button-scrolling.md).

```text
presentation/
├── artwork_provider.py
├── display.py
├── image_color.py
├── motion.py
├── i18n/
└── theme/
```

---

##### `GUI/presentation/display`

Owns the process-wide Qt display policy that must be established before
`QApplication` is created. Qt 6 performs native high-DPI scaling; application layout
uses device-independent logical pixels, typography uses positive point sizes derived
from Host system font metrics, and raster backing stores follow each screen's Device
Pixel Ratio. Widgets do not branch on the Host platform or apply production scale
environment variables. Vector or Device-Pixel-Ratio-aware assets are required when
icons and artwork are introduced.

---

##### `GUI/presentation/i18n`

Owns internationalization and runtime language switching.

Potential contents:

```python
I18nManager
LocaleFormatter
```

and translation resources such as:

```text
translations/
├── iopenpod_de.qm
├── iopenpod_fr.qm
└── ...
```

Responsibilities include:

- loading `QTranslator`
- installing/removing translations
- changing language at runtime
- locale-aware formatting
- propagating language-change events
- managing default/system locale behavior

Widgets with static user-facing text should support retranslation.

A typical reusable widget can implement:

```python
def retranslate_ui(self): ...
```

and respond to:

```python
QEvent.LanguageChange
```

Application identifiers should never rely on translated strings.

Use stable enum/data values and translate only their display labels.

---

##### `GUI/presentation/theme`

Owns the visual theme system.

The working palette, metric, typography, state, and cross-platform rules are
documented in [`gui-design-language.md`](gui-design-language.md). That contract is
independent of the prototype page composition, which remains replaceable.

Potential contents:

```python
ThemeManager
Theme
IconProvider
PaletteBuilder
StylesheetRenderer
```

Themes should use semantic tokens:

```text
window
surface
surface_alt
surface_hover
surface_pressed
surface_selected
text
text_secondary
text_disabled
border
border_strong
accent
accent_hover
accent_pressed
accent_ink
focus
danger
warning
success
```

rather than scattering literal colors throughout widgets.

The theme system should support the appearance modes:

```text
System
Light
Dark
```

and determine the effective theme centrally. Light and Dark each have an independent
exact-theme setting, so Auto/System mode selects the configured palette for each
family without conflating Host appearance with palette identity. Light choices are
Porcelain, Catppuccin Latte, Dune Plover, and Sea Glass. Dark choices are Slate,
Original iOpenPod, Catppuccin Frappé, Catppuccin Macchiato, Catppuccin Mocha, Gravity,
Northern Lights, Orchid, and Tech. Porcelain and Slate remain the defaults. The Original
iOpenPod palettes are translated into fixed semantic tokens with contrast-safe
interaction states; they do not require a runtime theme catalog or the Original
project.

Optional Colorful Mode uses a generic image-to-color presentation helper. The lazy
artwork provider computes colors outside the GUI thread and retains them in an
entry-bounded least-recently-used cache scoped to the Connection Generation. Only
Library-card delegates and the active Track-list context bar consume that value.
Delegates use it for quiet card fills; models and lower-level boundaries continue
to expose images and identities rather than GUI colors.

The recommended division is:

```text
QPalette
    fundamental application colors

QSS
    widget-specific visual styling

ThemeManager
    switching and orchestration
```

Most widgets should update automatically when the global palette or stylesheet changes.

Only custom-painted or dynamically generated assets should need direct theme-change handling.

---

## Cross-Module Responsibilities

The cleanest boundary between the four modules is:

## `Storage`

> How do I safely access this device and filesystem?

```text
devices
volumes
mounts
paths
reads
writes
copy
move
transactions
eject
```

## Device Registry (Recap)

> What iPod model is this and what can it do?

```text
identity
generation
capabilities
hardware metadata
format support
device definitions
```

## `iPodDB`

> How are iPod database files represented, parsed, and serialized?

```text
ArtworkDB
iTunesDB
binary records
parsers
writers
validation
```

## `iOpenPod`

> What should the application do with all of this?

```text
application workflows
sync
backup
playback
library management
models
GUI
theme
i18n
```

---

## Example Device Workflow

Connected iPods flow through the system like this:

```text
1. Storage detects removable devices
                ↓
2. Storage exposes physical/volume identifiers
                ↓
3. iOpenPod asks Device Registry to identify candidates
                ↓
4. Device Registry returns Device Profiles
                ↓
5. Device Picker presents candidates to the user
                ↓
6. User selects one Active iPod, or startup discovery restores the remembered selection
                ↓
7. iOpenPod opens a Storage Filesystem Session
                ↓
8. iOpenPod reads database bytes through Storage
                ↓
9. iOpenPod gives those bytes to iPodDB
                ↓
10. iPodDB publishes a common immutable Library Snapshot
                ↓
11. Application Layer exposes state to the GUI
```

For writing:

```text
1. Application Layer scans and correlates Host and iPod media
                ↓
2. User selects desired Host media and optional iPod-only removals
                ↓
3. Application Layer derives an immutable selected Sync Plan
                ↓
4. User examines the plan in Sync Review
                ↓
5. iPodDB constructs/serializes updated database bytes
                ↓
6. iOpenPod gives the bytes and file operations to Storage
                ↓
7. Storage Transaction stages file changes
                ↓
8. Storage verifies and commits the changes
                ↓
9. Storage removes/trashes obsolete files
                ↓
10. iOpenPod updates GUI and application state
```

---

## Dependency Direction

The architecture should preserve this dependency direction:

```text
                    ┌─────────────────┐
                    │    iOpenPod     │
                    │ App + GUI       │
                    └───────┬─────────┘
                            │
              ┌─────────────┼─────────────┐
              │             │             │
              ▼             ▼             ▼
      Device Registry     iPodDB       Storage

```

Let `iPodDB` only parse/serialize bytes and have `iOpenPod` perform all persistence through `Storage`:

```text
iPodDB
    bytes ↔ structured database

iOpenPod
    orchestration

Storage
    safe bytes ↔ filesystem
```

That provides the strongest decoupling.

---

## Architectural Rules

1. **`Storage` contains no iPod-specific knowledge.**
2. **Device Registry describes devices; it does not own filesystem access.**
3. **`iPodDB` owns binary database-format knowledge.**
4. **`iOpenPod` owns application workflows and orchestration.**
5. **GUI code never directly manipulates device files.**
6. **The Application Layer calls `Storage` for device mutations.**
7. **Models expose state; they do not perform arbitrary destructive I/O.**
8. **Parsers parse; writers serialize.**
9. **Safe persistence is a `Storage` responsibility.**
10. **Theme and i18n remain presentation concerns.**
11. **Reusable GUI components live under `GUI/widgets`.**
12. **Custom item-view rendering/editing lives under `GUI/delegates`.**
13. **Platform-specific device filesystem behavior stays inside `storage/platform`.**
14. **Application code should not branch on `sys.platform` outside platform infrastructure.**
15. **Lower-level modules must never depend on `iOpenPod`.**
16. **An unchanged iPod database round trip reproduces the original bytes exactly.**
17. **Unknown Data is retained and does not imply corruption.**
18. **Only one user-selected Active iPod is loaded at a time.**

This arrangement keeps device knowledge, database knowledge, storage safety, and application behavior distinct while still allowing the four modules to cooperate through narrow, explicit interfaces.

## Rating reconciliation

The Application Layer owns native rating interpretation, reviewed baseline
comparison and conflict policy. The Sync Plan records the selected outcome once.
The Library Draft applies the reviewed iPod target and Back Sync applies the
reviewed Host target after verified device publication. Storage validates the
source, then verifies that the staged replacement changes size or modification
time before atomically publishing it. The checksummed
`iPod_Control/iOpenPod/rating-sync.json` catalog stores rating baselines and
pending Host writes by persistent Track identity and paired Host path. Sync
records the pending target before device publication and checks the committed
iPod rating and reviewed Host rating before writing back. The v7 Library Sync
Helper remains readable by earlier installations. See
[ADR-0258](adr/0258-carry-rating-decisions-through-sync.md) and
[Host media tags](host-media-tags.md#rating-reads-and-back-sync).
