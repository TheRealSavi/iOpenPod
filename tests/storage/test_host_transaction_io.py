"""Read budgets and mutation checks for normal Host-backed publication."""

import hashlib
import os
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from os import PathLike
from pathlib import Path

import pytest
from tests.storage.test_host_transaction_recovery import (
    _small_plan,  # pyright: ignore[reportPrivateUsage]
)

from storage import (
    ConcurrentModificationError,
    CopyResult,
    DevicePath,
    FileContent,
    FileFingerprint,
    FilePrecondition,
    FilePreconditionError,
    HostPath,
    RecoverableWriteError,
    TransactionProgress,
    TransactionRecoveryFile,
    TransactionState,
    TransactionWrite,
)
from storage import _transactions as tx
from storage import session as session_module
from storage._filesystem import read_and_fingerprint


@pytest.mark.parametrize("desired_time", [None, 946_684_800_000_000_000])
def test_publication_reads_each_new_file_once_even_with_timestamps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, desired_time: int | None
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    (root / "dependency").write_bytes(b"retained")
    writes: list[TransactionWrite] = []
    for write in plan.writes:
        assert isinstance(write.source, bytes)
        source = tmp_path / f"incoming-{write.path.name}"
        source.write_bytes(write.source)
        writes.append(replace(write, source=HostPath(source), modified_ns=desired_time))
    plan = replace(
        plan,
        writes=tuple(writes),
        dependencies=(
            FilePrecondition(
                DevicePath("dependency"), session.fingerprint(DevicePath("dependency"))
            ),
        ),
    )
    hashes: Counter[tuple[str, str]] = Counter()
    captures: Counter[str] = Counter()
    host_checks: Counter[str] = Counter()
    original_copy = session.copy_to_host
    original_verify = tx._verify_host_content  # pyright: ignore[reportPrivateUsage]

    def read(
        path: Path,
        *,
        collect_data: bool,
        max_bytes: int | None,
        assert_active: Callable[[], None],
    ) -> tuple[bytes, FileFingerprint]:
        result = read_and_fingerprint(
            path,
            collect_data=collect_data,
            max_bytes=max_bytes,
            assert_active=assert_active,
        )
        if path.parent == root:
            hashes[path.name, result[1].sha256] += 1
        return result

    def copy(
        source: DevicePath,
        destination: HostPath,
        *,
        prepare_staged: Callable[[HostPath], None] | None = None,
        progress: Callable[[int], None] | None = None,
    ) -> CopyResult:
        captures[str(source)] += 1
        return original_copy(
            source, destination, prepare_staged=prepare_staged, progress=progress
        )

    def verify(
        file: TransactionRecoveryFile | TransactionWrite,
        *,
        checkpoint: Callable[[], None] | None,
    ) -> None:
        if isinstance(file.source, HostPath):
            host_checks[Path(file.source).name] += 1
        original_verify(file, checkpoint=checkpoint)

    monkeypatch.setattr(session_module, "read_and_fingerprint", read)
    monkeypatch.setattr(session, "copy_to_host", copy)
    monkeypatch.setattr(tx, "_verify_host_content", verify)
    result = session.execute_transaction(plan)
    session.finalize_committed_transaction(result.recovery.journal_path)

    assert captures == {"replace.bin": 1, "remove.bin": 1}
    for write in writes:
        # Hash the outgoing stream; read the destination once before commit.
        assert hashes[write.path.name, write.content.sha256] == 1, hashes
        if desired_time is not None:
            assert session.stat(write.path).modified_ns == desired_time
    before = plan.writes[0].expected
    assert before is not None
    # The recovery copy hashes each original (counted in captures). The
    # prepublication boundary and each deletion then compare identity only.
    assert hashes["replace.bin", before.sha256] == 0, hashes
    assert hashes["remove.bin", before.sha256] == 0, hashes
    dependency = plan.dependencies[0].fingerprint
    assert dependency is not None
    assert hashes["dependency", dependency.sha256] == 2, hashes
    assert host_checks == {
        "incoming-replace.bin": 1,
        "incoming-added.bin": 1,
        "original-0.bin": 1,
        "original-2.bin": 1,
    }


@pytest.mark.parametrize("changed", ["target", "dependency", "original", "input"])
def test_changes_at_prepared_callback_block_all_device_publication(
    tmp_path: Path, changed: str
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    (root / "dependency").write_bytes(b"retained")
    source = tmp_path / "incoming.bin"
    source.write_bytes(b"new")
    plan = replace(
        plan,
        writes=(replace(plan.writes[0], source=HostPath(source)), plan.writes[1]),
        dependencies=(
            FilePrecondition(
                DevicePath("dependency"), session.fingerprint(DevicePath("dependency"))
            ),
        ),
    )
    publishing = False

    def progress(event: TransactionProgress) -> None:
        nonlocal publishing
        publishing |= event.state is TransactionState.PUBLISHING
        if event.state is TransactionState.PREPARED:
            target = (
                root / "replace.bin"
                if changed == "target"
                else root / "dependency"
                if changed == "dependency"
                else source
                if changed == "input"
                else next((tmp_path / "recovery").rglob("original-0.bin"))
            )
            metadata = target.stat()
            target.write_bytes(b"X" * metadata.st_size)
            # Captured originals are rechecked by identity (ADR-0303), so the
            # target edit changes its modification time; the others keep it.
            shift = 2_000_000_000 if changed == "target" else 0
            os.utime(target, ns=(metadata.st_atime_ns, metadata.st_mtime_ns + shift))

    with pytest.raises(RecoverableWriteError):
        session.execute_transaction(plan, progress=progress)
    assert not publishing
    assert (root / "replace.bin").read_bytes() == (
        b"XXXXXXXX" if changed == "target" else b"original"
    )
    assert (root / "remove.bin").read_bytes() == b"original"
    assert not (root / "added.bin").exists()


def test_capture_rejects_replaced_original_even_if_bytes_and_mtime_match(
    tmp_path: Path,
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    target = root / "replace.bin"
    metadata = target.stat()
    replacement = root / "external.bin"
    replacement.write_bytes(target.read_bytes())
    os.utime(replacement, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
    replacement.replace(target)
    with pytest.raises(FilePreconditionError, match="changed"):
        session.execute_transaction(plan)
    assert (root / "remove.bin").read_bytes() == b"original"
    assert not (root / "added.bin").exists()


def test_final_verification_still_catches_edits_after_individual_publication(
    tmp_path: Path,
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)

    def progress(event: TransactionProgress) -> None:
        if (
            event.state is TransactionState.PUBLISHING
            and event.completed > 0
            and event.path == DevicePath("replace.bin")
        ):
            target = root / "replace.bin"
            metadata = target.stat()
            target.write_bytes(b"bad")
            os.utime(target, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))

    with pytest.raises(RecoverableWriteError, match="did not verify") as caught:
        session.execute_transaction(plan, progress=progress)
    assert (
        session.read_transaction_state(DevicePath(caught.value.recovery_path))
        is TransactionState.PUBLISHING
    )
    assert (
        next((tmp_path / "recovery").rglob("original-0.bin")).read_bytes()
        == b"original"
    )


@pytest.mark.parametrize("restoring", [False, True])
def test_corrupted_publication_cannot_record_a_terminal_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restoring: bool
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    committed = session.execute_transaction(plan) if restoring else None
    native_replace = os.replace

    def corrupt(source: str | PathLike[str], target: str | PathLike[str]) -> None:
        native_replace(source, target)
        destination = Path(target)
        if destination == root / "replace.bin":
            metadata = destination.stat()
            destination.write_bytes(b"X" * metadata.st_size)
            os.utime(destination, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))

    monkeypatch.setattr(os, "replace", corrupt)
    with pytest.raises(RecoverableWriteError, match="did not verify") as caught:
        if committed is None:
            session.execute_transaction(plan)
        else:
            session.restore_transaction(committed.recovery)
    assert session.read_transaction_state(DevicePath(caught.value.recovery_path)) is (
        TransactionState.RESTORING if restoring else TransactionState.PUBLISHING
    )
    assert (
        next((tmp_path / "recovery").rglob("original-0.bin")).read_bytes()
        == b"original"
    )


def test_outgoing_stream_hash_rejects_changed_input_before_publication(
    tmp_path: Path,
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    source = tmp_path / "incoming.bin"
    source.write_bytes(b"new")
    plan = replace(
        plan,
        writes=(replace(plan.writes[0], source=HostPath(source)), plan.writes[1]),
    )

    def progress(event: TransactionProgress) -> None:
        if event.state is TransactionState.PUBLISHING and event.completed == 0:
            source.write_bytes(b"bad")

    with pytest.raises(RecoverableWriteError, match="captured SHA-256") as caught:
        session.execute_transaction(plan, progress=progress)
    assert not (root / "replace.bin").exists()
    restored = session.restore_transaction(
        session.inspect_transaction(DevicePath(caught.value.recovery_path))
    )
    assert restored.recovery.state is TransactionState.RESTORED
    assert (root / "replace.bin").read_bytes() == b"original"


def test_restored_outputs_are_read_once_before_terminal_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    committed = session.execute_transaction(plan)
    original = plan.writes[0].expected
    assert original is not None
    restored_reads: Counter[str] = Counter()

    def read(
        path: Path,
        *,
        collect_data: bool,
        max_bytes: int | None,
        assert_active: Callable[[], None],
    ) -> tuple[bytes, FileFingerprint]:
        result = read_and_fingerprint(
            path,
            collect_data=collect_data,
            max_bytes=max_bytes,
            assert_active=assert_active,
        )
        if path.parent == root and result[1].sha256 == original.sha256:
            restored_reads[path.name] += 1
        return result

    monkeypatch.setattr(session_module, "read_and_fingerprint", read)
    restored = session.restore_transaction(committed.recovery)
    session.finalize_transaction(restored.recovery)
    assert restored_reads == {"replace.bin": 1, "remove.bin": 1}


def test_standalone_atomic_write_still_verifies_before_returning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _, session, _ = _small_plan(tmp_path)
    native_replace = os.replace

    def corrupt(source: str | PathLike[str], target: str | PathLike[str]) -> None:
        native_replace(source, target)
        Path(target).write_bytes(b"bad")

    monkeypatch.setattr(os, "replace", corrupt)
    with pytest.raises(ConcurrentModificationError, match="did not verify"):
        session.atomic_write(DevicePath("standalone.bin"), b"new")
    assert (root / "standalone.bin").read_bytes() == b"bad"


def _count_device_reads(monkeypatch: pytest.MonkeyPatch, root: Path) -> Counter[str]:
    reads: Counter[str] = Counter()

    def read(
        path: Path,
        *,
        collect_data: bool,
        max_bytes: int | None,
        assert_active: Callable[[], None],
    ) -> tuple[bytes, FileFingerprint]:
        if path.parent == root:
            reads[path.name] += 1
        return read_and_fingerprint(
            path,
            collect_data=collect_data,
            max_bytes=max_bytes,
            assert_active=assert_active,
        )

    monkeypatch.setattr(session_module, "read_and_fingerprint", read)
    return reads


def _rewrite_keeping_identity(path: Path, data: bytes) -> None:
    metadata = path.stat()
    assert len(data) == metadata.st_size
    path.write_bytes(data)
    os.utime(path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))


def test_review_validation_can_compare_identity_without_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    reads = _count_device_reads(monkeypatch, root)
    session.validate_transaction(plan)
    assert reads == {"replace.bin": 1, "remove.bin": 1}
    reads.clear()
    session.validate_transaction(plan, verify_content=False)
    assert reads == {}
    target = root / "remove.bin"
    metadata = target.stat()
    os.utime(target, ns=(metadata.st_atime_ns, metadata.st_mtime_ns + 2_000_000_000))
    with pytest.raises(FilePreconditionError, match="changed"):
        session.validate_transaction(plan, verify_content=False)
    target.unlink()
    with pytest.raises(FilePreconditionError, match="changed"):
        session.validate_transaction(plan, verify_content=False)


def test_identity_only_dependency_is_not_read_during_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    (root / "shard").write_bytes(b"retained")
    dependency = session.fingerprint(DevicePath("shard"))
    plan = replace(
        plan,
        dependencies=(
            FilePrecondition(DevicePath("shard"), dependency, identity_only=True),
        ),
    )
    reads = _count_device_reads(monkeypatch, root)
    session.validate_transaction(plan, verify_content=False)
    result = session.execute_transaction(plan)
    assert reads["shard"] == 0, reads
    # The journal still records the content; recovery inspection reads it.
    assert FilePrecondition(DevicePath("shard"), dependency) in result.recovery.files
    inspected = session.inspect_transaction(result.recovery.journal_path)
    assert reads["shard"] > 0, reads
    session.finalize_transaction(inspected)


@pytest.mark.parametrize("deleted", [False, True])
@pytest.mark.parametrize("boundary", [TransactionState.PREPARED, "published"])
def test_identity_only_dependency_change_blocks_commit(
    tmp_path: Path, boundary: object, deleted: bool
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    shard = root / "shard"
    shard.write_bytes(b"retained")
    plan = replace(
        plan,
        dependencies=(
            FilePrecondition(
                DevicePath("shard"),
                session.fingerprint(DevicePath("shard")),
                identity_only=True,
            ),
        ),
    )

    def progress(event: TransactionProgress) -> None:
        if event.state is boundary or (
            boundary == "published"
            and event.state is TransactionState.PUBLISHING
            and event.path == DevicePath("added.bin")
        ):
            if deleted:
                shard.unlink()
                return
            metadata = shard.stat()
            os.utime(
                shard, ns=(metadata.st_atime_ns, metadata.st_mtime_ns + 2_000_000_000)
            )

    with pytest.raises(RecoverableWriteError, match="changed") as caught:
        session.execute_transaction(plan, progress=progress)
    assert session.read_transaction_state(DevicePath(caught.value.recovery_path)) in (
        TransactionState.PREPARED,
        TransactionState.PUBLISHING,
    )


def test_deletion_rejects_an_identity_change_after_the_prepublication_check(
    tmp_path: Path,
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)

    def progress(event: TransactionProgress) -> None:
        if event.state is TransactionState.PUBLISHING and event.completed == 0:
            target = root / "replace.bin"
            metadata = target.stat()
            target.write_bytes(b"external")
            os.utime(
                target,
                ns=(metadata.st_atime_ns, metadata.st_mtime_ns + 2_000_000_000),
            )

    with pytest.raises(RecoverableWriteError, match="changed before deletion"):
        session.execute_transaction(plan, progress=progress)
    assert (root / "replace.bin").read_bytes() == b"external"
    assert (root / "remove.bin").read_bytes() == b"original"
    assert not (root / "added.bin").exists()


@pytest.mark.parametrize("boundary", [TransactionState.PREPARED, "deletion"])
def test_identity_preserving_edit_of_a_captured_original_is_not_detected(
    tmp_path: Path, boundary: object
) -> None:
    """Documented limit of ADR-0303.

    An edit that keeps size, nanosecond modification time, device and inode is
    invisible to identity checks. The original's verified Host copy is
    unaffected; only the external edit to a file being replaced is lost.
    """
    root, _, _, session, plan = _small_plan(tmp_path)

    def progress(event: TransactionProgress) -> None:
        if event.state is boundary or (
            boundary == "deletion"
            and event.state is TransactionState.PUBLISHING
            and event.completed == 0
        ):
            _rewrite_keeping_identity(root / "replace.bin", b"external")

    result = session.execute_transaction(plan, progress=progress)
    assert result.recovery.state is TransactionState.COMMITTED
    assert (root / "replace.bin").read_bytes() == b"new"
    assert (
        next((tmp_path / "recovery").rglob("original-0.bin")).read_bytes()
        == b"original"
    )


def test_adds_only_transaction_skips_the_input_prepass_but_rejects_corruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    sources: list[Path] = []
    writes: list[TransactionWrite] = []
    for name, data in (("first.bin", b"first"), ("second.bin", b"second")):
        source = tmp_path / f"incoming-{name}"
        source.write_bytes(data)
        sources.append(source)
        writes.append(
            replace(
                plan.writes[1],
                path=DevicePath(name),
                source=HostPath(source),
                content=FileContent(len(data), hashlib.sha256(data).hexdigest()),
            )
        )
    adds = replace(plan, writes=tuple(writes), removals=())
    host_checks: Counter[str] = Counter()
    original_verify = tx._verify_host_content  # pyright: ignore[reportPrivateUsage]

    def verify(
        file: TransactionRecoveryFile | TransactionWrite,
        *,
        checkpoint: Callable[[], None] | None,
    ) -> None:
        if isinstance(file.source, HostPath):
            host_checks[Path(file.source).name] += 1
        original_verify(file, checkpoint=checkpoint)

    monkeypatch.setattr(tx, "_verify_host_content", verify)

    def progress(event: TransactionProgress) -> None:
        if event.state is TransactionState.PREPARED:
            # Same size and modification time: only the content hash differs.
            _rewrite_keeping_identity(sources[1], b"SECOND")

    with pytest.raises(RecoverableWriteError, match="captured SHA-256") as caught:
        session.execute_transaction(adds, progress=progress)
    assert host_checks == {}
    journal = DevicePath(caught.value.recovery_path)
    assert session.read_transaction_state(journal) is TransactionState.PUBLISHING
    assert (root / "first.bin").read_bytes() == b"first"
    assert not (root / "second.bin").exists()
    restored = session.restore_transaction(session.inspect_transaction(journal))
    assert restored.recovery.state is TransactionState.RESTORED
    assert not (root / "first.bin").exists()


def test_prepared_check_rejects_a_removed_original_with_a_new_modification_time(
    tmp_path: Path,
) -> None:
    # Second guard for the post-PREPARED identity check: a removal, not a write.
    root, _, _, session, plan = _small_plan(tmp_path)
    publishing = False

    def progress(event: TransactionProgress) -> None:
        nonlocal publishing
        publishing |= event.state is TransactionState.PUBLISHING
        if event.state is TransactionState.PREPARED:
            target = root / "remove.bin"
            metadata = target.stat()
            os.utime(target, ns=(metadata.st_atime_ns, metadata.st_mtime_ns - 10**9))

    with pytest.raises(RecoverableWriteError, match="changed"):
        session.execute_transaction(plan, progress=progress)
    assert not publishing
    assert (root / "remove.bin").read_bytes() == b"original"
    assert (root / "replace.bin").read_bytes() == b"original"


def test_deletion_rejects_a_renamed_over_original_with_restored_time(
    tmp_path: Path,
) -> None:
    # Second guard for deletion: same bytes, size and mtime, but a new inode.
    root, _, _, session, plan = _small_plan(tmp_path)

    def progress(event: TransactionProgress) -> None:
        if event.state is TransactionState.PUBLISHING and event.completed == 0:
            target = root / "remove.bin"
            metadata = target.stat()
            other = root / "other.bin"
            other.write_bytes(target.read_bytes())
            os.utime(other, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
            other.replace(target)

    with pytest.raises(RecoverableWriteError, match="changed before deletion"):
        session.execute_transaction(plan, progress=progress)
    assert (root / "remove.bin").read_bytes() == b"original"


def test_device_backed_recovery_rechecks_identity_only_dependency_content(
    tmp_path: Path,
) -> None:
    root, _, _, session, plan = _small_plan(tmp_path)
    shard = root / "shard"
    shard.write_bytes(b"retained")
    plan = replace(
        plan,
        host_recovery=False,
        dependencies=(
            FilePrecondition(
                DevicePath("shard"),
                session.fingerprint(DevicePath("shard")),
                identity_only=True,
            ),
        ),
    )
    result = session.execute_transaction(plan)
    assert not any(f.identity_only for f in result.recovery.files)
    _rewrite_keeping_identity(shard, b"external")
    with pytest.raises(FilePreconditionError):
        session.restore_transaction(result.recovery)
    # Refused before any device write.
    assert (root / "replace.bin").read_bytes() == b"new"
    assert (root / "added.bin").read_bytes() == b"added"
    assert not (root / "remove.bin").exists()
