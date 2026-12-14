# ADR-0302: Run Sync media tools at low priority on POSIX

- Status: Accepted
- Date: 2026-12-13

## Context

`run_media_tool(low_priority=True)` only added the Windows
`BELOW_NORMAL_PRIORITY_CLASS` creation flag. On macOS and Linux it did nothing,
and Sync's conversion and verification FFmpeg runs did not request it. Encoders
on every core competed with the Qt event loop.

## Decision

After `Popen` returns, call `os.setpriority(os.PRIO_PROCESS, pid, 10)` on the
child. `preexec_fn` is rejected because Python documents it as unsafe in a
multi-threaded process, and this app runs Qt, reader and worker threads.
Wrapping the command in `nice` would change argv, the reported process and the
`pass_fds` descriptor path. `setpriority` on the child's pid needs neither.
The call is best effort: a missing function or an `OSError` keeps normal
priority. Raising niceness needs no privilege. The window before the call is
microseconds and FFmpeg creates its worker threads later, which inherit the
niceness (on Linux niceness is per thread; the main thread is the one set).
Windows behaviour is unchanged.

Sync's FFmpeg conversion and verification in `MediaTranscoder.prepare`
(`media/transcoding.py`) and the chaptered Album encode
(`chaptered_conversion.py`) now pass `low_priority=True`.

Eight earlier `low_priority=True` callers are also niced on POSIX from now on:
persistent analysis worker (`phase_worker_session.py`), Genius analysis, two
calls (`genius_analysis.py`), instrument-analysis runtime health check
(`phase_runtime_install.py`), fingerprinting, two calls
(`host_media_fingerprint.py`), container artwork (`container_artwork.py`) and
video artwork (`video_artwork.py`). All are long or background work that
reports progress and runs off the GUI thread. The health check downloads and
loads a model under a 1800 s deadline in a setup worker, so it keeps low
priority. Short probes the GUI waits on (inspection, tool setup checks, GPU
query) stay at normal priority.

## Preparation worker count

Sync preparation uses `available_compute_threads()` workers (cap 16) and gives
each job `compute threads // workers` FFmpeg threads, at least one. Raising the
pool above the CPU count would not add parallel I/O wait coverage: with one
thread per job the budget is already exhausted, so extra jobs would only
oversubscribe cores, and video jobs are multi-threaded. The count is unchanged.

## Consequences

Under CPU contention, such as every core busy on a Linux desktop, the Qt event
loop should get more time relative to encoders. A quick test on macOS showed no
measurable effect, so this ADR claims no measured UI improvement. Sync may be
slightly slower only while the machine is otherwise busy. Tests assert child
niceness on POSIX, the no-op without `setpriority`, and that conversion and
verification request low priority.
