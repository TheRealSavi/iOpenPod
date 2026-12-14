"""Scattered Track edits must project like a rebuild, with valid Qt signals."""

import random
from dataclasses import replace

import pytest
from PySide6.QtTest import QAbstractItemModelTester

from iOpenPod.app.models.album_list_model import AlbumListModel, AlbumSummary
from iOpenPod.app.models.collection_list_model import (
    CollectionKind,
    CollectionListModel,
)
from iOpenPod.app.models.track_table_model import TrackTableModel
from iPodDB.library import Track

_KINDS = (CollectionKind.ARTIST, CollectionKind.GENRE)


def _track(track_id: int, rng: random.Random) -> Track:
    return Track(
        track_id=track_id,
        title=f"Title {track_id}",
        artist=f"Artist {rng.randrange(12)}",
        album=f"Album {rng.randrange(30)}",
        length_ms=1000 + track_id,
        genre=f"Genre {rng.randrange(5)}",
        year=1990 + rng.randrange(20),
        artwork_id=rng.randrange(3),
    )


def _mutate(
    tracks: tuple[Track, ...], rng: random.Random, next_id: int
) -> tuple[tuple[Track, ...], int]:
    rows = list(tracks)
    for _ in range(rng.randrange(1, 12)):
        action = rng.choice(("edit", "edit", "edit", "insert", "remove"))
        if action == "insert" or not rows:
            rows.insert(rng.randrange(len(rows) + 1), _track(next_id, rng))
            next_id += 1
        elif action == "remove":
            rows.pop(rng.randrange(len(rows)))
        else:
            row = rng.randrange(len(rows))
            fresh = _track(rows[row].track_id, rng)
            rows[row] = replace(
                rows[row],
                artist=fresh.artist,
                album=fresh.album,
                genre=fresh.genre,
                year=fresh.year,
            )
    return tuple(rows), next_id


@pytest.mark.parametrize("seed", range(8))
def test_random_edits_match_a_full_rebuild(seed: int) -> None:
    rng = random.Random(seed)
    source = TrackTableModel()
    tracks = tuple(_track(i, rng) for i in range(150))
    source.replace_tracks(tracks)
    albums = AlbumListModel(source)
    collections = [CollectionListModel(source, kind) for kind in _KINDS]
    testers = [QAbstractItemModelTester(m) for m in (albums, *collections)]
    next_id = 1000
    for _ in range(25):
        tracks, next_id = _mutate(tracks, rng, next_id)
        source.replace_tracks(tracks)

        fresh_source = TrackTableModel()
        fresh_source.replace_tracks(tracks)
        assert albums._albums == AlbumListModel(fresh_source)._albums
        assert albums.rowCount() == len(albums._albums)
        for model, kind in zip(collections, _KINDS, strict=True):
            assert (
                model._collections
                == CollectionListModel(fresh_source, kind)._collections
            )
    del testers


def test_scattered_edits_project_each_model_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = TrackTableModel()
    rng = random.Random(1)
    tracks = tuple(_track(i, rng) for i in range(200))
    source.replace_tracks(tracks)
    albums = AlbumListModel(source)
    calls: list[None] = []
    original = albums._project

    def counted() -> tuple[AlbumSummary, ...]:
        calls.append(None)
        return original()

    monkeypatch.setattr(albums, "_project", counted)

    edited = list(tracks)
    for row in range(0, 200, 4):  # fifty separate dataChanged runs
        edited[row] = replace(edited[row], year=edited[row].year + 1)
    source.replace_tracks(tuple(edited))

    assert len(calls) == 1
