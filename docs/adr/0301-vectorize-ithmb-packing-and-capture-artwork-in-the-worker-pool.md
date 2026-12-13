# ADR-0301: Vectorize iTHMB packing and capture artwork in the worker pool

- Status: Accepted
- Date: 2026-12-13

## Context

`encode_ithmb` packed RGB565/RGB555 pixels, and subsampled YUV samples, with
per-pixel Python loops. Cover decoding and video frame grabs in Sync ran serially
after the Track worker pool had joined, leaving the configured workers idle.

## Decision

- `iPodDB.ArtworkDB.ithmb_writer.encode_ithmb` packs every raw layout with NumPy
  (already a dependency). The output bytes are unchanged; a test keeps the original
  loop implementation as a byte-for-byte oracle across formats, odd sizes, stride
  padding and symmetric padding.
- Sync artwork capture decodes covers and grabs video frames on a bounded
  `ThreadPoolExecutor` sized by the existing worker count, capped at four because
  a decoded cover can reach about 170 MiB. Results are consumed in
  input order, at most twice that bound are in flight (peak about eight decoded images), the cancellation
  checkpoint runs before every submission and result, and progress counts an item
  when its result is consumed, as before.

## Consequences

- Faster Sync preparation and artwork writing with identical device output.
- Issue ordering, provenance and progress semantics are unchanged.
- Checkpoints and capture callables must stay thread-safe, as for Track preparation.
