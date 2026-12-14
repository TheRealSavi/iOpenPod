"""Cover reads continue while a Library save holds the state lock (ADR-0314)."""

import hashlib
import os
import shutil
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from tests.iOpenPod.app.services.test_library_resources import (
    Device,
    build_device,
    cover_snapshot,
)
from tests.iPodDB.sidecars.test_sidecar_readers import counts

from iOpenPod.app.library_sync_helper import retain_retagged_sync_details
from iOpenPod.app.library_write import LibrarySaveResult, WriteProgress
from iOpenPod.app.models.artwork import ArtworkDeferredError, ArtworkRequest
from iOpenPod.app.services import device_coordinator
from iOpenPod.app.services.device_coordinator import DeviceCoordinator
from iPodDB.library import ArtworkRead, CoverFormat, IPodLibrary
from storage import (
    ConcurrentModificationError,
    DevicePath,
    FileContent,
    FileIdentity,
    FileRangeSnapshot,
    FilesystemSession,
    StorageOperationError,
    StorageTransaction,
    TransactionWrite,
)


@pytest.fixture
def device(tmp_path: Path) -> Iterator[Device]:
    fixture = build_device(tmp_path)
    try:
        yield fixture
    finally:
        fixture.coordinator.close()


def _cover_id(device: Device) -> int:
    return next(t.artwork_id for t in device.active.library.tracks if t.artwork_id)


def _ithmb(device: Device) -> Path:
    return next((device.root / "iPod_Control/Artwork").glob("*.ithmb"))


def _load(device: Device, artwork_id: int) -> object:
    """Return the cover, None, or the retry-later miss."""

    try:
        return device.coordinator.load_artwork(ArtworkRequest(artwork_id, 64))
    except ArtworkDeferredError as error:
        return error


def _ithmb_reads(
    monkeypatch: pytest.MonkeyPatch,
    reader: Callable[[FileRangeSnapshot], FileRangeSnapshot],
) -> None:
    """Route iTHMB range reads through ``reader`` after the real read."""

    original = FilesystemSession.read_range_snapshot

    def read(
        session: FilesystemSession, path: DevicePath, *, offset: int, length: int
    ) -> FileRangeSnapshot:
        result = original(session, path, offset=offset, length=length)
        return reader(result) if path.name.endswith(".ithmb") else result

    monkeypatch.setattr(FilesystemSession, "read_range_snapshot", read)


def _during_paused_save[T](
    device: Device,
    *,
    cover: bool,
    action: Callable[[], T],
    pause_on: Callable[[WriteProgress], bool] = lambda _event: True,
) -> tuple[T, LibrarySaveResult]:
    """Run ``action`` on another thread while the save waits inside its lock."""

    library = device.active.library
    desired = (
        cover_snapshot(device)
        if cover
        else replace(
            library,
            tracks=tuple(replace(t, title=t.title + " (edit)") for t in library.tracks),
        )
    )
    review = device.prepare(desired, cover=cover)
    assert review.result.prepared is not None, review.result.issues
    entered, release = Event(), Event()

    def progress(event: WriteProgress) -> None:
        if not entered.is_set() and pause_on(event):
            entered.set()
            release.wait(timeout=10)

    with ThreadPoolExecutor(2) as pool:
        save = pool.submit(
            device.coordinator.save_library, review, device.active, progress, Event()
        )
        try:
            assert entered.wait(timeout=10)
            # The save is paused inside its state lock until the action ends.
            outcome = pool.submit(action).result(timeout=5)
            assert not save.done()
        finally:
            release.set()
        return outcome, save.result(timeout=30)


def test_covers_load_while_a_save_holds_the_write_path(device: Device) -> None:
    artwork_id = _cover_id(device)
    before = device.active

    def read() -> tuple[object, tuple[int, ...]]:
        image = device.coordinator.load_artwork(ArtworkRequest(artwork_id, 64))
        return image, device.coordinator.artwork_display_times(artwork_id)

    (image, times), saved = _during_paused_save(device, cover=False, action=read)

    assert image is not None
    assert times == device.coordinator.artwork_display_times(artwork_id)
    assert saved.active is not None, saved.issues
    assert device.coordinator._save_artwork_snapshot is None  # pyright: ignore[reportPrivateUsage]
    # A tag save keeps the artwork source, so decoded covers may stay cached.
    assert saved.active.artwork_files_revision == before.artwork_files_revision
    assert (
        saved.active.artwork_database_fingerprint == before.artwork_database_fingerprint
    )


def test_changed_ithmb_identity_is_a_retry_later_miss(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    artwork_id = _cover_id(device)
    ithmb = _ithmb(device)
    ranges: list[str] = []
    original = FilesystemSession.read_range_snapshot

    def record(
        session: FilesystemSession, path: DevicePath, *, offset: int, length: int
    ) -> FileRangeSnapshot:
        ranges.append(path.name)
        return original(session, path, offset=offset, length=length)

    monkeypatch.setattr(FilesystemSession, "read_range_snapshot", record)

    def replace_then_read() -> object:
        # Same bytes, new inode: the artwork snapshot no longer describes it.
        copy = ithmb.with_suffix(".copy")
        shutil.copyfile(ithmb, copy)
        os.replace(copy, ithmb)
        try:
            return device.coordinator.load_artwork(ArtworkRequest(artwork_id, 64))
        except ArtworkDeferredError as error:
            return error

    outcome, _saved = _during_paused_save(device, cover=False, action=replace_then_read)

    assert isinstance(outcome, ArtworkDeferredError)
    # The changed file is never read with the snapshot's offsets.
    assert ithmb.name not in ranges
    # Once the save ends, the ordinary path reads the file again.
    assert device.coordinator.load_artwork(ArtworkRequest(artwork_id, 64)) is not None


def test_missing_ithmb_during_a_save_is_a_retry_later_miss(device: Device) -> None:
    artwork_id = _cover_id(device)
    ithmb = _ithmb(device)
    retained = ithmb.read_bytes()

    def remove_then_read() -> object:
        ithmb.unlink()
        try:
            return device.coordinator.load_artwork(ArtworkRequest(artwork_id, 64))
        except ArtworkDeferredError as error:
            return error
        finally:
            ithmb.write_bytes(retained)

    outcome, _saved = _during_paused_save(device, cover=False, action=remove_then_read)

    assert isinstance(outcome, ArtworkDeferredError)


def test_ithmb_files_the_save_replaces_are_never_opened(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    artwork_id = _cover_id(device)
    opened: list[str] = []
    original = FilesystemSession.file_identity

    def record(session: FilesystemSession, path: DevicePath) -> FileIdentity:
        opened.append(path.name)
        return original(session, path)

    def read() -> tuple[object, tuple[str, ...]]:
        monkeypatch.setattr(FilesystemSession, "file_identity", record)
        try:
            outcome: object = device.coordinator.load_artwork(
                ArtworkRequest(artwork_id, 64)
            )
        except ArtworkDeferredError as error:
            outcome = error
        return outcome, tuple(opened)

    (outcome, during), saved = _during_paused_save(device, cover=True, action=read)

    assert isinstance(outcome, ArtworkDeferredError)
    assert during == ()
    assert saved.active is not None, saved.issues
    assert saved.active.artwork_files_revision == 1


def test_artwork_writes_added_after_the_snapshot_withdraw_it(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = retain_retagged_sync_details
    data = b"later artwork write"

    def add_artwork_write(*args: object, **kwargs: object) -> StorageTransaction:
        transaction = original(*args, **kwargs)  # type: ignore[arg-type]
        write = TransactionWrite(
            DevicePath("iPod_Control/Artwork/F9999_1.ithmb"),
            data,
            FileContent(len(data), hashlib.sha256(data).hexdigest()),
        )
        return replace(transaction, writes=(*transaction.writes, write))

    monkeypatch.setattr(
        device_coordinator, "retain_retagged_sync_details", add_artwork_write
    )

    published, saved = _during_paused_save(
        device,
        cover=False,
        action=lambda: device.coordinator._save_artwork_snapshot,  # pyright: ignore[reportPrivateUsage]
        pause_on=lambda event: event.phase.startswith("save.storage."),
    )

    # Cover reads wait for the state lock instead of racing that write.
    assert published is None
    assert saved.active is not None, saved.issues


def test_a_file_that_changes_during_the_read_is_a_retry_later_miss(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    artwork_id = _cover_id(device)

    def changed(result: FileRangeSnapshot) -> FileRangeSnapshot:
        identity = replace(result.identity, inode=result.identity.inode + 1)
        return replace(result, identity=identity)

    def read() -> object:
        _ithmb_reads(monkeypatch, changed)
        return _load(device, artwork_id)

    outcome, _saved = _during_paused_save(device, cover=False, action=read)

    assert isinstance(outcome, ArtworkDeferredError)


def test_a_concurrent_modification_during_a_save_is_a_retry_later_miss(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    artwork_id = _cover_id(device)

    def interrupted(_result: FileRangeSnapshot) -> FileRangeSnapshot:
        raise ConcurrentModificationError("Device file changed while it was read")

    def read() -> object:
        _ithmb_reads(monkeypatch, interrupted)
        return _load(device, artwork_id)

    outcome, _saved = _during_paused_save(device, cover=False, action=read)

    assert isinstance(outcome, ArtworkDeferredError)


def test_a_cover_read_by_a_replaced_active_ipod_is_discarded(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    artwork_id = _cover_id(device)

    def deactivate(result: FileRangeSnapshot) -> FileRangeSnapshot:
        device.coordinator.deactivate()
        return result

    _ithmb_reads(monkeypatch, deactivate)

    assert _load(device, artwork_id) is None


def test_failed_identity_capture_makes_cover_reads_wait(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = FilesystemSession.file_identity

    def unreadable(session: FilesystemSession, path: DevicePath) -> FileIdentity:
        if path.name.endswith(".ithmb"):
            raise StorageOperationError(f"Could not inspect device file {path}")
        return original(session, path)

    monkeypatch.setattr(FilesystemSession, "file_identity", unreadable)

    published, saved = _during_paused_save(
        device,
        cover=False,
        action=lambda: device.coordinator._save_artwork_snapshot,  # pyright: ignore[reportPrivateUsage]
    )

    assert published is None
    assert saved.active is not None, saved.issues


def test_replaced_files_match_artworkdb_references_in_any_case(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ArtworkDB may spell a file in a different case than the transaction does."""

    artwork_id = _cover_id(device)
    file_paths = IPodLibrary.artwork_file_paths
    artwork_read = IPodLibrary.artwork_read

    def respell(name: str) -> str:
        directory, _, leaf = name.rpartition("/")
        return f"{directory}/{leaf.swapcase()}"

    def paths(library: IPodLibrary) -> tuple[str, ...]:
        return tuple(respell(name) for name in file_paths(library))

    def read_plan(
        library: IPodLibrary,
        identity: int,
        formats: tuple[CoverFormat, ...],
        target_px: int,
        *,
        display_time_ms: int | None = None,
    ) -> ArtworkRead | None:
        read = artwork_read(
            library, identity, formats, target_px, display_time_ms=display_time_ms
        )
        return (
            None
            if read is None
            else replace(read, relative_path=respell(read.relative_path))
        )

    monkeypatch.setattr(IPodLibrary, "artwork_file_paths", paths)
    monkeypatch.setattr(IPodLibrary, "artwork_read", read_plan)
    opened: list[str] = []
    original = FilesystemSession.file_identity

    def record(session: FilesystemSession, path: DevicePath) -> FileIdentity:
        opened.append(path.name)
        return original(session, path)

    def read() -> tuple[object, tuple[str, ...]]:
        monkeypatch.setattr(FilesystemSession, "file_identity", record)
        return _load(device, artwork_id), tuple(opened)

    (outcome, during), _saved = _during_paused_save(device, cover=True, action=read)

    assert isinstance(outcome, ArtworkDeferredError)
    assert during == ()


def test_a_save_inside_device_selection_publishes_no_snapshot(
    device: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The selected connection is not the Active iPod that views still show."""

    published: list[object] = []
    original = DeviceCoordinator._save_library_locked  # pyright: ignore[reportPrivateUsage]

    def record(
        coordinator: DeviceCoordinator, *args: object, **kwargs: object
    ) -> LibrarySaveResult:
        published.append(coordinator._save_artwork_snapshot)  # pyright: ignore[reportPrivateUsage]
        return original(coordinator, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(DeviceCoordinator, "_save_library_locked", record)
    (device.root / "iPod_Control/iTunes/Play Counts").write_bytes(counts())

    selected = device.coordinator.select_device(device.active.candidate.id)

    assert selected.library.tracks[0].play_count == 3
    assert published == [None]
