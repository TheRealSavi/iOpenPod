"""Unresolved Episode references in the special Podcasts Playlist."""

from dataclasses import replace

import pytest
from tests.iPodDB.library.test_playlist_datasets import rows
from tests.iPodDB.library.test_podcast_row_order import (
    assert_numbering,
    numbering_source,
)

from iPodDB.iTunesDB.builder.build_iTunesDB import new_itunes_chunk
from iPodDB.iTunesDB.parser.parse_iTunesDB import parse_iTunesDB
from iPodDB.iTunesDB.shared.chunk_defs.mhip import DEFINITION as MHIP
from iPodDB.iTunesDB.shared.chunk_defs.mhip import MhipHeader
from iPodDB.iTunesDB.writer.write_iTunesDB import write_iTunesDB
from iPodDB.library import IPodLibrary, PlaylistEntry

UNRESOLVED = 23016


def dangling_source(datasets: tuple[int, ...] = (2, 3)) -> IPodLibrary:
    """Add one Episode row whose Track is absent, as left by older managers."""
    document = parse_iTunesDB(numbering_source("ordered").serialize().itunes)
    for kind in datasets:
        selection = rows(document, kind)[1]
        items = [s.chunk for s in selection.find_chunks(MhipHeader)]
        group = next((i.header.group_id for i in items if i.header.is_group), 0)
        document = document.replace_chunk(
            selection,
            replace(
                selection.chunk,
                children=(
                    *selection.chunk.children,
                    new_itunes_chunk(
                        MHIP,
                        MhipHeader(
                            track_id=UNRESOLVED,
                            group_id=900,
                            group_id_ref=group,
                            mhip_persistent_id=7000 + kind,
                        ),
                    ),
                ),
            ),
        )
    return IPodLibrary(write_iTunesDB(document))


def episode_tracks(data: bytes, kind: int) -> list[int]:
    return [
        s.chunk.header.track_id
        for s in rows(parse_iTunesDB(data), kind)[1].find_chunks(MhipHeader)
        if not s.chunk.header.is_group
    ]


@pytest.mark.parametrize("datasets", ((2, 3), (3,)))
def test_unchanged_draft_retains_unresolved_rows(datasets: tuple[int, ...]) -> None:
    source = dangling_source(datasets)
    original = source.serialize().itunes
    result = source.prepare(source.analyze(source.begin_draft()))
    assert result.prepared is not None, result.issues
    assert source.serialize().itunes == original


@pytest.mark.parametrize("datasets", ((2, 3), (3,)))
@pytest.mark.parametrize("change", ("repair", "append"))
def test_affected_podcasts_drop_only_unresolved_rows(
    datasets: tuple[int, ...], change: str
) -> None:
    source = dangling_source(datasets)
    original = source.serialize().itunes
    before = parse_iTunesDB(original)
    if change == "repair":
        draft = source.begin_draft(repair_podcast_links=True)
    else:
        playlist = source.snapshot.playlists[0]
        draft = source.begin_draft(
            replace(
                source.snapshot,
                playlists=(
                    replace(
                        playlist,
                        entries=(*playlist.entries, PlaylistEntry("new", 2)),
                    ),
                ),
            )
        )
    result = source.prepare(source.analyze(draft))
    assert result.prepared is not None, result.issues
    data = result.prepared.itunes
    for kind in (2, 3):
        expected = [t for t in episode_tracks(original, kind) if t != UNRESOLVED]
        if change == "append":
            expected.append(2)
        assert sorted(episode_tracks(data, kind)) == sorted(expected)
    assert_numbering(parse_iTunesDB(data))
    retained = {
        s.chunk.header.mhip_persistent_id
        for s in parse_iTunesDB(data).find_chunks(MhipHeader)
    }
    assert {
        s.chunk.header.mhip_persistent_id
        for s in before.find_chunks(MhipHeader)
        if s.chunk.header.track_id != UNRESOLVED
    } <= retained
    assert not retained & {7002, 7003}
    warnings = [
        i for i in result.issues if i.code == "playlist.unresolved_entries_removed"
    ]
    assert warnings and all(i.severity.value == "warning" for i in warnings)
    assert source.serialize().itunes == original
    reopened = IPodLibrary(data)
    again = reopened.prepare(
        reopened.analyze(reopened.begin_draft(repair_podcast_links=True))
    )
    assert again.prepared and again.prepared.itunes == data
