# ADR-0301: Remove unresolved Episode rows from affected Podcasts

- Status: Proposed
- Date: 2026-12-22
- Amends: the unresolved-reference retention in ADR-0020 for the special
  Podcasts Playlist only

## Context

Issue #378 reports an iPod Classic 6G whose special Podcasts Playlist, in both
the grouped dataset 3 and the flat dataset 2, contains Episode rows for a Track
ID that no longer exists. Another manager probably left them. Every Sync that
touches podcasts fails with "An affected podcast group has unresolved Track
references", so the Library cannot be changed at all. The rows are hidden by
the browser, and the Podcasts Playlist is system managed, so the user cannot
remove them in iOpenPod.

Ordinary Playlists retain such rows when their membership is edited. That does
not work for grouped podcasts: reconciliation places each Episode under its
show group by the Track's Album, and an unresolved row has no Album. libgpod
drops playlist rows with unknown Track IDs when it reads a database and rebuilds
the grouped list on write, so Apple firmware and other managers already accept
the result.

## Decision

When a write affects the special Podcasts Playlist, Podcast reconciliation
removes Episode rows whose Track ID was absent from the source Library and is
absent from the desired Library. It removes them from the grouped row and from
its flat counterpart. Group rows and every other Episode row are kept with their
existing identities and metadata.

Each removal is reported as a `playlist.unresolved_entries_removed` warning that
names the missing Track IDs. A row that refers to a Track present in the source
but absent from the desired Library still fails, because that indicates an
inconsistent reconciliation rather than damaged source data.

Unchanged drafts and writes that do not affect the Podcasts Playlist keep the
rows and remain byte exact.

## Consequences

Libraries with this damage can Sync again, and the first affected write heals
them. The removed rows referred to no Track, so no playable content or Playlist
membership visible in the browser is lost. The warning keeps the change visible,
and the usual Backup Snapshot holds the original rows. If a new Track is later
allocated the same ID as an unresolved row, that row is not distinguished from
the new Track's rows; this matches the existing behavior for ordinary Playlists.
