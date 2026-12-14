# ADR-0307: Overlap Host preparation with batch publication

- Status: Accepted
- Date: 2026-12-13
- Amends: ADR-0293 (batch target, Track estimate and the alternation of
  encoding and publication)

## Context

ADR-0293 split large Syncs into batches. Each batch prepared all its Tracks,
then prepared, saved and verified its Library and published the Sync Helper.
The next batch started only after that. Encoding and device publication
alternated at batch boundaries, so a Sync took the sum of Host time and USB
time.

ADR-0293 also budgeted every Track at the larger of its file size and its
duration at the device's PCM ceiling. Every current profile has a PCM ceiling
of 192,000 bytes per second. A four-minute MP3 that is only copied was
therefore budgeted at about 46 MB instead of about 8 MB.

## Decision

Split Track preparation into two stages. The Host stage captures, probes,
converts and verifies each Track. It reads Host sources, the device profile
and the Sync Details of its own items, and never opens a Filesystem Session.
The allocation stage reserves iPod media locations through a Filesystem
Session. It runs on the executor thread against the Library left by the
previous batch.

When batch k finishes its Host stage, the Host stage of batch k+1 starts on a
background thread. It runs while batch k does the rest of its work: artwork,
Library preparation, `save_library` and Sync Helper publication. At most one
later batch is prepared ahead. Storage keeps its single device writer
(ADR-0076). The background stage holds back its progress until batch k+1
attaches to it, so it does not interleave with publication messages.

If batch k fails, is cancelled or stops for a pending cleanup, the background
stage is stopped. Its in-flight work observes the stop at its next checkpoint,
and all its staged Host files are released. A Sync cancellation reaches the
background stage directly. If releasing them fails, the result reports
`sync.host_cleanup_pending`. Batch k+1 still rechecks its Host sources and the
reviewed device preconditions before it publishes. If the background stage
cannot start, batch k+1 prepares itself later, without overlap.

Two batches can occupy Host staging at once. The batch target is therefore
one eighth of free staging space, at most 50 GiB, instead of one quarter, at
most 100 GiB. With two batches staged, the total headroom stays the same as in
ADR-0293. Before the background stage starts, free staging space is read
again. The stage starts only if its batch estimate is at most one quarter of
that space, as in ADR-0293. A batch with a single Track that exceeds the target
runs alone. Neither it nor its neighbours overlap.

The Track estimate follows what preparation actually stages. Every Track is
captured into private Host staging as a byte copy. A Track that scan facts
predict to be a plain copy is budgeted at its file size. Such a Track is an
audio file with an MP3, M4A or M4B suffix, at most 320 kbps, and a sample rate
within the device limit and the 44.1 kHz setting. It needs no lossy
re-encoding, no spoken-word conversion, no stream selection and no Rockbox
tags. Raw ADTS `.aac` files are always re-encoded, so they keep the ADR-0293
estimate, like all other Tracks.

Scan facts do not show the AAC profile. HE-AAC in an M4A file is re-encoded to
AAC-LC at about 192 kbps, so a 48 kbps HE-AAC Track stages about 4 to 5 times
its estimate. A misprediction costs time, never the iPod. If batch k overran
its estimate, the free-space check skips the overlap. If batch k+1 overruns, a
full Host volume makes capture or encoding fail. Those Tracks are reported and
skipped, and their existing iPod copies are kept. If a Library transaction
cannot stage on the Host, it fails before commit. Earlier batches stay
committed, and the result is partial. ADR-0293 already had this failure mode.

Example batch counts (arithmetic, not measured):

| Sync | Estimate before | Estimate now | ADR-0293, 200 GB / 400 GiB+ free | Now, 200 GB / 400 GiB+ free |
|-|-|-|-|-|
| 50 GB MP3/AAC copy, ~6,400 Tracks | ~295 GB | 50 GB | 6 / 3 | 2 / 1 |
| 50 GB FLAC to AAC, ~1,850 Tracks | ~92 GB | ~92 GB | 2 / 1 | 4 / 2 |

## Consequences

The cost of one Library save, verification and Sync Helper publication per
batch is not measured. No iPod with a large Library was available. A simple
model of the wall time is max(H, P) + min(H, P)/n + n·S. H is Host time, P is
USB time, n is the number of batches and S is the cost of one batch. If S is
large, raise the 50 GiB ceiling.

A Sync that fits one batch has no overlap. Copy-heavy Syncs now use fewer
batches than under ADR-0293. Transcoding Syncs use about twice as many.

Items of the background stage read the executor's current transcoder for each
Track. Batch k+1 may replace that transcoder with one whose threads per job
match its own job count. A transcoder holds no other state, so this changes
only how many threads later conversions use. While both stages run, the next
batch's encoders compete for Host CPU with the current batch's artwork and
Photo work.
