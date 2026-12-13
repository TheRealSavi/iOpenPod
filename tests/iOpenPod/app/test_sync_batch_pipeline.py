"""Host preparation of the next Sync batch overlaps the current publication.

See ADR-0307. Events order the stages; the only timeouts bound a failing run.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from inspect import signature
from pathlib import Path
from threading import Event, current_thread
from typing import TYPE_CHECKING, Any, cast

import pytest
from tests.iOpenPod.app.services.test_library_resources import Device, build_device
from tests.iOpenPod.app.test_sync_execution import (
    _AvailableTools,  # pyright: ignore[reportPrivateUsage]
    _Executor,  # pyright: ignore[reportPrivateUsage]
    _host,  # pyright: ignore[reportPrivateUsage]
    _request,  # pyright: ignore[reportPrivateUsage]
)

from iOpenPod.app import sync_execution
from iOpenPod.app.library_write import PreparationCancelledError, WriteProgress
from iOpenPod.app.sync_execution import (
    SyncExecutionRequest,
    SyncExecutionStatus,
    SyncExecutor,
    _HostStage,  # pyright: ignore[reportPrivateUsage]
    _PreparedTrack,  # pyright: ignore[reportPrivateUsage]
    _sized_media_batches,  # pyright: ignore[reportPrivateUsage]
)

if TYPE_CHECKING:
    from contextlib import ExitStack

    from iOpenPod.app.host_media_library import HostMediaLibrary
    from iPodDB.library import Track, WriteIssue
    from storage.media_processing import MediaTools

# Test Tracks are plain AAC copies, budgeted at their file size. A budget of
# 1,500 bytes (one eighth of this free space) admits one 1,000-byte Track.
_PAYLOAD = b"x" * 1000
_ONE_TRACK_FREE_BYTES = 8 * 1500

_Hook = Callable[[str, Callable[[], None], _PreparedTrack], None]


@pytest.fixture
def device(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Device]:
    monkeypatch.setattr(
        sync_execution, "staging_free_bytes", lambda: _ONE_TRACK_FREE_BYTES
    )
    built = build_device(tmp_path)
    try:
        yield built
    finally:
        built.coordinator.close()


def _executor(
    device: Device,
    prepared: list[str],
    hook: _Hook,
    transcoder: _AvailableTools | None = None,
) -> SyncExecutor:
    class Executor(_Executor):
        # Forward every argument: other branches add parameters to this method.
        def _prepare_one(self, *args: Any, **kwargs: Any) -> _PreparedTrack:
            bound = signature(SyncExecutor._prepare_one).bind(self, *args, **kwargs)
            track = cast("Track", bound.arguments["track"])
            checkpoint = cast("Callable[[], None]", bound.arguments["checkpoint"])
            prepared.append(track.title)
            result = super()._prepare_one(*args, **kwargs)
            try:
                hook(track.title, checkpoint, result)
            except BaseException:
                result.resources.close()
                raise
            return result

    return Executor(
        device.coordinator, transcoder=transcoder or _AvailableTools(), workers=1
    )


def _capture(result: _PreparedTrack) -> Path:
    return Path(result.song.source.source.path)


def _hold_until_stopped(checkpoint: Callable[[], None], stopped: Event) -> None:
    """Keep a staged Track in flight until its stage observes a stop."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            checkpoint()
        except PreparationCancelledError:
            stopped.set()
            raise
        Event().wait(0.01)


def _three_batches(tmp_path: Path, device: Device) -> SyncExecutionRequest:
    request = _request(
        device, _host(tmp_path, "A", "B", "C", playlists=True, payload=_PAYLOAD)
    )
    batches = _sized_media_batches(request)
    assert [(len(batch.items), batch.fits) for batch in batches] == [(1, True)] * 3
    return request


def _names_b(event: WriteProgress) -> bool:
    return event.current_item == "B" or any(
        item.name == "B" for item in event.active_items
    )


def test_next_batch_prepares_while_previous_batch_publishes(
    device: Device, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Device access stays on the executor thread while Host work overlaps."""
    publishing = Event()
    second_prepared = Event()
    in_parallel: list[bool] = []
    overlapped: list[bool] = []
    early_progress: list[WriteProgress] = []
    late_progress: list[WriteProgress] = []
    batches: list[int | None] = []
    session_threads: list[str] = []
    prepared: list[str] = []

    def hook(title: str, _check: Callable[[], None], _r: _PreparedTrack) -> None:
        if title == "B":
            # Inline preparation would block the executor before publication.
            in_parallel.append(publishing.wait(5))
            second_prepared.set()

    def progress(event: WriteProgress) -> None:
        if event.phase == "sync.batch":
            batches.append(event.completed)
        if event.phase == "sync.prepare" and _names_b(event):
            (early_progress if batches == [0] else late_progress).append(event)
        if (
            batches == [0]
            and event.phase == "save.storage.publishing"
            and not overlapped
        ):
            publishing.set()
            overlapped.append(second_prepared.wait(5))

    sync_session = device.coordinator.sync_session

    def recorded_session(*args: object, **kwargs: object) -> object:
        session_threads.append(current_thread().name)
        return sync_session(*args, **kwargs)  # type: ignore[arg-type]

    request = _three_batches(tmp_path, device)
    monkeypatch.setattr(device.coordinator, "sync_session", recorded_session)
    result = _executor(device, prepared, hook).execute(request, progress, Event())

    assert result.status is SyncExecutionStatus.SUCCESS, result.issues
    assert [item.name for item in result.completed] == ["A", "B", "C"]
    assert overlapped == [True]
    assert in_parallel == [True]
    # Batch 2 reports its preparation only after batch 1's publication ends,
    # including the progress it held back while preparing in the background.
    assert early_progress == []
    assert late_progress
    # Only the executor thread reaches the iPod; the Host stage never does.
    assert session_threads
    assert set(session_threads) == {current_thread().name}


def test_cancellation_stops_the_overlapping_host_stage(
    device: Device, tmp_path: Path
) -> None:
    cancelled = Event()
    second_started = Event()
    stopped = Event()
    stopped_during_publication: list[bool] = []
    captures: list[Path] = []
    batches: list[int | None] = []
    prepared: list[str] = []

    def hook(title: str, check: Callable[[], None], result: _PreparedTrack) -> None:
        if title == "B":
            captures.append(_capture(result))
            second_started.set()
            _hold_until_stopped(check, stopped)

    def progress(event: WriteProgress) -> None:
        if event.phase == "sync.batch":
            batches.append(event.completed)
        if (
            batches == [0]
            and event.phase == "save.storage.publishing"
            and not cancelled.is_set()
        ):
            assert second_started.wait(5)
            cancelled.set()
            stopped_during_publication.append(stopped.wait(5))

    request = _three_batches(tmp_path, device)
    result = _executor(device, prepared, hook).execute(request, progress, cancelled)

    assert result.status is SyncExecutionStatus.PARTIAL, result.issues
    assert [item.name for item in result.completed] == ["A"]
    assert stopped_during_publication == [True]
    assert captures and not any(path.exists() for path in captures)
    assert "C" not in prepared
    assert result.active is not None
    titles = {track.title for track in result.active.library.tracks}
    assert titles & {"A", "B", "C"} == {"A"}


@pytest.mark.parametrize("in_flight", [True, False])
def test_failed_batch_releases_the_next_batch(
    device: Device, tmp_path: Path, in_flight: bool
) -> None:
    second_started = Event()
    stopped = Event()
    captures: list[Path] = []
    batches: list[int | None] = []
    prepared: list[str] = []

    def hook(title: str, check: Callable[[], None], result: _PreparedTrack) -> None:
        if title == "B":
            captures.append(_capture(result))
            second_started.set()
            if in_flight:
                _hold_until_stopped(check, stopped)

    def progress(event: WriteProgress) -> None:
        if event.phase == "sync.batch":
            batches.append(event.completed)
        if batches == [0] and event.phase == "save.storage.publishing":
            assert second_started.wait(5)
            raise OSError("Interrupted first batch")

    request = _three_batches(tmp_path, device)
    result = _executor(device, prepared, hook).execute(request, progress, Event())

    assert result.status is SyncExecutionStatus.FAILED, result.issues
    assert result.completed == ()
    assert captures and not any(path.exists() for path in captures)
    assert stopped.is_set() is in_flight
    assert "C" not in prepared


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_stopped_stage_releases_its_finished_tracks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cleanup_fails: bool
) -> None:
    """A stage stopped mid-batch releases its finished Tracks or reports why not."""
    # Budget 2,000 bytes: batches [A], [B1, B2] and [C].
    monkeypatch.setattr(sync_execution, "staging_free_bytes", lambda: 8 * 2000)
    second_started = Event()
    stopped = Event()
    finished: list[Path] = []
    batches: list[int | None] = []
    prepared: list[str] = []

    def locked() -> None:
        raise OSError("staged file is locked")

    def hook(title: str, check: Callable[[], None], result: _PreparedTrack) -> None:
        if title == "B1":
            finished.append(_capture(result))
            if cleanup_fails:
                result.resources.callback(locked)
        if title == "B2":
            # This in-flight Track releases itself; B1 relies on the stage.
            second_started.set()
            _hold_until_stopped(check, stopped)

    def progress(event: WriteProgress) -> None:
        if event.phase == "sync.batch":
            batches.append(event.completed)
        if batches == [0] and event.phase == "save.storage.publishing":
            assert second_started.wait(5)
            raise OSError("Interrupted first batch")

    device = build_device(tmp_path)
    try:
        large = b"x" * 2000
        host = _host(
            tmp_path,
            "A",
            "B1",
            "B2",
            "C",
            payload=_PAYLOAD,
            payloads={"A": large, "C": large},
        )
        request = _request(device, host)
        planned = _sized_media_batches(request)
        assert [len(batch.items) for batch in planned] == [1, 2, 1]
        assert all(batch.fits for batch in planned)
        result = _executor(device, prepared, hook).execute(request, progress, Event())
    finally:
        device.coordinator.close()

    assert result.status is SyncExecutionStatus.FAILED, result.issues
    assert stopped.is_set()
    assert finished and not any(path.exists() for path in finished)
    assert (
        any(issue.code == "sync.host_cleanup_pending" for issue in result.issues)
        is cleanup_fails
    )


def test_batch_failing_before_preparation_releases_its_staged_tracks(
    device: Device, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captures: list[Path] = []
    prepared: list[str] = []
    released_before_next_batch: list[bool] = []
    # Keep every stage reachable, so garbage collection cannot release files.
    stages: list[_HostStage] = []

    class RetainedStage(_HostStage):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            stages.append(self)

    monkeypatch.setattr(sync_execution, "_HostStage", RetainedStage)

    def progress(event: WriteProgress) -> None:
        if event.phase == "sync.batch" and event.completed == 2:
            released_before_next_batch.append(
                not any(path.exists() for path in captures)
            )

    class SecondPreflightFails(_AvailableTools):
        calls = 0

        def preflight(self, *args: Any, **kwargs: Any) -> MediaTools:
            self.calls += 1
            if self.calls == 2:
                raise OSError("Media tools disappeared")
            return super().preflight(*args, **kwargs)

    def hook(title: str, _check: Callable[[], None], result: _PreparedTrack) -> None:
        if title == "B":
            captures.append(_capture(result))

    request = _three_batches(tmp_path, device)
    result = _executor(device, prepared, hook, SecondPreflightFails()).execute(
        request, progress, Event()
    )

    assert result.status is SyncExecutionStatus.PARTIAL, result.issues
    assert [item.name for item in result.completed] == ["A", "C"]
    assert any(issue.code == "sync.tools_unavailable" for issue in result.issues)
    assert stages and captures
    assert released_before_next_batch == [True]
    assert not any(path.exists() for path in captures)


def test_sync_continues_without_overlap_when_the_stage_cannot_start(
    device: Device, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_thread(*_args: object, **_kwargs: object) -> _HostStage:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(sync_execution, "_HostStage", no_thread)
    prepared: list[str] = []
    request = _three_batches(tmp_path, device)
    result = _executor(device, prepared, lambda *_: None).execute(
        request, lambda _: None, Event()
    )

    assert result.status is SyncExecutionStatus.SUCCESS, result.issues
    assert [item.name for item in result.completed] == ["A", "B", "C"]
    assert prepared == ["A", "B", "C"]


@pytest.mark.parametrize("reason", ["oversized", "staging_shrank"])
def test_batches_do_not_overlap_without_staging_space(
    device: Device, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    second_prepared = Event()
    overlapped: list[bool] = []
    batches: list[int | None] = []
    prepared: list[str] = []
    free = 8 * 500 if reason == "oversized" else _ONE_TRACK_FREE_BYTES
    # Planning sees the space; later readings show it was taken by others.
    monkeypatch.setattr(
        sync_execution,
        "staging_free_bytes",
        lambda: 0 if batches and reason == "staging_shrank" else free,
    )

    def hook(title: str, _check: Callable[[], None], _r: _PreparedTrack) -> None:
        if title == "B":
            second_prepared.set()

    def progress(event: WriteProgress) -> None:
        if event.phase == "sync.batch":
            batches.append(event.completed)
        if (
            batches == [0]
            and event.phase == "save.storage.publishing"
            and not overlapped
        ):
            # Overlap, if it were allowed, would prepare B well within this bound.
            overlapped.append(second_prepared.wait(1))

    host: HostMediaLibrary = _host(tmp_path, "A", "B", playlists=True, payload=_PAYLOAD)
    request = _request(device, host)
    fits = reason != "oversized"
    planned = _sized_media_batches(request)
    assert [(len(b.items), b.fits) for b in planned] == [(1, fits)] * 2
    result = _executor(device, prepared, hook).execute(request, progress, Event())

    assert result.status is SyncExecutionStatus.SUCCESS, result.issues
    assert overlapped == [False]


def test_stage_reports_cleanup_failure_after_it_stops() -> None:
    started = Event()

    def prepare(
        owned: ExitStack,
        report: Callable[[WriteProgress], None],
        check: Callable[[], None],
    ) -> tuple[list[_PreparedTrack], list[WriteIssue]]:
        def locked() -> None:
            raise OSError("staged file is locked")

        owned.callback(locked)
        report(WriteProgress("sync.prepare", "held back"))
        started.set()
        _hold_until_stopped(check, Event())
        raise AssertionError("The stage was not stopped")

    with ThreadPoolExecutor(max_workers=1) as pool:
        stage = _HostStage(pool, prepare, Event())
        assert started.wait(5)
        with pytest.raises(OSError, match="locked"):
            stage.close()
