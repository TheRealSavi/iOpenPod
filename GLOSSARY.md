# Glossary

This glossary defines the language used in iOpenPod documentation, conversation,
tests, and code. Preserve established brand spelling wherever practical: **iOpenPod**,
**iPod**, **iPodDB**, **iTunesDB**, **ArtworkDB**, and **PhotosDB**. Do not respell these as
“IOpenPod,” “Ipod,” or “Itunes.” Generic Python package and module names follow
normal lowercase conventions while retaining the same domain term.

## Product and actors

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **iOpenPod** | The desktop product that manages an iPod without iTunes. | iOP, the program, the tool |
| **Original iOpenPod** | The existing iOpenPod project whose behavior, research, tests, and fixtures form the compatibility baseline for iOpenPod 2.0. It is evidence, not a runtime dependency. | old app, legacy codebase |
| **iOpenPod 2.0** | The deliberate rebuild in this repository, developed toward parity with and then beyond the Original iOpenPod. | rewrite when the version matters, MVP |
| **Host** | The computer running iOpenPod. | PC when referring to all platforms, client |
| **iPod** | A supported Apple media device whose library is accessible through the Host filesystem. | player, drive, generic device |

## Firmware mods

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **Apple Firmware** | The unmodified Apple release and exact image used as a build input, identified independently of the mod platform. | mod platform version, latest for every iPod |
| **Reported Firmware** | The version string exposed by the running OS, with current or cached provenance. It does not certify unmodified Apple code, installed mods, or the bootloader. | hardware revision, transport revision |
| **OS Updater Family** | The updater family ID exposed by the running OS. A modified OS can report a different family from the physical iPod's SysCfg hardware revision. | immutable hardware identity |
| **Mod Platform Version** | The release of the custom firmware infrastructure, stored separately from Apple's version fields and from individual mods. | Apple firmware version, iOpenPod app version |
| **Bootloader Identity Record** | Public marker, schema, loader release and supported hardware target or mask embedded in the custom loader. It is separate from the Mod Platform Version; a matching marker alone does not prove a qualified loader or successful installation. | signing key, unlock proof, Mod Platform Version |
| **Bootloader Report** | Current USB response from the custom firmware carrying its boot-time NOR measurement: loader marker, complete executable hash and SysCfg identity. Kept separate from a historical DFU receipt; it is firmware-reported evidence, not cryptographic attestation. | installation receipt, cached SysInfo, instantaneous NOR read |
| **Universal Unlocked Bootloader** | The common Classic loader executable for updater families 24, 33, 35 and 38, installed with a device-authenticated header through DFU and able to accept the qualified unsigned custom OS format. | bootloader for every iPod, per-device executable |
| **Universal Classic Firmware** | The common complete 2.0.5-derived image, including OS, resources and an independent Mod Platform Version, bundled for Classic updater families 24, 33, 35 and 38. Device-specific state preserved during installation is separate from this image. | stock Apple firmware, universal for all iPod models |
| **Firmware Mod** | A versioned change with explicit target compatibility, dependencies, conflicts and a qualified build recipe. | arbitrary Host plugin, game slot |
| **Mod Memory Region** | The bounded RAM area reserved for linked firmware-mod code, constants, data, scratch and BSS. Its actual page-rounded extent is removed from Apple's heap; its capacity is independent of the on-disk OS slot. | firmware partition, unused disk space |
| **Firmware Build Plan** | The requested mod set and its pinned dependency closure against one exact Apple input and platform release. | installed mods, installation receipt |
| **Firmware Build ID** | A content-derived identity for the platform, Apple input and resolved mod composition. | release number, output image hash |
| **Firmware Mod Registry** | The build-generated record of the platform and included mods, exposed by the custom firmware and mirrored in its installed-build record. A disk copy alone does not prove current boot state. | mod catalog, checkbox selection, Device Registry |

## Device identity and storage

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **Physical Device** | A hardware storage device connected to the Host. | disk, drive, iPod when the generic storage object is meant |
| **Device Identity** | Stable evidence used to distinguish one Physical Device from another. | path, drive letter, mount name |
| **Volume** | A filesystem-bearing logical storage unit exposed by a Physical Device. | partition when no partition is known, drive |
| **Volume Identity** | Stable evidence used to distinguish one Volume from another. | Mount Point, drive letter |
| **Mount Point** | The temporary Host path at which a Volume is accessible. | Device Identity, Device Path |
| **Device Time Context** | Captured IANA key or effective fixed offset, with provenance, used for best-effort translation between native iPod dates and Unix instants for one Library source; retains the independent database header offset and uses deterministic estimates when evidence is insufficient. The key selects available Host rules, not a frozen tzdb or firmware DST table. | Host timezone, current UTC offset |
| **Raw Hardware Clock** | The running RTC calendar read by the firmware's hardware provider before software correction. Its initialization and UTC/local basis remain unqualified for the four latest Classic targets. | UTC clock, Firmware Calendar |
| **Saved Clock Correction** | The day/seconds displacement captured from qualified Classic Preferences and used by firmware to restore its software correction. Queued Host clock handling can refresh it, but a saved-file capture can lag that processing and persistence. It does not establish a geographical UTC offset or historical event order. | timezone, DST shift |
| **Firmware Calendar** | The iPod firmware's adjusted local calendar used by its clock display and date consumers; its relationship to the Raw Hardware Clock does not establish an exact UTC instant. | UTC clock, Host time |
| **Saved DST State** | A captured firmware daylight-saving value for a qualified profile; it does not by itself establish automatic-adjustment mode or historical offsets. | DST rules, timezone |
| **Firmware DST Rules** | Ordered annual transition selectors for a qualified firmware profile, optionally supplied by a saved override file; they do not contain historical timezone changes. | IANA timezone, Saved DST State |
| **Classic Calendar Target** | One qualified Classic updater-family and RetailOS-release pair whose saved clock and date behavior has been inspected; the latest targets are 24/1.1.2, 33/2.0.1, 35/2.0.4 and 38/2.0.5. It is separate from a retail model number or Device Profile generation. | SKU, storage capacity, transport revision |
| **Device Path** | A validated relative path inside an authorized device filesystem root. | Host path, absolute path, file path |
| **Filesystem Session** | Authorized access to one connected Volume for one Connection Generation. | mount, handle, device connection |
| **SCSI Session** | Exclusive native command access to one connected Volume for one Connection Generation, with a retained device handle and verified SCSI identity. | Filesystem Session, Hardware Probe, installer |
| **USB Control Session** | Serialized USB setup requests through retained native handles for one observed interface and Connection Generation, protected by a Host writer lease. Native driver exclusivity is separate and may be unavailable. | SCSI Session, Filesystem Session, firmware installer |
| **Connection Generation** | The unique lifetime of one attachment of a Physical Device. | session, connection ID |
| **Storage Transaction** | A planned unit of filesystem change that is validated, executed, verified, and committed together. | sync, batch, file operation |
| **Operation Journal** | A durable record of the intended and completed steps of a Storage Transaction. | log, history |
| **Backup Snapshot** | A user-controlled record of one iPod file tree whose immutable file catalog and verified content can be restored or exported from a Host archive. Its descriptive note may change. | backup when referring to the workflow, rollback |
| **Backup Identifier** | The serial-first value used to associate Backup Snapshots with an iPod. It uses a hashed product or transport serial when known and a hashed Volume Identity as a best-effort fallback. | stable Device Identity, Archive Key |
| **Backup Archive** | An iOpenPod Host repository containing verified Backup Snapshots and deduplicated content. Backup format v4 continues the Original iOpenPod v2 and v3 sequence. Its Archive Keys locate data but never authorize device mutation. | backup folder, Original archive |
| **Legacy Backup Import** | A read-only conversion of a verified Original iOpenPod backup format v2 or v3 archive into Backup Archive format v4. | migration when no source conversion occurs, opening an Original archive in place |
| **Restore Recovery** | The required continuation of a restore whose journaled device publication began but did not reach verified durable completion. | retry, automatic rollback |
| **Active iPod** | The one iPod currently loaded by iOpenPod, chosen by the user now or restored from the user's previous selection. Other connected iPods may be discoverable but are not active. | current drive, selected path |
| **Device Candidate** | The path-free Application Layer description of one currently discovered iPod-shaped Volume containing `iPod_Control`, its Identification Result, and whether it can become the Active iPod. It is not an authorization to perform device I/O. | drive entry, mount path, active device |
| **Device Picker** | The GUI through which the user chooses the Active iPod from discovered or manually located candidates. | drive picker, mount selector |

## Device identification

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **Device Registry** | The canonical catalog and lookup boundary for known iPod identities and capabilities. | Device-Registry in prose, device database, hardware service |
| **Device Identifier** | A normalized hardware, firmware, USB, model, or serial value used for registry lookup. | device ID when the identifier kind is important |
| **Device Evidence** | An immutable collection of typed Device Identifiers, their provenance, and whether they came from current hardware, device metadata, or derivation. | device dict, scan result, untyped metadata |
| **Identification Result** | The Device Registry's immutable answer containing identification status, connection mode, an optional exact Device Profile, bounded candidates, and structured conflicts. It does not authorize device I/O. | detected device, active device, write-safe device |
| **Device Profile** | The structured description of one recognized iPod model and generation. | device dict, model object, metadata blob |
| **Device Capabilities** | The structured set of behaviors and formats supported by a Device Profile. | flags, model checks, feature booleans |
| **Feature Support** | A native firmware capability state: supported, unsupported, or unknown when required evidence is unresolved. It does not establish application workflow readiness or data availability. | enabled, tested when referring only to firmware support |
| **Hardware Probe Observation** | A generic, current Host observation such as SCSI vendor, product, firmware, unit serial, vendor payload bytes, or opaque device-manager properties. Storage reports it without assigning iPod semantics. | probe dict, detected model, SysInfo |
| **Device Metadata Reconciliation** | The selection-time Application Layer workflow that analyzes ranked Device Evidence, plans desired SysInfo metadata, uses Storage for atomic writes, verifies the result, and records provenance. | scan, Sync, unconditional rewrite |
| **SysInfo Authority** | The version-1 `iOpenPodSysInfoAuthority` record beside SysInfo. It records per-field values and provenance plus hashes used to detect external metadata changes. | source cache, hardware truth, database authority |

## Libraries and databases

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **iPod Preferences** | The firmware-owned binary `iPod_Control/Device/Preferences` artifact, represented losslessly by iPodDB with known fields scoped to an evidenced layout. Its saved bytes can differ from the firmware's retained live settings; verified file publication does not itself establish live adoption. | iTunesPrefs, application settings, Device Profile |
| **iPodSettings.xml** | The separate firmware-owned named settings store at `iPod_Control/Device/iPodSettings.xml`, used by the studied Nano 5/6/7 UI. Its registered section/key values and XML framing require their own firmware qualification; the neighboring binary Preferences blob does not establish their meaning or live adoption. | iTunesPrefs, binary Preferences, application settings |
| **iTunesPrefs** | The binary `iPod_Control/iTunes/iTunesPrefs` artifact containing iTunes attachment, library-link, Sync, and media settings. Its companion `iTunesPrefs.plist` is a separate artifact. | iPod Preferences, application settings |
| **Game Authorization Store** | The device-bound `iPod_Control/iTunes/IC-Info.sidb` artifact containing account sessions and addressable key records. Updating it is separate from installing game executables. | game library, iTunesDB, game files |
| **Host Media Library** | The media collection on the Host that may be compared with an iPod Library. | PC library, source folder, local library |
| **Host Media Scan** | The read-only Application Layer workflow that enumerates the user-selected Host Media Library folders, reuses unchanged cached metadata, resolves explicitly accepted external Playlist references, and publishes an in-memory Library Snapshot. It stops before comparison or Sync planning. | import, Sync, folder crawl |
| **Host Media Scan Cache** | An application-owned, checksummed catalog of source path, media kind, size, modification time, inspected metadata, Track Acoustic Fingerprints, Host artwork references, and Photo Image Content Fingerprints used to avoid rereading unchanged files during a Host Media Scan. It is an optimization, never Library authority. | Host Media Library, Backup Snapshot, source of truth |
| **Acoustic Fingerprint** | The bounded raw Chromaprint algorithm-2 sequence calculated by `fpcalc` for a Host audio or video Track. It is source-specific matching evidence retained outside the common Library Snapshot and the accepted approximate signal for Sync media replacement. Matching sequences do not establish byte equality. | content hash, metadata identity, file fingerprint |
| **Image Content Fingerprint** | The SHA-256 digest of one Host or iPod full-resolution image file, used as exact-byte matching evidence. It does not claim that a resized, re-encoded, or packed iTHMB representation is the same content. | perceptual hash, Artwork ID, Photo ID |
| **iPod Media Scan** | The pre-Sync Application Layer workflow that inspects the Active iPod's Library files after Host Media Scan, reuses valid Library Sync Helper entries, and fingerprints only missing or stale Tracks and full-resolution Photos. | device discovery, iPod Library load, Sync execution |
| **Library Sync Helper** | The versioned, checksummed `iPod_Control/iOpenPod/library-sync-helper.json` correlation index from persistent iPod Track IDs and Photo IDs to fingerprints, device-file facts, and optional proven Sync Details, together with successful Host-to-iPod Playlist associations. It is an optimization and never Library or mutation authority. | iTunesDB, Host Media Scan Cache, source of truth |
| **iPod Analysis Cache** | A disposable, checksummed Host cache of completed iPod Track and Photo analysis, bound to a physical device and Volume and reused only while persistent identity, Device Path, size, and modification time match. It contains no Sync Details and permits repeated pre-Review scans without device writes. | Library Sync Helper, committed Sync provenance, Library authority |
| **Sync Details** | Provenance recorded for one Track or image only after a successful Sync commit, including the Sync time and the corresponding Host file's path hint, size, modification time, formats, conversion status, and optional Track artwork fingerprints, Host and committed iPod tag fingerprints, and applied embedded-tag policy. | scan time, cached file identity, Sync Plan |
| **Sync Plan** | An immutable, review-only Application Layer account prepared from completed Host and iPod Media Scans. It classifies uniquely correlated Tracks and full-resolution Photos as Add, Update, Remove, or In sync, while unsafe correlations remain Needs attention. It neither authorizes nor performs device mutation. | diff, command list, Sync execution |
| **Sync Plan Item** | One Track or Photo comparison in a Sync Plan, including its proposed action, Host and iPod identities, and typed matching basis. | table row when the domain result is meant, file operation |
| **Sync Duplicate Group** | Host and/or iPod candidates connected by content fingerprints or prior Sync Details, together with any established pairs, exposed in a Sync Plan for review. Matching content does not establish that separate Library entries are unwanted. | unwanted copies, identical files, consolidation plan |
| **Sync Duplicate Resolution** | Explicit choices within one captured Sync Duplicate Group: one-to-one Host/iPod pairs, separate Host Adds, and independent iPod Removes. Unmentioned ambiguous Host candidates are skipped and unmentioned iPod candidates are retained. | automatic deduplication, merge, committed Sync Details |
| **Sync Selection** | Mutable Application Layer intent over one immutable Host/iPod comparison. Correlated Host items start selected, Host-only items start unselected, and iPod-only removal candidates remain separate until Review. Final Review exclusions skip proposed actions without changing desired Host membership. | edited Library Snapshot, mutable Sync Plan, checkbox state in widgets |
| **Sync Workspace** | The staged full-window GUI surface for source scanning, Host media selection, Review, execution, and recovery results. It opens after the modal media-folder dialog is accepted, temporarily replaces the normal central content, and does not add a Host source to the normal sidebar. | Host Library tab, Sync Plan page |
| **Sync Review** | The GUI stage that presents the selected Sync Plan, unchecked iPod-only removal candidates, and individual Playlist choices with their targets and skipped reasons before the user authorizes validation and execution. | confirmation dialog, Sync Plan, Library Review |
| **Sync Execution** | The Application Layer workflow that validates a reviewed selection, prepares media on the Host, reconciles one isolated Library Draft, publishes verified changes through Storage, and records successful Sync Details after commit. Independent preparation failures may yield partial completion; interrupted publication requires recovery. | file copying, transcoding when referring to the whole workflow |
| **Media Inspection** | Immutable observed container, stream, timing, chapter, and tag facts tied to captured Host file content. It does not choose a Track's Library classification, establish Device Profile compatibility, or authorize publication. | imported Track, codec approval, file extension |
| **Media Stream Selection** | Explicit choices of audio, motion-video, subtitle, and caption streams saved on the Host for one source path across scans and Syncs. Selected stream facts accompany their indices and must match the captured Media Inspection before preparation. | Track selection, Library classification, persistent matching identity |
| **Media Content** | Caller-observed audio, video, audio/video, or document content supplied with Prepared Media. It determines required timing facts independently of the Track's Library classification; embedded cover images are not timed video. | Media Kind, Media Type, filename extension |
| **iPod Library** | The media collection represented by an iPod's files and databases. | device library, database, iTunes library |
| **Library Snapshot** | An ordered, immutable collection of Tracks and Playlists with an optional Photo Library and device name. It can be constructed by an iPod or another Library Source and contains no Database Document, Artwork Index, or transport handle. | parsed database, mutable library, model copy |
| **Playlist** | A named, ordered collection of Track occurrences. The same Track may occur more than once. | Track set, queue when referring to a saved collection |
| **Playback Sidecar** | A firmware-owned companion file containing pending playback evidence or On-The-Go Playlist membership outside the main Library database. Device selection captures understood evidence and commits it through a verified Library transaction before exposing the Active iPod. | database, Listening History when referring to the independent Podcast record |
| **On-The-Go Playlist** | A Playlist created on the iPod and captured from its OTG sidecar files before being committed as an ordinary Library Playlist. | playback queue |
| **Playlist Entry** | An occurrence of a Track with an opaque identity and optional zero-based Playlist Position scoped to its Playlist and source revision. Duplicate Tracks have distinct entries and retain their own private metadata. | Track ID when referring to an occurrence |
| **Playlist Sort Order** | The saved rule that determines the order of a Playlist's entries, such as Manual, Title, Album, or Artist. It is distinct from a temporary Track-table sort. | table sort, Smart Playlist limit sort |
| **Playlist Position** | The zero-based position stored on a Playlist Entry. The GUI presents it as a one-based number. Podcast grouping may use a firmware-specific native value instead. | Track number, table row when the stored value is meant |
| **Library Draft** | A complete desired Library Snapshot bound to the opaque revision of its retained source documents. It can explicitly request media replacement for retained Tracks even when projected metadata is unchanged. Omitting a previously projected Track or Playlist requests deletion, which requires an explicit opt-in for that draft. | mutable database, patch list |
| **Library Resolution** | An immutable account derived from a Library Draft: effective semantic values, generated changes, native consequences, causes, and preservation constraints. It is observable but cannot be submitted as a separate editable draft. | command list, mutable plan |
| **Write Effect** | A generated consequence of requested Library changes, with its affected subject, reason, and references to those requested changes. Exact resource-dependent bytes and identities are established by preparation. | implicit repair, writer command |
| **Library Preparation Request** | An immutable Application Layer capture of desired Library state, its loaded Active iPod, workspace generation and edit revision, and omission-deletion policy. It requests preparation, not a physical save. | save command, mutable draft, patch list |
| **Prepared Library** | Verified candidate iTunesDB or iTunesCDB bytes, optional SQLite Library Artifact Set, ArtworkDB and PhotosDB bytes, changed artwork-file bytes, retained source dependencies, resulting snapshot, and allocated identity mappings. Preparation does not save files or mark a draft saved. | synced library, saved database |
| **Smart Playlist** | A Playlist with rules and selection preferences, separate from its saved Track membership. | filter when referring to the saved Playlist |
| **Genius Playlist** | A Playlist generated from a selected seed Track using Genius relationship data. Native creation, playback, and saving are distinct from transferring an ordinary Host-generated Playlist. | Genius Mix, Smart Playlist |
| **Genius Mix** | A native firmware collection with candidate seed Tracks that uses Genius relationship data to generate playback. Its membership is not necessarily the complete playback queue. | Genius Playlist, ordinary Playlist |
| **Manual Genius Mix** | A catalog Genius Mix explicitly added by the user. It never expires and does not consume an automatic Mix slot. | automatic Mix, fixed Playlist |
| **Automatic Genius Mix** | An application-owned catalog Genius Mix added during Sync to satisfy the configured Count. Its recorded age determines eligibility for replacement by a different Mix after Expiry. | manual Mix, any preexisting native Mix |
| **Genius ID** | The native identity connecting a Track to Genius metadata and candidate relationships. It is separate from its short Track ID, persistent database identity, and Genius category. | Track ID, persistent Track ID, category ID |
| **Genius Data** | Native configuration instructions, metadata keys, and ordered candidate relationships consumed by firmware to generate Genius playback. iPodDB models this data independently of recommendation policy. | recommendation algorithm, Playlist membership |
| **Genius Audio Profile** | A compact Application Layer record of tempo, spectral-centroid statistics, and MFCC statistics for a music Track's intro, body, and outro, plus body rhythm/dynamics/texture measurements and optional sampled vocal evidence. Short Tracks have only a body. Versioned Host caching supports candidate ranking during Sync; the vectors are not written as native Genius metadata or used as Sync identity evidence. | Acoustic Fingerprint, Track Analysis, native Genius key |
| **Mood Genius Mix** | A catalog Genius Mix whose possible seed Tracks are selected from available Genius Audio Profiles. Focus requires very calm music with sparse detected vocals; unknown vocal presence does not qualify. Love also requires an explicit title or album cue. Native playback can leave the proposed seed set. | genre Mix, emotion classifier, fixed Playlist |
| **Genius Browse** | Immutable, read-only collections and diagnostics projected from native Genius Playlists, saved sidecars, and Classic binary or Nano SQLite Mix records. It references semantic Tracks beside the editable Library Snapshot. | second Library authority, generated playback queue |
| **Playlist Folder** | A named container for Playlists, Smart Playlists, and other Playlist Folders. | group when referring to the sidebar container |
| **Master Playlist** | The iTunesDB library-wide Playlist whose title names the iPod. It is not an ordinary user Playlist. | root folder, firmware category |
| **Library Workspace** | Application-owned session drafts for the Active iPod's Track metadata, device name, Playlists, and Photos. It retains the loaded Library Snapshot and produces one complete desired snapshot without writing database bytes. | Playlist Workspace, writer model, saved changes |
| **Library Source** | The adapter that translates one source's records into a Library Snapshot and retains the source-specific identity and access information needed to load media, artwork, or Photo thumbnails. | database document, GUI model |
| **Track** | One playable media item represented in a media library. | song when the item may be spoken word or video, file |
| **Chaptered Track** | One playable Track with named time positions that let the iPod navigate sections of its media. Album conversion makes one Chaptered Track from a complete saved Music Album. | Playlist, collection, multiple Track files |
| **Native Chapter Index** | A read-only interpretation of retained Chapter header flags and named Chapter entries using the traced Video, Classic, and nano 3/4/5 firmware rules. It preserves stored order and raw starts, exposes diagnostics, and remains separate from editable Chapter metadata and Host Player navigation policy. | sorted Chapters, universal playback schedule |
| **Podcast Subscription** | A user-added or device-recovered Podcast feed retained in the Active iPod's versioned iOpenPod metadata. Its document stores show-level metadata but neither Podcast Episodes nor current device membership. | feed row, Podcast Playlist, downloaded show |
| **Podcast Episode** | One Podcast publication identified across RSS and iTunesDB by GUID, legacy enclosure evidence, or unique same-feed title/publication evidence with compatible Episode and season numbers. Its current `on_device` state is projected from the Active iPod. | Track when the feed publication is meant, download |
| **Podcast GUID** | An opaque publisher identifier for a Podcast Episode, stored in MHOD 15 and SQLite `podcast_info.external_guid`. It may be a URL without identifying the downloadable media. | enclosure URL, Track ID |
| **Enclosure URL** | The feed-provided location used to download a Podcast Episode's media. It is retained separately from the Podcast GUID in the application catalog and Listening History. | Podcast GUID, RSS feed URL |
| **Listening History** | Persistent per-episode Podcast state independent of Podcast Subscriptions and current iPod membership. It retains catalog/download identity, observed play facts, an optional explicit listened/unlistened override, publication chronology, and exclusions for successful automatic clears. Neutral downloaded records and exclusions do not mark an Episode listened or advance the chronological listening position. | Playback History, play queue, subscription state |
| **iPod Track Details** | Optional typed diagnostic values associated with a Track read from an iPod. They are separate from the common metadata and are not required for Tracks from another Library Source. | universal metadata, arbitrary extras |
| **iTunesDB** | The primary family of iPod database formats that represents tracks, playlists, and related metadata. | database, library file, iPodDB |
| **iTunesCDB** | The late-iPod physical form of iTunesDB whose root header remains uncompressed while its child extent is one zlib stream. It uses the same logical Chunk document and is signed only after compression. | compressed database, SQLite database |
| **SQLite Library Artifact Set** | The coherent late-iPod firmware projection consisting of Library.itdb, Locations.itdb, Dynamic.itdb, Extras.itdb, Genius.itdb, and Locations.itdb.cbk. Its checked iTunesCDB projection updates captured firmware schemas while retaining version rows and unrepresented metadata, then publishes one complete generation; it is not read into the semantic Library. | SQLiteDB, one SQLite file, iTunesCDB, Library authority |
| **Locations Checksum Book** | `Locations.itdb.cbk`, containing SHA1 checksums for 1024-byte Locations.itdb blocks, their aggregate SHA1, and the Device Profile-required signature envelope. | CBK when its role is unclear, database signature |
| **ArtworkDB** | The iPod database format that indexes artwork records and image data. | artwork database file, image library |
| **PhotosDB** | The iPodDB artifact API for the on-device `Photos/Photo Database`, which indexes photos, albums, full-resolution image references, and photo thumbnail data. Its nested Chunk grammar overlaps ArtworkDB, but its root type and Database Definition are distinct. | PhotoDB, ArtworkDB when the Photo Database artifact is meant |
| **Photo Library** | The optional source-neutral collection of Photos, Photo Albums, and Photo file formats in a Library Snapshot. It contains semantic records and descriptive relative locations, not a PhotosDB document or filesystem authority. | PhotosDB, image library |
| **Photo** | One semantic image record in a Photo Library, including dates, rating, and its retained full-resolution or thumbnail representations. | artwork, cover |
| **Photo Album** | One named, ordered collection of Photo identities with slideshow preferences. The Master Photo Album is firmware-significant and is not an ordinary user album. | Playlist, Artwork album |
| **Artwork Index** | The immutable iPodDB projection that maps ArtworkDB image IDs and Track database IDs to bounded iTHMB locations. | artwork cache, image dict |
| **Artwork Read Snapshot** | The immutable cover-read state that a running Library save publishes: the Library Source, cover formats, Connection Generation, the iTHMB files its transaction may replace, and the file identity of every other iTHMB file. Cover reads use it instead of waiting for the save; a changed or replaced file is a retry-later miss. | artwork cache, save snapshot |
| **Artwork Display Time** | An unsigned playback-position key in milliseconds grouping an artwork image's representations. Time zero supplies the initial image. Firmware cursor transforms, asynchronous delivery, and special retained values are separate concerns; the raw key is not a guarantee of exact screen-update time. | chapter number, frame duration, transformed cursor key |
| **iTHMB** | A device-specific image file containing packed cover or Photo pixels referenced by ArtworkDB or PhotosDB byte ranges. | thumbnail database, album-art file |
| **Artwork Raster** | Pixel rows encoded for one device format, with visible dimensions distinct from row stride, primary read length and file allocation. F1061 has 55-by-55 visible pixels, 112-byte rows and a 6,160-byte native raster; a larger retained allocation does not enlarge its visible image. | allocated slot when visible pixels are meant, row stride as visible width |
| **Chunk** | A tagged binary record used within an iPod database format. | block, object, node |
| **Chunk Definition** | The immutable, header-typed binary contract for one known Chunk, including its Header Marker, extent, body kind, header sizes, fields, and allowed children. | chunk metadata, header map, parser config |
| **Database Definition** | The one immutable, root-typed aggregate of all Chunk Definitions and MHSD dataset definitions for iTunesDB, ArtworkDB, or PhotosDB. Parsers and writers share it. | registry, parser config, writer config |
| **Database Document** | The immutable, root-header-typed Chunk tree returned by an iPodDB parser, persistently edited by a consumer, and accepted directly by the matching writer. | final data structure, parsed database dict, writer model |
| **Chunk Selection** | A root-and-header-typed location and Chunk within one Database Document state. It lets a consumer replace a nested Chunk without reconstructing its ancestors. | cursor, loose path, node reference |
| **Header Marker** | The four-character tag that identifies a Chunk's binary record type. | magic, header, chunk name |
| **Unknown Data** | Fields, Chunks, flags, padding, or bytes that iPodDB can retain but does not yet understand. Unknown Data is expected and is not synonymous with malformed data. | garbage, corruption |

## Application workflows

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **Extras** | Device applications presented through Calendar, Alarms and Tones pages, with native support distinguished from qualified iOpenPod file editing. | SQLite Extras database |
| **Alarm Tone** | A named monophonic sequence of frequency/duration notes and rests, stored as a native tone file on Classic or Nano 3–5 and selected by name for a Clock Alarm. A Host preview approximates its pitches and timing. | Music Track, Countdown Timer sound, audio excerpt |
| **Calendar** | A named collection of Calendar Entries, or an explicitly unnamed collection. Its saved `X-WR-CALNAME` is distinct from entry titles and file paths; multiple source files can contribute to the same exact-name collection. | Calendar Entry, filename |
| **Calendar Entry** | One imported or authored VEVENT or VTODO component with retained source date forms; it is not an expanded recurrence occurrence. | Track date, UTC timestamp |
| **Calendar Occurrence** | One projected start/end pair belonging to a source Calendar Entry and returned for a queried civil day. It is a display result, not a separately writable event; series edits retain the source entry's identity. | Calendar Entry, detached event |
| **Calendar Reminder** | A VALARM attached to a Calendar Entry, with its own relative or absolute trigger and document-local timezone context. | Clock Alarm, Sleep Timer |
| **Clock Alarm** | An on-device Alarm application entry or saved Clock alarm setting, distinct from Calendar reminders and the hardware wake scheduler. | Calendar Reminder, Sleep Timer |
| **Clock City** | A native region/ordinal identity in the Nano 1-compatible or Video Clock catalog. Each saved city instance owns one daily Clock Alarm and a manual daylight-saving flag; duplicate city instances are allowed. | Host timezone, IANA zone |
| **Clock Alarm Projection** | Firmware-derived state for the next alarm, distinct from its persistent Clock Alarm entries. Latest Video firmware saves this projection in iPod Preferences while loading per-city alarms from `iPod_Control/Device/clock`; changing the projection does not edit a selected saved alarm. | Clock Alarm, timezone |
| **Sleep Timer** | The device's playback shutdown timer, distinct from a saved Clock Alarm or a Host playback countdown. Native support does not imply mounted-file control. | Clock Alarm, Host timer |
| **Countdown Timer** | The on-device elapsed timer on touch-screen Nano models. Its ending action can play a sound or sleep the iPod. iOpenPod does not inspect, edit or control it. | Clock Alarm, live timer status, Host countdown |
| **Sync** | The user-directed, primarily Host-to-iPod workflow that reconciles a Host Media Library with an iPod Library and may include supported iPod-to-Host updates. | copy, import, transaction |
| **Sync Plan** | An immutable proposal of additions, removals, updates, and conversions for one Sync. | diff, changes, queue |
| **Sync Review** | The user-facing examination and selection of operations in a Sync Plan before execution. | confirmation, preview, plan |
| **Playback Entry** | One runtime identity for a Track occurrence selected from the Playback Queue or Playback History. Duplicate occurrences of the same Track have distinct Playback Entries. | Track ID, Queue row, Playback Attempt |
| **Playback Queue** | The runtime-only ordered occurrences of Tracks that are waiting to start. Each occurrence has its own session identity, so duplicate Tracks can be reordered or removed independently. The current Track is not part of the Playback Queue. | playlist, Sync queue, current Track |
| **Playback History** | The runtime-only, newest-first record of every Track start in the current application session. Traversing an existing entry does not record it again. | listening log, persistent history, recently added |
| **Playback Backend** | A replaceable Application Layer adapter that decodes media, drives audio and optional video output, and reports transport events without owning Queue, History, or Player behavior. The current implementation adapts Qt Multimedia. | player widget, playback UI, Playback Service |
| **Playback Source** | A seekable, read-only view of a requested Track's encoded bytes. For an iPod Track, it is bound to the Active iPod's Filesystem Session and source identity and exposes neither a Mount Point nor an absolute Host path. | file path, media URL, byte copy |
| **Musical Evidence** | One typed time-varying measurement or discrete event inferred from a complete audio file, including its reliability, validity, calibrated meaning, timing, and provenance. It contains no rendering response or force policy. | FFT bin, visualizer control, shader setting |
| **Source Analysis** | An ephemeral acoustic family or learned instrument Source represented by source-local Musical Evidence, confidence, and provenance. A separated waveform is intermediate evidence and is not persisted. | stem file, Track, channel |
| **Track Analysis** | The immutable, runtime-only result of a Musical Analysis Job. It aligns calibrated energy, rhythm, spectrum, timbre, harmony, space, layers, Sections, events, and Sources on one sampling interface with explicit validity and confidence. | World Score, cache, visualization preset |
| **World Score** | The removed exploratory Synesthesia analysis contract. It remains historical terminology only; the current backend produces Track Analysis without a compatibility envelope. | Track Analysis, force map, visual preset |
| **Musical Analysis Job** | An Application Layer workflow that independently decodes one requested Track's encoded media and creates fresh in-memory Musical Evidence. It borrows identity-bound media access but neither controls Playback nor retains its temporary encoded copy, PCM, stems, embeddings, or evidence. | playback session, scan, cached analysis |
| **Field Conductor** | The renderer-neutral presentation component that samples Track Analysis at the current Transport Epoch, applies force-specific response policy, and produces Field Forcing. | renderer, analyzer, effect selector |
| **Synesthesia Preview** | The immediate, presentation-only field motion for a current Playback Entry while Track Analysis is pending. It follows the Player clock and Track identity without reading audio or claiming Musical Evidence. | Musical Analysis Job, beat estimate, cached analysis |
| **Mood Signature** | A presentation-owned vector derived from calibrated energy, brightness, harmony, percussion, bass, stereo width, and noise. It directs visual Scene choice without claiming emotion, genre, lyrics, or intent. | emotion label, Musical Evidence, genre classifier |
| **Scene Director** | The frontend presentation component that plans stable, mood-weighted visual Scene residences, Camera Shots, and transitions across a Track. | analyzer, random preset timer, renderer |
| **Camera Shot** | One bounded, seek-stable composition inside a visual Scene residence. It has an editorial kind, identity, position, target, roll, lens, and musical timing selected by the Scene Director. | zoom pulse, camera preset, Scene Motion |
| **Scene Motion** | The stable world choreography assigned to one visual Scene residence: travel direction, travel rate, orbit, depth velocity, waveform deformation, parallax, and world scale. | elapsed-time drift, Musical Evidence, Camera Shot |
| **Visual Scene** | One named procedural compositional grammar with its own silhouette, spatial logic, motion language, and shared-system visibility. | authored video, literal environment, color preset |
| **Field Forcing** | Typed continuous physical targets and idempotent Field Impulses offered to the Coupled Field. The Field Conductor derives them from Track Analysis; the Synesthesia Preview supplies only synthetic continuous targets. | shader settings, raw features, draw commands |
| **Field Impulse** | One confidence-gated, identity-bearing spatial cause that enters the Coupled Field once per Transport Epoch. It retains a presentation character so an admitted onset, rhythmic accent, Section boundary, and Source entrance can disturb the same world in visibly different ways. | generic pulse, scene cue |
| **Coupled Field** | Synesthesia's one bounded three-dimensional system of velocity, matter, pressure, charge, organization, and stable force poles. Every visible subsystem reads from or writes to this shared spatial state. | scene, tunnel, effect stack |
| **Field Frame** | An immutable CPU-side publication of current Field Forcing, accepted causes, stable force poles, transport context, and renderer diagnostics. High-volume particle and field buffers remain GPU-resident. | framebuffer, screenshot, scene state |
| **Transport Epoch** | A monotonic identity for one uninterrupted traversal of the Synesthesia musical timeline. A new Playback Entry or explicit Player seek starts a new epoch; ordinary playback does not. | timestamp, Playback Attempt, Track identity |
| **Back Sync** | Supported iPod-to-Host work associated with Sync, such as applying iPod ratings to Host media metadata or exporting iPod-only Tracks. | reverse sync, two-way Sync |
| **Export** | A user-directed copy of Tracks, playlists, or images from an iPod to the Host, independent of whether the item participates in the main Sync comparison. | Sync when no reconciliation occurs, extraction |
| **Commit** | The point at which a verified Storage Transaction becomes the accepted device state. | save, finish, write |
| **Rollback** | Recovery that restores the last accepted state after an incomplete or failed transaction. | undo, backup, retry |

## System boundaries

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **Storage** | The generic subsystem responsible for safe Host filesystem and removable-media operations. | storage layer when physical capacity is meant, device service |
| **iPodDB** | The subsystem responsible for representing, parsing, validating, and serializing iPod database formats. | iTunesDB, database service, persistence layer |
| **Application Layer** | The iOpenPod subsystem that coordinates workflows and dependencies without owning GUI rendering. | core, backend, service layer |
| **GUI** | The Qt presentation boundary that displays state and delegates work to the Application Layer. | application, frontend logic, UI service |

## Relationships

- One **Physical Device** may expose one or more **Volumes**.
- One **Volume** may have one or more temporary **Mount Points**.
- One **Filesystem Session** belongs to exactly one **Volume** and one
  **Connection Generation**.
- iOpenPod has at most one **Active iPod**. Selecting another iPod ends the previous
  Filesystem Session.
- **Device Registry** resolves **Device Evidence** into an **Identification Result**,
  which may contain one exact **Device Profile** or bounded candidates.
- A **Device Profile** owns one set of **Device Capabilities**.
- Storage returns **Hardware Probe Observations**; the **Application Layer**
  translates them into **Device Evidence** and may perform **Device Metadata
  Reconciliation** only after the user selects an exact Device Candidate.
- **SysInfo Authority** records provenance for persisted metadata but remains device
  metadata; it is never promoted to current hardware evidence merely because its
  hashes still match.
- An **iPod Library** is represented by media files plus one or more databases such
  as **iTunesDB** and **ArtworkDB**.
- A **Podcast Subscription** groups the **Podcast Episodes** fetched for the current
  session or reconciled from the Active iPod's Tracks. Episode metadata is not part
  of the persisted subscription document, while **Listening History** remains
  independent of both membership and subscription lifetime.
- A **Sync** produces a **Sync Plan**, presents a **Sync Review**, and may execute one
  or more **Storage Transactions**.
- Starting the first entry in the **Playback Queue** removes it from that Queue and
  adds it to the top of **Playback History**. Both collections end with the
  application session and are cleared when the whole Library changes.
- The Application Layer's playback controller owns **Playback Queue**, **Playback
  History**, and transport policy. It gives the current Track's **Playback Source**
  to a **Playback Backend** and responds to the backend's position, state,
  completion, and failure events.
- An iPod **Playback Source** reads through the Active iPod's **Filesystem Session**.
  A changed Connection Generation or source identity ends playback rather than
  reusing stale access.
- A **Musical Analysis Job** observes a requested Track but remains
  independent of audio output and transport. It reads through a separate,
  identity-bound **Playback Source**, computes one fresh **Track Analysis**, and
  retains no Track-derived artifacts after that runtime result is released.
  While active, Synesthesia holds the current result and at most one prepared
  result for the next **Playback Entry**, which becomes current without reanalysis.
- A **Field Conductor** translates the current **Track Analysis** into
  **Field Forcing**. The **Coupled Field** applies those causes while its GPU
  projections publish diagnostics through a **Field Frame**.
- An explicit Player seek observed by Synesthesia starts a new **Transport Epoch**
  but does not rewind the **Coupled Field** or replay events skipped by the seek.
- The **Application Layer** coordinates **Device Registry**, **iPodDB**, and
  **Storage**; the **GUI** calls the Application Layer.

## Scrobbling

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **Scrobble** | One music play submitted to a connected listening service account with Track metadata and a UTC Unix start timestamp. iPod starts are estimated from retained playback evidence; Last.fm submission dates outside its backdating window are adjusted under ADR-0102. | play count, Playback Entry |
| **Scrobble Queue** | The durable Host record of pending account deliveries, original playback estimates, optional Last.fm submission dates, and capture cursors, scoped to Volume Identity and persistent Track identity. It survives Track removal and stores each service/account's delivery state independently. | Listening History, Playback History, Unscrobbled Plays counter |
| **Rating Feedback** | An account-scoped change derived from committed iPod star ratings: Love or Unlove on Last.fm, or Recording Feedback on ListenBrainz. The default-off Scrobble Ratings setting controls both services. Observations and pending deliveries have independent receipts in the Scrobble Queue; they do not represent plays or Host-file rating writes. | Scrobble, play count, Back Sync |
| **Recording Feedback** | A ListenBrainz account's Love or Hate assignment to a MusicBrainz recording. This service-specific form of Rating Feedback maps 4-5 iPod stars to Love and 1-2 stars to Hate. Last.fm Unlove instead removes a loved status and does not express Hate. | Scrobble, Last.fm loved status |

## Application updates

| Term | Definition | Aliases to avoid |
| --- | --- | --- |
| **Install Channel** | The evidenced distribution source of the running iOpenPod installation, which determines its update provider. Package identity alone does not imply Microsoft Store. Python index installs can establish package ownership without recording the original index; their label identifies PyPI as the update source. | update server, platform |
| **Update Backend** | An Application Layer adapter that checks and requests installation through one Install Channel, exposing typed outcomes and progress without native package objects. | device updater, firmware updater |

## Phase

| Term | Meaning | Avoid |
| --- | --- | --- |
| **Phase Playlist** | The one editable Playlist selected to supply music to the installed Phase game. It keeps ordinary Playlist membership, naming and editing behavior. | game folder, analysis playlist |
| **Phase Library** | The game's companion index, containing the selected Playlist persistent ID and per-Track references to gameplay analysis files. It is separate from the iPod Library. | music database, playlist file |
| **Phase Placeholder Analysis** | A synthetic chart with regular timed events, accepted by the inspected game parser but not derived from the music. | analyzed audio, beat detection |
| **Phase Gameplay Analysis** | A chart derived from a Track's audio, containing timed transient and pulse events with quantized strengths for the Phase game. | audio file, playlist |
| **Phase Part** | Time-aligned attack, energy, and pitch-class evidence for one source estimated by a separation model, such as vocals or guitar. It guides chart selection without defining a game lane. | instrument lane, proven instrument identity |
| **Phase Hook** | A recurring pitch-and-rhythm phrase recognized within one Phase Part. Each occurrence retains its own observed attack times. | chorus label, copied note chart |

## Example dialogue

> **Developer:** "Storage found a new Mount Point. Is that enough to identify the
> iPod?"
>
> **Domain expert:** "No. Storage reports Device Identifiers and Volume Identity;
> Device Registry uses those identifiers to return a Device Profile."
>
> **Developer:** "Then iPodDB reads iTunesDB directly from the Mount Point?"
>
> **Domain expert:** "No. The Application Layer reads bytes through a Filesystem
> Session, gives those bytes to iPodDB, and later asks Storage to execute the reviewed
> Sync Plan as a Storage Transaction."

## Flagged ambiguities

- “iOpenPod” can mean the product, repository, distribution, or Application Layer.
  Use **iOpenPod** for the product and **Application Layer** for the architectural
  boundary.
- “device” can mean a generic **Physical Device**, a connected **iPod**, or a
  **Device Profile**. Name the intended concept.
- “model” can mean an iPod hardware model, domain data structure, or Qt item model.
  Prefer **Device Profile**, domain model, or Qt model respectively.
- “storage” can mean filesystem capacity or the **Storage** subsystem. Capitalize the
  subsystem name in prose.
- “database” can mean **iTunesDB**, **ArtworkDB**, or the **iPodDB** subsystem. Use the
  specific format or boundary name.
- “library” can mean the **Host Media Library** or **iPod Library**. Do not use it
  unqualified in synchronization discussions.
- Use **Device Registry** in prose and `device_registry` for its generic Python
  package. Branded packages retain **iOpenPod** and **iPodDB** where practical.
