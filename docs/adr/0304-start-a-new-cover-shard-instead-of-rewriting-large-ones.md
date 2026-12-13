# ADR-0304: Start a new cover shard instead of rewriting large ones

- Status: Accepted
- Date: 2026-12-13
- Amends: ADR-0117 and ADR-0203 (cover shard allocation only)
- Leaves unchanged: ADR-0135 (Photo shards)

## Context

Appending a cover to an existing `F<format>_<n>.ithmb` captures the whole file and
publishes the whole file again. The only bound was `max_artwork_file_bytes`
(256 MiB), so one new album on a mature library could read and rewrite hundreds
of MiB per cover format over USB. The performance review (A3 part 2) and the sync
trace review (F3) identified this as the dominant avoidable cost of adding a cover.

## Decision

`WriteTarget.append_shard_bytes` (keyword-only, default 32 MiB) is the size at and
above which an existing cover shard is not extended. Allocation then moves to the
next shard number, using the existing `number += 1` path. Smaller shards are still
extended exactly as before, so one Sync of many covers still packs into one shard
per format, and a shard written during the current Sync keeps filling up to
`max_artwork_file_bytes`. The worst-case rewrite per format and Sync falls from
256 MiB to about 32 MiB (roughly 1-2 s over USB 2.0), while the shard count grows
about eight times more slowly than it would at 4 MiB. Analysis rejects a value that
is not positive or exceeds `max_artwork_file_bytes`.

Per-format soft cap: once a format has 64 shards (`MAX_SHARDS_PER_FORMAT`), no new
shard is started for it; allocation fills the newest shard, as before this ADR, up
to `max_artwork_file_bytes`. One function, `appendable_shard_paths`, decides which
shards may be extended; allocation and the Application's byte capture both use it,
counting only shards in the captured inventory. The cap bounds exposure on models where many shards
were never observed.

The Application still fingerprints every listed `.ithmb` file as a precondition,
which reads it in full. The saving is the capture of shards at or above the
threshold into memory and the rewrite of them, not that read. Reducing the
precondition reads belongs to a separate change. Unreadable shards at or above
the threshold fall back to the regenerate-all handling like captured ones.

Allocation builds the case-folded name map once per save and remembers the first
usable shard number per format, so it no longer scans every path for each cover.

Unchanged: case-insensitive collision checks, damaged and unavailable names stay
reserved, no compaction, no reuse of holes, no deletion, deterministic output
(the next free number for the given inventory). Verification still bounds files by
`max_artwork_file_bytes`. Frames are never split between files.

Photos use a separate allocator governed by `max_photo_file_bytes` and ADR-0135.
They are not changed here; that decision rests on its own evidence.

## Firmware evidence

- MHNI carries filename, offset and size as independent fields; the Classic 7
  traces do not parse a format ID or shard ordinal from the name, and the native
  bitmap path read slices from `F1060_2.ithmb` in a fixture with several shards
  ([research](../research/classic7-artwork-firmware-178.md)).
- The Classic 120GB 2.0.1 importer reads filename, offset and size independently
  (ADR-0203). The emulator experiment moved a payload into `F1029_2.ithmb` with
  `_1` absent and read it back
  ([experiments](../research/ithmb/ipod-emulator-experiments.md)); it did not test
  shard count.

Multi-shard evidence therefore exists only for Classic 7G firmware traces and the
emulator. There is no hardware measurement of the shard count other models accept,
and iTunes writes far larger shards (about 500 MiB), so the 64-shard cap bounds the
exposure on other models. Change the threshold or cap only with device evidence.

## Consequences

- One new album no longer re-reads or rewrites a large shard; cost is bounded by
  the threshold (32 MiB).
- Libraries gain more, smaller shards over time. Existing large shards are kept
  untouched and are never compacted.
