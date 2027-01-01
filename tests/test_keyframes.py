from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from threading import Event, Semaphore, get_ident
from time import perf_counter_ns

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QTimer
from PySide6.QtTest import QTest

from multi_tile_player import keyframes


@pytest.mark.unit
def test_ffprobe_keyframes_use_the_normalized_playback_clock(tmp_path, monkeypatch):
    path = tmp_path / "clip.mts"
    path.touch()
    executable = tmp_path / "ffprobe.exe"
    monkeypatch.setattr(keyframes, "_probe_executable", lambda: executable)
    calls = []

    def probe(actual_executable, actual_path, options, deadline_ns):
        assert actual_path == path and actual_executable == executable
        calls.append(options)
        if options == ["-select_streams", "V", "-show_entries", "format=start_time:stream=index"]:
            return {"format": {"start_time": "1.420289"}, "streams": [{"index": 0}]}
        return {"packets": [
            {"pts_time": "6074.333533", "flags": "K__"},
            {"pts_time": "6066.091967", "flags": "K__"},
            {"pts_time": "6067.091967", "flags": "KD_"},
            {"pts_time": "6068.091967", "flags": "___"},
            {"pts_time": "6057.750300", "flags": "K__"},
            {"pts_time": "nan", "flags": "K__"},
            None,
        ]}

    monkeypatch.setattr(keyframes, "_probe_json", probe)
    assert keyframes._previous_keyframe(path, 6_070_276, perf_counter_ns() + 1_000_000_000) == 6_064_672
    assert len(calls) == 2
    assert calls[1][:4] == ["-read_intervals", "6056.696289%6071.796289", "-select_streams", "V:0"]


@pytest.mark.unit
def test_unsupported_clock_has_no_keyframe_result(tmp_path, monkeypatch):
    path = tmp_path / "clip.mts"
    path.touch()
    monkeypatch.setattr(keyframes, "_probe_executable", lambda: tmp_path / "ffprobe")
    calls = []

    def probe(*args):
        calls.append(args)
        return {"format": {"start_time": "N/A"}, "streams": [{"index": 0}]}

    monkeypatch.setattr(keyframes, "_probe_json", probe)
    assert keyframes._previous_keyframe(path, 60_000, perf_counter_ns() + 1_000_000_000) is None
    assert len(calls) == 1


@pytest.mark.unit
def test_multiple_video_streams_have_no_keyframe_result(tmp_path, monkeypatch):
    path = tmp_path / "clip.mts"
    path.touch()
    monkeypatch.setattr(keyframes, "_probe_executable", lambda: tmp_path / "ffprobe")
    monkeypatch.setattr(
        keyframes, "_probe_json",
        lambda *_: {"format": {"start_time": "0"}, "streams": [{"index": 0}, {"index": 2}]},
    )
    assert keyframes._previous_keyframe(path, 60_000, perf_counter_ns() + 1_000_000_000) is None


@pytest.mark.unit
def test_probe_uses_local_input_and_remaining_deadline(tmp_path, monkeypatch):
    executable = tmp_path / "ffprobe.exe"
    path = tmp_path / "file name.mts"

    def run(args, *, timeout, **kwargs):
        assert args[0] == str(executable) and args[-2:] == ["-i", str(path)]
        assert args[args.index("-protocol_whitelist") + 1] == "file"
        assert "mpegts" in args[args.index("-format_whitelist") + 1].split(",")
        assert 0 < timeout <= 1 and not kwargs.get("shell")
        return CompletedProcess(args, 0, b'{"format":{"start_time":"0.000000"}}')

    monkeypatch.setattr(keyframes.subprocess, "run", run)
    assert keyframes._probe_json(executable, path, [], perf_counter_ns() + 1_000_000_000) == {
        "format": {"start_time": "0.000000"},
    }


@pytest.mark.qml
def test_keyframe_lookup_delivers_results_on_the_gui_thread(app, monkeypatch):
    owner = QObject()
    gui_thread = get_ident()
    loop = QEventLoop()
    results = []
    seen = []

    def lookup(path, target, deadline):
        seen.append((get_ident(), path, target))
        return 900

    def finished(result):
        results.append((get_ident(), result))
        loop.quit()

    monkeypatch.setattr(keyframes, "_previous_keyframe", lookup)
    keyframes.request_previous_keyframe(owner, Path("clip.mts"), 1000, finished)
    assert not results
    QTimer.singleShot(1500, loop, loop.quit)
    loop.exec()
    assert len(seen) == 1 and seen[0][0] != gui_thread and seen[0][1:] == (Path("clip.mts"), 1000)
    assert results == [(gui_thread, 900)]


@pytest.mark.qml
def test_slow_keyframe_lookup_returns_none_and_ignores_late_result(app, monkeypatch):
    owner = QObject()
    entered, release, left = Event(), Event(), Event()
    loop = QEventLoop()
    results = []

    def lookup(*_):
        entered.set()
        release.wait(1.5)
        left.set()
        return 900

    def finished(label, result):
        results.append((label, result))
        if len(results) == 2:
            loop.quit()

    monkeypatch.setattr(keyframes, "_slot", Semaphore(1))
    monkeypatch.setattr(keyframes, "_previous_keyframe", lookup)
    monkeypatch.setattr(keyframes, "LOOKUP_BUDGET_MS", 90)
    try:
        keyframes.request_previous_keyframe(owner, Path("one.mts"), 1000, lambda value: finished("first", value))
        assert entered.wait(1)
        keyframes.request_previous_keyframe(owner, Path("two.mts"), 1000, lambda value: finished("second", value))
        QTimer.singleShot(1000, loop, loop.quit)
        loop.exec()
        assert sorted(results) == [("first", None), ("second", None)]
    finally:
        release.set()
        left.wait(2)
    QTest.qWait(25)
    assert len(results) == 2


@pytest.mark.qml
def test_subprocess_failure_and_owner_deletion(app, monkeypatch):
    def lookup(*_):
        raise TimeoutExpired("ffprobe", 0.1)

    monkeypatch.setattr(keyframes, "_previous_keyframe", lookup)
    owner = QObject()
    results = []
    loop = QEventLoop()

    def finished(result):
        results.append(result)
        loop.quit()

    keyframes.request_previous_keyframe(owner, Path("clip.mts"), 1000, finished)
    QTimer.singleShot(1000, loop, loop.quit)
    loop.exec()
    assert results == [None]

    keyframes.request_previous_keyframe(owner, Path("clip.mts"), 1000, finished)
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QTest.qWait(25)
    assert results == [None]
