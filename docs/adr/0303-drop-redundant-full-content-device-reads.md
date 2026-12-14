# ADR-0303: Drop redundant full-content device reads

- Status: Accepted
- Date: 2026-12-13
- Amends: ADR-0181 (read budgets and the deletion check) and ADR-0167

## Context

ADR-0181 left each replaced or removed original with three full device reads during
Host transaction execution: the recovery copy, the prepublication precondition, and
a hash immediately before deletion. Library review added a fourth read through
`validate_transaction`, and capture a fifth. The last two execution reads repeat
the recovery copy's hash of the same bytes, with no write by the transaction between
them. All originals are copied before PREPARED, so for a large batch that interval
is minutes, not seconds.
On USB 2.0 iPods at 15 to 22 MB/s, every pass over 5 GB of removed media costs
about four minutes.

An artwork shard that a save does not change was also hashed four times: at capture,
at review, at the prepublication check, and at final verification. That contradicts
the Library writing guide, which says that a full shard can be retained without
reading its bytes. Adds-only transactions also hashed every incoming Host file
before the first device write, although the copy hashes it again before replacing
the target.

## Decision

Storage distinguishes content verification from identity verification. A file
identity is the size, nanosecond modification time, device, and inode from `fstat`.

1. Host transaction deletion compares only identity, immediately before unlinking.
   `_delete_unrecoverably` checks the open handle and then the named entry. The
   expected identity is the one that the prepublication check matched. Restoration
   still hashes each target before it deletes it, because its observation can be
   much older.
2. After PREPARED, each captured original is checked by identity. Its recovery copy
   hashed the complete source and matched the reviewed fingerprint, including
   identity, earlier in the same execution. `_material` then verifies the Host
   copy. Dependencies that were not copied keep a full content check.
3. `validate_transaction(plan, verify_content=False)` compares identities only. The
   Library review uses it after capture. Review never authorizes destruction:
   execution verifies the content of every original through its recovery copy and
   every ordinary dependency after PREPARED.
4. `FilePrecondition(identity_only=True)` marks an unchanged file that the caller
   hashed earlier in the same Filesystem Session. Validation, the prepublication
   check, and final verification compare its identity. The journal still records
   its content. Recovery inspection, restoration, and unconfirmed-durability
   finalization still read it in full, so recovery semantics are unchanged.
   Recovery observations returned by execution clear the flag. Library capture marks
   the artwork shards that it inventories but does not capture. Storage does not
   enforce the same-session rule: identities can survive reconnection. The
   application enforces it, because deactivating an Active iPod discards its
   prepared write (`_discard_prepared_write`).
5. A Host transaction without originals does not hash its incoming Host files
   before publication. Nothing is destroyed before a copy. Each copy hashes the
   stream it writes and compares it with the planned content before atomic
   replacement. A mismatch raises before COMMITTED, leaves a PUBLISHING journal,
   and restoration removes the files already published. A transaction with
   originals keeps the pre-pass, because it reclaims originals before copying.
   Consequence: a corrupt or vanished Host input, for example an external music
   drive unplugged during Sync, now fails after a partial publication and goes
   through recovery. Before, it failed cleanly before the first device write.

The final readback of ADR-0182, file `fsync` before rename, journals, flushes,
capacity checks, and connection invalidation are unchanged.

## Safety argument

ADR-0181 requires that each destructive deletion checks its immediate target and
that a long batch cannot reuse an earlier observation as deletion authority. An
identity check immediately before `unlink` meets that rule. ADR-0181 did not require
a new content hash. Before any deletion, the bytes are on the Host, hashed against
the reviewed fingerprint, and verified again after PREPARED. Restoration can always
reproduce the reviewed original.

Ordinary writes change the modification time once its granularity slot has passed,
so identity checks detect them. A rename over the file changes the inode. ADR-0128
already relies on identity for permanent Track media deletion.

## Limits

An edit that keeps size, modification time, device, and inode is not detected:

- For a copied original, the window runs from its recovery copy to its deletion.
  For an identity-only shard, it runs from capture to commit. For large batches
  these windows are minutes long.
- FAT (macOS msdosfs) stores modification time in 2-second units. A same-size
  rewrite in the same slot keeps the identity without any metadata change. HFS+
  has 1-second units.
- On msdosfs the inode follows the file's first cluster. It survives an in-place
  rewrite, a truncating rewrite, and unlink plus recreate. Only a rename over the
  file changed it in tests. Detection of those edits depends on the modification
  time alone. A program that restores the old time, as some tag editors can, is
  not detected.
- Device and inode numbers survived detach and reattach of a FAT image on macOS.
  Only the application's discard of prepared writes keeps an old identity from
  being reused in a new session.

Worst case: an outside edit that keeps size, modification time, and inode is lost
for a file that the transaction replaces or removes. The reviewed original stays
recoverable from its verified Host copy. For an identity-only shard, the committed
ArtworkDB can refer to changed bytes. Unconfirmed-durability finalization and
restoration still read that shard in full, so they then refuse to proceed and keep
the recovery material until the user resolves it. Tests show these limits.

`st_ctime_ns` is not added to the identity. On msdosfs it equals the modification
time, on Windows it is the creation time, and fingerprints and journals do not
record it. It would help only on HFS+ and APFS.

The capture read of an untouched shard remains. The iPodDB inventory
(`FileDependency`) and the journal require its SHA-256. Removing that read would
need a content-free inventory entry and a journal dependency that records only an
identity. Recovery after reconnection would then accept any edit that keeps that
identity, which weakens the restoration check for unchanged dependencies. It is not
adopted.

## Measured read budgets

Full content passes per object in virtual-Volume tests, counted by spying on
`read_and_fingerprint`, `copy_to_host`, and Host input verification. These replace
the matching rows of ADR-0181.

| Object | Before | After |
| --- | ---: | ---: |
| Original replaced or removed, Storage execution (copy, precondition, delete) | 3 | 1 |
| Original rewritten by a Library save, capture to commit, excluding output readback | 5 | 2 |
| Untouched artwork shard, Library save from capture to commit | 4 | 1 |
| Library database precondition at review | 1 | 0 |
| Unchanged ordinary transaction dependency during execution | 2 | 2 |
| Incoming Host source in an adds-only transaction before copying | 1 | 0 |
| Incoming Host source when originals are reclaimed | 1 | 1 |
| Published file readback before commit (ADR-0182) | 1 | 1 |

## Validation

Tests count the reads above. Mutation tests cover:

- an identity change after the prepublication check, which deletion rejects;
- an identity-preserving edit of a captured original at PREPARED and before
  deletion, which commits as the documented limit;
- identity changes of an identity-only dependency at PREPARED and after publication,
  which block commit;
- a review identity check that rejects a changed modification time;
- a corrupted staged input in an adds-only transaction, rejected before COMMITTED
  and restored;
- deleted identity-only dependencies at PREPARED and after publication, and a
  deleted file at review;
- a removed original with a new modification time at PREPARED, and a rename over
  an original with restored time before deletion;
- device-backed recovery observations that clear `identity_only`, so restoration
  refuses an identity-preserving dependency edit before any device write.

Each identity guard (prepublication, deletion, final dependency check, missing
file) fails at least two tests when it is mutated away.

Existing mutation tests still cover content-preserving identity edits of
dependencies, Host inputs, and recovery copies. No physical-device timing is claimed.
