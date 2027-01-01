from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSize
from PySide6.QtMultimedia import QMediaMetaData, QMediaPlayer, QVideoFrame, QVideoFrameFormat, QVideoSink

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("duration", "mode", "minutes", "expected", "unknown"), [
    (1_800_000, "random", 0, 0, False),
    (1_799_999, "random", 0, 0, False),
    (1_801_234, "random", 0, 1234, False),
    (180_000, "from_start", 0, 0, False),
    (180_000, "from_start", 1, 60_000, False),
    (180_000, "from_start", 3, 179_999, False),
    (180_000, "from_start", 9, 179_999, False),
    (180_000, "from_end", 0, 179_999, False),
    (180_000, "from_end", 1, 120_000, False),
    (180_000, "from_end", 3, 0, False),
    (180_000, "from_end", 9, 0, False),
    (0, "from_end", 1, 0, True),
    (0, "from_start", 1, 0, True),
    (0, "random", 0, 0, True),
])
def test_start_position_ms(duration, mode, minutes, expected, unknown):
    from multi_tile_player.playback import start_position

    def upper(lo, hi):
        assert lo == 0 and hi == 1234
        return hi

    result = start_position(duration, mode, minutes, upper)
    assert (result.position_ms, result.duration_unknown) == (expected, unknown)


class FakePlayer(QMediaPlayer):
    def __init__(self, parent):
        super().__init__(parent)
        self.calls = []
        self.length = 180_000
        self.at = 0
        self.can_seek = True
        self.track_duration = 0
        self.audio_count = 0
        self.audio_track = -1
        self.fail_on_pause = False
        self.rate = 1.0

    def playbackRate(self):
        return self.rate

    def setPlaybackRate(self, rate):
        self.rate = rate
        self.calls.append(("rate", rate))

    def setSource(self, source):
        self.calls.append(("source", source.toLocalFile()))

    def duration(self):
        return self.length

    def hasVideo(self):
        return True

    def activeVideoTrack(self):
        return 0 if self.track_duration else -1

    def videoTracks(self):
        if not self.track_duration:
            return []
        track = QMediaMetaData()
        track.insert(QMediaMetaData.Key.Duration, self.track_duration)
        return [track]

    def audioTracks(self):
        return [QMediaMetaData() for _ in range(self.audio_count)]

    def activeAudioTrack(self):
        return self.audio_track

    def setActiveAudioTrack(self, index):
        self.audio_track = index
        self.calls.append(("audio", index))

    def isSeekable(self):
        return self.can_seek

    def position(self):
        return self.at

    def setPosition(self, position):
        self.at = position
        self.calls.append(("seek", position))
        self.positionChanged.emit(position)

    def play(self):
        self.calls.append(("play",))

    def pause(self):
        self.calls.append(("pause",))
        if self.fail_on_pause:
            self.errorOccurred.emit(self.Error.ResourceError, "pause failed")

    def stop(self):
        self.calls.append(("stop",))

    def loaded(self):
        self.mediaStatusChanged.emit(self.MediaStatus.LoadedMedia)

    def ended(self):
        self.mediaStatusChanged.emit(self.MediaStatus.EndOfMedia)

    def frame(self, start_ms, end_ms):
        frame = QVideoFrame(QVideoFrameFormat(QSize(16, 16), QVideoFrameFormat.PixelFormat.Format_YUV420P))
        frame.setStartTime(start_ms * 1000)
        if end_ms is not None:
            frame.setEndTime(end_ms * 1000)
        self.videoSink().setVideoFrame(frame)


@pytest.fixture
def playback(app):
    from multi_tile_player.playback import TilePlayback

    players = []

    def player_factory(parent):
        player = FakePlayer(parent)
        players.append(player)
        return player

    controller = TilePlayback(player_factory=player_factory)
    controller.attach_output(QVideoSink(controller))
    yield controller, players
    controller.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_opens_paused_at_the_requested_frame_then_retains_on_end_and_replays(playback, monkeypatch):
    controller, players = playback
    assert controller.open_media(Path("test.mkv"), "test", "from_start", 1)
    player = players[-1]
    assert controller.state == "loading"
    assert not controller.frameVisible
    assert all(call[0] not in ("seek", "play") for call in player.calls)
    player.frame(0, 33)
    assert not controller.frameVisible
    player.loaded()
    assert player.calls[-2:] == [("seek", 60_000), ("play",)]
    assert player.audioOutput().isMuted()
    player.frame(0, 33)
    assert not controller.frameVisible
    pause_player = player.pause

    def pause_before_showing_frame():
        assert controller.state == "seeking"
        assert not controller.frameVisible
        pause_player()

    with monkeypatch.context() as patch:
        patch.setattr(player, "pause", pause_before_showing_frame)
        player.frame(60_000, 60_033)
    assert controller.state == "paused" and controller.frameVisible
    assert player.calls[-1] == ("pause",)
    assert not controller.wants_playback()
    assert not player.audioOutput().isMuted()
    controller.toggle()
    assert controller.state == "playing" and controller.frameVisible
    assert player.calls[-1] == ("play",)
    player.ended()
    assert controller.state == "ended" and controller.frameVisible
    assert not any(call[0] == "stop" for call in player.calls)
    controller.toggle()
    assert player.calls[-2:] == [("seek", 0), ("play",)]
    player.frame(179_967, 180_000)
    assert not controller.frameVisible
    player.frame(0, 33)
    assert controller.state == "playing"
    controller.close()
    assert controller.state == "empty" and not controller.frameVisible
    assert ("stop",) in player.calls and player.calls[-1] == ("source", "")
    assert not player.videoSink() and not player.audioOutput()


@pytest.fixture
def audio_checks(monkeypatch):
    calls = []
    monkeypatch.setattr("multi_tile_player.playback.request_audio_gap_check",
                        lambda _owner, path, target, callback: calls.append((path, target, callback)))
    return calls


@pytest.mark.parametrize(("minutes", "filename", "tracks", "active"), [
    (0, "normal.mp4", 1, 0),
    (1, "normal.mkv", 1, 0),
    (1, "normal.mp4", 0, -1),
    (1, "normal.mp4", 1, -1),
    (1, "normal.mp4", 2, 0),
])
def test_skips_audio_check_outside_supported_opening_cues(playback, audio_checks, minutes, filename, tracks, active):
    controller, players = playback
    controller.open_media(Path(filename), "test", "from_start", minutes)
    player = players[-1]
    player.audio_count, player.audio_track = tracks, active
    player.loaded()
    player.frame(minutes * 60_000, minutes * 60_000 + 33)
    assert controller.state == "paused"
    assert not audio_checks
    assert controller.seek(90_000)
    assert ("seek", 90_000) in player.calls
    assert not audio_checks and player.activeAudioTrack() == active


def test_temporary_audio_bypass_restores_only_after_confirmed_pause(playback, audio_checks, monkeypatch):
    controller, players = playback
    path = Path("gap.MP4")
    controller.open_media(path, "test", "from_end", 1)
    player = players[-1]
    player.audio_count, player.audio_track = 1, 0
    player.loaded()
    player.loaded()
    assert controller.state == "loading" and not controller.frameVisible
    assert not controller._timeout.isActive()
    assert len(audio_checks) == 1 and audio_checks[0][:2] == (path, 120_000)
    audio_checks[0][2](True)
    assert player.calls[-3:] == [("audio", -1), ("seek", 120_000), ("play",)]
    assert controller._timeout.isActive() and controller._timeout.interval() == 20_000

    monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PlayingState)
    player.frame(120_000, 120_033)
    assert player.calls[-1] == ("pause",)
    assert controller.state == "seeking" and player.activeAudioTrack() == -1
    assert not controller.frameVisible

    monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PausedState)
    player.playbackStateChanged.emit(player.PlaybackState.PausedState)
    assert player.calls[-2:] == [("pause",), ("audio", 0)]
    assert controller.state == "paused" and controller.frameVisible and controller.positionMs == 120_000
    assert not player.audioOutput().isMuted()


def test_stale_audio_check_cannot_affect_replacement_tile(playback, audio_checks):
    controller, players = playback
    controller.open_media(Path("first.mp4"), "first", "from_start", 1)
    first = players[-1]
    first.audio_count, first.audio_track = 1, 0
    first.loaded()
    controller.close()

    controller.open_media(Path("second.mp4"), "second", "from_start", 1)
    second = players[-1]
    second.audio_count, second.audio_track = 1, 0
    second.loaded()
    audio_checks[0][2](True)
    assert not any(call[0] in ("audio", "seek", "play") for player in players for call in player.calls)
    audio_checks[1][2](False)
    second.frame(60_000, 60_033)
    assert controller.state == "paused" and controller.frameVisible
    assert not any(call[0] == "audio" for call in second.calls)


def test_eof_audio_bypass_restores_after_final_frame_and_stop(playback, audio_checks):
    controller, players = playback
    controller.open_media(Path("tail.mp4"), "tail", "from_end", 0)
    player = players[-1]
    player.audio_count, player.audio_track = 1, 0
    player.loaded()
    assert audio_checks[0][1] == 179_999
    audio_checks[0][2](True)
    assert player.calls[-3:] == [("audio", -1), ("seek", 179_699), ("play",)]
    player.frame(179_900, None)
    assert player.activeAudioTrack() == -1
    player.ended()
    assert controller.state == "ended" and controller.frameVisible
    assert player.calls[-1] == ("audio", 0)


@pytest.mark.parametrize(("phase", "message"), [
    ("load", "動画の読み込み"),
    ("seek", "開始位置へのシーク"),
    ("pause", "一時停止待ち"),
])
def test_open_timeout_has_a_twenty_second_budget_and_reports_the_phase(playback, monkeypatch, phase, message):
    controller, players = playback
    assert controller.open_media(Path("test.mkv"), "test", "from_start", 1)
    player = players[-1]
    assert controller._timeout.isActive()
    assert controller._timeout.interval() == 20_000
    if phase != "load":
        controller._timeout.start(1)
        player.loaded()
        assert controller._timeout.interval() == 20_000
    if phase == "pause":
        monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PlayingState)
        controller._timeout.start(1)
        player.frame(60_000, 60_033)
        assert controller._timeout.interval() == 1
        assert not controller.frameVisible
    controller._timeout.timeout.emit()
    assert controller.state == "failed"
    assert controller.message == f"test: {message}がタイムアウトしました。"


def test_seek_when_paused_and_seek_to_end_then_replay(playback):
    controller, players = playback
    controller.open_media(Path("test.mkv"), "test", "random", 0)
    player = players[-1]
    player.loaded()
    player.frame(0, 33)
    assert controller.state == "paused"
    assert controller.seek(60_000)
    player.frame(145_000, 145_033)
    assert controller.state == "seeking"
    player.frame(60_000, 60_033)
    assert controller.state == "paused"
    assert player.calls[-1] == ("pause",)
    assert controller.seek(player.duration())
    player.frame(179_967, 180_000)
    assert controller.state == "ended" and controller.frameVisible
    controller.toggle()
    assert player.calls[-2:] == [("seek", 0), ("play",)]


@pytest.fixture
def opening_recovery(playback, monkeypatch):
    controller, players = playback
    requests = []

    def request(owner, path, target_ms, finished):
        assert owner is controller and path == Path("synthetic.mts").absolute()
        requests.append((target_ms, finished))

    monkeypatch.setattr("multi_tile_player.playback.request_previous_keyframe", request)
    assert controller.open_media(Path("synthetic.mts"), "synthetic", "from_start", 1)
    player = players[-1]
    player.loaded()
    return controller, player, requests


@pytest.mark.parametrize(("keyframe", "rewind"), [(54_500, 54_400), (None, 52_000)])
def test_opening_recovers_forward_landing_with_accelerated_preroll(opening_recovery, monkeypatch, keyframe, rewind):
    controller, player, requests = opening_recovery
    player.rate = 1.25
    player.frame(64_600, 64_633)
    assert controller.state == "seeking" and not controller.frameVisible
    assert player.audioOutput().isMuted()
    assert [target for target, _ in requests] == [60_000]

    # The keyframe lookup and the retry both use the existing seek deadline.
    monkeypatch.setattr(controller._timeout, "start", lambda *_: pytest.fail("seek deadline restarted"))
    requests[0][1](keyframe)
    assert player.calls[-3:] == [("rate", 2.0), ("seek", rewind), ("play",)]
    assert controller._timeout.interval() == 20_000
    player.frame(-1, None)
    player.frame(59_650, 59_683)
    player.frame(64_600, 64_633)
    assert len(requests) == 1
    assert not controller.frameVisible

    monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PlayingState)
    player.frame(59_990, 60_023)
    assert player.calls[-1] == ("pause",)
    assert not controller.frameVisible and player.rate == 2.0
    player.frame(60_720, 60_753)
    assert player.videoSink().videoFrame().startTime() == 60_720_000
    monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PausedState)
    player.playbackStateChanged.emit(player.PlaybackState.PausedState)
    assert controller.frameVisible and controller.state == "paused"
    assert player.videoSink().videoFrame().startTime() == 59_990_000
    assert player.calls[-1] == ("rate", 1.25)
    assert not player.audioOutput().isMuted()


def test_closing_during_opening_keyframe_lookup_ignores_late_result(opening_recovery):
    controller, player, requests = opening_recovery
    player.frame(64_600, 64_633)
    assert len(requests) == 1
    controller.close()
    requests[0][1](54_500)
    assert controller.state == "empty"
    assert [value for action, *value in player.calls if action == "seek"] == [[60_000]]
    assert not any(call[0] == "rate" for call in player.calls)


def test_opening_recovery_timeout_restores_rate_and_releases_tile(opening_recovery):
    controller, player, requests = opening_recovery
    player.frame(64_600, 64_633)
    requests[0][1](54_500)
    assert player.rate == 2.0
    controller._timeout.timeout.emit()
    assert controller.state == "failed" and not controller.frameVisible
    assert "開始位置へのシーク" in controller.message
    assert player.rate == 1.0 and player.audioOutput() is None


def test_opening_recovery_restores_audio_and_rate_after_pausing(playback, audio_checks, monkeypatch):
    controller, players = playback
    monkeypatch.setattr("multi_tile_player.playback.request_previous_keyframe",
                        lambda _owner, _path, _pos, finished: finished(54_500))
    assert controller.open_media(Path("gap.mp4"), "gap", "from_start", 1)
    player = players[-1]
    player.audio_count, player.audio_track = 1, 0
    player.loaded()
    audio_checks[0][2](True)
    player.frame(64_600, 64_633)
    assert player.rate == 2.0 and player.activeAudioTrack() == -1
    monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PlayingState)
    player.frame(60_000, 60_033)
    assert not controller.frameVisible
    assert player.rate == 2.0 and player.activeAudioTrack() == -1
    monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PausedState)
    player.playbackStateChanged.emit(player.PlaybackState.PausedState)
    assert controller.frameVisible and controller.state == "paused"
    assert player.calls[-2:] == [("audio", 0), ("rate", 1.0)]


def test_ordinary_corrective_seek_allows_time_to_decode_the_preroll(playback):
    controller, players = playback
    assert controller.open_media(Path("synthetic.mts"), "synthetic", "from_start", 0)
    player = players[-1]
    player.loaded()
    player.frame(0, 33)
    assert controller.seek(60_000)
    seek_timeout = controller._timeout.interval()

    player.at = 67_800
    player.frame(67_800, 67_833)
    QCoreApplication.processEvents()

    command, retry_ms = player.calls[-2]
    assert command == "seek" and retry_ms < 60_000
    assert controller._timeout.interval() >= seek_timeout + 60_000 - retry_ms


def test_corrective_seek_keeps_paused_preview_muted_until_target(playback):
    controller, players = playback
    assert controller.open_media(Path("synthetic.mts"), "synthetic", "from_start", 0)
    player = players[-1]
    player.loaded()
    player.frame(0, 33)
    assert controller.seek(60_000)
    assert player.calls[-1] == ("seek", 60_000)

    player.at = 64_600
    player.frame(64_600, 64_633)
    QCoreApplication.processEvents()
    assert player.calls[-1] == ("play",)
    assert controller.state == "seeking" and not controller.frameVisible
    assert player.audioOutput().isMuted()

    player.frame(59_990, 60_023)
    assert player.calls[-1] == ("pause",)
    assert controller.state == "paused" and controller.frameVisible
    assert not player.audioOutput().isMuted()


@pytest.fixture
def move_recovery(playback, monkeypatch):
    controller, players = playback
    requests = []

    def request(owner, path, target_ms, finished):
        assert owner is controller and path == Path("synthetic.mts").absolute()
        requests.append((target_ms, finished))

    monkeypatch.setattr("multi_tile_player.playback.request_previous_keyframe", request)
    assert controller.open_media(Path("synthetic.mts"), "synthetic", "from_start", 0)
    player = players[-1]
    player.loaded()
    player.frame(0, 33)
    assert controller.state == "paused"
    return controller, player, requests


@pytest.mark.parametrize(("keyframe_ms", "rewind_ms"), [(54_400, 54_300), (None, 52_000)])
def test_move_recovers_forward_preview_even_when_clock_stays_at_target(
    move_recovery, monkeypatch, keyframe_ms, rewind_ms,
):
    controller, player, requests = move_recovery
    player.rate = 1.25
    assert controller.seek(60_000, pause=True)
    player.frame(62_637, 62_670)
    player.frame(63_000, 63_033)
    assert [target for target, _ in requests] == [60_000]
    assert player.at == 60_000
    assert controller.state == "seeking" and not controller.frameVisible

    requests[0][1](keyframe_ms)
    assert player.calls[-3:] == [("rate", 2.0), ("seek", rewind_ms), ("play",)]
    assert controller._timeout.interval() == 8_000
    assert player.audioOutput().isMuted()
    player.frame(62_637, 62_670)
    assert len(requests) == 1 and not controller.frameVisible

    monkeypatch.setattr(player, "playbackState", lambda: QMediaPlayer.PlaybackState.PlayingState)
    player.frame(59_990, 60_023)
    assert player.calls[-1] == ("pause",)
    assert controller.state == "seeking" and not controller.frameVisible
    assert player.rate == 2.0 and player.audioOutput().isMuted()
    monkeypatch.setattr(player, "playbackState", lambda: player.PlaybackState.PausedState)
    player.playbackStateChanged.emit(QMediaPlayer.PlaybackState.PausedState)
    assert controller.state == "paused" and controller.frameVisible
    assert player.calls[-1] == ("rate", 1.25)
    assert not player.audioOutput().isMuted()


def test_move_does_not_lookup_a_keyframe_for_an_unrelated_preview(move_recovery):
    controller, player, requests = move_recovery
    assert controller.seek(60_000, pause=True)
    player.at = 20_000
    player.frame(62_637, 62_670)
    assert not requests
    assert controller.state == "seeking"
    player.frame(60_000, 60_033)
    assert controller.state == "paused" and controller.frameVisible
    assert player.rate == 1.0


@pytest.mark.parametrize("target_ms", [0, 60_000])
def test_move_waits_until_backend_acknowledges_pause(move_recovery, monkeypatch, target_ms):
    controller, player, requests = move_recovery
    state = QMediaPlayer.PlaybackState.PlayingState
    monkeypatch.setattr(player, "playbackState", lambda: state)
    seeks = [call for call in player.calls if call[0] == "seek"]

    assert controller.seek(target_ms, pause=True)
    if target_ms:
        player.frame(target_ms, target_ms + 33)
    else:
        # The already-correct frame needs no seek, but the native player
        # can still be playing after the grid requested a pause.
        assert [call for call in player.calls if call[0] == "seek"] == seeks
    assert not requests
    assert controller.state == "seeking"
    assert controller._timeout.isActive()
    assert player.calls[-1] == ("pause",)
    player.ended()
    assert controller.state == "seeking"
    player.playbackStateChanged.emit(QMediaPlayer.PlaybackState.PausedState)
    assert controller.state == "seeking"

    state = QMediaPlayer.PlaybackState.PausedState
    player.playbackStateChanged.emit(state)
    assert controller.state == "paused" and controller.frameVisible
    assert not controller._timeout.isActive()


def test_move_pause_at_existing_frame_uses_bounded_rollback(move_recovery, monkeypatch):
    controller, player, _ = move_recovery
    state = QMediaPlayer.PlaybackState.PlayingState
    monkeypatch.setattr(player, "playbackState", lambda: state)
    assert controller.seek(0, pause=True)
    controller._timeout.timeout.emit()
    assert controller.state == "seeking"
    assert "一時停止待ち" in controller.message

    state = QMediaPlayer.PlaybackState.PausedState
    player.playbackStateChanged.emit(state)
    assert controller.state == "paused"
    assert controller.positionMs == 0 and controller.frameVisible


def test_move_ignores_frames_before_the_backend_receives_the_seek(move_recovery):
    controller, player, requests = move_recovery

    def announce():
        if controller.state == "seeking" and player.at == 0:
            player.frame(60_000, 60_033)

    controller.changed.connect(announce)
    assert controller.seek(60_000, pause=True)
    assert player.calls[-1] == ("seek", 60_000)
    assert controller.state == "seeking" and not controller.frameVisible
    assert not requests


@pytest.mark.parametrize("clock_ms", [60_000, 40_000])
def test_move_ignores_old_frame_even_if_backend_reports_the_target(move_recovery, clock_ms):
    controller, player, requests = move_recovery
    assert controller.seek(60_000)
    player.frame(60_000, 60_033)
    assert controller.state == "paused"
    assert controller.seek(40_000, pause=True)

    player.at = clock_ms
    player.frame(60_000, 60_033)
    assert not requests and not controller.frameVisible
    player.at = 40_000
    player.frame(40_000, 40_033)
    assert controller.state == "paused" and controller.frameVisible


def test_move_to_zero_can_recover_a_forward_preview(move_recovery):
    controller, player, requests = move_recovery
    assert controller.seek(60_000)
    player.frame(60_000, 60_033)
    assert controller.seek(0, pause=True)
    player.frame(2_000, 2_033)
    assert [target for target, _ in requests] == [0]
    requests[0][1](None)
    assert player.calls[-3:] == [("rate", 2.0), ("seek", 0), ("play",)]
    player.frame(0, 33)
    assert controller.state == "paused" and controller.frameVisible
    assert player.rate == 1.0


def test_move_can_recover_large_overshoot_but_requires_a_timed_result(move_recovery):
    controller, player, requests = move_recovery
    assert controller.seek(60_000, pause=True)
    player.frame(80_000, 80_033)
    assert [target for target, _ in requests] == [60_000]
    requests[0][1](54_400)
    player.frame(-1, None)
    assert controller.state == "seeking" and not controller.frameVisible
    assert player.rate == 2.0
    player.frame(59_990, 60_023)
    assert controller.state == "paused" and controller.frameVisible
    assert player.rate == 1.0


@pytest.mark.parametrize("ending", ["close", "timeout", "replace"])
def test_stale_move_keyframe_result_cannot_resume_playback(move_recovery, ending):
    controller, player, requests = move_recovery
    assert controller.seek(60_000, pause=True)
    player.frame(62_637, 62_670)
    assert len(requests) == 1
    if ending == "close":
        controller.close()
    elif ending == "timeout":
        controller._timeout.timeout.emit()
        assert controller.state == "paused" and controller.positionMs == 0
    else:
        assert controller.seek(80_000)
    calls = player.calls[:]
    requests[0][1](54_400)
    assert player.calls == calls


@pytest.mark.parametrize("ending", ["close", "timeout", "replace"])
def test_in_progress_move_recovery_restores_rate_on_abort(move_recovery, ending):
    controller, player, requests = move_recovery
    player.rate = 0.75
    assert controller.seek(60_000, pause=True)
    player.frame(62_637, 62_670)
    requests[0][1](54_400)
    assert player.rate == 2.0
    if ending == "close":
        controller.close()
        assert controller.state == "empty"
    elif ending == "timeout":
        controller._timeout.timeout.emit()
        assert controller.state == "paused"
        assert controller.positionMs == 0
        assert controller.frameVisible
        assert not player.audioOutput().isMuted()
    else:
        assert controller.seek(80_000)
        assert player.at == 80_000
    assert player.rate == 0.75


def test_timed_out_move_stays_pending_until_backend_confirms_pause(move_recovery, monkeypatch):
    controller, player, requests = move_recovery
    assert controller.seek(60_000, pause=True)
    player.frame(62_637, 62_670)
    requests[0][1](54_400)
    state = QMediaPlayer.PlaybackState.PlayingState
    monkeypatch.setattr(player, "playbackState", lambda: state)

    controller._timeout.timeout.emit()
    assert controller.state == "seeking" and not controller.frameVisible
    assert player.rate == 2.0 and player.audioOutput().isMuted()
    assert player.calls[-1] == ("pause",)

    state = QMediaPlayer.PlaybackState.PausedState
    player.playbackStateChanged.emit(state)
    assert controller.state == "paused" and controller.frameVisible
    assert controller.positionMs == 0 and player.rate == 1.0
    assert not player.audioOutput().isMuted()


@pytest.mark.parametrize("stop_succeeds", [True, False])
def test_move_rollback_stop_is_bounded(move_recovery, monkeypatch, stop_succeeds):
    controller, player, requests = move_recovery
    assert controller.seek(60_000, pause=True)
    player.frame(62_637, 62_670)
    requests[0][1](54_400)
    state = QMediaPlayer.PlaybackState.PlayingState
    stop = player.stop

    def attempt_stop():
        nonlocal state
        stop()
        if stop_succeeds:
            state = QMediaPlayer.PlaybackState.StoppedState
            player.playbackStateChanged.emit(state)

    monkeypatch.setattr(player, "playbackState", lambda: state)
    monkeypatch.setattr(player, "stop", attempt_stop)
    controller._timeout.timeout.emit()  # The original move timeout requests pause.
    assert controller.state == "seeking"
    controller._timeout.timeout.emit()  # An unacknowledged pause triggers stop.
    assert ("stop",) in player.calls
    if stop_succeeds:
        assert controller.state == "paused" and controller.frameVisible and controller.positionMs == 0
    else:
        assert controller.state == "seeking"
        controller._timeout.timeout.emit()
        assert controller.state == "failed" and not controller.frameVisible
        assert "一時停止を確認できなかった" in controller.message
    assert player.rate == 1.0


def test_play_requested_during_paused_correction_survives_synchronous_frame(playback, monkeypatch):
    controller, players = playback
    assert controller.open_media(Path("synthetic.mts"), "synthetic", "from_start", 0)
    player = players[-1]
    player.loaded()
    player.frame(0, 33)
    assert controller.seek(60_000)
    player.at = 64_600
    player.frame(64_600, 64_633)
    controller.set_playing(True)
    set_position = player.setPosition

    def deliver_frame_during_seek(position):
        set_position(position)
        player.at = 60_000
        player.frame(60_000, 60_033)

    monkeypatch.setattr(player, "setPosition", deliver_frame_during_seek)
    QCoreApplication.processEvents()
    assert controller.state == "playing" and controller.frameVisible
    assert player.calls[-1] == ("play",)
    assert not player.audioOutput().isMuted()


def test_new_seek_supersedes_a_scheduled_corrective_seek(playback):
    controller, players = playback
    assert controller.open_media(Path("synthetic.mts"), "synthetic", "from_start", 1)
    player = players[-1]
    player.loaded()
    player.at = 64_600
    player.frame(64_600, 64_633)
    assert controller.seek(80_000)

    QCoreApplication.processEvents()
    assert player.calls[-2:] == [("seek", 80_000), ("play",)]
    assert controller.state == "seeking" and not controller.frameVisible
    assert player.audioOutput().isMuted()
    player.frame(80_000, 80_033)
    assert controller.state == "paused" and controller.frameVisible
    assert not player.audioOutput().isMuted()


def test_unknown_duration_falls_back_and_failure_releases_without_stale_updates(playback):
    controller, players = playback
    controller.open_media(Path("unknown.mkv"), "unknown", "from_end", 1)
    first = players[-1]
    first.length = 0
    first.loaded()
    assert first.calls[-1] == ("play",)
    assert "長さ" in controller.message
    first.errorOccurred.emit(QMediaPlayer.Error.FormatError, "bad codec")
    assert controller.state == "failed"
    assert "unknown" in controller.message and "bad codec" in controller.message
    assert first.audioOutput() is None
    controller.open_media(Path("next.mkv"), "next", "from_start", 0)
    first.ended()
    assert controller.state == "loading"
    assert players[-1] is not first


def test_unseekable_start_reports_reason_and_stays_hidden(playback):
    controller, players = playback
    controller.open_media(Path("test.mkv"), "test", "from_start", 1)
    player = players[-1]
    player.can_seek = False
    player.loaded()
    assert controller.state == "failed"
    assert not controller.frameVisible
    assert "シーク" in controller.message


def test_tail_cue_retains_valid_frame_without_end_timestamp(playback):
    controller, players = playback
    controller.open_media(Path("test.mkv"), "test", "from_end", 0)
    player = players[-1]
    player.track_duration = 178_000
    player.loaded()
    assert controller.durationMs == 178_000
    assert player.calls[-2:] == [("seek", 177_699), ("play",)]
    player.frame(177_900, None)
    player.videoSink().setVideoFrame(QVideoFrame())
    player.ended()
    assert controller.state == "ended" and controller.frameVisible


def test_tail_cue_without_any_valid_frame_reports_failure(playback):
    controller, players = playback
    controller.open_media(Path("test.mkv"), "test", "from_end", 0)
    player = players[-1]
    player.loaded()
    player.videoSink().setVideoFrame(QVideoFrame())
    player.ended()
    assert controller.state == "failed" and not controller.frameVisible
    assert "映像を表示できません" in controller.message


@pytest.mark.parametrize("during_seek", [False, True])
def test_synchronous_pause_failure_cannot_restore_released_state(playback, during_seek):
    controller, players = playback
    controller.open_media(Path("test.mkv"), "test", "random", 0)
    player = players[-1]
    player.loaded()
    player.frame(0, 33)
    if during_seek:
        assert controller.seek(60_000)
        player.fail_on_pause = True
        player.frame(60_000, 60_033)
    else:
        controller.set_playing(True)
        player.fail_on_pause = True
        controller.toggle()
    assert controller.state == "failed" and not controller.frameVisible
    assert "pause failed" in controller.message
