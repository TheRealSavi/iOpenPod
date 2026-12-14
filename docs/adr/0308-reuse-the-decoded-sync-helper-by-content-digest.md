# ADR-0308: Reuse the decoded Sync helper by content digest

- Status: Accepted
- Date: 2026-12-13

Each media tag save that retains Sync Details reads the whole Library Sync
Helper, decodes it, re-encodes it and publishes it in the same Storage
transaction. Measured on a synthetic 40,000-Track helper (one 950-value
Acoustic Fingerprint per Track, as from a 120-second `fpcalc` run), the helper is
about 200–220 MiB. One save spent about 6.6 seconds decoding it and 8.2 seconds
encoding it on the Host, before the transaction's device I/O.

## Decision

Keep one decoded helper in the application, keyed by the SHA-256 digest of the
exact bytes it was decoded from.

- `_load_helper` still reads the whole file with `read_snapshot`, which supplies
  the full File Fingerprint that publication needs as its precondition. It uses
  the kept decode only when the digest of those bytes matches. Otherwise it
  decodes the file and replaces the kept entry. Invalid helpers are never kept.
- After building its payload, a retained-file retag keeps the decoded form of
  that payload under the payload digest. The next load uses it only after the
  committed file is shown to have those exact bytes. Helpers with inline ratings
  are not kept this way because their decoded form carries those ratings. The
  encoder now rejects an invalid Library fingerprint, so it cannot write bytes
  that the decoder would refuse.
- The decoded helper also keeps, for each Acoustic Fingerprint, the exact
  stored text it was decoded from. It keeps that text only when the current
  encoder would write it: the packed `u32z:` form, or canonical text that was
  not packed. It keeps nothing for a document of an older version. The encoder
  reuses a kept form when the canonical value is unchanged, and packs only new
  or changed fingerprints. The retag entry keeps the forms of its own payload.
  Sync publication reuses them too.
- The entry is not scoped to a Filesystem Session: every save opens its own
  session, so a per-session entry would never be reused between saves. The
  Device Coordinator releases the entry whenever it releases the Active iPod,
  including eject, disconnect, deactivation and close.

Decoding is a pure function of the bytes, so a digest match gives the same
result as a fresh decode, whichever session or device the entry came from. Any
other writer changes the digest. This includes Sync publication, Storage
recovery, an interrupted-write restore and external programs. No writer has to
invalidate the entry explicitly, and stale helper data cannot be used or
published. Storage still re-hashes the helper before commit.

## Consequences

- After the first save of an Active iPod connection, later tag saves decode
  nothing and pack no unchanged fingerprint. On the 40,000-Track helper, the
  Host time before Storage work fell from about 14.7 seconds per save to about
  8.6 seconds when only the decode was reused, and then to about 1.3 seconds.
  If a commit fails, the old bytes stay on the device and the next load decodes
  them once.
- A reused form decodes to the same value as a fresh encode. For files that this
  build wrote, the payload is byte-identical to a fresh encode. A packed form
  written with another zlib build can differ in bytes but decodes to the same
  value, so it is kept as written.
- While an Active iPod is loaded, at most one decoded helper stays in memory:
  about 16 KB for each Track, or about 600 MiB for 40,000 Tracks. Of that,
  about 180 MiB is the kept stored forms. The entry is released with the Active
  iPod. Before this change, the memory was held only while each helper read ran.
- The full helper read, the JSON encode and the whole-file device write still
  happen on every save.
- An append-only change journal could also remove the whole-file device write.
  It was rejected for now: it needs a format change that older readers ignore,
  journal compaction and crash-recovery proofs. Reconsider it if measurements on
  the device show that the write is the main cost.
