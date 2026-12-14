# ADR-0314: Read covers from a snapshot during Library saves

- Status: Accepted
- Date: 2026-12-14
- Extends: ADR-0041
- Amends: ADR-0012 (request queue, cache clearing and retry behavior)

## Context

A Library save holds the Device Coordinator's state lock from validation through
staging, publication, flush and cleanup. Sync and tag saves both use it. Every
cover read took the same lock to read the Library Source, so covers that were not
already decoded stayed as placeholders until the save ended. The artwork display
times lookup took the lock on the GUI thread and could stall it.

ADR-0041 fixed the same problem for Backup capture. A save is different: it
writes. Storage publishes every device file through a private stage and
`os.replace`, or a verified move, and never writes an existing file in place. On
POSIX a reader that already opened the old iTHMB file keeps reading the old bytes.
On Windows, Storage opens reads without delete sharing. An open reader can then
make the replacement of that same file fail, and the save fails with recovery.

The artwork request queue accepted at most 32 keys. During a blocked save it
refused newer requests, which were usually the visible ones. The track table
repainted only cells whose artwork ID matched a result, so cells whose requests
were refused stayed as placeholders. A successful save also cleared every decoded
cover, even when it did not change artwork.

## Decision

While a Library save holds the state lock, it publishes one immutable **Artwork
Read Snapshot** of the Active iPod connection, Library Source, cover formats,
Connection Generation and ArtworkDB fingerprint. The snapshot names the iTHMB
files that the issued Storage Transaction writes or removes. It records the
Storage file identity (size, modification time, device and inode) of every other
iTHMB file that the Library Source references. Paths match without regard to
case, as on the iPod filesystem, because ArtworkDB and the transaction may spell
one file differently. The save withdraws the snapshot before it releases the lock.
A save that runs inside Active iPod selection publishes no snapshot, because its
connection is not yet the Active iPod that views show.

If the final transaction changes an Artwork path that the snapshot did not name,
the save withdraws the snapshot before execution. This guard does not wait for a
read that already holds the snapshot. Today the final transaction can add only the
Sync helper, so the guard is defensive and a test pins it.

If recording an identity fails, the save publishes no snapshot and cover reads
wait for the lock, as before. Cover reads and artwork display times take the
state lock only briefly. While
another thread holds it, they use the published snapshot instead of waiting. With
a snapshot, a cover read:

- never opens an iTHMB file that the transaction may replace or remove;
- uses the existing Filesystem Session and opens no new session;
- reads only when the file identity equals the recorded identity, before and
  after the range read.

Otherwise the read is a retry-later miss (`ArtworkDeferredError`). This includes
a missing file and a file that changes while it is read. A retry-later miss is not
a permanent miss. The artwork controller keeps it out of its unavailable set,
does not report a failure and does not queue the same key again at once. After a
short delay it asks views to paint those covers again. A finished save also
produces a new Active iPod or a released snapshot, so the next request succeeds.
Other long state-lock holders keep the previous behavior: reads wait for the lock.

The iTHMB byte cache has its own lock. The state lock is not needed to use it.

When the request queue is full, the controller drops the oldest request that has
not started, so the newest (visible) request can be queued. Running reads are
never cancelled. The track table repaints its whole viewport after any artwork
result or retry, as the album grid already does. This also covers cancelled and
failed saves.

A save counts in the Active iPod how often it replaced or removed files below
`iPod_Control/Artwork`. When the Active iPod changes but keeps the same Device
Candidate object, a known ArtworkDB fingerprint and that count, decoded covers
stay cached. Covers that failed during that save are requested again, because the
failure may have been transient. Any other change clears the caches, as before.

## Consequences

Covers that were never shown load during the long part of a tag save or Sync.
The exception is covers stored in iTHMB files that the save replaces. Those return
after the save. The single device writer (ADR-0076), the writer lease and the
staged publication are unchanged. A read never opens a file that the running
transaction replaces, so it cannot block that replacement on Windows. Cover reads
share device bandwidth with the save. The visible viewport bounds them. Where a
filesystem does not keep inode numbers stable, such as vfat on Linux, an unchanged
file can look changed; its covers are deferred and retried, never shown wrong.

Playback range reads and other long state-lock holders, such as selection, Sync
journal recovery and Sync content retention, still block cover reads. They need
separate decisions.
