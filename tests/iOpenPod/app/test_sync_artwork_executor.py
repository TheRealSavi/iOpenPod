"""Ordered, bounded, cancellable artwork capture (ADR-0301)."""

from contextlib import closing
from threading import Lock
from time import sleep

import pytest

from iOpenPod.app.library_write import PreparationCancelledError
from iOpenPod.app.sync_execution import (
    _ordered_futures,  # pyright: ignore[reportPrivateUsage]
)


def test_results_keep_input_order_and_in_flight_work_is_bounded() -> None:
    running = peak = 0
    lock = Lock()

    def work(value: int) -> int:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        sleep(0.01 * (value % 3))
        with lock:
            running -= 1
        return value

    with closing(_ordered_futures(tuple(range(20)), work, 3, lambda: None)) as futures:
        assert [future.result() for future in futures] == list(range(20))
    assert peak <= 3


def test_worker_count_is_capped_for_memory() -> None:
    running = peak = 0
    lock = Lock()

    def work(value: int) -> int:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        sleep(0.01)
        with lock:
            running -= 1
        return value

    with closing(_ordered_futures(tuple(range(40)), work, 16, lambda: None)) as fs:
        assert [f.result() for f in fs] == list(range(40))
    assert peak <= 4


def test_checkpoint_errors_surface_to_the_consumer() -> None:
    def checkpoint() -> None:
        raise RuntimeError("boom")

    with (
        pytest.raises(RuntimeError, match="boom"),
        closing(_ordered_futures((1, 2), lambda v: v, 2, checkpoint)) as futures,
    ):
        next(futures)


def test_cancellation_stops_submitting_further_work() -> None:
    started: list[int] = []
    calls = 0

    def checkpoint() -> None:
        nonlocal calls
        calls += 1
        if calls > 3:
            raise PreparationCancelledError

    def work(value: int) -> int:
        started.append(value)
        return value

    with (
        pytest.raises(PreparationCancelledError),
        closing(_ordered_futures(tuple(range(50)), work, 2, checkpoint)) as futures,
    ):
        for future in futures:
            future.result()
    assert len(started) < 50
