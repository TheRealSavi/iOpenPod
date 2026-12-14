"""Known retained-file edits preserve Sync associations transactionally."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from tests.iOpenPod.app.test_library_sync_helper import (
    _Fingerprinter,  # pyright: ignore[reportPrivateUsage]
    _library,  # pyright: ignore[reportPrivateUsage]
    _session,  # pyright: ignore[reportPrivateUsage]
    _write_media,  # pyright: ignore[reportPrivateUsage]
)

from iOpenPod.app import library_sync_helper as helper
from iOpenPod.app.library_sync_helper import (
    LIBRARY_SYNC_HELPER_PATH,
    IPodMediaScanner,
    LibrarySyncHelperError,
    SyncDetails,
    SyncedImage,
    SyncedTrack,
    publish_sync_helper,
)
from iOpenPod.app.library_sync_helper import (
    _LoadedHelper as LoadedHelper,  # pyright: ignore[reportPrivateUsage]
)
from iOpenPod.app.media.fingerprint_codec import (
    decode_fingerprint,
    encode_fingerprint,
)
from iOpenPod.app.playlist_sync import PlaylistAssociation
from iPodDB.library import Playlist
from storage import (
    DevicePath,
    FileContent,
    FilePreconditionError,
    RecoverableWriteError,
    StorageTransaction,
    TransactionProgress,
    TransactionRecovery,
    TransactionState,
    TransactionWrite,
)


@pytest.mark.parametrize("acoustic", ["1,2,3", ""])
def test_retag_transaction_preserves_every_sync_detail(
    tmp_path: Path, acoustic: str
) -> None:
    root, session = _session(tmp_path)
    _write_media(root)
    library = _library()
    track = library.tracks[0]
    path = DevicePath(track.metadata.location)
    details = SyncDetails(
        "2026-10-01",
        "Videos/episode.mkv",
        123,
        456,
        "mkv",
        "m4v",
        True,
        host_artwork_sha256="a" * 64,
        host_tag_sha256="b" * 64,
        stream_selection_sha256="c" * 64,
    )
    payload = b"audio-with-new-cover"
    with session:
        initial = publish_sync_helper(
            session,
            library,
            None,
            (SyncedTrack(path, acoustic, details),),
            library_sha256="a" * 64,
        )
        transaction = StorageTransaction(
            (
                TransactionWrite(
                    path,
                    payload,
                    FileContent(len(payload), hashlib.sha256(payload).hexdigest()),
                    session.fingerprint(path),
                ),
            )
        )
        updated_library = replace(
            library, tracks=(replace(track, title="Device edit", artwork_id=99),)
        )
        augmented = helper.retain_retagged_sync_details(
            session,
            transaction,
            library,
            updated_library,
            (track.track_id,),
            library_sha256="b" * 64,
        )
        assert len(augmented.writes) == 2
        assert augmented.writes[-1].path == LIBRARY_SYNC_HELPER_PATH
        assert augmented.writes[-1].expected == initial.helper_revision
        assert augmented.writes[0].modified_ns is not None
        committed = session.execute_transaction(augmented)
        fingerprinter = _Fingerprinter()
        fingerprinter.values = []
        scanned = IPodMediaScanner(fingerprinter).scan(
            session,
            updated_library,
            library_sha256="b" * 64,
            persist=False,
            checkpoint=lambda: None,
        )
        assert not fingerprinter.calls
        record = scanned.tracks[0]
        assert record.sync == initial.tracks[0].sync
        assert record.acoustic_fingerprint == acoustic
        assert record.size_bytes == len(payload)
        assert session.modified_time_matches(
            record.modified_ns, session.stat(path).modified_ns
        )
        session.restore_transaction(committed.recovery)
        assert session.read(path) == b"audio-one"
        restored = helper._load_helper(session)[0]  # pyright: ignore[reportPrivateUsage]
        assert restored.tracks == initial.tracks


@pytest.mark.parametrize("invalid", ["facts", "identity", "path", "unknown"])
def test_retag_never_claims_stale_or_unrelated_evidence(
    tmp_path: Path, invalid: str
) -> None:
    root, session = _session(tmp_path)
    _write_media(root)
    library = _library()
    track = library.tracks[0]
    path = DevicePath(track.metadata.location)
    details = SyncDetails("2026-10-01", "song.flac", 123, 456, "flac", "mp3", True)
    with session:
        publish_sync_helper(
            session,
            library,
            None,
            (SyncedTrack(path, "1,2,3", details),),
            library_sha256="a" * 64,
        )
        if invalid == "facts":
            (root / str(path)).write_bytes(b"external changed media")
        elif invalid == "identity":
            assert track.ipod is not None
            track = replace(track, ipod=replace(track.ipod, db_track_id=99))
        updated = (
            replace(
                track, metadata=replace(track.metadata, location="iPod_Control/new")
            )
            if invalid == "path"
            else track
        )
        transaction = StorageTransaction(
            (
                TransactionWrite(
                    path,
                    b"new",
                    FileContent(3, hashlib.sha256(b"new").hexdigest()),
                    session.fingerprint(path),
                ),
            )
        )
        assert (
            helper.retain_retagged_sync_details(
                session,
                transaction,
                replace(library, tracks=(track,)),
                replace(library, tracks=(updated,)),
                () if invalid == "unknown" else (track.track_id,),
                library_sha256="b" * 64,
            )
            is transaction
        )


def test_invalid_helper_blocks_retag_and_remains_untouched(tmp_path: Path) -> None:
    root, session = _session(tmp_path)
    _write_media(root)
    library = _library()
    path = DevicePath(library.tracks[0].metadata.location)
    with session:
        session.atomic_write(LIBRARY_SYNC_HELPER_PATH, b"invalid", create_parents=True)
        transaction = StorageTransaction(
            (
                TransactionWrite(
                    path,
                    b"new",
                    FileContent(3, hashlib.sha256(b"new").hexdigest()),
                    session.fingerprint(path),
                ),
            )
        )
        with pytest.raises(LibrarySyncHelperError, match="invalid"):
            helper.retain_retagged_sync_details(
                session, transaction, library, library, (7,), library_sha256="b" * 64
            )
        assert session.read(LIBRARY_SYNC_HELPER_PATH) == b"invalid"
        assert session.read(path) == b"audio-one"


def test_missing_helper_does_not_create_sync_history(tmp_path: Path) -> None:
    root, session = _session(tmp_path)
    _write_media(root)
    library = _library()
    path = DevicePath(library.tracks[0].metadata.location)
    with session:
        transaction = StorageTransaction(
            (
                TransactionWrite(
                    path,
                    b"new",
                    FileContent(3, hashlib.sha256(b"new").hexdigest()),
                    session.fingerprint(path),
                ),
            )
        )
        assert (
            helper.retain_retagged_sync_details(
                session, transaction, library, library, (7,), library_sha256="b" * 64
            )
            is transaction
        )
        session.execute_transaction(transaction)
        assert not session.exists(LIBRARY_SYNC_HELPER_PATH)
        assert session.read(path) == b"new"


@pytest.mark.parametrize("failure", ["revision", "media", "helper"])
def test_retag_helper_is_guarded_and_recovers_with_media(
    tmp_path: Path, failure: str
) -> None:
    root, session = _session(tmp_path)
    _write_media(root)
    library = _library()
    path = DevicePath(library.tracks[0].metadata.location)
    details = SyncDetails("2026-10-01", "song.flac", 123, 456, "flac", "mp3", True)
    with session:
        publish_sync_helper(
            session,
            library,
            None,
            (SyncedTrack(path, "1,2,3", details),),
            library_sha256="a" * 64,
        )
        original_helper = session.read(LIBRARY_SYNC_HELPER_PATH)
        transaction = helper.retain_retagged_sync_details(
            session,
            StorageTransaction(
                (
                    TransactionWrite(
                        path,
                        b"new",
                        FileContent(3, hashlib.sha256(b"new").hexdigest()),
                        session.fingerprint(path),
                    ),
                )
            ),
            library,
            library,
            (7,),
            library_sha256="b" * 64,
        )
        if failure == "revision":
            session.atomic_write(
                LIBRARY_SYNC_HELPER_PATH,
                b"external helper",
                expected=session.fingerprint(LIBRARY_SYNC_HELPER_PATH),
            )
            with pytest.raises(FilePreconditionError):
                session.execute_transaction(transaction)
            assert session.read(path) == b"audio-one"
            assert session.read(LIBRARY_SYNC_HELPER_PATH) == b"external helper"
        else:

            def interrupt(event: TransactionProgress) -> None:
                if event.state is TransactionState.PUBLISHING and event.completed == (
                    1 if failure == "media" else 2
                ):
                    raise OSError("interrupted during retained media publication")

            with pytest.raises(RecoverableWriteError) as caught:
                session.execute_transaction(transaction, progress=interrupt)
            assert (session.read(LIBRARY_SYNC_HELPER_PATH) == original_helper) is (
                failure == "media"
            )
            recovery = session.inspect_transaction(
                DevicePath(caught.value.recovery_path)
            )
            session.restore_transaction(recovery)
            assert session.read(path) == b"audio-one"
            assert session.read(LIBRARY_SYNC_HELPER_PATH) == original_helper


def test_repeated_retag_saves_reuse_the_decoded_helper_until_another_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helper.release_decoded_sync_helper()
    root, session = _session(tmp_path)
    _write_media(root)
    library = replace(_library(), playlists=(Playlist(10, "A"),))
    track = library.tracks[0]
    path = DevicePath(track.metadata.location)
    details = SyncDetails(
        "2026-10-01",
        "song.flac",
        123,
        456,
        "flac",
        "mp3",
        True,
        host_rating=60,
        ipod_rating=80,
    )
    image_path = DevicePath("Photos/Full Resolution/2026/09/image.jpg")
    image_details = SyncDetails("2026-10-01", "photo.jpg", 11, 456, "jpg", "jpg", False)
    decode = helper._decode_helper  # pyright: ignore[reportPrivateUsage]
    decoded: list[bytes] = []

    def counting_decode(payload: bytes) -> LoadedHelper:
        decoded.append(payload)
        return decode(payload)

    monkeypatch.setattr(helper, "_decode_helper", counting_decode)
    encode = encode_fingerprint
    encoded: list[str] = []

    def counting_encode(value: str) -> str:
        encoded.append(value)
        return encode(value)

    monkeypatch.setattr(helper, "encode_fingerprint", counting_encode)

    def load() -> LoadedHelper:
        return helper._load_helper(session)[0]  # pyright: ignore[reportPrivateUsage]

    def retag(content: bytes) -> TransactionRecovery:
        transaction = helper.retain_retagged_sync_details(
            session,
            StorageTransaction(
                (
                    TransactionWrite(
                        path,
                        content,
                        FileContent(len(content), hashlib.sha256(content).hexdigest()),
                        session.fingerprint(path),
                    ),
                )
            ),
            library,
            library,
            (track.track_id,),
            library_sha256="b" * 64,
        )
        assert transaction.writes[-1].path == LIBRARY_SYNC_HELPER_PATH
        return session.execute_transaction(transaction).recovery

    with session:
        publish_sync_helper(
            session,
            library,
            None,
            (SyncedTrack(path, "1,2,3", details),),
            (
                SyncedImage(
                    image_path,
                    hashlib.sha256(b"image-bytes").hexdigest(),
                    image_details,
                ),
            ),
            library_sha256="a" * 64,
            playlists=(PlaylistAssociation(100, 10),),
        )
        retag(b"first")
        assert len(decoded) == 1
        encoded.clear()
        recovery = retag(b"second")
        cached = load()
        assert len(decoded) == 1
        assert encoded == []
        on_disk = session.read(LIBRARY_SYNC_HELPER_PATH)
        memo = helper._decoded_helper  # pyright: ignore[reportPrivateUsage]
        assert memo == (hashlib.sha256(on_disk).hexdigest(), decode(on_disk))
        assert memo[1].images and memo[1].playlists
        helper.release_decoded_sync_helper()
        assert load() == cached
        assert len(decoded) == 2
        sync = cached.tracks[0].sync
        assert sync is not None
        assert (sync.host_rating, sync.ipod_rating) == (60, 80)

        # Recovery rewrites the helper outside this module: its digest differs.
        decoded.clear()
        session.restore_transaction(recovery)
        assert helper._decoded_helper is not None  # pyright: ignore[reportPrivateUsage]
        restored = load()
        assert decoded == [session.read(LIBRARY_SYNC_HELPER_PATH)]
        assert restored.tracks[0].size_bytes == len(b"first")
        assert load() == restored
        assert len(decoded) == 1

        # Sync publication reuses the stored forms as well.
        encoded.clear()
        publish_sync_helper(session, library, None, (), library_sha256="c" * 64)
        republished = json.loads(session.read(LIBRARY_SYNC_HELPER_PATH))
        assert republished["library_sha256"] == "c" * 64
        assert len(republished["tracks"]) == 1
        assert encoded == []


def test_retag_of_inline_rating_helper_reloads_what_it_published(
    tmp_path: Path,
) -> None:
    root, session = _session(tmp_path)
    _write_media(root)
    library = _library()
    track = library.tracks[0]
    path = DevicePath(track.metadata.location)
    assert track.ipod is not None
    with session:
        record = helper.IPodTrackFingerprint(
            track.ipod.db_track_id,
            track.track_id,
            path,
            session.stat(path).size,
            session.stat(path).modified_ns,
            "1,2,3",
            SyncDetails(
                "2026-10-01",
                "song.flac",
                123,
                456,
                "flac",
                "mp3",
                True,
                host_rating=60,
                ipod_rating=80,
            ),
        )
        legacy = helper._encode_helper(  # pyright: ignore[reportPrivateUsage]
            (record,),
            (),
            "a" * 64,
            updated_at="2026-10-01T00:00:00+00:00",
            include_inline_ratings=True,
        )
        session.atomic_write(LIBRARY_SYNC_HELPER_PATH, legacy, create_parents=True)
        transaction = helper.retain_retagged_sync_details(
            session,
            StorageTransaction(
                (
                    TransactionWrite(
                        path,
                        b"new",
                        FileContent(3, hashlib.sha256(b"new").hexdigest()),
                        session.fingerprint(path),
                    ),
                )
            ),
            library,
            library,
            (track.track_id,),
            library_sha256="b" * 64,
        )
        session.execute_transaction(transaction)
        reloaded = helper._load_helper(session)  # pyright: ignore[reportPrivateUsage]
        helper.release_decoded_sync_helper()
        assert reloaded == helper._load_helper(session)  # pyright: ignore[reportPrivateUsage]
        assert reloaded[0].inline_ratings


def test_helper_encoder_rejects_an_invalid_library_fingerprint() -> None:
    with pytest.raises(ValueError, match="Library fingerprint"):
        helper._encode_helper((), (), "A" * 64, updated_at="2026-10-01")  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    ("source", "value", "stored"),
    [
        ("older_version", ",".join(str(4_000_000_000 + n) for n in range(500)), None),
        ("non_canonical_text", "1,2,3", "001,2,3"),
    ],
)
def test_retag_encodes_fingerprints_it_cannot_reuse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    value: str,
    stored: str | None,
) -> None:
    root, session = _session(tmp_path)
    _write_media(root)
    library = _library()
    track = library.tracks[0]
    path = DevicePath(track.metadata.location)
    assert track.ipod is not None
    with session:
        record = helper.IPodTrackFingerprint(
            track.ipod.db_track_id,
            track.track_id,
            path,
            session.stat(path).size,
            session.stat(path).modified_ns,
            value,
            SyncDetails("2026-10-01", "song.flac", 123, 456, "flac", "mp3", True),
        )
        document = json.loads(
            helper._encode_helper(  # pyright: ignore[reportPrivateUsage]
                (record,), (), "a" * 64, updated_at="2026-10-01T00:00:00+00:00"
            )
        )
        if source == "older_version":
            document["version"] = 6
            del document["playlists"]
        else:
            document["tracks"][0]["acoustic_fingerprint"] = stored
        records = {
            key: document[key]
            for key in ("tracks", "images", "playlists")
            if key in document
        }
        canonical = helper._canonical_json  # pyright: ignore[reportPrivateUsage]
        document["catalog_sha256"] = hashlib.sha256(canonical(records)).hexdigest()
        session.atomic_write(
            LIBRARY_SYNC_HELPER_PATH, canonical(document), create_parents=True
        )
        calls: list[str] = []

        def counting_encode(raw: str) -> str:
            calls.append(raw)
            return encode_fingerprint(raw)

        monkeypatch.setattr(helper, "encode_fingerprint", counting_encode)
        transaction = helper.retain_retagged_sync_details(
            session,
            StorageTransaction(
                (
                    TransactionWrite(
                        path,
                        b"new",
                        FileContent(3, hashlib.sha256(b"new").hexdigest()),
                        session.fingerprint(path),
                    ),
                )
            ),
            library,
            library,
            (track.track_id,),
            library_sha256="b" * 64,
        )
        session.execute_transaction(transaction)
        assert calls == [value]
        on_disk = session.read(LIBRARY_SYNC_HELPER_PATH)
        written = json.loads(on_disk)["tracks"][0]["acoustic_fingerprint"]
        assert decode_fingerprint(written) == value
        decode = helper._decode_helper  # pyright: ignore[reportPrivateUsage]
        assert helper._decoded_helper == (  # pyright: ignore[reportPrivateUsage]
            hashlib.sha256(on_disk).hexdigest(),
            decode(on_disk),
        )
