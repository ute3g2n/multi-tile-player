"""Look up the previous video keyframe for a bounded seek recovery."""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import Future
from math import isfinite
from pathlib import Path
from queue import SimpleQueue
from threading import Semaphore, Thread
from time import perf_counter_ns

from PySide6.QtCore import QObject, QTimer, Qt

LOOKUP_BUDGET_MS = 350
LOOKBACK_SECONDS = 15
_POLL_MS = 4
_DEMUXERS = "mov,mp4,m4a,3gp,3g2,mj2,mpegts,matroska,webm,avi"
_slot = Semaphore(1)
_jobs: SimpleQueue[Callable[[], None]] = SimpleQueue()


def _run_jobs() -> None:
    while True:
        _jobs.get()()


# Start before the GUI accepts requests. A stalled probe must not block exit.
Thread(target=_run_jobs, name="keyframe-probe", daemon=True).start()


def _probe_executable() -> Path | None:
    name = "ffprobe.exe" if sys.platform == "win32" else "ffprobe"
    # Only use the user's explicit PATH directories, not the current directory.
    for entry in os.get_exec_path():
        directory = Path(entry.strip('"'))
        if not directory.is_absolute():
            continue
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _probe_json(executable: Path, path: Path, options: list[str], deadline_ns: int) -> dict[str, object]:
    remaining = (deadline_ns - perf_counter_ns()) / 1_000_000_000
    if remaining <= 0:
        return {}
    result = subprocess.run(
        [str(executable), "-v", "error", "-protocol_whitelist", "file", "-format_whitelist", _DEMUXERS,
         *options, "-of", "json", "-i", str(path)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=remaining, check=True, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    data = json.loads(result.stdout)
    return data if isinstance(data, dict) else {}


def _timestamp(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if isfinite(seconds) and abs(seconds) <= 1_000_000_000 else None


def _previous_keyframe(path: Path, target_ms: int, deadline_ns: int) -> int | None:
    if target_ms <= 0 or not path.is_absolute() or not path.is_file():
        return None
    executable = _probe_executable()
    if executable is None:
        return None
    # The caller does not identify a stream by its container index.
    # An unambiguous video stream is required before trusting its keyframes.
    metadata = _probe_json(
        executable, path, ["-select_streams", "V", "-show_entries", "format=start_time:stream=index"], deadline_ns,
    )
    streams = metadata.get("streams")
    if not isinstance(streams, list) or len(streams) != 1:
        return None
    raw_format = metadata.get("format")
    origin = _timestamp(raw_format.get("start_time")) if isinstance(raw_format, dict) else None
    if origin is None:
        return None

    target = target_ms / 1000 + origin
    lower = max(origin, target - LOOKBACK_SECONDS)
    start = f"{lower:.6f}" if lower > 0 else ""
    packets = _probe_json(
        executable, path,
        ["-read_intervals", f"{start}%{target + 0.1:.6f}", "-select_streams", "V:0",
         "-show_packets", "-show_entries", "packet=pts_time,flags"], deadline_ns,
    ).get("packets")
    if not isinstance(packets, list):
        return None

    latest = None
    for packet in packets:
        if not isinstance(packet, dict):
            continue
        flags = packet.get("flags")
        timestamp = _timestamp(packet.get("pts_time"))
        if not isinstance(flags, str) or "K" not in flags or "D" in flags or timestamp is None:
            continue
        if lower <= timestamp <= target and (latest is None or timestamp > latest):
            latest = timestamp
    return round((latest - origin) * 1000) if latest is not None else None


def request_previous_keyframe(
    owner: QObject, path: Path, target_ms: int, finished: Callable[[int | None], None],
) -> None:
    deadline_ns = perf_counter_ns() + LOOKUP_BUDGET_MS * 1_000_000
    slot = _slot
    if not slot.acquire(blocking=False):
        QTimer.singleShot(0, owner, lambda: finished(None))
        return

    result: Future[int | None] = Future()

    def lookup() -> None:
        try:
            keyframe = _previous_keyframe(path, target_ms, deadline_ns)
            result.set_result(keyframe if perf_counter_ns() < deadline_ns else None)
        except (OSError, ValueError, subprocess.SubprocessError):
            result.set_result(None)
        finally:
            slot.release()

    timer = QTimer(owner)
    timer.setTimerType(Qt.TimerType.PreciseTimer)

    def collect() -> None:
        complete = result.done()
        if not complete and perf_counter_ns() < deadline_ns:
            return
        timer.stop()
        timer.deleteLater()
        finished(result.result() if complete else None)

    timer.timeout.connect(collect)
    _jobs.put(lookup)
    timer.start(_POLL_MS)
