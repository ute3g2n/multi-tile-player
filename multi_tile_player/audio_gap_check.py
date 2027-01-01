"""Run the optional opening check without waiting on file I/O in the UI."""

from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from queue import SimpleQueue
from threading import BoundedSemaphore, Thread
from time import perf_counter_ns

from PySide6.QtCore import QObject, QTimer, Qt

from .audio_gaps import needs_audio_bypass

CHECK_BUDGET_MS = 20
CHECK_POLL_MS = 1
_WORKER_COUNT = 5
_worker_slots = BoundedSemaphore(_WORKER_COUNT)
_jobs: SimpleQueue[Callable[[], None]] = SimpleQueue()


def _run_checks() -> None:
    while True:
        _jobs.get()()


# Start workers at import, before the window can accept an opening request.
# A stalled disk or share must not block application shutdown.
for _ in range(_WORKER_COUNT):
    Thread(target=_run_checks, name="audio-gap-check", daemon=True).start()


def request_audio_gap_check(owner: QObject, path: Path, target_ms: int, finished: Callable[[bool], None]) -> None:
    deadline = perf_counter_ns() + CHECK_BUDGET_MS * 1_000_000
    slots = _worker_slots
    if not slots.acquire(blocking=False):
        QTimer.singleShot(0, owner, lambda: finished(False))
        return

    result: Future[bool] = Future()

    def read_index() -> None:
        try:
            bypass = needs_audio_bypass(path, target_ms) if perf_counter_ns() < deadline else False
            result.set_result(bypass and perf_counter_ns() < deadline)
        except Exception:
            # An optional probe must never prevent the normal seek.
            result.set_result(False)
        finally:
            slots.release()

    timer = QTimer(owner)
    timer.setTimerType(Qt.TimerType.PreciseTimer)

    def collect() -> None:
        complete = result.done()
        if not complete and perf_counter_ns() < deadline:
            return
        timer.stop()
        timer.deleteLater()
        finished(complete and result.result())

    timer.timeout.connect(collect)
    _jobs.put(read_index)
    timer.start(CHECK_POLL_MS)
