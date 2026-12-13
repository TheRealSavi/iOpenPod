# ADR-0306: Project each Track snapshot once

- Status: Accepted
- Date: 2026-12-13

Album and Collection models aggregate the Track snapshot of `TrackTableModel`.
One `replace_tracks` emits one `dataChanged` per contiguous changed run, and
each emission used to rebuild every aggregate in full.

- A projection model records the snapshot tuple it last projected. Tuples are
  immutable, so the same object always yields the same projection, and a
  repeated notification for that snapshot returns without work.
- `reconcile_keyed_rows` removes each contiguous run with one notification and
  one commit, and finds moved keys with `list.index` over a parallel key list.
- Search text of aggregate rows is built on first read after a commit, not on
  every structural commit.
- Proxy filter setters keep their filter pass followed by `invalidate()`: the
  row signals feed count labels and the current item, so `invalidate()` alone
  is not enough.

Measured on 40,000 Tracks with five projection models and 200 scattered edits:
year-only edits fell from 70.7 s to 0.53 s. Edits that move Tracks between
albums with a sorted proxy fell from 345 s to 205 s. That case is still slow and
is a follow-up: it needs per-group incremental projection, which this ADR does
not provide.
