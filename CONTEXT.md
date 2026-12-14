# iOpenPod Context

## Purpose

iOpenPod is a cross-platform desktop application for managing filesystem-accessible
iPods without iTunes. The long-term product will browse and edit an iPod library,
plan and apply media synchronization, preserve device-specific database behavior,
and protect removable media from unsafe writes.

iOpenPod 2.0 is a deliberate rebuild of the Original iOpenPod. There is no reduced
"first usable version" that defines the product's final scope. Development may be
incremental, but it continues toward feature parity with the Original iOpenPod and
then beyond it.

## Current stage

GUI transitions share restrained, interruptible motion. Selectors and panels settle
without a decorative bounce; quick reversals retain momentum. Fades reveal the new
state promptly, and the Host's widget-animation preference also applies to Settings,
expanding sections, and discrete wheel scrolling. See ADR-0298.

Bootloader **2.1.0** supports the expanded OS slot introduced with Mod Platform
Version **0.3.0-dev**: 16 MiB on disk and a 4 MiB Mod Memory Region. Native
overlap-copy/BSS tests pass at full capacity. The app bundles this loader with
the current firmware and requires qualified loader evidence
before upload; existing shared 2.0.0 users need one DFU upgrade. The expanded pair
awaits physical installation. See [expanded-space evidence](docs/research/classic-expanded-mod-space-2026-11-17.md)
and ADR-0285.

The bundled Universal Classic Firmware currently has Mod Platform
Version **0.12.3-dev**, with temporary artwork diagnostics omitted,
and a native **Extras → Mods** list of its thirteen included Firmware Mods.
Highlighting Mods shows a silver gear in the Extras preview pane. The list and
build provenance derive from the same composition. Native relocation and
the compiled resource hook pass emulation; the menu awaits an on-device visual
check. See [menu evidence](docs/research/classic-mod-menu-2026-11-17.md).
**Settings → Mono Audio** sends the average of the left and right channels to
both sides of headphone, analog dock and USB digital dock playback. It defaults
to Off and persists across restarts. Both output drivers passed ARM emulation.
Physical listening checks are pending. See [Mono Audio](docs/research/classic-mono-audio.md).
With **Time in Title** enabled, Title Bar Clock shows the native local time at the
right of full-width bars and aligns the screen title to the left edge.
The clock fits its measured text width, removing the unused space beside the
status indicators. Native spacing checks pass; physical confirmation is pending.
Half-width and partial-width bars retain Apple's title rotation. See the
[title-bar layout inventory](docs/research/classic-title-bar-clock-2026-11-19.md).
Photo Zoom and Pan adds 100%–500% wheel zoom and time-based directional panning
to the full-size photo viewer. Center enters the mode, then pans up while held.
Menu resets a changed view and exits at fit. A bottom-right magnifier indicates
the active mode, including at fit. Magnification uses the native 720 × 480 F1067
photo cache when available and falls back to the 320 × 240 F1024 rendition.
On a Classic running 0.8.1-dev, Center entered and exited the mode, but scrolling
and panning left the displayed image unchanged. Version 0.8.2-dev hooks the
BitmapView used by the full-size Photos layout. In emulation, wheel turns and
directional holds now move the displayed pixels. Physical LCD confirmation is pending.
See [photo viewer controls and qualification](docs/research/classic-photo-zoom-2026-11-19.md).
The 0.6.1-dev correction darkens the previously missed World Clock row backdrop,
with exact Light restoration and unchanged reserved RAM. See
[clock-row evidence](docs/research/classic-dark-mode-clocks-2026-11-18.md).
The sixth mod adds **Settings → Appearance**, with persistent Light/Dark/Auto values,
separate text/shadow/selection drawing, and embedded native artwork changes.
The latest refinement darkens Genius/Shuffle controls, Search entry and built-in
artwork placeholders, and fixes Calendar day/weekday and playback-control ink.
Auto uses the iPod's Firmware Calendar: Light 07:00–18:00, Dark overnight. It
reevaluates on the native clock UI timer without additional timers or preference
writes. Compiled native tests cover cached colors, all 24 hours and 258 settings
cycles with exact bitmap restoration; the fixed RAM reservation is unchanged.
Compressed artwork packets apply in place without a second image buffer.
User feedback identified gaps in the prior dark mode; this new build's physical
visual validation remains outstanding. See [appearance design](docs/research/classic-dark-mode-design-2026-11-17.md)
and ADR-0286.
The seventh mod, **Now Playing Preview Artwork**, connects the main-menu hover
preview to native current-track artwork. A 128 × 128 cover fits above the
unchanged title, artist and album. It reuses Apple's model, fallbacks and change
notifications without another pixel cache. Version 0.6.2-dev releases dynamic
BitmapView contexts across visibility changes. A native cache-replacement replay
and 512 lifetime cycles pass with no leaked contexts or extra reserved RAM.
The user reports that 0.6.2-dev mostly fixes the loss after Cover Flow, but the
Now Playing preview can still disappear after Dark → Light while ordinary menu
previews work. Version 0.6.3-dev adds the missing playback-artwork notification
to manual and Auto appearance refreshes, with no additional retained RAM. A
native cache-replacement regression passes, but the user confirms the preview
still disappears and does not recover even on a different album. Diagnostic
builds retained bounded preview/source snapshots for normal-USB reading.
A physical 0.6.4-diag capture confirms that the missing preview still paints with
valid image geometry; its source-query hook incorrectly targeted the static path.
Version 0.6.5-diag corrects that hook and captures source pixels and final draw
inputs, tested through native load/paint calls. The user confirmed Podcasts art
as a trigger. The physical 0.6.5 capture has valid draw geometry but flat source
pixel samples and no retained current-track artwork. Version 0.6.6-dev loads and
retains the thumbnail through Apple's existing model reference before returning
its bitmap. A replay of that captured failure fails on 0.6.5 and passes on 0.6.6,
including bounded ownership across track changes and missing-file recovery. It
holds about 32 KiB of thumbnail data, briefly 64 KiB during replacement, with
unchanged fixed RAM reservation. The user reproduced the Podcasts failure on
0.6.6: retained image samples match the stored thumbnail, but native paint uses
mask mode for the color image. Version 0.6.7-dev selects the format from the actual
dynamic bitmap rather than the embedded static bitmap. The stale-mask replay
fails on 0.6.6 and passes on 0.6.7, adding no dynamic allocation or reserved page.
The user now confirms correct behavior on 0.6.7. Version 0.6.8 keeps those fixes
and omits temporary artwork tracing from the bundle, freeing one 4 KiB RAM page.
The developer diagnostic flag remains available; Bootloader Report stays enabled.
See
[drawing-mode evidence](docs/research/classic-now-playing-render-mode-2026-11-18.md).
See [diagnostic capture](docs/research/classic-artwork-diagnostics-2026-11-18.md)
and [appearance refresh evidence](docs/research/classic-appearance-artwork-refresh-2026-11-18.md).
See [lifetime investigation](docs/research/classic-menu-artwork-lifetime-2026-11-18.md) and
[preview artwork evidence](docs/research/classic-now-playing-preview-artwork-2026-11-18.md).
The eighth mod, **Bootloader Report**, measures the plaintext NOR loader at startup
and publishes its marker, complete executable hash and SysCfg identity through
normal USB. A qualified current report enables compatible updates on any Host;
current failures override old receipts. Legacy firmware without a report retains
the DFU receipt migration path. Device Summary distinguishes **Reported by firmware**
from **Last verified in DFU**. Native reader/XML/bootstrap tests pass; physical
validation remains outstanding. See ADR-0287 and
[report evidence](docs/research/classic-bootloader-report-2026-11-18.md).
The ninth and tenth mods repair long MP4 audio playback and accelerate audio
seeking. Three native comparisons now use the complete 64-bit media time. A
validated chunk jump replaces only the audio call inside Apple's seek path,
retaining duration checks, video/chapter alignment, fallback and error semantics.
Native tests cover 390 seek/packet comparisons, timestamp boundaries, failed
reads and recovery. These mods add one 4 KiB reserved page and no heap cache;
the user reports successful audio testing on a Classic 120GB running 0.7.0-dev,
and normal seeking and A/V sync on existing videos. A test-video classification
mistake was corrected separately; its physical retest and other models remain
unqualified. See
[long-audio evidence](docs/research/classic-long-audio-fixes-2026-11-18.md).
The unsigned eapp manifest mod selects Apple's existing unsigned reader
at the game-loader call site, preserving executable Verify/DRM checks. Native
manifest-gate and import-resolution probes pass with Parachute. The first physical
launch returned immediately to Games; a game allocation larger than Apple's
512 KiB per-request limit was reproduced and fixed in the game repository.
The corrected package was installed and the user confirmed game launch and
wheel/Center input on the Classic 120 GB. The user confirmed the preceding 0.2.0-dev loader/OS
installation through iOpenPod's complete GUI workflow. See
[homebrew evidence](docs/research/classic-homebrew-eapp-manifests-2026-11-17.md).

Device Summary distinguishes current OS-reported firmware/updater family from
cached metadata and the hardware family last verified in DFU. Reconnect and
explicit refresh probe again; a saved bootloader result is labelled historical.
Its Firmware section conditionally offers bootloader setup or firmware installation
for Classic families 24, 33, 35 and 38. Bootloader setup is implemented on Windows,
macOS and Linux. The macOS/Linux transports await physical installation and result
verification. Routine USB updates use the Host's native SCSI interface on all
three platforms. macOS and Linux uploads still await physical verification. See
ADR-0276 and ADR-0296. Bootloader setup bundles libusb on all three Hosts,
with Apple's installed driver as the Windows fallback and one-time Linux desktop
permission setup. The new access paths still need physical qualification.
Windows normal-mode firmware access requests UAC only for the initial Volume
open when needed; a bundled native helper hands the handle to the normal app,
which retains identity checks, locking and transfers (ADR-0297).
Both installation actions are omitted in the Microsoft Store edition and its
sideloaded MSIX test packages. Device Summary still displays reported versions.
Current versions hide their
buttons; updates name the target bootloader or Mod Platform Version. When both
versions are current, it says “Bootloader and firmware are up to date.” The summary
includes Mod Platform Version, hardware family ID and bootloader version, with
provenance in tooltips. Both workflows use bundled assets
and work offline from first use. Apple catalog checks and stock Restore/Update
downloads have been removed. The earlier mod selection panel and device-load registry
capture are disconnected. The
experimental composition, registry and panel code remains outside the active
workflow; it does not provide installation support. See
[Firmware mods](docs/firmware-mods.md) and ADR-0275.

Classic stock-update preparation is offline and limited to the original family-33
2.0.1 package. It validates the complete image and produces a bounded transfer
description. Native handler research has established the hidden firmware write
path and update reboot request. Storage now owns exclusive Windows SCSI Sessions;
the journalled vendor upload has completed a stock 2.0.1 reinstall on the connected
family-33 Classic. It booted normally with unchanged library databases and disk
layout. A temporary read-only RAM helper independently verified all 93,515,776
written bytes against the retained preimage. Recovery files are retained in Host
application data. Physical interruption recovery and other models remain
unqualified. This stock-only experiment has no UI installer. See ADR-0276.
See [Classic update research](docs/research/classic-stock-update-source-path-2026-11-17.md).

The Classic33 experiment adds an independent Mod Platform Version and a native
About row. The conditional bootloader is installed: its fresh helper receipt
and independent full NOR readback match the prepared image, with all bytes
outside the 128 KiB boot span unchanged. It booted stock 2.0.1 normally. The
About-row firmware was then uploaded and independently verified across all
93,515,776 firmware bytes. A second complete NOR read confirmed the loader
persisted, and the final normal boot retained the same library files and disk
layout. The user confirmed both Apple **2.0.1** and **Mod Version: 0.1.0-dev**
display correctly on the physical About page. Apple's Disk Mode has
rewritten the complete saved stock firmware, independently verified across all
93,515,776 bytes. Interrupted-write rollback remains unqualified. Storage now
owns retained USB Control Sessions for DFU research, separate from mounted-volume
SCSI Sessions; the Apple driver does not enforce an exclusive native open.
See ADR-0277 and the [About resource evidence](docs/research/classic33-about-resource-extension-2026-11-17.md).

That Classic now has the corrected unsigned-OS loader installed. Its one-use
helper verified the complete NOR result and unchanged bytes outside the boot
span. An unsigned **0.1.2-dev** build was then uploaded through normal USB,
without DFU or per-device OS signing, and booted normally. The library files and
visible disk layout remained unchanged; the user confirmed Apple **2.0.1** and
**Mod Version: 0.1.2-dev** on the About page. Existing recovery material was reused.
This increment used the helper's NOR readback and the physical boot/display test,
not another independent full NOR or firmware-partition acquisition. Initial
bootloader installation and recovery still use DFU. Device Summary includes a
guided Windows unlock for Classic targets 24/1.1.2, 33/2.0.1, 35/2.0.4 and
38/2.0.5. The initial shared release installed one **2.0.0** bootloader body and authenticates
its header on the destination device. Pinned stock and previous custom loaders
migrate to the same output; the current shared body is recognized without a write.
Unfinished handoffs still receive read-only result checking. A common Apple
**2.0.5** OS with Mod Version **0.2.0-dev** has been built offline, including
the latest resources and native About row. Its framing, boot handoff, native
relocation and memory reservation pass offline execution. Real SysCfg remains
intact; only a shared OS's copied compatibility fields are adapted. The new
shared loader and OS have now booted on the physical family-33 MB565 Classic.
The writer verified its NOR result, the shared loader first booted the existing
2.0.1 OS, and the complete common firmware then installed through normal USB.
Live USB reports 2.0.5; library databases and visible disk layout are unchanged.
The user confirmed both About versions, working menus/clickwheel and headphone
playback. Families 24, 35 and 38 remain physically untested with this shared pair;
interruption recovery and independent full shared-firmware readback remain
unqualified. Device Summary now enables all four Classic families by project-owner
direction: Install unlocked bootloader guides DFU installation, and Install universal 2.0.5
prepares the pinned common image and uploads it over normal USB. A qualified current Bootloader Report or, for legacy firmware without a report,
a verified local unlock receipt enables installation; interrupted uploads are never replayed.
Fresh discovery checks running 2.0.5, disk layout and library hashes before safe
ejection and the user's About-version confirmation. The complete image, including
its OS and resources, is bundled as a 56,752,710-byte compressed asset. Preparation
checks the image and caches it persistently, with no download or network fallback.
No compiler or lab checkout is needed. Device Registry uses the
observed 38/2.0.5 firmware contract while retaining the physical Classic generation.
See ADR-0282, ADR-0283 and the
[physical trial](docs/research/classic-shared-205-os-layout-2026-11-17.md#physical-family-33-trial).
See ADR-0278, ADR-0279, ADR-0281 and the
[unsigned boot-path evidence](docs/research/classic33-unsigned-boot-path-2026-11-17.md).

Settings > Sync offers default-off **Scrobble Ratings** for connected Last.fm and
ListenBrainz accounts. During manual scrobbling or the enabled Sync scrobble step,
committed music ratings map 4-5 stars to Love on both services and 1-2 stars to
Last.fm Unlove or ListenBrainz Hate. Neutral ratings leave remote feedback unchanged.
Last.fm uses artist/title; ListenBrainz prefers embedded recording IDs before
artist/title lookup. Failed feedback retries independently of each account's
accepted plays and Host-file rating Back Sync. See
[Scrobbling](docs/scrobbling.md#scrobble-ratings), ADR-0268 and ADR-0269.

Native star ratings in MP4, FLAC/Vorbis, APE and ASF now reach scanned Tracks.
Settings > Sync offers default-off rating Back Sync to paired Host files, with
Host/iPod/average conflict choices and separate rating baselines. Host tag writes
follow verified device publication. Pending Host writes survive a failed write
or interrupted Sync in a separate iPod catalog. Exports include the current
rating. See ADR-0252. See
[Host media tags](docs/host-media-tags.md#rating-reads-and-back-sync).

Settings > iPod Preferences groups and searches saved observations. Explicit
Apply/Revert editing is implemented behind the currently disabled development
flag `ENABLE_IPOD_PREFERENCES_WRITES`, for verified fields in the latest studied Mini 1/2,
Nano 1/3/4/5/6/7, Video 5/5.5 and Classic firmwares. The readable catalog is
broader than the edit allowlist: partial meanings, raw values and bounded Unknown
Data summaries remain visible without authorizing writes. Exact identity and
file framing qualify each interpretation and editor. Nano 5/6/7 use the separate
`iPodSettings.xml` model; earlier targets use binary Preferences. Nano 4's
extensionless named store is read-only in the Preferences catalog. Nano 6/7
Countdown Timer support has been removed by user direction (ADR-0267).
Optional legacy Nano binary state does not gate XML edits. Clock uncertainty
remains nonblocking, and unrelated bytes remain preserved. Changes use
source-checked Storage Transactions. Successful file publication is distinct from
live firmware adoption, because the iPod can retain and later save its in-memory
settings.
Qualified saved Nano 5/6/7 cities now join Classic city rules and Mini effective
offsets as evidence for the Library's captured Device Time Context. Its historical
Host interpretation is shared by date reads and explicit new date writes;
unchanged native words remain preserved. Missing, contradictory or reset-request
clock evidence falls back to the database offset or UTC without blocking Library
work. Video and Nano 1/3/4 retain that fallback until a clock source is qualified.
Later settings changes do not reinterpret the loaded Library or become Library
write preconditions. See [the time contract](docs/ipod-time.md#captured-clock-sources).
See [ADR-0248](docs/adr/0248-edit-qualified-firmware-preferences.md) and the
[supported fields](docs/ipod-preferences.md#qualified-firmware-preference-editing).
The [coverage matrix and remaining questions](docs/research/preferences-model-coverage-2026-11-07.md)
distinguish the independently verified targets and unknown settings.

Calendar is available for Mini 1/2, Nano 1–5, Video and Classic through their
Device Profiles. The same editor serves these models without a firmware version.
Nano 2 follows the shared policy by user direction while its native firmware
remains unreadable in the lab. Nano 6/7 report no Calendar support. Compact
navigation offers Calendar under **Extras**, and Sidebar lists it directly.
The Alarms page remains behind `ENABLE_EXTRAS_PAGES`.

Calendar lists named and empty calendars alongside All calendars. Users can
create or rename calendars, import original `.ics`/`.vcs` files, choose a name
on import and select a destination for new entries. Group renames publish the
captured member files together. The month grid and day agenda project daily,
weekly, monthly and yearly series, supported selectors and added/excluded dates.
They use the native day-query fallback and retain source identity for edits.
Events can use local time, UTC or a usable zone defined in their Calendar.
The editor supports saved start-relative, end-relative and absolute reminders,
and the native To Do states. Unknown properties and unsupported combinations
retain their original bytes. See [ADR-0251](docs/adr/0251-use-shared-calendar-behavior-by-model.md)
and the [firmware evidence](docs/research/calendar-firmware-coverage-2026-11-08.md).
Alarms use localized times, explicit saved enable states and contextual editing.
The latest studied Classic and Nano 3–5 firmwares support creation, removal,
date/time, repeat, native labels, enable, tones and native Playlist selection. Mini 1/2 support
saved time, sound and source-qualified enable edits. Nano 1 and Video edit
the persistent per-city Clock Alarms, including city creation/removal, manual DST,
Beep and native Playlist choices; their Preferences projection is not edited.
Nano 2 1.1.3 follows Nano 1's city editor by explicit user-directed compatibility
policy (ADR-0261, extended by ADR-0263);
its encrypted firmware remains unverified. Nano 6/7 have no Alarms route or
Countdown Timer workflow. Unknown data remains preserved; optional
Extras failures never block Library loading. Library writes leave saved Alarm
selections unchanged, including when Playlist positions change or selected Playlists
are deleted (ADR-0262). Publication uses
source-checked Storage Transactions and remains distinct from firmware adoption.
See [Alarms](docs/alarms.md) and
[ADR-0260](docs/adr/0260-bind-alarm-sounds-to-native-sources-and-preserve-playlist-identities.md).

Classic and Nano 3–5 also expose Tones under Extras. A saved Music Track's
**Convert to tone…** action analyzes the song locally and arranges a short melodic
phrase as native notes. Users listen, name and explicitly save the tone; it then
appears in Alarm sound selection. The original Track and existing Alarms are
preserved. See [ADR-0265](docs/adr/0265-author-alarm-tones-from-local-melody-arrangements.md)
for the analysis limits and verified publication path.

The Track metadata editor offers 22 translated EQ presets and **Use iPod setting**.
Unknown assignments remain preserved until explicitly replaced, and mixed
selections remain unchanged until edited. The Track table uses the same labels.
Sync preserves per-Track EQ through Host metadata updates and media replacement;
EQ-only edits do not request embedded media-tag work. Global device EQ settings
remain separate. See [ADR-0246](docs/adr/0246-edit-track-eq-with-canonical-presets-and-preserve-it-during-sync.md).

Settings > Sync offers **Calculate missing BPM**, off by default. It shares the
existing Genius audio-analysis pass and cache, covering new and retained music.
BPM and Genius are independent options; each file is analyzed once when both are
on. Existing BPM and Host files are preserved. Normal Smart Playlist evaluation,
optional Rockbox tagging, Library publication, and Sync history use the resulting
metadata. See ADR-0076 and ADR-0179.

Desktop launches paint a loading window before composing the main window.
Windows standalone and MSIX builds also show the app icon during extraction.
Settings loads when first opened. See ADR-0299.

First launch opens a nine-page onboarding dialog before device loading
and startup prompts. Users choose navigation style, iPod Library View Mode, device
artwork, then learn about transcoding and the four steps of Sync: opening the
workflow, choosing folders, selecting media, and reviewing/applying changes.
A final help page links to the website, Discord, GitHub issues, Ko-fi, and the
GitHub repository for users who want to star the project.
Finish saves the three chosen Host preferences
and then `application/onboarding-complete`; the flag defaults to false. Closing
or choosing Set up later leaves setup due on the next launch. Existing settings
are preselected. Settings > About offers Retake onboarding; dismissing a retake
preserves the existing completion flag and preferences. Screenshots show actual widgets with fictional sample media;
see [the capture notes](src/iOpenPod/assets/onboarding/README.md).
Settings > About > Help and support opens only the final help page in a standalone
dialog, without changing preferences or onboarding completion.
The language button at the top right of every onboarding page lists the system
default and packaged languages. Language changes save immediately and translate
the tour in place, preserving the current page and unfinished preference choices.

When no Active iPod is loaded at startup, a welcome page invites the user to
connect an iPod and click its prominent **Choose Device** button. It opens the
existing Device Picker. Loading an iPod from this page opens Albums; clearing the Active iPod
returns to the welcome page. Both navigation styles retain access to Settings.
Without an Active iPod, both styles show Welcome as the only Library navigation
entry. Loading an iPod replaces Welcome with the supported Library entries;
clearing it restores Welcome. The disconnected compact strip shows Choose Device
in place of Sync with Host.

The Library setting **Navigation style** chooses Compact top bar (the default) or
Sidebar immediately. The compact strip centers Audio, Video, Playlists, Photos,
and Games, with Device and Sync on the left and Maintenance and Settings on the
right. Device, Audio, Video, Playlists, and Maintenance share one hover dropdown
implementation. Tab focuses headings; click or Enter/Space/Down opens and highlights
the first enabled item. Arrows move the highlight, Enter activates, and Escape
closes. Hover and keyboard highlighting preserve the current page and Playlist
selection. Device Summary is the first Device menu item. See
[ADR-0234](docs/adr/0234-unify-desktop-navigation-dropdowns.md).
Both styles share routes, device capability rules, and Playlist editing.
Dragging Tracks over Playlists opens its menu; hovering over Playlist
Folders expands them before a drop onto a regular Playlist. See
[ADR-0233](docs/adr/0233-share-navigation-behavior-between-shell-styles.md).

Unrelated Library writes bypass Phase evaluation entirely. Only changes to the
Phase Playlist or its member audio inputs enter companion preparation. CPU/CUDA/MPS
changes alone reuse existing charts, including older provenance. Skip Phase analysis
is available during automatic saves, Review Changes and Sync; verified completed
charts are kept and unfinished Tracks remain unavailable in the game until a later
Phase edit. See [ADR-0239](docs/adr/0239-gate-and-skip-phase-analysis.md).
Relevant edits reuse charts through persisted source/chart metadata and content
provenance, without audio scans or retained-media transaction hashes.
Phase membership and ordering changes update the companion index incrementally;
new or changed analysis retains full verification. Legacy caches need one content
validation pass to establish metadata receipts. See
[ADR-0232](docs/adr/0232-cache-phase-input-metadata-across-library-saves.md).

The sidebar device information opens a Device Summary with a large device portrait,
observed firmware and serial details, and color-coded capacity estimates from the
committed Library. A pencil beside the name opens inline renaming through the
existing Library save workflow. Storage estimates also include Games files across Games_RO,
GameData_RW, and GameStats_WO, and Album artwork from the entire Artwork folder.
Games is pink and Album artwork is cyan. Other retains unclassified used space; inconsistent metadata
falls back to observed used/free capacity. Restore iPod remains disabled beside
“Coming soon”. See
[ADR-0230](docs/adr/0230-project-device-summary-from-committed-library-state.md).

Phase preparation reports its current method, live CPU/CUDA/MPS backend and GPU
name when available. A stage ETA beside the status-bar progress indicator learns
from completed audio duration. See
[ADR-0229](docs/adr/0229-report-phase-activity-and-stage-eta.md).

Phase can measure whole-mix acoustics while confirmed CUDA source analysis runs
for the same Track, then combine the evidence using unchanged musical rules.
Resource limits, live runtime capability and caller-owned cancellation retain the
serial fallback. See [ADR-0228](docs/adr/0228-overlap-phase-mix-and-source-analysis.md).

Phase preparation copies up to five upcoming compressed songs to bounded Host
staging while the current Track is analyzed. Captures supply the initial content
hash; full source checks and transaction preconditions remain required. Large
inputs and Host capacity failures retain direct device reads. See
[ADR-0227](docs/adr/0227-prefetch-bounded-phase-audio-inputs.md).

Phase analysis reuses feature calculations and retains the downloaded model for
one preparation. CUDA inference overlaps bounded CPU feature work; CPU and MPS
keep the serial path. Preparation exit and parent-process loss release the worker,
and failures retain acoustic analysis. Musical parameters stay at version 7.
See [ADR-0226](docs/adr/0226-reuse-phase-analysis-work-without-changing-gameplay.md)
for lifetime, compatibility and evaluation limits.

Phase can explicitly install an isolated optional analysis runtime from Settings
without changing the bundled application or its FFmpeg selection. Available GPU
analysis retries on CPU; optional failures retain acoustic analysis, with cache
provenance identifying the analyzer that actually succeeded. Unsafe or undecodable
inputs still stop preparation. See
[ADR-0225](docs/adr/0225-install-optional-phase-analysis-with-safe-fallbacks.md)
for Windows evidence and remaining Mac/Linux, Store and gameplay acceptance.

Library preparation now makes dataset 2 agree with authoritative dataset 3.
Missing, extra, conflicting, and reordered Playlists are reconciled for every
write, including repair-only preparations. Podcast Episodes remain grouped in
dataset 3 and flat in dataset 2. Pure serialization retains the original bytes.
Synthetic and virtual-device checks cover the change; the reported database and
physical firmware acceptance remain unavailable. See
[ADR-0223](docs/adr/0223-reconcile-playlist-datasets-from-dataset3.md).

F1061 now authors 55-by-55 visible pixels with 112-byte rows on Classic 6/6.5/7
and nano 3, based on independent firmware checks. Normal saves and Sync repair
evidenced legacy geometry through fresh thumbnail shards and the existing
recoverable transaction. Larger valid allocations remain distinct from visible
geometry; uncertain sources are preserved and reported. Video 5/5.5 use other
cover formats. See [ADR-0218](docs/adr/0218-author-and-repair-native-f1061-geometry.md).

Device selection commits playback history without regenerating Phase charts.
Saves and Sync affecting Phase can perform pending Phase upgrades; shutdown signals
cancellation through selection's history save. The pinned model bypasses Hub
alias lookup. See [ADR-0216](docs/adr/0216-defer-phase-analysis-during-device-selection.md).

Phase Gameplay Analysis favors audible percussion, preserving measured drum
timing when nearby vocal or guitar attacks compete. Melodic phrases remain
available and carry passages without an eligible drum pattern. The optional audio
stack supplies separated vocal, guitar, bass, drum, piano, and other evidence.
See [ADR-0222](docs/adr/0222-anchor-phase-attacks-to-percussion.md).
Full-mix attacks remain available under held leads, while foreground preference
and whole-mix energy supply evidence for native difficulty selection. Acoustic
analysis remains available without the model. A local Windows harness matches
native ARM tap and sweep output on five music fixtures. Spectral magnitudes now
use the shipped band ranges and preserve relative band balance independently of
attack detection. Physical gameplay acceptance remains unfinished.
See [ADR-0217](docs/adr/0217-preserve-phase-evidence-for-native-difficulty.md) and
[ADR-0221](docs/adr/0221-preserve-phase-spectral-lane-evidence.md).

Automatic Smart Playlist refresh now reconciles differing saved membership in
otherwise matching native counterparts, including when the canonical copy is
already current. Occurrences retain each copy's own metadata; conflicting
dataset-2 definitions now follow dataset 3 under ADR-0223. Selection,
ordinary saves, and Sync keep automatic refresh. Synthetic and virtual iPod Video
checks cover preservation and verification; the reported database remains
unavailable. See
[ADR-0213](docs/adr/0213-refresh-compatible-smart-playlist-counterparts.md).

Large Track Syncs alternate preparation and verified Library saves in batches
sized against available Host staging space. Cancelling a later batch retains
earlier commits and their Sync Details. See
[ADR-0293](docs/adr/0293-bound-host-track-staging-during-sync.md).

Large Syncs bound Host staging ownership handles independently of Track count
while retaining crash cleanup and protecting other processes' live preparations.
Track preparation failures reach the logs, and Library DEBUG diagnostics use
bounded samples. Windows checks retain 10,000 workspaces; complete NAS-backed
physical Sync acceptance remains open. See
[ADR-0212](docs/adr/0212-share-host-staging-ownership-across-workspaces.md).

Playlists can designate one Phase Playlist when the game is installed, with a
distinct sidebar marker and ordinary editing behavior. Library saves include its
companion index and gameplay charts generated from the actual audio using
librosa. Content-checked charts are reused on subsequent saves. Native-parser
and virtual-device checks pass, while physical gameplay remains untested. See
[ADR-0210](docs/adr/0210-analyze-phase-playlist-audio-with-librosa.md).

Games displays installed titles, versions, and landscape covers from Games_RO.
Background Storage reads retain one card per installation, tolerate individual
metadata failures, and clear on Active iPod changes. See
[IC-Info and Games](docs/ipod-games.md) for the manifest contract and read-only
device validation.

Install Games now allows an explicit Continue anyway attempt for unverified family
or firmware evidence. The dialog shows reported values, uses the identified model
when a codec fallback is needed, and scopes confirmation to the current connection
and identity values. Storage and recovery protections remain mandatory. See
[ADR-0219](docs/adr/0219-confirm-unverified-game-compatibility.md).

Games now prepares the bundled Classic 6.5 Game Authorization Store for an
identified supported iPod using a standalone iPodDB codec. The explicit sidebar
action merges account/key records, gives bundled entries precedence on conflicts,
and preserves destination-only authorizations through a recoverable Storage
Transaction. Firmware and emulators remain lab-only verification tools. Game
executables are installed separately by selecting cards and pressing Add in the
Available games dialog. Install Games first downloads and extracts the complete
preservation collection onto the Host, showing progress. Later clicks reuse those
files. The app retains the catalog and artwork while game payloads stay outside
its assets and source distribution. Selected games publish through Storage
without replacing existing game folders or modifying iTunesDB. See ADR-0208,
[ADR-0211](docs/adr/0211-download-the-game-collection-on-demand.md), and
[IC-Info and Games](docs/ipod-games.md) for supported builds, merge limits, and
native differential evidence. Physical device publication remains untested.

Storage can resume a create-only transaction interrupted during staging through a
new identity-bound Filesystem Session. It verifies and reuses completed stages,
copies missing stages, and replaces only damaged stages while retaining their
bytes until cleanup. See [ADR-0207](docs/adr/0207-resume-create-only-transaction-staging.md).

Classic lyrics preparation now checks the final embedded representation against
the native byte bounds, encoding branches and frame/atom layout before issuing
publication evidence. Incompatible ID3v2.4 tags automatically convert to v2.3 on
the private iPod copy; metadata loss there is accepted, while Host files and
encoded audio remain unchanged. Unrepresentable text is reported rather than
truncated. The Library projects the lyrics flag's low bit, and Review explains
podcast/audiobook description precedence. See
[ADR-0206](docs/adr/0206-validate-native-lyrics-publication.md).

Video stream choices can retain primary and alternate audio with their languages,
default status and saved intent. Native subtitle preparation validates track
headers and repairs unsafe clocks only through exact rescaling. Caption payloads
are verified, including rejection of remuxes that would drop field-2 data. The
initial qualified Classic Preferences view exposed Alternate Audio read-only;
the exact-firmware editor now offers saved-byte edits under ADR-0248. Device
switching and rendering still require playback
acceptance. See [ADR-0205](docs/adr/0205-adopt-native-video-playback-contracts.md).

Artwork reads now use stored filenames and primary pixel lengths, preserve
supported nested paths, and leave ambiguous reverse owners unresolved. Only
thumbnail containers contribute artwork times; other containers remain retained.
Preparation independently checks new allocation conflicts and native thumbnail
count limits, and captures explicitly referenced sources independently of their
shard naming. See [ADR-0203](docs/adr/0203-validate-artwork-file-references-and-allocations.md).

Artwork projection now follows the firmware's direct-ID lookup rule: a broken
nonzero link remains unresolved. Chapter header flags have typed interpretations,
and a separate Native Chapter Index exposes firmware eligibility without changing
editable metadata. Explicit timed artwork on chapter-capable targets enables the
known flags when recognized named Chapter data exists; mismatched sequences are
diagnosed without retiming them. These findings are directly verified in Classic
120GB RetailOS 2.0.1. Independent nano 5 RetailOS 1.0.2 checks verify its Chapter
flags and native F1073 format. Video 5/5.5 and nano 3/4 now also declare their
independently verified Chapter formats. Explicit timeline saves enable both known
header masks, preserve shared cover pixels, and add nano 3's missing F1029 images.
Nano 5 carries the flags into CDB and Extras. Ordinary covers preserve Chapter
flags. Physical display behavior remains unverified. See the
[firmware matrix](docs/research/chapter-artwork-firmware-matrix.md),
[nano 5 evidence](docs/research/nano5-chapter-artwork-contract.md), and
[ADR-0202](docs/adr/0202-adopt-native-artwork-and-chapter-semantics.md).

Podcast group projection now follows the whole native marker byte. Smart Checked
and Compilation rules retain operand-aware truth, and unsupported numeric/text
operands preserve saved membership. Four city mappings are corrected; a
contradictory qualified Classic city remains unresolved with a diagnosed header
fallback. See [ADR-0198](docs/adr/0198-adopt-native-rule-operands-and-import-markers.md)
for evidence and cross-model limits.

Binary Play Counts now replaces present playback dates even after clock setbacks,
while retaining the Finder sentinel and exact native words through approximate
date interpretation. Calendar metadata never blocks Library workflows; see
[ADR-0240](docs/adr/0240-treat-calendar-dates-as-best-effort-metadata.md).
Unsupported Smart date ranges preserve both native endpoints and saved membership.
A qualified Classic 120GB 2.0.1 Preferences view reads full city IDs and exposes
saved DST and clock-bias observations without using them as extra timestamp
adjustments. Historical IANA interpretation remains explicit Host policy; raw
hardware-clock UTC/local provenance remains unproved. See
[ADR-0196](docs/adr/0196-adopt-firmware-clock-and-date-evidence.md).

Firmware DST Rules now have a lossless read-only document with separate Classic
2.0.1/2.0.4/2.0.5 framing and week semantics. Optional saved rules are inspected
through Storage; incomplete or unknown files never gate Library workflows.
Latest Classic Calendar Targets now cover updater 24 / 1.1.2, 33 / 2.0.1,
35 / 2.0.4 and 38 / 2.0.5. All expose full city IDs and saved clock observations;
the latter three also qualify saved annual DST files. Strongest-authority updater
and release evidence distinguishes the later 160GB branches without inventing a
retail model split. Family 24's optional DST file remains opaque.
Saved DST State and the automatic predicate cache are separate observations, and
annual rules do not reconstruct historical UTC times. See
[ADR-0241](docs/adr/0241-inspect-firmware-dst-rules-as-optional-evidence.md).
See [ADR-0242](docs/adr/0242-qualify-the-latest-classic-calendar-targets.md) and
[the per-target research questions](docs/classic-calendar-support.md).
The concrete deferred clock callback now resolves to a protected-media timing
cache updater on all four targets; its body does not rebase ordinary Track dates.
Fresh Smart evaluations initialize their own day context. Later DST prefix bytes
remain opaque after bounded native loader/lookup execution and a reference audit;
retained prefix bytes do not establish the active rules. These findings reinforce
native-date preservation and non-blocking optional evidence, rather than adding
calendar prerequisites to Library workflows.
Queued Host clock handling is now traced through concrete application handlers
on all four targets: it mirrors live correction, reconciles the saved city and
marks Preferences dirty. City selection can be automatic and can fall back to
unresolved ID zero. Saved files can lag this processing and later persistence;
iOpenPod explains the uncertainty without rebasing native dates or blocking saves.

iPodDB now uses the firmware-backed total skip counter, preserves the independent
secondary counter, and retains Playlist repeat data during text edits. Binary
Play Counts can clear bookmarks and explicitly set or clear played state; an empty
On-The-Go base file activates numbered Playlists without creating an empty one.
The shared field interpretation is directly verified in Classic 2.0.1 and inferred
for other models. Existing Smart Playlist Host policies remain explicit. See
[ADR-0195](docs/adr/0195-adopt-firmware-database-field-semantics.md) for evidence,
preservation rules, and validation limits.

Linux Storage access now permits known readable files and readable directory
listings beneath search-only ancestors. It retains pinned no-follow access,
ordinary file/listing permissions, final identity checks, and cancellation cleanup.
Native permission and path-swap tests cover Host and device reads. See ADR-0192.

Linux Host recovery now compares live physical backing independently of persisted
Device Identity. Supported local filesystems, bind aliases, eCryptfs, device-mapper
stacks, and complete MD RAID graphs reject any shared backing with the selected
iPod. Btrfs recovery resolves every member device, including subvolumes and members
on supported device mappings. Missing, changing, and unsupported backing fails
closed; loop images remain unsupported recovery locations. Existing recovery
journal keys are unchanged. See ADR-0191 and ADR-0193 for the supported boundary
and native acceptance limits.
Device inspection failures retain their details in the picker and
log new or changed failures. Native frozen Linux desktop helpers receive a clean
Host environment, and Settings > About exposes a copyable log path. These changes
cover a reproduced failure consistent with issue 270; the reporter's cause and
released Linux desktop behavior still need confirmation. See ADR-0190.

Track deletion now reconciles Genius collections through the same Library save.
Surviving occurrences retain their order and duplicates; a deleted known Playlist
seed becomes the first surviving member. Saved sidecars are remapped against final
persistent identities and Track positions. Collections emptied by deletion and
matching Mix ownership are removed recoverably. Metadata edits preserve collection
membership. See ADR-0186; firmware acceptance of replacement seeds remains open.

Genius now offers manual genre Mix additions and per-iPod Count/Expiry settings.
The Genius sidebar shows Mixes only on iPods with confirmed native Mix support
(ADR-0201).
Focus, Love, Energy, and Relax Mixes use version-2 Genius Audio Profiles with
rhythm, dynamics, spectral activity and texture measurements. Focus requires very
calm music and sparse sampled vocal evidence from the optional installed instrument
runtime; unknown vocals do not qualify. Love also requires an explicit title or
album cue. Ranking balances feature families and excludes gain-sensitive MFCC0.
The source-bound Host cache retains compact measurements only. See ADR-0290.
Existing Mix membership changes only when recreated or rotated.
The Add dialog defers their eligibility check until save. These are
candidate seeds, so native playback may extend beyond the mood selection.
Supported Classics and SQLite iPods can select multiple proposals in a grid; automatic Mixes
rotate during Sync while manual Mixes remain permanent and outside the automatic
count. Ownership and ages publish with native Mix changes through the same Storage
transaction. Existing unowned Mixes remain preserved. See ADR-0184; this workflow
has virtual-device coverage and still needs physical acceptance.
The Genius page now stages explicit removal of selected Playlists and Mixes.
Canonical Playlists, matching saved sidecars, Mix containers, and Mix ownership
are updated through the reviewed Library save. See ADR-0185.

Sync now prepares native Genius relationships for all music Tracks on
Genius-capable iPods. Elephant-Ear-style audio profiles rank up to 32 candidates
using body similarity and outro-to-intro compatibility, with metadata fallback.
The Analyze for Genius Sync setting is on by default and can be disabled per iPod;
disabled Syncs preserve existing Genius data without regenerating relationships or
rotating automatic Mixes (ADR-0199).
During Genius analysis, Skip for this Sync stops unfinished audio work, retains
completed profiles, and continues Sync with metadata fallback for remaining Tracks
(ADR-0200).
Profiles are cached on the Host; short Tracks use body-only analysis. Stable Genius
identities, real artist and album keys, and native spacing rules accompany the
final Library. The new spacing policy still needs hardware listening validation.
Existing unowned Mixes remain retained; ADR-0184 adds explicit Mix management.
Sync creates no saved Genius Playlists or Host playback controls.
Classic `Extras.itdb` participates in the same captured and verified transaction as
iTunesDB, including pruning during ordinary affected Library saves. See ADR-0178,
ADR-0179, and the [Genius data contract](docs/ipod-genius.md).

iOpenPod now exposes native Genius Playlists and Mixes in a dedicated Genius
browser with explicit collection removal. Classic MHOD 54 seed records identify
Genius Playlists before
ordinary Smart classification; these records retain their bytes and do not enter
Smart refresh or ordinary Playlist editing. Saved nano sidecars, Classic binary Mixes, and SQLite Mixes
are captured as separate browse state, without changing Library authority or
consuming the sidecars. See ADR-0177.

iPodDB now models native Genius graphs, saved Genius Playlist sidecars, and
Classic binary and Nano SQLite Genius Mixes. Explicit Library preparation coordinates Genius Track
identities and companion artifacts; regeneration preserves Mixes and prunes
understood relationships for removed media. Application editing/import workflows
remain separate. Basic Sync generation is
specified in ADR-0178. See ADR-0176 and the
[Genius data contract](docs/ipod-genius.md).

ADR-0289 adds Classic Mix management using MHYP records in iTunesDB, with a
twelve-Mix limit and initialized Genius result counts. Actual writer records pass
stock 2.0.4/2.0.5 importers in native execution. Virtual devices cover publication,
removal, rotation, and recovery; physical Mix playback remains to be accepted.

ADR-0291 adds native Mix covers using the colored Add Mixes genre/mood artwork.
Qualified Classic 2.0.4/2.0.5 and nano 7 1.0.4/2015 refresh 1.1.2 targets receive
142/240-pixel images linked by Mix identity in ArtworkDB. Existing owned Mixes
receive covers on the next save/Sync, in the same recoverable publication as
their native data. Other firmware combinations remain gated; physical artwork
display verification is outstanding.

Device Registry now distinguishes native Genius Playlist and Mix capabilities.
Classic 7G Mix support is refined from ranked RetailOS release evidence against
2.0.3; missing or conflicting versions remain unknown. Transport revisions remain
separate from RetailOS versions. These feature flags are independent of the
implemented Genius generation and Sync workflows. Reconciliation caches the release
in both SysInfo files with recorded hardware provenance. SysInfo Authority version 2
invalidates older caches once for every iPod model. Successful capture and selection
repair restore cache reuse across refreshes and connections; failed capture remains
eligible for retry. See [ADR-0220](docs/adr/0220-version-sysinfo-authority-cache-invalidation.md), ADR-0175, and the
[capability matrix](docs/genius-capabilities.md).

Affected Playlist writes create a missing flat dataset-2 counterpart for a retained
special Podcasts Playlist in dataset 3. Existing counterparts keep their own
metadata, and ordinary counterpart consistency checks remain required. See ADR-0174.

Selecting an exactly identified, writable iPod whose Library database is absent
now initializes its base directories and a device-compatible empty Library. This
restores Original iOpenPod behavior for Apple restores that omit iTunesDB, including
the reported iPod 4 mono case. Discovery stays read-only. Existing databases are
preserved; required signatures and complete CDB/SQLite artifact sets use normal
iPodDB preparation and a verified, recoverable Storage Transaction. See ADR-0173
for qualification, conflicting artifacts, and hardware-validation limits.

The Metadata Editor assigns artwork through named Chapters and shows thumbnails
alongside their titles and start times. Existing unmatched Artwork Display Times
remain accessible; changing Chapter metadata never silently moves or deletes images.
Applied artwork edits preview in the Player before a Library save, including
untouched retained images within an edited sequence.
**Find Artwork Online…** searches iTunes and MusicBrainz for the shared Album and
Album Artist as soon as its dialog opens; empty search text sends nothing. Only
the search text is sent, downloads are limited to allow-listed HTTPS hosts, and a
chosen image follows the Host import, crop, and apply path. See ADR-0313.
Drafts retain references to untouched images; preparation writes ordered time
groups and preserves later images during ordinary cover replacement. Explicit
timelines also supply configured chapter representations and count each saved
image time once. Playback behavior remains device- and firmware-dependent. See
ADR-0138, ADR-0139, ADR-0204, and the
[timing investigation](docs/research/ithmb/artwork-timing-experiments.md).

Sync distinguishes unavailable Host covers from deliberate removal and preserves
reviewed artwork intent during media replacement. Complete artwork records hidden
by an incorrect image-list count can be recovered for display and transactionally
repaired through a repair-only Sync. Original database bytes remain retained until
publication. Requested fresh covers can also regenerate damaged thumbnail ranges
into fresh shards while preserving old records and surviving bytes. See ADR-0133 and the
[artwork investigation](docs/research/artwork-sync-loss-2026-10-08.md).
Storage records confirmed content durability. Unconfirmed or legacy terminal
transactions require a successful flush and fresh result verification before
recovery cleanup; ordinary publication retains its flush-warning behavior. See ADR-0134.

Settings offers Host defaults and portable iPod overrides. Each eligible iPod
setting can follow the Host or hold an explicit value; reconnecting reloads the
saved choices. Library presentation, transcoding, optional Sync behavior, and
Backup Snapshot retention support overrides. Computer-specific preferences and
credentials remain on the Host. See ADR-0126 for persistence and failure behavior.

Microsoft Store installs now check for application updates at launch and expose
progress and an Update now action through the status bar. Installation waits for
unsaved Library Drafts and running workflows to be resolved, then hands consent and
package replacement to Windows. Install Channel detection and typed Update Backends
also route standalone GitHub releases through signed metadata and an independent
portable helper or Sparkle on macOS. The public trust key and repository signing
secret are configured for future releases; existing downloads still need a manual
bootstrap upgrade. Store eligibility and a full signed-release A-to-B upgrade still
require native release validation. See [Application updates](docs/app-updates.md)
and ADR-0105.
Settings > About also shows the detected Install Channel beside the version and
offers a manual check using the same update workflow. Other channels are identified
where runtime evidence permits. Mac App Store, Flatpak and Snap remain managed by
their installation source. See ADR-0109 for standalone trust and recovery policy.
Installed Python packages also check PyPI. **Update now** stages a compatible,
non-yanked stable wheel; **Restart to install** protects pending work, closes the
app, upgrades that same Python environment, verifies the runtime and relaunches.
Standard UV tool installs upgrade through UV's tool manager. Editable checkouts
are excluded. Customized UV tools, pipx, locked, externally managed and read-only
environments retain manual update guidance. See ADR-0113 for package
identity, ownership and failure limits; Python package replacement has no automatic
rollback.

Startup checks media tools and offers a skippable setup popup for missing FFmpeg,
FFprobe, or fpcalc. Settings > Media Tools shows tool and FFmpeg encoder status,
with setup offered when a tool is missing. Installation is explicitly user-directed
through WinGet, architecture-specific Homebrew, or supported Linux
package managers, with progress and subsequent executable verification. Tools stay
outside the app distribution. FFmpeg, FFprobe and fpcalc are required dependencies
for supported installations (ADR-0264). Current code still permits reduced Sync
operation without fpcalc; that behavior does not satisfy the dependency requirement.
See [Media-tool setup](docs/media-tools.md) and ADR-0103 for platform prerequisites.

Scrobbling now submits committed iPod music plays to Last.fm and ListenBrainz from
Maintenance or an optional Sync step. Account-specific Host receipts prevent
normal retries from replaying accepted listens; pending submissions survive Sync
removals. Credentials use the native OS keyring. The iPod's aggregate playback
counters remain evidence rather than per-service delivery state. See
[Scrobbling](docs/scrobbling.md) and ADR-0101 for timestamp estimates and limits.
Last.fm dates older than its backdating window are moved to the current day for
submission, with original evidence retained separately while pending (ADR-0102).

iPodDB also provides lossless typed readers/writers for firmware Preferences,
qualified named settings in `iPodSettings.xml`, and binary iTunesPrefs. Pure
inspectors additionally expose exact-profile saved fields and named Nano stores,
with raw values and explicit limits. Observation
catalogs do not grant editing authority. Unknown Data remains retained;
model-specific fields require explicit caller assertions, and layout recognition
remains separate from Device Identity. Companion plist modeling and physical
firmware adoption tests remain separate work.
Library dates now use a captured Device Time Context: an IANA key for historical city rules or an
explicit fixed-offset fallback, UTC-only release/purchase fields, and local Mac
conversion for Photo dates. Unknown zones fall back to UTC when no valid fixed
offset exists; ambiguous dates receive deterministic estimates. Preferences are
read-only evidence, not a save precondition. Native dates remain losslessly
retained, and new dates are bounded before verification. See ADR-0240 and
[the time contract](docs/ipod-time.md). Calendar interpretation, Host clocks and
date display use Whenever; native words and semantic Unix seconds retain their
integer contracts. [ADR-0243](docs/adr/0243-use-whenever-for-calendar-interpretation.md)
and the [engineering guide](docs/datetime-engineering.md) document the type,
precision, packaging and firmware-evidence boundaries. Monotonic elapsed timers
and required plistlib/WinRT adapters remain distinct.
Settings includes an iPod Preferences tab with grouped, searchable observations
and explicit edits for qualified fields. Device selection remains read-only: it
captures binary preferences and optional saved DST rules through Storage and
publishes display summaries with the Active iPod. The editor separately captures
its binary or XML source and optional model-specific stores on refresh. An
unreadable optional store does not hide other settings; switching or disconnecting
clears the previous device's values and drafts.
See [the Preferences contract](docs/ipod-preferences.md) and ADR-0097.

iOpenPod 2.0 is in its foundation and binary-format implementation stage. Current
binary-format work includes definition-driven, lossless parser/writer foundations
for iTunesDB, ArtworkDB, and PhotosDB. PhotosDB exposes the on-device Photo Database
as a root-typed artifact over the evidenced ArtworkDB-format nested Chunk and MHOD
layouts. Every database artifact uses the same mandatory, header-typed Chunk
Definition contract, one root-typed Database Definition, and the same shared
structural reader/writer path. These
foundations remain subject to review as broader application workflows establish
their stable public interfaces. The repository also contains an architecture draft
and exploratory application settings and database-definition code whose public
interfaces and internal layout are not yet settled. Treat
`docs/source_architecture.md` as the target direction and untested source as evidence
and experimentation, not as completed implementation.

This stage prioritizes shared language, documented decisions, a reproducible Python
environment, consistent verification tools, and careful implementation of the iPod
database formats as device-writing workflows become available.

Storage now has a generic mounted-volume and Filesystem Session foundation with
native snapshot discovery for Windows, macOS, and Linux, plus a virtual-volume test
adapter. It can also return generic SCSI VPD and Host property observations from an
identity-bound Physical Device without interpreting them as iPod facts. Its current
macOS adapter correlates each `diskutil` BSD whole-disk identity with generic USB
identifiers from IOKit before the Application Layer interprets that evidence. Its
mutation surface includes verified single-file operations, recoverable trash, and
ordered multi-file Storage Transactions with retained originals and durable Operation
Journals. Transactions validate unchanged dependencies, stage verified content,
publish writes before removals, and support explicit restoration after reconnecting.
Storage now also performs user-directed native safe removal through Windows Plug and
Play, macOS Disk Arbitration's `diskutil` client, and Linux UDisks2. It never forces
an unmount, preserves native refusal details, and models an unmounted-but-not-ejected
partial result by expiring the Connection Generation. Linux sibling checks use
standard Drive introspection to support UDisks releases before 2.11 while still
refusing shared power-off hardware and incomplete inventories; see
[the safe-removal research](docs/research/safe-native-eject.md).
Incoming-media planning/import
and event-driven connection monitoring remain prerequisites for general Sync and
destructive maintenance workflows. See ADR-0029 and ADR-0060.

The Application Layer now coordinates device discovery and selection through
`DeviceCoordinator`. It reads identity metadata and iTunesDB snapshots only through
Storage, translates generic Host observations into Device Evidence, asks Device
Registry to identify each Device Candidate, gives already-read database bytes to
iPodDB, and owns one Active iPod Filesystem Session. Discovery never writes. When the
Application Layer builds a discovery snapshot, only mounted Volumes containing the
`iPod_Control` marker become Device Candidates; ordinary removable media stays a
Storage observation and never reaches the Device Picker. When the user selects an
exactly identified iPod, a narrow metadata-reconciliation workflow
can atomically repair SysInfo, SysInfoExtended, and the version-1
iOpenPodSysInfoAuthority record on a write-safe Volume before the Library is loaded.
The repair is verified, flushed, idempotent, and does not authorize Sync or any
destructive workflow.
SysInfo and SysInfoExtended remain optional metadata, never the sole required
source of device knowledge. Signing can use current hardware evidence directly,
and every SQLite-capable profile can use the built-in Library projection without
device-supplied postprocess commands. See ADR-0115.
`DeviceController` runs discovery and selection outside the Qt GUI thread and
publishes immutable results to the shared library models. If a previous Volume
Identity is saved, startup makes one background discovery pass and restores that
iPod when exactly one eligible Device Candidate matches.
On Windows, macOS, and Linux, opening the Device Picker starts discovery immediately
and repeats it two seconds after each pass while the picker stays open. Closing it
stops further picker passes. Searching feedback stays inside the picker, and
unchanged observations preserve the Active iPod and Library Draft. Native
event-driven connection monitoring remains separate future work. See ADR-0069 and
ADR-0071. Later connections appear in the picker and require explicit selection,
including after a manual Refresh (ADR-0300). A successful selection saves the
stable Volume Identity in global settings for the next launch.
The GUI first opens a modal folder dialog that stages Host Media Library folders and
their recursive, per-media-type scan settings. Explicit selections may use symbolic
links. A per-folder Follow symbolic links option, disabled by default, also permits
discovered links; cycle detection and shared observations prevent duplicate work.
Scan issues remain visible in Select Media and Review. See ADR-0132.
Host media can also reside on ordinary Windows UNC shares or mapped network
drives. Mounted network filesystems on POSIX remain supported. Storage retains
source validation and per-file preparation; users need not copy their entire
Host Media Library locally before Sync. See ADR-0136.
Accepting the dialog persists that
configuration in global settings, starts a cancellable background Host Media Scan,
and opens the full-window Sync Workspace for scan progress, media selection, and
Review. The scan covers audio, video, Photos, and Playlists and projects the result
through the common Library Snapshot API,
calculates and caches bounded raw Chromaprint fingerprints for Host Tracks and
SHA-256 content fingerprints for Host Photos, discovers embedded or common
folder-level Track artwork for lazy source-validated display, and
explicitly reviews Playlist references outside the selected media catalog, including
excluded media types and subfolders. M3U/M3U8, PLS, XSPF, WPL, and ASX/WAX/WVX
documents use bounded Storage reads; only explicitly accepted filesystem audio/video
references can extend the scan, through identity-checked private Storage captures.
Ordinary Windows UNC and mapped-drive references are supported, including relative
references from network-hosted Playlists and Windows UNC file URLs. Non-file URLs,
nested Playlists, indirect Playlist links, and XML entity declarations cannot
expand access. Host file and folder-artwork churn during scanning is retained as a
diagnostic instead of failing the best-effort scan; Sync revalidates current source
facts before writing. See ADR-0074 and ADR-0082. On completion,
the workspace presents a read-only, source-isolated Host browser made from the same
Album, collection, Track, Playlist, Photo, and media-category pages as the iPod
browser. The normal sidebar stays iPod-focused, and the Active iPod Library Draft is
never replaced. See ADR-0063, ADR-0064, and ADR-0067.
The main Library browser also accepts dropped Host folders, audio, video, Photos,
and Playlist files while an Active iPod is available. A drop-zone overlay marks
accepted drags; each folder opens the shared folder settings to choose recursion
and audio, video, Photo, and Playlist scanning. Drops enter the
same Sync Workspace with temporary sources and leave saved media-folder settings
unchanged. Individual files do not scan sibling media, and Playlist references
outside the dropped selection retain their explicit review step. Settings,
Backups, Podcasts management, Synesthesia, and the Sync Workspace reject these drops.
When an Active iPod is available, the pre-Sync workflow next runs an iPod Media Scan.
It reads a checksummed Library Sync Helper from
`iPod_Control/iOpenPod/library-sync-helper.json`, reuses entries whose persistent
identity and cheap device-file facts still match, and fingerprints only missing or
stale Tracks and full-resolution Photos. Newly discovered media gets no invented Sync
history; Sync Details are written only after a successful Sync commit. The
helper remains matching evidence rather than Library or mutation authority. The
pre-Review scan does not persist it; successful Sync publishes its new provenance
after the verified Library commit. A separate, device-bound iPod Analysis Cache on
the Host retains completed analysis across pre-Review scans and cancellation,
including for read-only devices; it contains no Sync Details. Native device
fingerprinting now uses pinned, seekable Storage inputs without whole-file
captures. Both Host and iPod analysis caches retain confirmed absence of audio
while retrying other failures. See ADR-0123 and ADR-0156.
The Application Layer then
prepares an immutable Sync Plan for Tracks and full-resolution Photos. Proven Host
path relationships are considered before unique content identities; current Host
size and modification time are compared with the Host facts recorded by a successful
prior Sync. With unchanged Host file facts, current iPod Track details are compared
with the committed Sync Details tag fingerprint; a difference prompts a targeted
Host reread before the plan is finalized. Artwork is checked independently so a
changed folder cover can also produce Update. Cached Acoustic Fingerprints decide
whether media must be replaced, accepting their bounded and encoding-insensitive
comparison. Tag and artwork updates retain existing payloads, with one verified
file-tag rewrite for lyrics and optional Rockbox tags. Unchanged covers retain
their iTHMB bytes. Legacy caches migrate without media rereads. When acoustic
evidence is unavailable, changed Host file facts conservatively need replacement.
Separate Host and iPod tag baselines prevent normalization from causing repeated
Updates. Photos retain the file-fact Update rule. See ADR-0120. The
initial comparison classifies Host-only media as Add and iPod-only media as Remove,
while missing or ambiguous identities remain Needs attention. Sync Duplicate Groups
expose possible copies on either side, preserving established pairs and separate
Album entries. Users can resolve ambiguous one-to-one associations, select separate
Adds, and independently select iPod removals. Unresolved candidates are skipped
while unrelated work proceeds. Successful associations record durable Sync Details;
cleanup never merges playback history or redirects Playlist occurrences. Repeated
references to one Host path share one Track while preserving Playlist repetitions.
See ADR-0127. The Select Media stage
defaults correlated Host items on and Host-only items off, supports aggregate Album
and collection selection,
and can group grid items as Selected, Mixed, or Deselected. Opening an Album or
collection card in Select Media replaces the browser with a full detail page,
including artwork, metadata, bulk selection, and the shared Track table with its
own search. Back returns to the retained browser; these Sync pages have no split
Track pane. The **iPod Library View Mode** setting also offers this shared
presentation in the iPod browser as **Whole Page Table**, without Sync Selection
controls. Opening these full-page Track tables and going Back uses a brief
crossfade in both Library and Sync with Host, retaining immediate navigation.
The mouse Back button invokes the same Back action while a full-page table is open.
**iTunes 11 style** opens an album-colored Track list with artwork beneath
the selected row of the Albums grid, pushing later rows down. Artists and Genres
use a source list beside a collection heading, playback/queue controls, and stacked
Albums with two columns of Tracks. Covers sit on the left; Genres use smaller
covers and an Album Artist byline. These rows omit ratings. See ADR-0235.
Music Videos uses the same single-cover artwork, Album cards, and layout policy
as Albums, scoped to Music Video Tracks. See ADR-0237. TV Shows uses one cover per
show. In iTunes 11 style its inline panel has Season tabs, Season-specific artwork
and colors, and episode rows with number, release date, duration, title, and an
elided description. Other layouts show all episodes together. See ADR-0238.
Movies defaults to artwork/title
cards with a grid/list toggle for its existing table, independently of this setting.
Single clicks select Movies without opening details or playback. See ADR-0236.
**iTunes 11 style** is the default. Changes apply immediately,
persist across restarts, and support individual iPod overrides. See ADR-0072 and
ADR-0126. Review derives an
immutable selected Sync Plan in collapsible change groups; iPod-only removal
candidates start unchecked. Review can exclude individual actions or whole groups
without changing desired Host membership. Sync Selected validates that plan, checks
required media tools, prepares compatible media on the Host, and builds an isolated
Library Draft. Failed independent items are reported and excluded while successful
items can still commit. Incoming Track metadata and metadata-only source failures
are checked per item; skipped Updates preserve the existing iPod copy. The result
screen offers **Save Sync report** with every reported source and error reason,
including entries omitted from compact message previews. The verified Library and media publish through Storage;
successful Sync Details follow the commit. Cancellation and interrupted publication
have explicit cleanup/recovery results. See ADR-0065 through ADR-0067, ADR-0070,
and ADR-0076. Playlist Review has individual choices, visible iPod targets, and
reasons for skipped updates. Users can choose an existing regular Playlist or
create a new one. Successful source-to-iPod associations survive title and
membership changes; skipping a Playlist leaves Track selection unchanged.
See ADR-0159.
Interrupted Sync recovery is a choice for the selected iPod: restore the previous
Library or explicitly keep current contents after a warning about incomplete
changes. Recovery and cleanup are discovered from device journals and identity-bound
Host recovery journals (ADR-0167). Declining restoration retains recovery copies and leaves media
and databases untouched; unrelated iPods remain usable. Successful Library saves
automatically clean their committed recovery files; Sync does so after attempting
its Library Sync Helper update. Selection also cleans matching completed
transactions after checking all journals for unfinished recovery. Discovery stays
read-only, and foreign or declined journals remain untouched. Only actual cleanup
failures require a cleanup warning and retry. See ADR-0089 and ADR-0093.
Host tag interpretation now shares native ID3, MP4, Vorbis/APE, ASF, and FFprobe
aliases across scanning and import. Media classification, TV and Podcast fields,
lyrics, sorting, advisory, and normalization metadata survive Scan Cache v16.
Embedded artwork availability is retained separately from absence; older cached
no-cover records are reinspected once.
Migrating cache versions 9 through 13 retains reusable Track and Photo records but
reparses Playlists once so previously excluded network references and valid POSIX
names become available without editing the files. Host scanning accepts trailing
periods, trailing spaces, and Windows reserved names on POSIX Hosts; Windows keeps
its spelling restrictions. See ADR-0083 and ADR-0136.
Successful metadata and optional Acoustic Fingerprints are reused independently.
Playlist completion is recorded separately from parser diagnostics so temporary
read failures retry on later scans. Older warning-bearing Playlist records are
reparsed once; unreadable Photo records no longer invalidate healthy cached media.
Images exceeding Pillow's pixel limit remain individual scan issues, with readable
alternative covers preferred. Existing iPod covers remain protected when no safe
Host cover is available. See ADR-0168.
Completed Host inspection is cached periodically and on inspection exit,
including cancellation, so a later scan can reuse work after checking fresh file
facts. macOS AppleDouble companion directories are omitted alongside `._` files.
Compact fingerprints, unchanged-cache reuse, and bounded directory concurrency
reduce scan overhead; both selected-tree passes retain fresh Storage observations.
See [Host tag coverage](docs/host-media-tags.md) and ADR-0099 for precedence and limits.

Optional acoustic analysis no longer gates readable Host media or explicit Adds.
Sync checks media tools only for incoming Tracks and preserves committed Host-path
provenance independently of Acoustic Fingerprints in Library Sync Helper v7.
Embedded artwork uses seekable reads, including for large audiobooks. Successful
FFprobe output remains usable with incidental metadata diagnostics. Preparation
reports all concurrent Tracks with separate phase progress measured from FFmpeg's
output time and speed, and groups repeated informational conversion notices.
When a source Track stops decoding on a damaged packet, preparation decodes it
again the way players do, skipping the damage, and reports the skipped packets as a
Track warning. Converted output must still match the source duration, copied audio
(including stream-copy remuxes) must still play for its reported length, and
verification of iOpenPod's own encoder output remains strict.
Device selection immediately commits captured Play Counts, iTunesStats,
PlayCounts.plist, and On-The-Go Playlists before exposing the Active iPod. The
verified Storage Transaction archives consumed files as inactive `.bak` companions
and removes the active inputs. iPodDB itself retains original source bytes and
performs no file I/O. Discovery and explicit recovery reloads remain read-only
with respect to playback evidence. Invalid evidence or a failed commit stops
selection; no pending projected Library is published. Unsupported
positional data retains the conservative preservation/remapping policy. See
[the sidecar contract](docs/playback-sidecars.md) and ADR-0100.
Short Track headers expand only when an edit requires it and the selected Device
Profile supports the larger format. Skip evidence is never discarded to fit a
retained header; no-op byte preservation remains mandatory. See ADR-0144.
Mini 2G and full-size iPod 5G/5.5G now use the standard 624-byte layout for new
Tracks and required expansion, allowing Podcast Sync to preserve retained artist
relationships. Their database baseline is `0x30`; other capabilities and unchanged
database bytes retain their existing behavior. See ADR-0171.
Oversized Photo containers become bounded PNG stills, with separate Host and iPod
content digests. Photo sources now use Pillow's existing pixel limits; ordinary
6K and 16K widescreen originals retain their encoded bytes. Preparation and previews
reduce working images before orientation and color copies. See ADR-0130.
Publication verification and automatic recovery report their
current files; verified restoration cleanup retries do not repeat media reads.
macOS AppleDouble companions are excluded from artwork dependencies, and cleanup
tolerates entries already removed by filesystem metadata maintenance.
See ADR-0084 through ADR-0087 and `docs/sync-workflow-audit-2026-09-26.md`.
Compressed iTunesCDB and SQLite-backed iPod Library variants are selected from the
identified Device Profile. iPodDB unwraps and reproduces CDB framing and treats the
CDB as the sole readable Library authority. It generates all five SQLite databases
and the Locations checksum book from the checked CDB snapshot and its native
firmware categories, smart preferences, and chapter data, and supports HASH58,
HASH72, and HASHAB finalization. Selection without pending playback history or
On-The-Go Playlists neither requires nor reads SQLite companions. Selection with
consumed sidecars uses the normal save path and captures existing companions.
When a CDB change is prepared, the Application Layer captures the
current companion paths as write preconditions and publishes the CDB, the complete
replacement SQLite set, and compatibility iTunesDB truncation in one recoverable
Storage Transaction. User-directed Sync also regenerates the complete SQLite set
without a CDB edit, so corrected firmware projections replace earlier output.
Signing and source preconditions still protect that replacement. SQLite browse
identities and selected record defaults now follow the verified 1.x baseline;
Nano 6 also uses that baseline for newly created artwork records. Existing native
Unknown Data remains retained. See ADR-0061, ADR-0141, and ADR-0147.
Nano 5 now follows Original iOpenPod's HASH72 signing for both iTunesCDB and the
Locations Checksum Book. Preparation can recover missing HashInfo material from a
verified retained database or checksum book, while selection still uses only CDB
for Library state. See ADR-0122.
Recognized Device Profiles now include typed artwork formats and packaged product
images. Selection optionally loads ArtworkDB metadata, while visible album covers
are read from iTHMB ranges and decoded lazily through a generation-scoped,
memory-bounded artwork pipeline. Missing or malformed artwork falls back to the
deterministic placeholder without making an otherwise valid iPod Library unusable.
Known cover-capable Device Profiles also provide the creation policy for a first
ArtworkDB, so an empty Artwork directory needs no template database or additional
format files. Profiles without native cover support receive an iOpenPod-only
`F1060` representation for browsing; this does not claim firmware album-art
support. Preparation writes every native or application-only layout, preserves
retained variants, and supports older reverse Track links. See ADR-0033 and
ADR-0118.
With Rockbox Metadata Support enabled, Sync and ordinary Library saves embed
changed metadata and artwork in media files. Metadata-only edits preserve embedded
covers; artwork removal clears them. Non-cover profiles use a 120x120 grayscale
JPEG; this file-tag copy is separate from the iOpenPod-only ArtworkDB representation.
Library transactions retain verified originals on the Host and reuse the allocation
of reviewed replacements and removals. Nearly full iPods need room for net growth
and a small journal reserve. Interrupted saves can be restored on the same computer
after reconnecting, independently of Backup Snapshots. See ADR-0167.
Terminal cleanup reuses confirmed durability without rereading media. Only
unconfirmed results need one fresh verification pass after a successful flush;
recovery inspection remains required for restoration. See ADR-0180.
Host publication also reuses capture fingerprints for its initial original checks
and verifies the complete staged inputs once after the final preparation callback.
Podcast state is included before the single Library review validation; retained
Podcast covers reuse their capture fingerprint. Timestamp-preserving writes set
metadata on the private stage before output verification. See ADR-0181 for read
budgets and the checks retained at publication and commit. ADR-0182 further reduces
Host transaction output verification to one destination read before commit: the copy
hashes outgoing bytes and defers its immediate readback to the final batch check.
When preparing new cover artwork, conflicting retained MHIF image sizes are
corrected automatically when the Device Profile, retained image metadata, and
captured thumbnail ranges establish the correct size. Unverifiable conflicts
still block preparation; reads and unrelated edits remain lossless. Corrections
use the existing recoverable Storage Transaction without an additional prompt.
For F1061, individually validated 55-row and 56-row rasters may coexist, including
55-row rasters in 56-row allocations. New artwork follows a recognized retained
MHIF layout or the most common retained raster size, with the Device Profile
breaking ties. Packed RGB artwork with an explicit row stride may retain smaller
visible dimensions inside the validated raster; new images still fill the selected
output layout. For example, retained 55-by-56 and 56-by-56 visible images can receive
new 56-by-56 artwork without rewriting either retained image. Other codecs keep
their existing geometry rules. See ADR-0111, ADR-0121, ADR-0124, and ADR-0131.
If cover changes still prevent Sync preparation, Sync retries once with existing
cover links retained and new Tracks without covers. A verified retry publishes
the remaining changes, reports deferred covers and leaves them eligible for a
later Sync. Source and transaction safety checks still apply. See ADR-0125.

Selection also loads an optional `Photos/Photo Database` into the common Library
Snapshot as an immutable Photo Library. The Application Layer can request a Photo
thumbnail lazily by semantic Photo identity and Device Profile format; Storage reads
only the validated range beneath `Photos/`. Malformed optional PhotosDB metadata is
reported without making an otherwise usable iPod Library unavailable.

The Photos route is a three-pane browser with Photo Albums on the left, the shared
virtualized Library card grid in the center, and a read-only Photo inspector on the
right. Selecting a Photo loads only its visible device representation through a
generation-scoped, byte-bounded worker cache. The inspector can request an exact
format copy and offers a Full res chip when the semantic Photo retains an original.
That original is read through Storage and downsampled before entering the display
cache. The inspector shows grouped semantic metadata without receiving a PhotosDB
Chunk, Mount Point, or Filesystem Session. Selected Photos export to a chosen Host
folder; Photo Albums and All Photos export into a uniquely named child folder. Readable
full-resolution files are copied byte-for-byte through Storage. Every exported Photo
gets its own folder containing that original when available and an ordinary JPEG for
each retained, supported iTHMB format. Exports never replace existing Host files,
run outside the GUI thread, and can be cancelled safely between files. See ADR-0054,
ADR-0055, and ADR-0056. The selected-Photo context menu also opens one Manage Albums
dialog. Its collection-card grid previews up to four Photos per retained user Photo
Album and overlays a large circular membership checkbox. Single and bulk membership
toggles are Library Draft edits persisted through the shared automatic or manual
review/save workflow. Dragging selected Photos from the grid onto
a user Photo Album in the sidebar adds only missing memberships through that same
draft workflow. Existing memberships remain unchanged; All Photos, stale drags, and
locked workspaces reject drops. The same context menu opens a revision-bound
Photo metadata editor for rating, original date, and taken date. Mixed values remain
unchanged unless the user edits that field, and a multi-Photo apply publishes one
atomic Library Draft revision. See ADR-0053 and ADR-0057.

Library Snapshots now use a common immutable Track contract that is constructed by
both iPod and Host Media Library Sources and can support future remote sources. iPod database translation
and lossless documents remain inside iPodDB; GUI and application models consume
semantic values rather than database flags or Chunk trees. Optional iPod Track
Details retain diagnostic values without requiring other sources to invent them.
See `docs/library-contract.md` and ADR-0019.

Library Snapshots also contain semantic Playlists, Smart Playlists, nested Playlist
Folders, and the name read from an unambiguous Master Playlist. The browser uses
saved membership and a sidebar hierarchy, while creation and editing operate on
internal Library Drafts. Editors use ordinary editing labels. The global
**Draft all changes** setting defaults to off: Library edits are automatically
prepared, accepted, and saved through the existing verified Storage Transaction,
and the sidebar hides Review Changes. On restores Review Changes and manual Save
to iPod. Turning it off also applies pending changes. Failed or blocked attempts
retain the draft and open diagnostics without repeatedly retrying that revision.
See ADR-0073. The internal workspace contracts from ADR-0020 and ADR-0026 remain.
Typed Playlist Sort Orders and per-occurrence Playlist
Positions are parsed, shown, edited, recalculated, and written through the same
lossless path. Applying changed Smart Playlist rules also updates saved matching
Tracks. Every Sync and Library save refreshes supported Smart Playlists with Live
updating enabled from the completed draft. Playlists with Live updating disabled
keep their saved membership. A Sync with no other changes can refresh date-based
rules or stale membership. Unsupported rules
remain preserved. See ADR-0142. Regular Playlists accept Track drags; folders retain nested
organization. The firmware-maintained Podcasts Playlist remains in the Library
Snapshot and Library Workspace for reconciliation but is omitted from the sidebar
tree. Unsaved drafts clear when the Active iPod changes or the application closes.
See ADR-0020 and ADR-0022 for hierarchy and editor behavior.

Sync's **Refresh Library** action can repair existing Albums browse indexes on
non-SQLite iPods with Tracks, including Classic models, without reimporting media.
Retained Album indexes may omit jump tables; refresh preserves that absence while
still rejecting duplicate or orphan records and ambiguous Master membership.
SQLite targets refresh their companion Library artifacts while retaining captured
firmware schemas, version rows, and metadata absent from the CDB. Changed HASH72
databases receive valid HASH58 and HASH72 signatures. Binary Play Counts ignores
the evidenced missing-date reference epoch. Both paths use the normal verified
Storage Transaction. Loading and ordinary no-op serialization remain byte-exact.
See ADR-0147, ADR-0148, ADR-0150, and ADR-0194.

The Library Workspace retains Photos and Photo Albums in that same desired snapshot.
Retained Photo rating/dates and retained user Photo Album names, membership,
slideshow settings, and music Track references use the existing source-bound Library
Draft, review, preparation, and safe-save contract. The plus glyph beside the Photo
Albums sidebar heading creates an empty user Photo Album using the selected Device
Profile's explicit MHBA type policy; the new album uses the same automatic or manual
safe-save policy. User Photo Album
deletion requires explicit omission intent. Selected Photos can also be omitted from
the Photo Library and every Photo Album as one reversible draft edit. Preparation
removes their MHII/MHIA references, while Save recoverably removes unshared
full-resolution and supported thumbnail files after PhotosDB publication.
Unused ranges in shared iTHMB files are retained. Sync can now create or replace
Photos with a captured original and every supported Device Profile thumbnail
format, including a first Photo Database where the profile declares its creation
policy. It preserves original image bytes, applies rotation and fitting to viewing
copies, and removes only fully unreferenced obsolete Photo files after publication.
Thumbnail frames share per-format iTHMB shards up to a configured capacity,
including across Syncs when the existing prefix and retained allocations can be
verified. Damaged shard names remain reserved while replacements use fresh files.
PhotosDB uses the same bounded image-list count recovery as ArtworkDB, through its
own parser, and retains the original bytes until a verified save publishes repair.
Direct arbitrary Master Photo Album edits and deletion remain blocked. See
ADR-0053, ADR-0058, ADR-0059, ADR-0076, and ADR-0135.

Library Draft preparation now compares complete desired snapshots with retained
Database Documents, maintains supported Track/Playlist/Photo/artwork relationships,
and
returns verified bytes and structured diagnostics. Preparation runs in the
background and rejects stale or cancelled results. With Draft all changes on,
Review Changes labels success Prepared for review and Save to iPod requires manual
acceptance; with it off, acceptance is automatic. Both modes commit verified
metadata, device-name, Playlist, Photo, artwork, and Track-removal changes through a
captured Storage Transaction with retained originals and a recovery journal. Ordinary
Remove from Library actions permanently delete obsolete Track media after the
transaction commits and its recovery files are cleaned up (ADR-0128). General Sync
stays disabled. Missing device-bound signing material, unsupported ArtworkDB signatures,
pending positional sidecars, and ambiguous affected structures block preparation.
See ADR-0021, ADR-0022, ADR-0061, and `docs/library-writing.md`.
Preparation requests capture source and workspace revisions together. Read-only
developer inspection exposes changes, requirements, observed stages, output
fingerprints, and diagnostics without exposing private document bindings or granting
save authority. See ADR-0023.
Semantic resolution now accounts for requested edits and generated consequences
before reconciliation. Explicit field ownership, independent browse-index checks,
and the existing review's resolved-value inspection strengthen that workflow without
changing the editing or saving scope. See ADR-0025.
Library Drafts also accept explicit media replacement intent when projected
metadata stays unchanged. Preparation validates the supplied media, verifies native
codec output, and returns captured file dependencies. Application replacement
capture and publication remain unfinished. See ADR-0034.

The Track context action can now turn a complete saved Music Album into one
Chaptered Track. It copies source media through Storage, encodes and checks one
Host output in the background, and stages that output with source omissions in one
reversible Library Draft revision. The ordinary Library save publishes the new
media and database before recoverably removing unshared originals. See ADR-0095.

Lyrics edits now require verified text embedded in the media file as well as the
iTunesDB presence flag. The Application Layer prepares focused lyric-tag updates;
Storage publishes them with the database in one recoverable transaction. This is
independent of optional full metadata writing for Rockbox compatibility. Rockbox-
enabled Sync also embeds captured Track artwork in prepared media files; non-cover
devices use an optimized grayscale JPEG fitting within 120x120 pixels. Unrelated
edits preserve file-only lyrics, and incoming music reads embedded lyrics into its
draft. Preparation exceeding the whole-media memory budget uses private Host disk
staging, preserving complete media and lyrics without a warning for normal overflow.
Sync prepares lyrics when the Device Profile supports native display or Rockbox
Metadata Support is enabled. Explicit Library lyrics edits remain available on
every target. Text is published in media tags; the native presence flag is enabled
only on capable devices. iTunesDB no longer stores or projects a lyrics cache in
MHOD 10, whose unidentified retained records remain lossless. Lazy media reads
supply the Player and editor, and explicit clearing remains draft intent even
when no text was loaded from the database. Unrelated tag edits preserve file-only
lyrics. Sync does not inspect unchanged iPod media for lyric differences.
See ADR-0075, ADR-0270, and `docs/research/itunesdb-lyrics.md`.

Artwork capture, generated artwork, and Photo batches also use private Host disk
staging when preparation memory budgets are reached. Large valid batches continue
while retaining complete content, independent
verification, and recoverable publication. See ADR-0117.

Backup Snapshots use Backup Archive format v4, continuing the Original iOpenPod v2
and v3 format sequence, with lossless
Device Paths, serial-first Backup Identifiers, checksummed catalogs, and deduplicated
Host content. A known product or transport serial identifies the iPod; otherwise a
hashed Volume Identity supplies a best-effort fallback rather than blocking backup or
restore. Capture hashes new and changed files during their single Device-to-Host
stream, reuses previously verified content when path, size, and modified time still
match, and finishes with a metadata-only tree rescan. Original iOpenPod backup formats
v2 and v3 enter only through a read-only Legacy Backup Import to v4. Restore is
authorized separately from archive location, first creates a forced Host safety
snapshot, and executes as one bounded, journaled Storage Transaction whose recovery
material remains in that Host archive. Verified completion, pre-mutation failure,
incomplete restore, and durability pending are distinct user-visible outcomes. Backup
and restore remain independent of Sync and other application workflows. Capture
blocks Application Layer device writes and Active iPod changes while allowing
foreground reads such as browsing, artwork, export, and playback; Restore remains
exclusive. An Original archive whose serial key matches the Active iPod is assigned
that iPod's native Backup Identifier and Archive Key, preventing imported and native
snapshots from splitting into separate sidebar devices; unmatched and explicitly
unstable imports retain their stricter legacy authorization. See ADR-0039, ADR-0040,
ADR-0041, and ADR-0062.

Private Podcast feeds support HTTPS username/password login, including
pasted credential URLs. Logins stay in the Host's native credential store or the
current application session and apply to feed refreshes, downloads and protected
publisher images on the same server. Podcast Login updates or forgets a login.
Failed feed logins preserve that show's existing Episodes, and failed Episode
replacements keep their current Tracks. See ADR-0266.

The Podcasts browser now projects a typed Podcast Snapshot from versioned
subscriptions, independent Listening History, refreshed RSS/Atom metadata, and the
current Active iPod's Podcast Tracks. Existing device Podcasts are recovered into
subscriptions automatically; enclosure-based reconciliation exposes current
on-device membership immediately, while listened state survives later Track removal
or unsubscription. The GUI can search Apple's public directory, add direct RSS
feeds, refresh a show on navigation once its last successful refresh is at least
15 minutes old, mark episodes listened or
unlistened, and play Tracks already on the iPod. Its All Podcasts view combines
every subscription's Episodes newest-first while retaining each Episode's source
identity; it is a runtime projection, not another persisted Podcast Subscription.
Search results lazily resolve publisher-feed show covers, and Episode tiles prefer
Episode RSS artwork with device/show fallbacks. Compact metadata and an optional
direct-RSS form keep browsing focused on shows and Episodes. See ADR-0155.
Device files use
fingerprint-checked Storage writes under
`iPod_Control/iOpenPod/Podcasts`. Podcast Episodes can be added or removed manually,
and per-show Sync settings select and retain Episodes during ordinary Sync or the
Sync Podcast and Sync Podcasts actions. Settings > Sync in the Host scope offers
**Default Podcast Sync Settings**, opening the same dialog and saving all five
choices in Host `settings-v2.json`. Newly added subscriptions copy these defaults;
existing subscriptions retain their own policy when defaults change or feeds refresh.
These operations refresh feeds, preserve
Listening History, prepare compatible media on the Host, and publish through the
shared verified Library and Storage Transaction workflow. Failed feed refreshes
leave that show's media unchanged. Imported chapters are ordered chronologically;
invalid incoming Episode metadata is reported by title and show and skipped before
the shared Library build. Independent Episodes can still Sync, and failed
replacements keep their existing Tracks. Blocking Library errors do not generate
secondary missing-lyrics errors, and cover retries do not inflate diagnostic counts.
Podcast downloads and media preparation now overlap across up to four Episodes,
within the Sync worker limit. Each active Episode has independent transfer or
codec progress, while destination allocation and device publication remain
ordered. Cancellation joins active work before releasing Host captures. See ADR-0087.
Incoming Episodes prefer embedded covers from their original downloads, then
publisher Episode covers, with show covers as the final fallback. Covers use shared
ArtworkDB and thumbnail preparation; Podcast Sync also fills missing covers on
retained Episodes from refreshed feeds without downloading their media again. See the
[Finder capture research](docs/research/podcast-finder-captures-2026-10-18.md).
ID3 chapter pictures feed the timed-artwork writer from those same captured
originals, including after transcoding. Publisher JSON and inline Podlove chapter
images also supply Artwork Display Times without importing external chapter
navigation.
Show metadata retains multiple categories, copyright, website, and show type;
Episodes retain individual authors, episode type, and publisher links. Native
imports use Episode authors and show copyright, while the Podcast browser exposes
the additional display metadata and links. See ADR-0154. Podcast GUIDs occupy MHOD 15
separately from download URLs. Audio Podcasts use media mask 4 and preserve supplied or retained
disc numbers, with publication year, modification time, subtitle, and publisher
advisory supplied. Sync repairs
missing show links, and checked CDB metadata supplies SQLite Podcast identity,
container classification, and descriptions. See ADR-0149 and ADR-0151.
Sync now normalizes retained and new Podcasts to the 12.6 baseline's album, show,
Playlist, and database-reference relationships. Classic traversal and SQLite
Podcast order follow their respective captured structures; SQLite show ownership
and partial-playback evidence are preserved across refreshes.
It also recovers missing native covers from retained embedded media. Both supplied
starting structures use this explicit policy; loading and ordinary no-op writes
remain lossless. See ADR-0152 and ADR-0153.
Ordinary metadata saves also retain shared native Podcast albums across optional
Episode tag differences, preserving unrelated show metadata and validating the
album once across all its members. Explicit title/feed changes can split shows;
ordinary saves do not merge separate source albums. See ADR-0165.
Episode slots are an automatic filling target;
manual additions may exceed it. **All**, after 50 in the Keep choices, removes the
count limit while preserving the selected ordering and clearing rules. It is also
available in Host defaults. Episode count alone never authorizes removal.
Setting the target to zero disables automatic feed refresh, filling, clearing,
replacement, and retained-cover repair during Sync for that Podcast Subscription;
manual Episode additions and removals remain available.
Both Newest and Next clear by listened state or time on the iPod. Newest replaces
only clear-eligible Episodes with newer publications. Next starts after the furthest listened
publication, or with the oldest available Episode when no listened publication is
known. Replace waits for successful one-for-one replacement, including above the
target; Remove clears eligible Episodes even without replacements.
Listening History retains publication chronology and separate automatic-clear
exclusions. These exclusions prevent automatic re-addition without marking an
unlistened Episode listened; explicit additions bypass them. Pre-Sync reconciliation
saves observed history, while new exclusions commit in the same verified Storage
Transaction as successful media and Library removals. Subscription documents encode
version 3 and read versions 1 and 2; Listening History encodes version 2 and reads
version 1. Existing paths remain unchanged. See ADR-0037, ADR-0091, and ADR-0154.

The Library Workspace now holds Track metadata, the device name, Playlists, and
Photos in one session draft. Sidebar naming, shared Track and collection context
menus, and
a manual metadata editor apply explicit changes to this draft. Normalize Tags scans
the Library in the background using Original iOpenPod's grouping and sorting
baseline, with conservative corrections that preserve supplied credits and custom
sorts and require evidence for album and compilation inference (ADR-0163). It
previews the results and applies them only on request. A shared, debounced background
scan keeps the Normalize Tags Sidebar badge current with the number of suggested
tag-field edits. Opening or closing the preview reuses that scan; applying changes,
editing, locking, or switching the Active iPod invalidates old results. Mixed metadata, stale
dialogs, and cancelled scans cannot silently overwrite current edits. The save
workflow now stages artwork, Track removals, and full-resolution Photo removals
alongside database changes. Shared context menus can remove Tracks as reversible
draft edits; the Photos context menu stages confirmed Photo deletions through the
same workflow;
the Track metadata editor can choose, orient, square-crop, replace, clear, or
consolidate its selection onto one existing cover and submits that intent atomically
with metadata. Its consolidation grid combines byte-identical decoded artwork.
Application callers can also supply bounded artwork pixels. Backend music import
inspects supplied compatible songs, extracts embedded covers, and adds a reversible
draft for the existing review/save workflow. Music import has no GUI entry point,
file picker, or progress dialog. Application media replacement remains unfinished.
The Track context menu can also reclassify retained
audio or video as a Podcast without replacing its media; the existing review/save
path writes its firmware classification, playback flags, presentation fields, and
Podcasts Playlist consequences. The metadata editor's Media type selector also
reclassifies retained audio or video within its current media family, including
Movie to TV Show, atomically with explicit metadata and artwork edits. Mixed and
retained compound classifications stay unchanged until selected for replacement.
Podcasts, Audiobooks, and videos always use Remember position and Skip when shuffling in
application imports, edits, and prepared Library Drafts. Save and Sync repair
retained Tracks with those flags off. Audio and video Podcasts also enable the
native Podcast Now Playing marker. Merely loading an iPod preserves its raw
database state. See ADR-0026, ADR-0030, ADR-0032, ADR-0036, ADR-0088, and ADR-0092.

The application can now inspect real incoming audio/video files through FFprobe
over a temporary Host snapshot captured by Storage. Typed Media Inspection preserves
all streams, embedded-picture dispositions, exact rational timing, chapters, and
tags independently of Library classification. Inspection has cancellation, process
and output limits, and content fingerprints. Music import applies a bounded audio
compatibility policy and maps observed facts into native codec fields. The same
reviewed transaction stages the song, thumbnails, ArtworkDB, and iTunesDB before
publication. Sync preparation accepts Host-native path spelling and prepares media
for the Active iPod. Select Media offers per-Track audio, video, subtitle, and
caption choices; automatic selection uses marked-default or first-probe-order
audio/video streams. Choices are remembered for each Host path across scans and
Syncs. Changed choices request replacement; successfully applied choices remain
In sync. Changed video sources are prepared again, and audio alone cannot silently
establish a new video association. See [Choose streams for Sync](docs/media-streams.md),
ADR-0083, ADR-0157, and ADR-0158.
Supported embedded text subtitles are retained automatically or by explicit choice.
Preparation preserves readable words when styling cannot survive and reports
unrecoverable subtitles instead of creating empty tracks. See ADR-0160.
Exact gapless analysis and document inspection such as PDF/EPUB remain future work.

Playback is an Application Layer workflow behind a typed, replaceable Playback
Backend. `PlaybackController` owns runtime Queue, History, current Track, and
transport policy; the GUI only sends intents and renders reported state. The
production backend adapts Qt Multimedia. It receives a seekable Playback Source
rather than a Mount Point or Host path, and each source range is read through the
Active iPod's identity-bound Filesystem Session. A changed Active iPod, Connection
Generation, or media-file identity fails closed. Queue, History, volume, and
transport state remain runtime-only. Monotonic Playback Attempt identities correlate
backend events with the active start so delayed decoder events cannot mutate a
successor Track. An optional System Media Session sits above that controller and is
independent of the Playback Backend. The macOS and Windows adapters publish Track
metadata, timeline, state, and lazily loaded album artwork through their native media
surfaces and route media commands back through the controller. Artwork remains bounded
RGB888 data until each native adapter converts and caches it. Linux publishes the
same fail-open contract through MPRIS on the desktop session bus.

The Player uses semantic iTunesDB chapter titles and millisecond positions for
scrubber markers, chapter-title suffixes, and Previous/Next navigation. Marker
tooltips show the title and exact timestamp, including milliseconds. Previous
restarts the current chapter after more than ten seconds; within ten seconds it
selects the previous chapter, or follows Track History at the start of the Track.
Next moves through chapters before advancing to the next Track. Decoder completion
always advances Tracks independently of its last reported position. Playback uses
ordered, unique starts within the Track duration without changing retained metadata.
Any Track with reachable chapters shows a book action that opens a compact Chapter
index beneath the Player. Non-Audiobook Tracks retain the visualizer action beside
it. Audiobooks show only the book action, including when they have no chapters.
Selecting a chapter seeks to its start without
changing the playing or paused state. The index highlights the current chapter and
shows a read-only empty state when the Audiobook has no chapter metadata.
Visible Chapter rows show their exact artwork image when available. During Host
playback and seeking, the Player selects the latest reached ordinary Artwork
Display Time, excluding the special retained sentinel. This preview policy does
not claim to reproduce firmware refresh timing. See ADR-0204.

The Library setting **Double click shortcut** applies immediately to Track tables,
Album cards, and collection grids and lists and persists across restarts. **Add to
queue** remains the default. **Play next** places the selection atop the Playback
Queue. **Play now** starts the first selected Track and places the remainder atop
the Queue. **Edit** opens the metadata editor for the selection. Selections retain
visible order and Playlist occurrences; explicit queue buttons keep their own
actions.

Clicking the Player artwork for an audio Track opens Now Playing across the app's content area,
temporarily hiding navigation, the Player bar, and the status bar. Its two columns
show larger shadowed artwork with Title, Artist, Album, a scrubber and the existing
Previous, Play/Pause and Next actions on the left, and the pending Playback Queue
on the right. A top-right Queue toggle slides the Queue through the right edge
and centers the playback controls while it is hidden. The page retains that
visibility choice when reopened, without changing playback or pending entries.
Opening and closing crossfade the entire content area over 320 ms.
The background magnifies and heavily blurs the current artwork, boosts its color
saturation, and preserves readable theme text. Its color fields flow slowly, with smooth
crossfades when artwork changes. Motion stops while hidden or minimized and follows
the Host's widget-animation preference. Timed artwork changes and missing covers follow
the Player's existing artwork rules. The top-left close button or Escape restores
the previous layout without interrupting playback or changing the Queue.

For Movies, TV Shows, Music Videos and Video Podcast Episodes, clicking Player
artwork opens a basic video player instead. Video retains its aspect ratio and
shares the current Track's play/pause, seeking, volume and Previous/Next controls.
Space toggles playback; Close or Escape restores the previous layout while playback
continues. An open viewer follows transitions between audio and video Tracks, and
clearing playback restores the shell. Errors appear inside the video player and
Play retries through the existing transport. No additional package is required;
see [ADR-0245](docs/adr/0245-present-video-through-the-existing-playback-backend.md).

The video's Subtitles selector offers Off and the embedded subtitle streams,
including `tx3g` timed text, using title/language labels when available. Choices
last for the current Playback Entry and survive closing the viewer; a new video
starts with subtitles off. A choice made while paused takes effect on resume.
Viewing subtitles changes neither Sync choices nor the media on the iPod.

The Player's Queue/History/Lyrics slideout displays read-only lyrics for the
current Track. Known Library text appears immediately. When the Lyrics tab is
visible, a background worker checks that Track's embedded media tags through the
same identity-bound Playback Source. Nonempty file text wins for display unless
an explicit Library Draft lyrics edit exists. Reads are bounded, obsolete results
are discarded, and missing or unreadable tags fall back to Library text without
interrupting playback. The single-Track metadata editor also reads that file's
lyrics lazily. Viewing lyrics does not create a draft or device write.

Synesthesia is entered from the Player while a Track is current; it has no sidebar
entry or separate page controls. The Playback Controller and Playback Backend
remain the only owners of audio and transport, so playback continues while
Synesthesia analyzes the current Playback Entry and prepares the next entry while
the page is active. Preparation follows the Player's Queue and forward History,
retains at most one upcoming result in memory, and is promoted when that entry
becomes current. Leaving the page releases both analyses. The Qt-facing Synesthesia
Controller opens a separate,
identity-bound Playback Source, materializes its encoded bytes only in an
application-owned temporary Host file, runs one Job at a time outside the GUI
thread, rejects stale completion, and always removes that temporary copy. It
publishes one ephemeral, calibrated Track Analysis with absolute and relative
energy, rhythm, spectrum, timbre, harmony, spatial evidence, structural Sections,
musical events, and typed Sources behind one sampling interface with explicit
confidence and provenance. The Field Conductor preserves energy, spectrum, rhythm,
harmony, stereo space, Sources, and Section development as independent typed Field
Forcing.

The frontend Scene Director derives a presentation-only Mood Signature and directs
twelve procedural visual Scenes across Sections and bounded subspans. Scene changes
follow Section boundaries with a two-second minimum hold, grouping only shorter
Sections. Long Sections retain subspans of at most 22 seconds. Recent Scenes have a
cooldown, with
extra spacing for Solar Bloom and radial compositions;
contours, crystal shards, braided currents, and falling signals expand the visual
vocabulary. Scene-specific gains change which shared particle, comet, filament, and
event systems are visible. Particle density and comet visibility build gradually
with activity, leaving room for musical peaks. Each residence also receives Scene
Motion for directional travel, orbit, depth,
waveform deformation, parallax, and world scale. Inside each residence the Scene
Director composes establishing, tracking, orbital, inspection, fly-through, and
reveal Camera Shots from interval summaries, upper-transient evidence, and sparse
event density. The renderer projects both the
procedural composition and shared three-dimensional field through that directed
pose, while feedback advects retained light along the journey and erodes during
meaningful camera travel. Transitions and nearby editorial edit points are
deterministic and music-weighted rather than a random preset timer or beat-pulsed
lens. The graphics-only page observes the Playback Controller's current position
and playing state. Pause freezes the simulation; an explicit Player seek begins a
new Transport Epoch, preserves live field state, clears view-dependent feedback,
and does not replay a skipped event backlog. A Synesthesia Preview follows
the current Playback Entry immediately without reading audio. When Track Analysis
finishes, the renderer aligns with the Player clock and blends its forcing and
Scene direction into the existing field without resetting GPU state. The analysis
backend remains independent of transport and presentation policy, and no
Track-derived evidence, stems, simulation state, or feedback is persisted. See
ADR-0042, ADR-0045, ADR-0046, ADR-0047, ADR-0048, ADR-0049, ADR-0050, ADR-0051,
ADR-0068, ADR-0077, ADR-0078, `docs/synesthesia_backend.md`, and
`docs/synesthesia_visual_direction.md`.

With **Manage iPod drive appearance** enabled (the default), selecting a writable
iPod also derives desktop names and model icons from its saved
Master Playlist name and Device Profile. Renames update portable Windows, GVfs,
KDE, and macOS icon companions through the Library's recoverable save workflow.
Storage updates native volume labels and the macOS custom icon flag after file
publication. Native limitations are reported without undoing a saved Library name;
filesystem label limits never change the full iPod name. Turning this global setting
off preserves custom companions, icons, native labels, and Finder flags across
selection and saved renames. See ADR-0090 and
`docs/volume-presentation.md` for platform limits and verification status.

## Product and compatibility target

- The Original iOpenPod is the behavioral and research baseline. Its code,
  documentation, tests, fixtures, and accumulated format knowledge are evidence for
  iOpenPod 2.0, not a runtime dependency or an architecture that must be copied.
- The release target is Windows, macOS, and Linux.
- The standard native macOS candidate targets 12.3 or later on Apple Silicon and
  Intel with platform-specific Qt and numerical dependencies. Build selection and
  binary deployment checks enforce that target; execution on macOS 12.3 on both
  architectures remains an acceptance gate. See ADR-0094 and `docs/packaging.md`.
- Planned store channels are the Mac App Store, Microsoft Store, Flatpak/Flathub,
  and Snap. Native packaging candidates are available; store publication remains
  gated on signing, sandbox-compatible Storage access, user-installed media-tool
  integration, and installed-package acceptance. FFmpeg/FFprobe and Chromaprint's
  fpcalc executables are installed separately by the user; Qt's playback libraries
  remain bundled. See `docs/packaging.md`, ADR-0079, and ADR-0081.
- The release target includes filesystem-accessible iPod families supported by the
  Original iOpenPod: full-size iPod generations 1 through 5.5, iPod Classic, iPod
  Mini, and iPod Nano across their supported generations. iPod touch and iPod
  shuffle are outside this target.
- iOpenPod ships as one application and one distribution. Device Registry, iPodDB,
  and Storage are internal packages, not separately released products.
- Development and automated testing use captured database fixtures, virtual device
  volumes, and knowledge from the Original iOpenPod instead of writing to a physical
  iPod as part of routine verification.

## System boundaries

| Boundary | Responsibility | Must not own |
| --- | --- | --- |
| **Storage** | Safe, cross-platform access to devices, volumes, filesystems, and removable-media operations | iPod identity, database formats, application workflows, or GUI behavior |
| **Device Registry** | Identification and capability descriptions for known iPod models | OS discovery, mounting, filesystem mutation, database parsing, or GUI behavior |
| **iPodDB** | Parsing, representing, validating, and serializing iPod database formats | Device persistence, application workflows, or GUI behavior |
| **iOpenPod** | Application orchestration, state, services, and GUI behavior | Platform filesystem implementations or duplicated database-format knowledge |

The intended dependency direction is:

```text
iOpenPod ──> Device Registry
         ├─> iPodDB
         └─> Storage
```

Storage, Device Registry, and iPodDB do not depend on iOpenPod. iOpenPod coordinates
them through narrow interfaces.

## Application operating model

- Storage may discover multiple connected iPods, but the user chooses one in the
  Device Picker and iOpenPod loads only that Active iPod.
- Only one Active iPod exists in the application at a time. Selecting another iPod
  ends the previous Filesystem Session and begins a new Connection Generation.
- Sync is primarily Host-to-iPod: the Host Media Library supplies the media and most
  metadata used to update the iPod Library.
- iPod-to-Host behavior is also supported. This includes Back Sync of ratings and
  other supported metadata, exporting iPod-only tracks, and exporting images.
- Long-running work occurs outside the GUI thread, reports progress, and supports
  cancellation where stopping is safe. The exact worker mechanism is not yet fixed.
- If the Active iPod disconnects, iOpenPod invalidates its Filesystem Session and
  stops issuing operations. It cannot guarantee rollback while the Volume is absent;
  it must report that the operation may be incomplete and require a new selection or
  reconnection before continuing.

## Data locations

- The Host Media Library remains in the folders selected and owned by the user,
  including supported network filesystem locations.
- iPod media and databases remain on the Active iPod and are accessed only through a
  Filesystem Session.
- Global settings, logs, caches, and temporary files use the standard application
  locations for Windows, macOS, and Linux. Global settings are one typed JSON file;
  Storage resolves its Host location and atomically persists its bytes while
  iOpenPod owns the settings schema. iOpenPod 2.0 uses `settings-v2.json`; it does
  not read or rewrite the Original iOpenPod's `settings.json` file in the same Host
  directory.
- Global settings remember the previously selected iPod by stable Volume Identity.
  This behavior has no separate visible preference.
- Library and Sync recovery retain originals and an authoritative Operation Journal
  on the Host, with a journal mirror on the iPod (ADR-0167). They are operational
  data and do not belong in global settings or depend on Backup Snapshots.
- Backup Snapshots use the configured backup location, with a platform-appropriate
  application data location as the default.
- Device-specific settings intended to travel with an iPod are associated with its
  stable Device Identity and stored in an application-owned Device Path on that iPod.
  iOpenPod coordinates their access through Storage. Podcast Subscriptions and
  Listening History use separate version-3 and version-2 JSON documents under
  `iPod_Control/iOpenPod/Podcasts/`, retaining the existing `-v1.json` filenames and
  backward reads of subscription versions 1 and 2 and History version 1; other
  settings retain their own formats.

## Core device workflow

1. Storage detects removable Physical Devices and their Volumes.
2. iOpenPod keeps Volumes containing `iPod_Control`, reads device metadata, and
   requests identity-bound Host observations.
3. iOpenPod passes normalized Device Evidence to Device Registry.
4. Device Registry returns an Identification Result and, when exact, a Device
   Profile with Device Capabilities.
5. The GUI presents Device Candidates in the Device Picker.
6. The user selects one candidate as the Active iPod, or iOpenPod restores the
   previous selection when startup discovery finds exactly one eligible candidate
   with the remembered Volume Identity.
7. On a write-safe Volume, iOpenPod analyzes, atomically repairs, and verifies stale
   or missing identity metadata; read-only Volumes with an existing Library remain
   loadable with an issue. Before metadata repair, an absent Library can be
   initialized through the selected-device workflow in ADR-0173.
8. iOpenPod opens a read-only Filesystem Session through Storage.
9. iOpenPod reads database bytes through Storage and gives them to iPodDB.
10. iPodDB parses and retains lossless Database Documents in the iPod Library Source,
    then publishes a common immutable Library Snapshot.
11. The Application Layer exposes that snapshot and application state to the GUI.

For review, iOpenPod submits a Library Draft and asks iPodDB to prepare supported
semantic changes against its retained Database Documents. Typed Chunk Selections
and the matching writers remain the one lossless path. Future physical Sync will
use a Storage Transaction to stage, verify, and commit the resulting filesystem
changes. Constructing, editing, or preparing a Library Snapshot does not authorize
or perform device writes.

Backup Snapshots are a standalone, user-controlled protection. The implemented
backup and restore workflow does not participate in Sync, Library save, or any other
device workflow; those operations retain their own Storage safety requirements.

## Safety invariants

- A Mount Point is a temporary location, not a Device Identity.
- A Filesystem Session becomes invalid when its connection ends.
- Device-facing paths are relative, root-bound, and traversal-safe.
- iPodDB returns or consumes data and bytes; it does not mutate device files.
- Parsing and serializing an unchanged database must reproduce its original bytes
  exactly, including unknown fields, unknown Chunks, ordering, and padding.
- Unknown database data is expected and preserved. It is not treated as corruption
  merely because iPodDB does not understand it.
- Destructive operations are planned, validated, journaled, verified, and made
  recoverable where practical.
- Obsolete files are removed only after replacement data has been verified.

## Development constraints

- iOpenPod uses GPL-3.0-or-later, with free distribution and optional donations.
  Releases must preserve third-party notices and provide corresponding source;
  store compatibility remains a separate release requirement. See ADR-0080 and
  `docs/licensing.md`.
- Python 3.12 is the only supported development runtime.
- UV manages Python, the environment, dependencies, the lockfile, and commands.
- VS Code and Codex Desktop are the development surfaces.
- Ruff, Mypy, Pytest, and Rumdl provide formatting, linting, type checking, and
  testing from one UV-managed environment.
- `pyproject.toml`, `.editorconfig`, and `.vscode/` keep terminal and editor behavior
  consistent across development machines.
- Branded names retain their established capitalization where practical, including
  iOpenPod, iPodDB, iTunesDB, ArtworkDB, and iPod. Generic Python package and module
  names use normal lowercase conventions.

## Documentation map

- `GLOSSARY.md` defines canonical terms.
- `docs/source_architecture.md` describes the detailed target architecture.
- `docs/how-media-scanning-works.md` explains first scans, cache reuse, recovery,
  and the handoff into Sync Review.
- `docs/ipoddb-editing.md` defines the sole typed parse/edit/write workflow.
- `docs/adr/` records durable decisions.
- `docs/agents/` configures agent-oriented engineering workflows.
- `.scratch/` holds private, uncommitted plans and work items.

## Open questions

- What is the smallest stable public interface for each boundary?
- Which existing exploratory modules should be retained, rewritten, or removed?
- Which Original iOpenPod behaviors should be migrated together as complete vertical
  workflows, and in what order?

These questions are intentionally unresolved. Resolve them through focused design
work and ADRs before reorganizing the source tree.
