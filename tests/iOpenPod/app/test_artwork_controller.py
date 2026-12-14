"""Asynchronous, generation-scoped artwork cache behavior."""

import weakref
from collections.abc import Callable
from dataclasses import replace
from threading import Event, Lock
from time import monotonic

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from device_registry import DEFAULT_DEVICE_REGISTRY, IdentificationStatus
from iOpenPod.app.artwork_controller import ArtworkController
from iOpenPod.app.models.artwork import (
    ArtworkDeferredError,
    ArtworkImage,
    ArtworkRequest,
)
from iOpenPod.app.models.device import (
    ActiveIPod,
    DeviceCandidate,
    DeviceCandidateId,
    DeviceReadiness,
)
from iPodDB.library import LibrarySnapshot
from storage import FileFingerprint


def _application() -> QApplication:
    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    return QApplication([])


APPLICATION = _application()


class _ArtworkLoader:
    def __init__(self, *, gate: Event | None = None) -> None:
        self.gate = gate
        self.started = Event()
        self.requests: list[ArtworkRequest] = []

    def load_artwork(self, request: ArtworkRequest) -> ArtworkImage:
        self.requests.append(request)
        self.started.set()
        if self.gate is not None:
            self.gate.wait(timeout=2)
        return ArtworkImage(
            cache_key=f"device:{request.artwork_id}:1061:{request.display_time_ms}",
            artwork_id=request.artwork_id,
            format_id=1061,
            width=2,
            height=2,
            rgb888=bytes(
                (0, 0, 255) if request.display_time_ms == 10000 else (255, 0, 0)
            )
            * 4,
            display_time_ms=request.display_time_ms,
        )


def test_requests_are_deduplicated_then_served_from_the_rgb_lru() -> None:
    loader = _ArtworkLoader()
    controller = ArtworkController(loader)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)

    try:
        assert controller.request(64, 152) is None
        assert controller.request(64, 152) is None
        _wait_until(lambda: bool(ready))

        assert loader.requests == [ArtworkRequest(64, 152)]
        assert controller.request(64, 152) is ready[0]
        assert controller.cached_byte_count == 12
    finally:
        controller.shutdown()


def test_results_from_an_invalidated_device_generation_are_discarded() -> None:
    gate = Event()
    loader = _ArtworkLoader(gate=gate)
    controller = ArtworkController(loader)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)

    try:
        controller.request(64, 152)
        assert loader.started.wait(timeout=1)
        controller.invalidate()
        gate.set()
        _wait_until(lambda: controller.pending_count == 0)

        assert ready == []
        assert controller.cached_byte_count == 0
    finally:
        gate.set()
        controller.shutdown()


def test_invalidation_releases_queued_jobs_and_accepts_new_generation_results() -> None:
    gate = Event()
    loader = _ArtworkLoader(gate=gate)
    controller = ArtworkController(loader)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)
    try:
        for identity in range(1, 9):
            controller.request(identity, 64)
        assert loader.started.wait(timeout=1)
        references = [
            weakref.ref(job)
            for job in controller._work_items.values()  # pyright: ignore[reportPrivateUsage]
        ]
        controller.invalidate()
        assert controller.pending_count == 0
        gate.set()
        controller.request(99, 64)
        _wait_until(lambda: controller.pending_count == 0)
        assert [image.artwork_id for image in ready] == [99]
        _wait_until(lambda: all(reference() is None for reference in references))
    finally:
        gate.set()
        controller.shutdown()


def test_exact_time_requests_do_not_share_pending_work_or_cached_images() -> None:
    loader = _ArtworkLoader()
    controller = ArtworkController(loader)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)
    try:
        assert controller.request(64, 152, display_time_ms=0) is None
        assert controller.request(64, 152, display_time_ms=10000) is None
        assert controller.request(64, 152, display_time_ms=10000) is None
        _wait_until(lambda: len(ready) == 2)
        first = controller.request(64, 152, display_time_ms=0)
        later = controller.request(64, 152, display_time_ms=10000)
        assert first is not None and later is not None
        assert first.rgb888 == bytes((255, 0, 0)) * 4
        assert later.rgb888 == bytes((0, 0, 255)) * 4
        assert {request.display_time_ms for request in loader.requests} == {0, 10000}
        assert len(loader.requests) == 2
        # An ordinary cover request remains distinct from an exact-group request.
        assert controller.request(64, 152) is None
        _wait_until(lambda: len(ready) == 3)
        assert len(loader.requests) == 3
    finally:
        controller.shutdown()


def test_time_group_metadata_does_not_load_images_and_invalidates_with_source() -> None:
    loader = _ArtworkLoader()
    groups = {64: (0, 10000, 0xFFFFFFFF)}
    controller = ArtworkController(
        loader, display_times=lambda identity: groups.get(identity, ())
    )
    try:
        assert controller.display_times(64) == (0, 10000, 0xFFFFFFFF)
        assert controller.display_times(0) == ()
        assert loader.requests == []
        groups.clear()
        controller.invalidate()
        assert controller.display_times(64) == ()
    finally:
        controller.shutdown()
    assert controller.display_times(64) == ()


@pytest.mark.parametrize("value", (-1, 0x100000000, True))
def test_artwork_requests_reject_invalid_time_groups(value: int) -> None:
    with pytest.raises(ValueError, match="display time"):
        ArtworkRequest(64, 152, display_time_ms=value)


def test_image_larger_than_the_rgb_cache_limit_is_delivered_but_not_retained() -> None:
    loader = _ArtworkLoader()
    controller = ArtworkController(loader, cache_byte_limit=8)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)

    try:
        assert controller.request(64, 152) is None
        _wait_until(lambda: bool(ready))

        assert ready[0].byte_count == 12
        assert controller.cached_byte_count == 0
        _wait_until(lambda: controller.pending_count == 0)
        assert controller.request(64, 152) is None
        _wait_until(lambda: len(loader.requests) == 2)
    finally:
        controller.shutdown()


def _wait_until(predicate: Callable[[], bool], timeout_ms: int = 3000) -> None:
    deadline = monotonic() + timeout_ms / 1000
    while not predicate() and monotonic() < deadline:
        APPLICATION.processEvents()
        QTest.qWait(10)
    APPLICATION.processEvents()
    assert predicate(), "Timed out waiting for asynchronous artwork work"


class _DeferringLoader(_ArtworkLoader):
    """Defer covers while ``deferring`` is set, then load them normally."""

    def __init__(self) -> None:
        super().__init__()
        self.deferring = True

    def load_artwork(self, request: ArtworkRequest) -> ArtworkImage:
        if self.deferring:
            self.requests.append(request)
            raise ArtworkDeferredError("A save is replacing this iTHMB file")
        return super().load_artwork(request)


def test_deferred_covers_are_not_permanent_misses_and_are_retried() -> None:
    loader = _DeferringLoader()
    controller = ArtworkController(loader)
    unavailable: list[object] = []
    failed: list[object] = []
    retry: list[object] = []
    ready: list[ArtworkImage] = []
    controller.artworkUnavailable.connect(unavailable.append)
    controller.artworkFailed.connect(failed.append)
    controller.artworkRetryReady.connect(retry.append)
    controller.artworkReady.connect(ready.append)
    try:
        controller.request(64, 152)
        _wait_until(lambda: controller.pending_count == 0)
        # Repaints while deferred do not queue the same read again.
        assert controller.request(64, 152) is None
        assert controller.pending_count == 0
        assert unavailable == [] and failed == []

        loader.deferring = False
        _wait_until(lambda: retry == [64])
        controller.request(64, 152)
        _wait_until(lambda: bool(ready))
        assert [request.artwork_id for request in loader.requests] == [64, 64]
    finally:
        controller.shutdown()


class _OrderedGateLoader(_ArtworkLoader):
    def __init__(self, gate: Event) -> None:
        super().__init__(gate=gate)
        self._lock = Lock()

    def load_artwork(self, request: ArtworkRequest) -> ArtworkImage:
        with self._lock:
            self.requests.append(request)
        assert self.gate is not None
        self.gate.wait(timeout=2)
        return ArtworkImage(
            cache_key=f"device:{request.artwork_id}",
            artwork_id=request.artwork_id,
            format_id=1061,
            width=1,
            height=1,
            rgb888=bytes(3),
        )


def test_full_queue_drops_the_oldest_queued_request_for_the_newest() -> None:
    gate = Event()
    loader = _OrderedGateLoader(gate)
    controller = ArtworkController(loader, max_pending=4)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)
    try:
        controller.request(1, 64)
        controller.request(2, 64)
        # Both workers are now busy; later requests wait in the queue.
        _wait_until(lambda: len(loader.requests) == 2)
        for identity in (3, 4, 5):
            controller.request(identity, 64)

        assert controller.pending_count == 4
        gate.set()
        _wait_until(lambda: len(ready) == 4)
        assert sorted(r.artwork_id for r in loader.requests) == [1, 2, 4, 5]
        assert controller.pending_count == 0
        # The dropped request was not marked unavailable.
        controller.request(3, 64)
        _wait_until(lambda: len(ready) == 5)
    finally:
        gate.set()
        controller.shutdown()


def _active_ipod(
    *, artwork_sha: str | None = "1" * 64, revision: int = 0
) -> ActiveIPod:
    profile = DEFAULT_DEVICE_REGISTRY.profiles[0]
    return ActiveIPod(
        DeviceCandidate(
            DeviceCandidateId("artwork-test"),
            "Test iPod",
            "Virtual iPod",
            "virtual",
            IdentificationStatus.EXACT,
            DeviceReadiness.READY,
            profile,
            1,
            1,
        ),
        profile,
        LibrarySnapshot(()),
        "iTunesDB",
        FileFingerprint(1, 0, 0, 0, "0" * 64),
        artwork_database_fingerprint=None
        if artwork_sha is None
        else FileFingerprint(1, 0, 0, 0, artwork_sha),
        artwork_files_revision=revision,
    )


def test_a_save_without_artwork_changes_keeps_decoded_covers() -> None:
    loader = _ArtworkLoader()
    controller = ArtworkController(loader)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)
    before = _active_ipod()
    try:
        controller.active_ipod_changed(before)
        controller.request(64, 152)
        _wait_until(lambda: bool(ready))

        controller.active_ipod_changed(replace(before, database_name="iTunesDB"))
        assert controller.request(64, 152) is ready[0]
    finally:
        controller.shutdown()


@pytest.mark.parametrize(
    "after",
    [
        lambda active: replace(
            active,
            artwork_database_fingerprint=FileFingerprint(1, 0, 0, 0, "2" * 64),
        ),
        lambda active: replace(active, artwork_files_revision=1),
        lambda active: replace(active, candidate=replace(active.candidate)),
    ],
)
def test_changed_artwork_sources_clear_decoded_covers(
    after: Callable[[ActiveIPod], ActiveIPod],
) -> None:
    _assert_covers_cleared(_active_ipod(), after)


def test_unknown_artworkdb_fingerprints_clear_decoded_covers() -> None:
    _assert_covers_cleared(
        _active_ipod(artwork_sha=None),
        lambda active: replace(active, database_name="iTunesDB"),
    )


class _FailOnceLoader(_ArtworkLoader):
    def __init__(self) -> None:
        super().__init__()
        self.failures = 1

    def load_artwork(self, request: ArtworkRequest) -> ArtworkImage:
        if self.failures:
            self.failures -= 1
            raise OSError("Sharing violation")
        return super().load_artwork(request)


def test_failures_during_an_artwork_preserving_save_are_retried() -> None:
    loader = _FailOnceLoader()
    controller = ArtworkController(loader)
    retry: list[object] = []
    ready: list[ArtworkImage] = []
    controller.artworkRetryReady.connect(retry.append)
    controller.artworkReady.connect(ready.append)
    before = _active_ipod()
    try:
        controller.active_ipod_changed(before)
        controller.request(64, 152)
        _wait_until(lambda: controller.pending_count == 0)
        assert controller.request(64, 152) is None
        assert controller.pending_count == 0

        controller.active_ipod_changed(replace(before, database_name="iTunesDB"))
        assert retry == [64]
        controller.request(64, 152)
        _wait_until(lambda: bool(ready))
    finally:
        controller.shutdown()


def _assert_covers_cleared(
    before: ActiveIPod, after: Callable[[ActiveIPod], ActiveIPod]
) -> None:
    loader = _ArtworkLoader()
    controller = ArtworkController(loader)
    ready: list[ArtworkImage] = []
    controller.artworkReady.connect(ready.append)
    try:
        controller.active_ipod_changed(before)
        controller.request(64, 152)
        _wait_until(lambda: bool(ready))

        controller.active_ipod_changed(after(before))
        assert controller.request(64, 152) is None
    finally:
        controller.shutdown()
