from pathlib import Path
from threading import BoundedSemaphore, Event, get_ident
from time import sleep

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QTimer
from PySide6.QtTest import QTest

from multi_tile_player import audio_gap_check

pytestmark = pytest.mark.qml


def test_audio_gap_result_is_delivered_on_the_gui_thread(app, monkeypatch):
    owner = QObject()
    gui_thread = get_ident()
    worker_threads = []
    results = []
    loop = QEventLoop()

    def read_index(path, target_ms):
        assert path == Path("clip.mp4") and target_ms == 60_000
        worker_threads.append(get_ident())
        return True

    def finished(result):
        results.append((get_ident(), result))
        loop.quit()

    monkeypatch.setattr(audio_gap_check, "CHECK_BUDGET_MS", 500)
    monkeypatch.setattr(audio_gap_check, "needs_audio_bypass", read_index)
    audio_gap_check.request_audio_gap_check(owner, Path("clip.mp4"), 60_000, finished)
    assert not results
    QTimer.singleShot(2000, loop, loop.quit)
    loop.exec()
    assert len(worker_threads) == 1 and worker_threads[0] != gui_thread
    assert results == [(gui_thread, True)]


def test_blocked_audio_check_times_out_and_late_result_is_ignored(app, monkeypatch):
    owner = QObject()
    worker_started = Event()
    release_read = Event()
    worker_finished = Event()
    requests = []
    results = []
    loop = QEventLoop()

    def read_index(path, target_ms):
        requests.append(path.name)
        worker_started.set()
        try:
            return release_read.wait(2)
        finally:
            worker_finished.set()

    def finished(slot, result):
        results.append((slot, result))
        if len(results) == 2:
            loop.quit()

    monkeypatch.setattr(audio_gap_check, "_worker_slots", BoundedSemaphore(1))
    monkeypatch.setattr(audio_gap_check, "needs_audio_bypass", read_index)
    try:
        audio_gap_check.request_audio_gap_check(owner, Path("slow.mp4"), 60_000, lambda result: finished(0, result))
        assert worker_started.wait(1)
        audio_gap_check.request_audio_gap_check(owner, Path("next.mp4"), 60_000, lambda result: finished(1, result))
        QTimer.singleShot(1000, loop, loop.quit)
        loop.exec()
        assert sorted(results) == [(0, False), (1, False)]
        assert requests == ["slow.mp4"]
    finally:
        release_read.set()
        worker_finished.wait(2)
    QTest.qWait(35)
    assert len(results) == 2


def test_completed_audio_check_survives_delayed_gui_delivery(app, monkeypatch):
    owner = QObject()
    completed = Event()
    results = []
    deadline_ms = 200

    def read_index(*_):
        completed.set()
        return True

    monkeypatch.setattr(audio_gap_check, "CHECK_BUDGET_MS", deadline_ms)
    monkeypatch.setattr(audio_gap_check, "needs_audio_bypass", read_index)
    audio_gap_check.request_audio_gap_check(owner, Path("clip.mp4"), 60_000, results.append)
    assert completed.wait(deadline_ms / 1000)
    sleep((deadline_ms + 20) / 1000)
    assert not results
    QTest.qWait(20)
    assert results == [True]


def test_deleting_owner_cancels_audio_gap_delivery(app, monkeypatch):
    owner = QObject()
    results = []
    monkeypatch.setattr(audio_gap_check, "needs_audio_bypass", lambda *_: True)
    audio_gap_check.request_audio_gap_check(owner, Path("clip.mp4"), 60_000, results.append)
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QTest.qWait(25)
    assert not results
