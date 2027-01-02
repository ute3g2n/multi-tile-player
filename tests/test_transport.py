import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QWheelEvent
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from test_playback import FakePlayer
from test_window import close

from multi_tile_player.app import SettingsController, create_engine
from multi_tile_player.playback import TilePlayback, start_position
from multi_tile_player.settings import Settings, SettingsStore

pytestmark = pytest.mark.qml


def item(window, name):
    pending = [window.contentItem()]
    while pending:
        node = pending.pop()
        if node.objectName() == name:
            return node
        pending.extend(node.childItems())
    result = window.findChild(QQuickItem, name)
    assert result is not None, name
    return result


def point(node, x=0.5, y=0.5):
    return node.mapToScene(QPointF(node.width() * x, node.height() * y)).toPoint()


def click(window, name):
    node = item(window, name)
    if name.startswith("tileClose_"):
        QTest.mouseMove(window, QPoint(window.width() - 3, window.height() - 3))
        for _ in range(36):
            if not window.property("operationBarOpen"):
                break
            QTest.qWait(10)
        QTest.mouseMove(window, point(item(window, name.replace("tileClose_", "tileInput_"))))
    if not node.isVisible() and window.property("operationBarOpen") is False:
        QTest.mouseMove(window, QPoint(4, window.height() - 3))
        QTest.mouseMove(window, QPoint(20, 2))
        for _ in range(36):
            if node.isVisible():
                break
            QTest.qWait(10)
    position = point(node)
    QTest.mouseMove(window, position)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, position)


def click_move(window, grid):
    click(window, "moveToStartButton")
    for _ in range(36):
        if not grid.movePreview:
            return
        QTest.qWait(10)
    assert not grid.movePreview


def wheel(window, slot, dy, dx=0, *, inverted=False, pixels=QPoint(), target="tileInput"):
    local = point(item(window, f"{target}_{slot}"))
    event = QWheelEvent(
        QPointF(local), QPointF(window.mapToGlobal(local)), pixels, QPoint(dx, dy),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, inverted,
    )
    QCoreApplication.sendEvent(window, event)


def finish(player):
    start = player.at // 33 * 33
    player.frame(start, start + 33)
    QCoreApplication.processEvents()


@pytest.fixture
def transport(app, tmp_path, monkeypatch):
    media = tmp_path / "media"
    media.mkdir()
    for number in range(2):
        (media / f"clip{number}.mp4").touch()
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(video_folder=str(media), rows=1, cols=2, seek_seconds=7, wheel_seconds=3))
    def controller(settings, owner):
        return SettingsController(settings, owner, tile_factory=lambda parent: TilePlayback(parent, FakePlayer))

    monkeypatch.setattr("multi_tile_player.app.SettingsController", controller)
    engine = create_engine(store)
    window, = engine.rootObjects()
    assert QTest.qWaitForWindowExposed(window, 3000)
    click(window, "openButton")
    grid = window.property("grid")
    first, second = grid.tile_at(0), grid.tile_at(1)
    assert first is not None and second is not None
    players = [tile.findChild(FakePlayer) for tile in (first, second)]
    for player in players:
        player.loaded()
        finish(player)
    assert first.state == second.state == "paused"
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert first.state == second.state == "playing"
    try:
        yield window, grid, (first, second), players, store
    finally:
        close(engine, window)


def test_mouse_dispatch_and_wheel_detents_are_local(transport):
    window, grid, (first, second), (one, two), store = transport
    click(window, "tileInput_0")
    assert (first.state, second.state) == ("paused", "playing")

    wheel(window, 0, -45)
    wheel(window, 1, -75)
    assert [one.at, two.at] == [0, 0]
    wheel(window, 0, -75)
    finish(one)
    assert [one.at, two.at] == [3_000, 0]
    assert (first.state, second.state) == ("paused", "playing")

    wheel(window, 0, -240)
    wheel(window, 0, -120)
    assert one.at == 9_000
    finish(one)
    finish(one)
    assert [one.at, two.at] == [12_000, 0]
    wheel(window, 0, 0, 240)
    wheel(window, 0, 0, pixels=QPoint(0, -200))
    assert one.at == 12_000
    wheel(window, 0, 120)
    finish(one)
    assert one.at == 9_000
    wheel(window, 0, 120, inverted=True)
    finish(one)
    assert one.at == 12_000

    field = item(window, "wheelSecondsField")
    field.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(window, Qt.Key.Key_0)
    wheel(window, 0, -120)
    assert one.at == 12_000
    assert store.load().wheel_seconds == 3
    click(window, "tileClose_1")
    assert grid.tile_at(1) is None
    assert first.state == "paused" and one.at == 12_000


def test_seek_overlay_covers_labels_and_bottom_padding_without_moving_rail(transport):
    window, _, (first, second), (one, two), _ = transport
    tile = item(window, "tileInput_0")
    QTest.mouseMove(window, point(tile))
    overlay = item(window, "tileInfo_0")
    slider = item(window, "tileSeek_0")
    label = item(window, "tileTime_0")
    rail = slider.property("background")
    assert rail.mapToItem(overlay, QPointF(0, rail.height() / 2)).y() == pytest.approx(overlay.height() - 7.5)

    # Click on the label and drag from the same row into the bottom padding.
    label_point = point(label)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label_point)
    assert first.state == "seeking"
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label_point)
    assert first.wants_playback()
    finish(one)
    label_position = one.at
    assert label_position > 0
    bottom = point(overlay, 0.35, 0.98)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label_point)
    QTest.mouseMove(window, bottom)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, bottom)
    finish(one)
    assert 50_000 < one.at < 75_000 and one.at != label_position
    assert two.at == 0 and first.state == second.state == "playing"


def test_move_button_cues_existing_tiles_and_pauses_them(transport):
    window, grid, (first, second), (one, two), _ = transport
    button = item(window, "moveToStartButton")
    assert not item(window, "openButton").property("canFillVacancies")
    two.length = 240_000
    settings = window.property("settings")
    assert settings.update("start_mode", "from_start")
    minutes = item(window, "toolbarMinutesField")
    minutes.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(window, Qt.Key.Key_A)
    assert not button.property("enabled")
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(window, Qt.Key.Key_1)
    assert button.property("enabled")
    assert point(button).x() < point(item(window, "openButton")).x()
    click_move(window, grid)
    assert second.state == "paused" and not first.wants_playback()
    finish(one)
    finish(two)
    assert (one.at, two.at) == (60_000, 60_000)
    assert first.state == second.state == "paused"

    assert settings.update("start_mode", "from_end")
    click_move(window, grid)
    finish(one)
    finish(two)
    assert (one.at, two.at) == (120_000, 180_000)
    assert first.state == second.state == "paused"
    assert (grid.tile_at(0), grid.tile_at(1)) == (first, second)
    grid.close_all()
    assert not button.property("enabled")


def test_move_button_applies_random_positions_without_a_valid_minutes_draft(transport, monkeypatch):
    window, grid, (first, second), (one, two), _ = transport
    settings = window.property("settings")
    button = item(window, "moveToStartButton")
    minutes = item(window, "toolbarMinutesField")
    one.length, two.length = 2_000_000, 1_800_000
    draws = iter([50_000, 85_000])
    monkeypatch.setattr("multi_tile_player.grid.start_position",
                        lambda duration, mode, count: start_position(duration, mode, count, lambda _a, _b: next(draws)))

    assert settings.update("start_mode", "from_start")
    minutes.setProperty("text", "invalid")
    assert not button.isEnabled()
    assert settings.update("start_mode", "random")
    assert not minutes.isEnabled() and button.isEnabled()
    for target in (50_000, 85_000):
        click_move(window, grid)
        assert one.at == target and grid.moving
        finish(one)
        assert first.state == second.state == "paused" and two.at == 0
        assert not grid.moving
    assert (grid.tile_at(0), grid.tile_at(1)) == (first, second)


def test_move_pauses_an_unseekable_tile_and_reports_it(transport):
    window, grid, (first, second), (one, two), _ = transport
    one.at = 33_000
    one.can_seek = False
    settings = window.property("settings")
    assert settings.update("start_mode", "from_start")
    assert settings.update("minutes", 1)
    click_move(window, grid)
    finish(two)
    assert (one.at, two.at) == (33_000, 60_000)
    assert first.state == second.state == "paused"
    assert first.name in grid.transportMessage


@pytest.mark.parametrize("failure", ["timeout", "pause"])
def test_move_restores_the_previous_frame_after_a_failed_seek(transport, failure):
    window, grid, (first, second), (one, two), _ = transport
    one.at = 33_000
    finish(one)
    original_frame_time = one.videoSink().videoFrame().startTime()
    settings = window.property("settings")
    assert settings.update("start_mode", "from_start")
    assert settings.update("minutes", 1)
    click_move(window, grid)
    assert first.state == "seeking"
    if failure == "timeout":
        first._timed_out()
    else:
        one.fail_on_pause = True
        finish(one)
    QCoreApplication.processEvents()
    finish(two)
    assert grid.tile_at(0) is first and first.frameVisible
    assert one.at == 33_000 and one.videoSink().videoFrame().startTime() == original_frame_time
    assert first.state == second.state == "paused" and two.at == 60_000
    reason = "タイムアウト" if failure == "timeout" else "pause failed"
    assert first.name in first.message and reason in first.message


def test_common_shortcuts_drag_clamping_and_failure_are_independent(transport):
    window, grid, (first, second), (one, two), _ = transport
    click(window, "tileInput_0")
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert (first.state, second.state) == ("paused", "paused")
    repeat = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ", True)
    QCoreApplication.sendEvent(window, repeat)
    assert (first.state, second.state) == ("paused", "paused")

    slider = item(window, "tileSeek_0")
    start = point(slider, 0.08)
    end = point(slider, 0.55)
    QTest.mousePress(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(window, end)
    QTest.mouseRelease(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
    finish(one)
    assert 50_000 < one.at < 150_000 and two.at == 0
    assert first.state == "paused"
    previous = one.at
    QTest.keyClick(window, Qt.Key.Key_Right)
    finish(one)
    finish(two)
    assert [one.at, two.at] == [previous + 7_000, 7_000]

    two.can_seek = False
    QTest.keyClick(window, Qt.Key.Key_Left)
    finish(one)
    assert [one.at, two.at] == [previous, 7_000]
    assert second.name in grid.transportMessage and "シーク" in grid.transportMessage
    two.can_seek = True

    one.at = 179_000
    wheel(window, 0, -120)
    one.frame(179_967, 180_000)
    assert first.state == "ended" and first.frameVisible
    click(window, "allPlayPause")
    finish(one)
    assert (first.state, second.state) == ("playing", "playing")
    assert [one.at, two.at] == [0, 7_000]
    QTest.keyClick(window, Qt.Key.Key_Left)
    finish(one)
    finish(two)
    assert [one.at, two.at] == [0, 0]


def test_editors_ime_steppers_and_enter_focus(transport):
    window, _, (first, second), (one, two), store = transport
    assert "秒送り" in item(window, "allSeekForward").property("accessibleLabel")
    assert "再生" in item(window, "allPlayPause").property("accessibleLabel")
    field = item(window, "seekSecondsField")
    field.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(window, Qt.Key.Key_0)
    assert not item(window, "allSeekForward").property("enabled")
    QTest.keyClick(window, Qt.Key.Key_Right)
    assert [one.at, two.at] == [0, 0]
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert store.load().seek_seconds == 7

    click(window, "seekSecondsDown")
    click(window, "seekSecondsDown")
    click(window, "wheelSecondsUp")
    assert (store.load().seek_seconds, store.load().wheel_seconds) == (1, 8)

    click(window, "settingsButton")
    filter_input = item(window, "filterField")
    filter_input.forceActiveFocus()
    QCoreApplication.sendEvent(window, QInputMethodEvent("かな", []))
    QTest.keyClick(window, Qt.Key.Key_Space)
    QTest.keyClick(window, Qt.Key.Key_Left)
    assert [one.at, two.at] == [0, 0]
    assert (first.state, second.state) == ("playing", "playing")
    QCoreApplication.sendEvent(window, QInputMethodEvent("", []))
    combo = item(window, "startModeField")
    combo.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Right)
    assert [one.at, two.at] == [0, 0]
    click(window, "settingsButton")

    forward = item(window, "allSeekForward")
    forward.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Return)
    finish(one)
    finish(two)
    assert [one.at, two.at] == [1_000, 1_000]
    assert (first.state, second.state) == ("playing", "playing")


def test_latest_seek_bar_request_replaces_queued_group_target(transport):
    window, _, (first, second), (one, two), _ = transport
    QTest.keyClick(window, Qt.Key.Key_Right)
    assert first.state == "seeking" and two.at == 0
    click(window, "tileSeek_1")
    assert second.state == "playing" and two.at == 0
    finish(one)
    finish(two)
    assert 80_000 < two.at < 100_000 and one.at == 7_000
    assert (first.state, second.state) == ("playing", "playing")


def test_wheel_on_tile_controls_does_not_seek(transport):
    window, _, (first, second), (one, two), _ = transport
    QTest.mouseMove(window, point(item(window, "tileInput_0")))
    QTest.qWait(170)
    for control in ("tileClose", "tileSeek"):
        wheel(window, 0, -120, target=control)
    assert [one.at, two.at] == [0, 0]
    assert (first.state, second.state) == ("playing", "playing")


def test_queued_slider_reverts_when_tile_loses_seek_support(transport):
    window, grid, (_, second), (one, two), _ = transport
    QTest.keyClick(window, Qt.Key.Key_Right)
    click(window, "tileSeek_1")
    slider = item(window, "tileSeek_1")
    assert slider.property("value") > 80_000 and two.at == 0
    two.can_seek = False
    finish(one)
    assert slider.property("value") == 0 and two.at == 0
    assert second.name in grid.transportMessage
    click(window, "tileSeek_1")
    assert slider.property("value") == 0 and two.at == 0


def test_repeated_group_seek_can_cancel_before_pending_tiles_start(transport):
    window, grid, (first, _), (one, two), _ = transport
    QTest.keyClick(window, Qt.Key.Key_Right)
    QTest.keyClick(window, Qt.Key.Key_Right)
    assert first.state == "seeking" and two.at == 0
    finish(one)
    assert two.at == 14_000
    finish(two)
    assert one.at == 14_000
    QTest.keyClick(window, Qt.Key.Key_Right)
    click(window, "endAllButton")
    QCoreApplication.processEvents()
    assert grid.occupied == 0
    assert [call for call in two.calls if call[0] == "seek"] == [("seek", 14_000)]
