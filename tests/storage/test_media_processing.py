"""External tool cancellation, bounded diagnostics and private file lifetime."""

from __future__ import annotations

import hashlib
import io
import os
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from threading import get_ident
from typing import BinaryIO

import pytest

from storage import ConcurrentModificationError, HostPath, UnsafeFilesystemPathError
from storage.content_workspace import StagedContent, content_workspace
from storage.media_processing import (
    MediaToolError,
    MediaToolProgress,
    media_workspace,
    run_media_tool,
)


def test_large_prepared_batches_do_not_use_the_default_system_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    system_temp = tmp_path / "system-temp"
    system_temp.mkdir()
    cache = tmp_path / "cache"
    for name in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(cache))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))

    def isolated_home(cls: type[Path]) -> Path:
        return tmp_path / "home"

    monkeypatch.setattr(Path, "home", classmethod(isolated_home))
    monkeypatch.setattr(tempfile, "tempdir", str(system_temp))
    # Exercise the same retained context lifetime used by Sync preparation.
    outputs: list[Path] = []
    with ExitStack() as resources:
        for _ in range(16):
            workspace = resources.enter_context(
                media_workspace(checkpoint=lambda: None)
            )
            output = Path(workspace.output_path(".mp3"))
            output.write_bytes(bytes(256 * 1024))
            outputs.append(output)
        overflow = resources.enter_context(
            content_workspace(memory_budget=0, checkpoint=lambda: None)
        ).store(b"complete artwork and Photo overflow")
        assert isinstance(overflow, StagedContent)
        outputs.append(Path(overflow.path))
        assert all(path.exists() for path in outputs)
        assert not list(system_temp.iterdir())
    assert all(not path.exists() for path in outputs)


@pytest.mark.parametrize(
    ("payload", "limit", "expected"),
    [(b"oversized", 3, None), (b"short", 20, 10), (b"long", 20, 2), (b"", 20, None)],
)
def test_incoming_stream_limits_reject_and_clean_partial_files(
    payload: bytes,
    limit: int,
    expected: int | None,
) -> None:
    path: Path | None = None
    with (
        pytest.raises(ValueError),
        media_workspace(checkpoint=lambda: None) as workspace,
    ):
        path = Path(workspace.output_path(".mp3"))
        workspace.capture_stream(
            io.BytesIO(payload), ".mp3", max_bytes=limit, expected_size=expected
        )
    assert path is not None and not path.exists()


def test_incoming_stream_cancellation_cleans_partial_capture() -> None:
    cancelled = False
    path: Path | None = None

    def checkpoint() -> None:
        if cancelled:
            raise InterruptedError("cancelled")

    def progress(_size: int) -> None:
        nonlocal cancelled
        cancelled = True

    with (
        pytest.raises(InterruptedError),
        media_workspace(checkpoint=checkpoint) as workspace,
    ):
        path = Path(workspace.output_path(".mp3"))
        workspace.capture_stream(
            io.BytesIO(b"bytes"), ".mp3", max_bytes=100, progress=progress
        )
    assert path is not None and not path.exists()


def test_progress_is_delivered_while_tool_runs_on_the_calling_thread(
    tmp_path: Path,
) -> None:
    acknowledgement = tmp_path / "progress-received"
    caller = get_ident()
    updates: list[MediaToolProgress] = []

    def progress(update: MediaToolProgress) -> None:
        assert get_ident() == caller
        updates.append(update)
        acknowledgement.touch()

    result = run_media_tool(
        HostPath(sys.executable),
        (
            "-c",
            "import sys, time; from pathlib import Path; "
            "sys.stdout.write('out_t'); sys.stdout.flush(); "
            "sys.stdout.write('ime_us=2500000\\nspeed=2.50x\\nprogress=continue\\n'); sys.stdout.flush(); "
            "ack = Path(sys.argv[1]); "
            "exec('while not ack.exists(): time.sleep(0.01)'); "
            "print('out_time_us=5000000\\nspeed=3.0x\\nprogress=end'); "
            "sys.stderr.write('retained diagnostics')",
            str(acknowledgement),
        ),
        checkpoint=lambda: None,
        progress=progress,
        timeout_seconds=3,
    )
    assert updates[0] == MediaToolProgress(2.5, 2.5, False)
    assert updates[-1] == MediaToolProgress(5, 3, True)
    assert result.stdout == b""
    assert result.stderr == b"retained diagnostics"


def test_progress_records_are_bounded_without_accumulating_the_full_stream() -> None:
    updates: list[MediaToolProgress] = []
    run_media_tool(
        HostPath(sys.executable),
        (
            "-c",
            "print('out_time_us=1000\\nprogress=continue\\n' * 10000, end=''); print('out_time_us=2000\\nprogress=end')",
        ),
        checkpoint=lambda: None,
        progress=updates.append,
        max_output_bytes=64,
    )
    assert updates[-1] == MediaToolProgress(0.002, None, True)
    with pytest.raises(MediaToolError) as error:
        run_media_tool(
            HostPath(sys.executable),
            ("-c", "print('x' * 1000)"),
            checkpoint=lambda: None,
            progress=updates.append,
            max_output_bytes=64,
        )
    assert error.value.code == "media.tool_output_limit"


@pytest.mark.parametrize("value", ["N/A", "nan", "inf", "invalid"])
def test_unknown_progress_measurements_do_not_claim_completion(value: str) -> None:
    updates: list[MediaToolProgress] = []
    run_media_tool(
        HostPath(sys.executable),
        ("-c", f"print('out_time_us={value}\\nspeed={value}\\nprogress=end')"),
        checkpoint=lambda: None,
        progress=updates.append,
    )
    assert updates == [MediaToolProgress(None, None, True)]


def test_progress_callback_failure_kills_and_reaps_the_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = subprocess.Popen
    processes: list[subprocess.Popen[bytes]] = []

    def launch(
        args: list[str],
        *,
        stdin: int,
        stdout: int,
        stderr: int,
        creationflags: int,
        pass_fds: tuple[int, ...],
        env: dict[str, str],
    ) -> subprocess.Popen[bytes]:
        process = original(
            args,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            creationflags=creationflags,
            pass_fds=pass_fds,
            env=env,
        )
        processes.append(process)
        return process

    def progress(_update: MediaToolProgress) -> None:
        raise RuntimeError("progress consumer stopped")

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(RuntimeError, match="progress consumer stopped"):
        run_media_tool(
            HostPath(sys.executable),
            (
                "-c",
                "import time; print('out_time_us=1000\\nprogress=continue', flush=True); time.sleep(30)",
            ),
            checkpoint=lambda: None,
            progress=progress,
            timeout_seconds=3,
        )
    assert len(processes) == 1 and processes[0].poll() is not None


@pytest.mark.parametrize(
    ("program", "code", "timeout", "limit"),
    [
        ("import time; time.sleep(30)", "media.tool_timeout", 0.1, 4096),
        ("print('x' * 100000)", "media.tool_output_limit", 3, 1024),
        (
            "import sys; print('invalid input', file=sys.stderr); sys.exit(2)",
            "media.tool_failed",
            3,
            4096,
        ),
    ],
)
def test_external_tools_fail_with_bounded_diagnostics_and_reap_processes(
    monkeypatch: pytest.MonkeyPatch, program: str, code: str, timeout: float, limit: int
) -> None:
    original = subprocess.Popen
    processes: list[subprocess.Popen[bytes]] = []

    def launch(
        args: list[str],
        *,
        stdin: int,
        stdout: int,
        stderr: int,
        creationflags: int,
        pass_fds: tuple[int, ...],
        env: dict[str, str],
    ) -> subprocess.Popen[bytes]:
        process = original(
            args,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            creationflags=creationflags,
            pass_fds=pass_fds,
            env=env,
        )
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(MediaToolError) as error:
        run_media_tool(
            HostPath(sys.executable),
            ("-c", program),
            checkpoint=lambda: None,
            timeout_seconds=timeout,
            max_output_bytes=limit,
        )
    assert error.value.code == code
    assert len(str(error.value)) < 3000
    assert len(processes) == 1 and processes[0].poll() is not None


def test_cancellation_kills_and_reaps_running_tool(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = subprocess.Popen
    processes: list[subprocess.Popen[bytes]] = []

    def launch(
        args: list[str],
        *,
        stdin: int,
        stdout: int,
        stderr: int,
        creationflags: int,
        pass_fds: tuple[int, ...],
        env: dict[str, str],
    ) -> subprocess.Popen[bytes]:
        process = original(
            args,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            creationflags=creationflags,
            pass_fds=pass_fds,
            env=env,
        )
        processes.append(process)
        return process

    source = tmp_path / "source.bin"
    source.write_bytes(b"source")

    def checkpoint() -> None:
        if processes:
            raise RuntimeError("cancel requested")

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(RuntimeError, match="cancel requested"):
        run_media_tool(
            HostPath(sys.executable),
            ("-c", "import time; time.sleep(30)"),
            checkpoint=checkpoint,
            input_file=HostPath(source),
        )
    assert len(processes) == 1 and processes[0].poll() is not None
    source.unlink()


def test_rejected_byte_transforms_remove_staging_and_preserve_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.mp3"
    source.write_bytes(b"original")
    snapshot: Path | None = None
    with (
        pytest.raises(MediaToolError, match="limit"),
        media_workspace(checkpoint=lambda: None) as workspace,
    ):
        captured = workspace.capture(HostPath(source))
        snapshot = Path(captured.snapshot)
        workspace.transform_bytes(
            captured.snapshot, ".mp3", lambda data: data, max_bytes=3
        )
    assert source.read_bytes() == b"original"
    assert snapshot is not None
    assert not snapshot.exists()


def test_stream_transform_edits_only_private_copy_and_hashes_final_bytes(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.mp3"
    source.write_bytes(b"original")

    def update(stream: BinaryIO) -> None:
        stream.seek(0)
        stream.write(b"updated bytes")
        stream.truncate()

    with media_workspace(checkpoint=lambda: None) as workspace:
        with pytest.raises(ValueError, match="private files"):
            workspace.transform_stream(HostPath(source), update)
        captured = workspace.capture(HostPath(source))
        output = workspace.transform_stream(captured.snapshot, update)
        assert Path(output.snapshot).read_bytes() == b"updated bytes"
        assert output.fingerprint.size == len(b"updated bytes")
        assert output.fingerprint.sha256 == hashlib.sha256(b"updated bytes").hexdigest()
    assert source.read_bytes() == b"original"
    assert not Path(output.snapshot).exists()


def test_discard_output_preserves_sources_and_other_workspaces(tmp_path: Path) -> None:
    source = tmp_path / "source.mp3"
    source.write_bytes(b"original")
    with (
        media_workspace(checkpoint=lambda: None) as workspace,
        media_workspace(checkpoint=lambda: None) as other,
    ):
        captured = workspace.capture(HostPath(source))
        output = workspace.output_path(".mp3")
        foreign = other.output_path(".mp3")
        Path(output).write_bytes(b"partial")
        Path(foreign).write_bytes(b"unrelated")
        for protected in (HostPath(source), captured.snapshot, foreign):
            with pytest.raises(ValueError, match="workspace's output"):
                workspace.discard_output(protected)
        workspace.discard_output(output)
        workspace.discard_output(output)  # A failed tool may not create output.
        assert not Path(output).exists()
        assert Path(captured.snapshot).read_bytes() == b"original"
        assert Path(foreign).read_bytes() == b"unrelated"
        assert source.read_bytes() == b"original"


def test_discard_output_observes_cancellation() -> None:
    cancelled = False

    def checkpoint() -> None:
        if cancelled:
            raise InterruptedError("cancelled")

    with media_workspace(checkpoint=checkpoint) as workspace:
        output = workspace.output_path(".mp3")
        Path(output).write_bytes(b"partial")
        cancelled = True
        with pytest.raises(InterruptedError, match="cancelled"):
            workspace.discard_output(output)
        assert Path(output).read_bytes() == b"partial"


def test_tool_input_remains_seekable_and_preserves_selected_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"before-middle-after")
    result = run_media_tool(
        HostPath(sys.executable),
        (
            "-c",
            "import sys; "
            "f = open(sys.argv[1], 'rb'); f.seek(7); "
            "sys.stdout.buffer.write(f.read(6)); f.close()",
        ),
        input_file=HostPath(source),
        checkpoint=lambda: None,
    )
    assert result.stdout == b"middle" and result.returncode == 0
    assert source.read_bytes() == b"before-middle-after"


def test_tool_accepts_arguments_after_pinned_seekable_input(tmp_path: Path) -> None:
    source = tmp_path / "source with spaces.bin"
    source.write_bytes(b"before-middle-after")
    result = run_media_tool(
        HostPath(sys.executable),
        (
            "-c",
            "import sys; "
            "f = open(sys.argv[1], 'rb'); f.seek(int(sys.argv[2])); "
            "sys.stdout.buffer.write(f.read(int(sys.argv[3]))); f.close()",
        ),
        input_file=HostPath(source),
        arguments_after_input=("7", "6"),
        checkpoint=lambda: None,
    )
    assert result.stdout == b"middle" and result.returncode == 0
    assert source.read_bytes() == b"before-middle-after"


def test_tool_rejects_input_suffix_without_input_before_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def launch(*_args: object, **_kwargs: object) -> None:
        pytest.fail("An input suffix requires an input before process launch")

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(ValueError, match="require a pinned input"):
        run_media_tool(
            HostPath(sys.executable),
            ("-c", "print('unexpected')"),
            arguments_after_input=("suffix",),
            checkpoint=lambda: None,
        )


def test_unchecked_tool_returns_bounded_stderr_and_exit_status() -> None:
    result = run_media_tool(
        HostPath(sys.executable),
        ("-c", "import sys; sys.stderr.write('decoder error'); sys.exit(2)"),
        checkpoint=lambda: None,
        check=False,
        max_stderr_bytes=128,
    )
    assert result.returncode == 2
    assert result.stderr == b"decoder error"


def test_tool_rejects_linked_input_before_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, link = tmp_path / "source.bin", tmp_path / "link.bin"
    source.write_bytes(b"source")
    try:
        link.symlink_to(source)
    except OSError as error:
        pytest.skip(f"This Host cannot create a test symlink: {error}")

    def launch(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A linked source must be rejected before process launch")

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(UnsafeFilesystemPathError):
        run_media_tool(
            HostPath(sys.executable),
            ("-c", "print('unexpected')"),
            input_file=HostPath(link),
            checkpoint=lambda: None,
        )


@pytest.mark.skipif(os.name != "nt", reason="Windows denies replacement while pinned")
def test_windows_tool_input_stays_pinned_until_child_is_reaped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"source")
    original = subprocess.Popen

    def launch(
        args: list[str],
        *,
        stdin: int,
        stdout: int,
        stderr: int,
        creationflags: int,
        pass_fds: tuple[int, ...],
        env: dict[str, str],
    ) -> subprocess.Popen[bytes]:
        with pytest.raises(PermissionError):
            source.unlink()
        with pytest.raises(PermissionError):
            source.write_bytes(b"changed")
        return original(
            args,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            creationflags=creationflags,
            pass_fds=pass_fds,
            env=env,
        )

    monkeypatch.setattr(subprocess, "Popen", launch)
    result = run_media_tool(
        HostPath(sys.executable),
        ("-c", "import sys; sys.stdout.buffer.write(open(sys.argv[1], 'rb').read())"),
        input_file=HostPath(source),
        checkpoint=lambda: None,
    )
    assert result.stdout == b"source"
    source.unlink()


@pytest.mark.skipif(os.name == "nt", reason="POSIX descriptor inheritance")
def test_posix_child_reads_pinned_file_when_input_path_is_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, unrelated = tmp_path / "source.bin", tmp_path / "unrelated.bin"
    source.write_bytes(b"approved")
    unrelated.write_bytes(b"unapproved")
    original = subprocess.Popen
    processes: list[subprocess.Popen[bytes]] = []

    def launch(
        args: list[str],
        *,
        stdin: int,
        stdout: int,
        stderr: int,
        creationflags: int,
        pass_fds: tuple[int, ...],
        env: dict[str, str],
    ) -> subprocess.Popen[bytes]:
        source.rename(tmp_path / "original.bin")
        source.symlink_to(unrelated)
        process = original(
            args,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            creationflags=creationflags,
            pass_fds=pass_fds,
            env=env,
        )
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises((ConcurrentModificationError, UnsafeFilesystemPathError)):
        run_media_tool(
            HostPath(sys.executable),
            (
                "-c",
                "import sys; assert open(sys.argv[1], 'rb').read() == b'approved'",
            ),
            input_file=HostPath(source),
            checkpoint=lambda: None,
        )
    assert len(processes) == 1 and processes[0].returncode == 0


_REPORT_NICE = "import os; print(os.getpriority(os.PRIO_PROCESS, 0))"


@pytest.mark.skipif(os.name == "nt", reason="POSIX niceness")
@pytest.mark.parametrize("low_priority", [False, True])
def test_low_priority_lowers_posix_child_niceness(low_priority: bool) -> None:
    base = os.getpriority(os.PRIO_PROCESS, 0)
    result = run_media_tool(
        HostPath(sys.executable),
        ("-c", _REPORT_NICE),
        checkpoint=lambda: None,
        low_priority=low_priority,
        timeout_seconds=10,
    )
    assert int(result.stdout) == (max(base, 10) if low_priority else base)


def test_low_priority_without_setpriority_keeps_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(os, "setpriority", raising=False)
    result = run_media_tool(
        HostPath(sys.executable),
        ("-c", "print('ok')"),
        checkpoint=lambda: None,
        low_priority=True,
        timeout_seconds=10,
    )
    assert result.stdout.strip() == b"ok"
