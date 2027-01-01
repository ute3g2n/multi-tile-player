"""Playback and cueing for one in-app video tile."""

import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from PySide6.QtCore import QMetaObject, QObject, Property, Qt, QTimer, QUrl, Signal, SignalInstance, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer, QVideoFrame, QVideoSink

from .audio_gap_check import request_audio_gap_check
from .keyframes import request_previous_keyframe

MINUTE_MS = 60_000
OPEN_TIMEOUT_MS = 20_000
SEEK_TIMEOUT_MS = 8_000
END_PREROLL_MS = 300
FRAME_TOLERANCE_MS = 150
SEEK_PREROLL_MARGIN_MS = 1000
MAX_SEEK_OVERSHOOT_MS = 15_000
KEYFRAME_MARGIN_MS = 100
KEYFRAME_FALLBACK_PREROLL_MS = 8_000
KEYFRAME_RECOVERY_RATE = 2.0
MOVE_ROLLBACK_GRACE_MS = 250


@dataclass(frozen=True)
class StartPosition:
    position_ms: int
    duration_unknown: bool = False
    at_end: bool = False


def start_position(
    duration_ms: int, mode: str, minutes: int, choose: Callable[[int, int], int] = random.randint,
) -> StartPosition:
    if duration_ms <= 0:
        return StartPosition(0, duration_unknown=True)
    if mode == "random":
        limit = duration_ms - 30 * MINUTE_MS
        return StartPosition(choose(0, limit) if limit > 0 else 0)
    offset = minutes * MINUTE_MS
    position = offset if mode == "from_start" else duration_ms - offset
    return StartPosition(max(0, min(position, duration_ms - 1)), at_end=position >= duration_ms)


def video_track_duration(player: QMediaPlayer) -> int:
    index = player.activeVideoTrack()
    tracks = player.videoTracks()
    if 0 <= index < len(tracks):
        duration = tracks[index].value(QMediaMetaData.Key.Duration)
        if type(duration) is int and duration > 0:
            return duration
    return 0


@dataclass(frozen=True)
class MoveOrigin:
    position_ms: int
    frame: QVideoFrame
    ended: bool


@dataclass
class Cue:
    target_ms: int
    next_state: str
    seek_ms: int
    saw_tail_frame: bool = False
    paused_preview: bool = False
    corrections: int = 0
    correction_pending: bool = False
    move_origin: MoveOrigin | None = None
    opening: bool = False
    completing_pause: bool = False
    waiting_for_pause: bool = False
    restore_audio_track: int | None = None
    restore_playback_rate: float | None = None
    opening_frame: QVideoFrame | None = None
    move_seek_started: bool = False
    rollback_stopping: bool = False

    @property
    def timeout_ms(self) -> int:
        return OPEN_TIMEOUT_MS if self.opening else SEEK_TIMEOUT_MS


class TilePlayback(QObject):
    changed = Signal()
    positionChanged = Signal()

    def __init__(
        self, parent: QObject | None = None,
        player_factory: Callable[[QObject], QMediaPlayer] = QMediaPlayer,
    ):
        super().__init__(parent)
        self.setObjectName("tilePlayback")
        self._factory = player_factory
        self._output: QObject | None = None
        self._sink: QVideoSink | None = None
        self._player: QMediaPlayer | None = None
        self._cue: Cue | None = None
        self._state = "empty"
        self._frame_visible = False
        self._message = ""
        self._name = ""
        self._source_path: Path | None = None
        self._mode = "random"
        self._minutes = 0
        self._video_duration = 0
        self._restoring_move = False
        self._rollback_cue: Cue | None = None
        self._checking_open_audio = False
        self._timeout = QTimer(self)
        self._timeout.setTimerType(Qt.TimerType.PreciseTimer)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self._timed_out)

    @Property(str, notify=changed)
    def state(self) -> str:
        return self._state

    @Property(bool, notify=changed)
    def frameVisible(self) -> bool:
        return self._frame_visible

    @Property(str, notify=changed)
    def message(self) -> str:
        return self._message

    @Property(str, notify=changed)
    def name(self) -> str:
        return self._name

    @Property(float, notify=positionChanged)
    def positionMs(self) -> float:
        if self._player is None:
            return 0
        duration = self._duration()
        position = self._player.position()
        return min(position, duration) if duration > 0 else position

    @Property(float, notify=changed)
    def durationMs(self) -> float:
        return self._duration()

    def _duration(self) -> int:
        if self._player is None:
            return 0
        duration = self._player.duration()
        if self._video_duration and duration > 0:
            return min(duration, self._video_duration)
        return self._video_duration or duration

    @Slot(QObject)
    def attach_output(self, output: QObject) -> None:
        self._output = output

    def open_media(self, path: Path, name: str, mode: str, minutes: int) -> bool:
        if self._output is None or self._player is not None:
            return False
        self._name, self._mode, self._minutes = name, mode, minutes
        self._source_path = path.absolute()
        self._message = ""
        player = self._factory(self)
        self._player = player
        player.setObjectName("tileMediaPlayer")
        audio = QAudioOutput(player)
        audio.setMuted(True)
        player.setAudioOutput(audio)
        if isinstance(self._output, QVideoSink):
            player.setVideoSink(self._output)
        else:
            player.setVideoOutput(self._output)
        self._sink = player.videoSink()
        player.mediaStatusChanged.connect(lambda status: self._media_status(player, status, path))
        player.playbackStateChanged.connect(lambda state: self._playback_state(player, state))
        player.errorOccurred.connect(lambda _, message: self._on_error(player, message))
        player.durationChanged.connect(lambda _: self._notify_player(player, self.changed))
        player.positionChanged.connect(lambda _: self._notify_player(player, self.positionChanged))
        self._state = "loading"
        self._timeout.start(OPEN_TIMEOUT_MS)
        self.changed.emit()
        if player is self._player:
            player.setSource(QUrl.fromLocalFile(str(path.absolute())))
        return True

    def _notify_player(self, player: QMediaPlayer, signal: SignalInstance) -> None:
        if player is self._player and not self._restoring_move:
            signal.emit()

    def _playback_state(self, player: QMediaPlayer, state: QMediaPlayer.PlaybackState) -> None:
        if player is not self._player or state == QMediaPlayer.PlaybackState.PlayingState:
            return
        if self._rollback_cue is not None:
            if player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                self._finish_move_rollback(player)
            return
        cue = self._cue
        if (cue is not None and cue.waiting_for_pause
                and (cue.move_origin is None or player.playbackState() != QMediaPlayer.PlaybackState.PlayingState)):
            self._complete_cue(player, cue, already_stopped=True)

    def _media_status(self, player: QMediaPlayer, status: QMediaPlayer.MediaStatus, path: Path) -> None:
        if player is not self._player or self._restoring_move:
            return
        if status == QMediaPlayer.MediaStatus.LoadedMedia and self._state == "loading":
            if self._checking_open_audio:
                return
            if not player.hasVideo():
                self._fail("映像トラックが見つかりません。")
                return
            self._video_duration = video_track_duration(player)
            start = start_position(self._duration(), self._mode, self._minutes)
            if start.duration_unknown:
                self._message = f"{self._name}: 動画の長さを取得できないため先頭から再生します。"
            if start.position_ms and not player.isSeekable():
                self._fail("指定した開始位置にシークできません。")
                return
            self._begin_opening_cue(player, path, start)
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self._state == "seeking":
                cue = self._cue
                if cue is not None and cue.completing_pause:
                    if (cue.waiting_for_pause
                            and player.playbackState() != QMediaPlayer.PlaybackState.PlayingState):
                        self._complete_cue(player, cue, already_stopped=True)
                    return
                if cue is not None and cue.next_state == "ended" and cue.saw_tail_frame:
                    self._complete_cue(player, cue, already_stopped=True)
                else:
                    self._fail("指定位置の映像を表示できませんでした。")
            elif self._state in ("playing", "paused"):
                self._state = "ended"
                self.changed.emit()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._fail(player.errorString() or "動画を読み込めませんでした。")

    def _begin_opening_cue(self, player: QMediaPlayer, path: Path, start: StartPosition) -> None:
        next_state = "ended" if start.at_end else "paused"
        # Identify the selected track by requiring a single track in Qt and in
        # the MP4 index. The index check also confirms that the track uses AAC.
        if (
            not start.position_ms or path.suffix.lower() != ".mp4"
            or player.activeAudioTrack() != 0 or len(player.audioTracks()) != 1
        ):
            self._begin_cue(player, start.position_ms, next_state)
            return

        self._checking_open_audio = True
        self._timeout.stop()

        def checked(bypass: bool) -> None:
            if self._player is not player or not self._checking_open_audio:
                return
            restore_audio_track = None
            if bypass and player.activeAudioTrack() == 0 and len(player.audioTracks()) == 1:
                restore_audio_track = player.activeAudioTrack()
                player.setActiveAudioTrack(-1)
                if self._player is not player:
                    return
            self._checking_open_audio = False
            self._begin_cue(player, start.position_ms, next_state, restore_audio_track=restore_audio_track)

        request_audio_gap_check(self, path, start.position_ms, checked)

    def _begin_cue(
        self, player: QMediaPlayer, target_ms: int, next_state: str, *, move_origin: MoveOrigin | None = None,
        restore_audio_track: int | None = None,
    ) -> None:
        sink = self._sink
        if sink is None:
            self._fail("映像の出力先がありません。")
            return
        from_state = self._state
        paused_preview = next_state == "paused" and (
            from_state == "paused" or (self._cue is not None and self._cue.paused_preview)
        )
        opening = from_state == "loading" or (self._cue is not None and self._cue.opening)
        if self._cue is not None:
            restore_audio_track = self._cue.restore_audio_track
        self._restore_rate(player, self._cancel_cue())
        if self._player is not player or self._sink is not sink:
            return
        # Let the decoder produce the last frame instead of seeking beyond its timestamp.
        position = max(0, target_ms - END_PREROLL_MS) if next_state == "ended" else target_ms
        cue = Cue(
            target_ms, next_state, position, paused_preview=paused_preview,
            move_origin=move_origin, opening=opening, restore_audio_track=restore_audio_track,
        )
        self._cue = cue
        self._state = "seeking"
        self._frame_visible = False
        player.audioOutput().setMuted(True)
        self._timeout.start(cue.timeout_ms)
        sink.videoFrameChanged.connect(self._on_frame)
        self.changed.emit()
        if self._cue is not cue:
            return
        if from_state != "loading" or position:
            cue.move_seek_started = True
            player.setPosition(position)
        if self._cue is cue and not paused_preview:
            player.play()

    @Slot(QVideoFrame)
    def _on_frame(self, frame: QVideoFrame) -> None:
        player, cue = self._player, self._cue
        if player is None or cue is None or cue.correction_pending or cue.completing_pause or not frame.isValid():
            return
        target_us = cue.target_ms * 1000
        start_us, end_us = frame.startTime(), frame.endTime()
        origin = cue.move_origin
        if origin is not None and not cue.corrections:
            if not cue.move_seek_started or (
                start_us == origin.frame.startTime() and end_us == origin.frame.endTime()
                and not start_us <= target_us < end_us
            ):
                return
        if start_us < 0 and cue.restore_playback_rate is not None:
            return
        if cue.next_state == "ended":
            # Some outputs omit the end timestamp. Keep the last valid tail frame
            # at EOF even when no frame declares a range that contains the target.
            preroll_us = max(0, target_us - END_PREROLL_MS * 1000)
            if start_us >= preroll_us or end_us > preroll_us:
                cue.saw_tail_frame = True
        if start_us >= 0:
            contains_target = start_us <= target_us < end_us
            # A decoder may return the first frame after the requested time.
            close_after = target_us <= start_us <= target_us + FRAME_TOLERANCE_MS * 1000
            if not (contains_target or close_after):
                self._correct_overshoot(player, cue, start_us // 1000)
                return
        if cue.opening and cue.restore_playback_rate is not None:
            # Qt may deliver more frames while acknowledging the pause.
            cue.opening_frame = QVideoFrame(frame)
        self._complete_cue(player, cue)

    def _correct_overshoot(self, player: QMediaPlayer, cue: Cue, frame_ms: int) -> None:
        drift = frame_ms - cue.target_ms
        if cue.next_state == "ended" or cue.corrections >= 2 or drift <= FRAME_TOLERANCE_MS:
            return
        position = player.position()
        at_frame = abs(position - frame_ms) <= FRAME_TOLERANCE_MS
        move_preview = cue.move_origin is not None and cue.paused_preview and cue.next_state == "paused"
        if (cue.opening and cue.seek_ms > 0) or move_preview:
            # A seek can advance the frame while the clock still reports the
            # request. Either timestamp can corroborate the forward landing.
            if at_frame or abs(position - cue.target_ms) <= FRAME_TOLERANCE_MS:
                self._retry_keyframe_overshoot(player, cue)
            return
        if cue.seek_ms == 0 or not at_frame or drift > MAX_SEEK_OVERSHOOT_MS:
            return
        # Some indexed seeks land at a later decodable segment. Rewind the
        # backend request and decode muted up to the original display target.
        cue.correction_pending = True
        cue.corrections += 1
        cue.seek_ms = max(0, cue.seek_ms - drift - SEEK_PREROLL_MARGIN_MS)

        def retry() -> None:
            if self._cue is not cue or self._player is not player:
                return
            cue.correction_pending = False
            self._timeout.start(cue.timeout_ms + cue.target_ms - cue.seek_ms)
            player.setPosition(cue.seek_ms)
            if self._cue is cue:
                cue.paused_preview = False
                player.play()

        QTimer.singleShot(0, self, retry)

    def _retry_keyframe_overshoot(self, player: QMediaPlayer, cue: Cue) -> None:
        path = self._source_path
        if path is None:
            return
        cue.correction_pending = True
        cue.corrections = 2  # The accelerated recovery gets one attempt.

        def checked(keyframe_ms: int | None) -> None:
            if self._cue is not cue or self._player is not player:
                return
            if keyframe_ms is not None and 0 < cue.target_ms - keyframe_ms <= MAX_SEEK_OVERSHOOT_MS:
                before = keyframe_ms - KEYFRAME_MARGIN_MS
            else:
                before = cue.target_ms - KEYFRAME_FALLBACK_PREROLL_MS
            cue.seek_ms = max(0, before)
            cue.paused_preview = False
            cue.restore_playback_rate = player.playbackRate()
            player.setPlaybackRate(KEYFRAME_RECOVERY_RATE)
            if self._cue is not cue or self._player is not player:
                return
            cue.correction_pending = False
            player.setPosition(cue.seek_ms)
            if self._cue is cue and not cue.completing_pause:
                player.play()

        request_previous_keyframe(self, path, cue.target_ms, checked)

    def _complete_cue(self, player: QMediaPlayer, cue: Cue, *, already_stopped: bool = False) -> None:
        if (cue.opening or cue.move_origin is not None) and cue.next_state != "playing" and not already_stopped:
            # Publish the frame as ready after pausing has completed, keeping
            # any move origin available if the backend reports an error.
            cue.completing_pause = True
            player.pause()
            if self._cue is not cue or self._player is not player:
                return
            if player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                cue.waiting_for_pause = True
                return
            already_stopped = True
        if cue.restore_audio_track is not None:
            # Restoring the track may itself generate state or media status
            # callbacks. Keep the cue protected until that call returns.
            cue.completing_pause = True
            cue.waiting_for_pause = False
            player.setActiveAudioTrack(cue.restore_audio_track)
            if self._cue is not cue or self._player is not player:
                return
        if cue.restore_playback_rate is not None:
            cue.completing_pause = True
            cue.waiting_for_pause = False
            self._restore_rate(player, cue)
            if self._cue is not cue or self._player is not player:
                return
        self._cancel_cue()
        if cue.opening_frame is not None and self._sink is not None:
            self._sink.setVideoFrame(cue.opening_frame)
            if self._player is not player or self._cue is not None:
                return
        self._frame_visible = True
        self._state = cue.next_state
        if cue.next_state == "playing" and cue.paused_preview:
            player.play()
        elif cue.next_state != "playing" and not already_stopped:
            player.pause()
        if player is self._player:
            player.audioOutput().setMuted(False)
            self.changed.emit()

    @staticmethod
    def _restore_rate(player: QMediaPlayer, cue: Cue | None) -> None:
        if cue is not None and cue.restore_playback_rate is not None:
            rate, cue.restore_playback_rate = cue.restore_playback_rate, None
            player.setPlaybackRate(rate)

    def _cancel_cue(self) -> Cue | None:
        cue = self._cue
        if cue is not None and self._sink is not None:
            self._sink.videoFrameChanged.disconnect(self._on_frame)
        self._cue = None
        self._timeout.stop()
        return cue

    def _on_error(self, player: QMediaPlayer, message: str) -> None:
        if player is self._player:
            self._fail(message or "動画を再生できませんでした。")

    def _timed_out(self) -> None:
        if self._rollback_cue is not None:
            self._advance_move_rollback(self._rollback_cue)
            return
        cue = self._cue
        if self._state == "loading":
            phase = "動画の読み込み"
        elif cue is not None:
            if cue.waiting_for_pause:
                phase = "一時停止待ち"
            elif cue.opening:
                phase = "開始位置へのシーク"
            else:
                phase = "シーク"
        else:
            return
        self._fail(f"{phase}がタイムアウトしました。")

    def _fail(self, reason: str) -> None:
        if self._restoring_move:
            return
        self._message = f"{self._name}: {reason}"
        player, sink, cue = self._player, self._sink, self._cue
        if player is not None and sink is not None and cue is not None and cue.move_origin is not None:
            self._restore_move(player, cue)
            return
        self._release()
        self._state = "failed"
        self.changed.emit()

    def _restore_move(self, player: QMediaPlayer, cue: Cue) -> None:
        self._cancel_cue()
        self._restoring_move = True
        self._rollback_cue = cue
        self._timeout.start(MOVE_ROLLBACK_GRACE_MS)
        player.pause()
        if self._rollback_cue is cue and player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self._finish_move_rollback(player)

    def _advance_move_rollback(self, cue: Cue) -> None:
        player = self._player
        if player is None:
            return
        if player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self._finish_move_rollback(player)
        elif not cue.rollback_stopping:
            # A decoder that does not acknowledge pause still has a bounded stop attempt.
            cue.rollback_stopping = True
            self._timeout.start(MOVE_ROLLBACK_GRACE_MS)
            player.stop()
            if self._rollback_cue is cue and player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                self._finish_move_rollback(player)
        else:
            self._message += " 一時停止を確認できなかったため動画を閉じました。"
            self._release()
            self._state = "failed"
            self.changed.emit()

    def _finish_move_rollback(self, player: QMediaPlayer) -> None:
        cue, sink = self._rollback_cue, self._sink
        origin = cue.move_origin if cue is not None else None
        if origin is None or sink is None:
            return
        self._rollback_cue = None
        self._timeout.stop()
        try:
            self._restore_rate(player, cue)
            if self._player is player:
                player.setPosition(origin.position_ms)
            if self._player is player and origin.frame.isValid():
                sink.setVideoFrame(origin.frame)
            if self._player is player:
                player.audioOutput().setMuted(False)
        finally:
            self._restoring_move = False
        if self._player is player:
            self._state = "ended" if origin.ended else "paused"
            self._frame_visible = True
            self.positionChanged.emit()
            if self._player is player:
                self.changed.emit()

    @Slot()
    def toggle(self) -> None:
        self.set_playing(not self.wants_playback())

    def wants_playback(self) -> bool:
        return self._state == "playing" or (self._cue is not None and self._cue.next_state == "playing")

    def set_playing(self, playing: bool) -> None:
        player = self._player
        if player is None or self._restoring_move:
            return
        if self._cue is not None:
            if not self._cue.opening and self._cue.next_state != "ended":
                self._cue.next_state = "playing" if playing else "paused"
            return
        if playing and self._state == "ended":
            self._begin_cue(player, 0, "playing")
            return
        if not playing and self._state == "playing":
            self._state = "paused"
            player.pause()
        elif playing and self._state == "paused":
            self._state = "playing"
            player.play()
        else:
            return
        if player is self._player:
            self.changed.emit()

    @Slot(float, result=bool)
    def seek(self, position_ms: float, *, pause: bool = False) -> bool:
        player = self._player
        if player is None or self._restoring_move or self._state not in ("playing", "paused", "ended", "seeking"):
            return False
        duration = self._duration()
        if not player.isSeekable() or duration <= 0:
            self._message = f"{self._name}: シークできません。"
            self.positionChanged.emit()
            self.changed.emit()
            return False
        target = max(0, min(int(position_ms), duration - 1))
        state = "playing" if not pause and self.wants_playback() else "paused"
        if target == duration - 1:
            state = "ended"
        elif self._cue is None and self._frame_visible and target == player.position():
            if pause:
                if self._sink is not None and player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                    self._wait_for_move_pause(player, target, self._sink)
                    return True
                had_message = bool(self._message)
                was_playing = self.wants_playback()
                self._message = ""
                self.set_playing(False)
                if had_message and not was_playing and self._player is player:
                    self.changed.emit()
            return True
        move_origin = None
        if pause and self._sink is not None and self._frame_visible:
            move_origin = MoveOrigin(player.position(), self._sink.videoFrame(), self._state == "ended")
        self._message = ""
        self._begin_cue(player, target, state, move_origin=move_origin)
        return True

    def _wait_for_move_pause(self, player: QMediaPlayer, target: int, sink: QVideoSink) -> None:
        origin = MoveOrigin(target, sink.videoFrame(), self._state == "ended")
        cue = Cue(target, "paused", target, move_origin=origin, completing_pause=True)
        self._cue = cue
        self._state = "seeking"
        self._message = ""
        self._timeout.start(cue.timeout_ms)
        sink.videoFrameChanged.connect(self._on_frame)
        self.changed.emit()
        if self._cue is cue and self._player is player:
            self._complete_cue(player, cue)

    def relative_target(self, delta_ms: int, pending_ms: int | None = None) -> int:
        if pending_ms is not None:
            current = pending_ms
        elif self._cue is not None:
            current = self._cue.target_ms
        elif self._state == "ended":
            current = self._duration()
        else:
            current = int(cast(float, self.positionMs))
        return max(0, min(current + delta_ms, self._duration()))

    def can_seek(self) -> bool:
        return self._player is not None and self._player.isSeekable() and self._duration() > 0

    def _release(self) -> None:
        cue = self._cancel_cue() or self._rollback_cue
        self._rollback_cue = None
        self._restoring_move = False
        self._checking_open_audio = False
        player, self._player = self._player, None
        self._source_path = None
        self._sink = None
        self._video_duration = 0
        self._frame_visible = False
        if player is not None:
            player.stop()
            self._restore_rate(player, cue)
            player.setVideoSink(None)  # type: ignore[arg-type]
            player.setAudioOutput(None)  # type: ignore[arg-type]
            player.setSource(QUrl())
            player.deleteLater()
            if self._output is not None and not isinstance(self._output, QVideoSink):
                QMetaObject.invokeMethod(self._output, "clearOutput")  # type: ignore[call-overload]
        self.positionChanged.emit()

    @Slot()
    def close(self) -> None:
        self._release()
        self._state = "empty"
        self._name = ""
        self._message = ""
        self.changed.emit()
