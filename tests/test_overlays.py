from collections.abc import Callable

import pytest
from PySide6.QtCore import QCoreApplication, QPoint, QSize, Qt
from PySide6.QtMultimedia import QMediaPlayer, QVideoFrame, QVideoFrameFormat
from PySide6.QtTest import QSignalSpy, QTest
from test_playback import FakePlayer
from test_transport import click, item, point
from test_transport import transport as transport_fixture
from test_window import close, window_from

transport = transport_fixture

pytestmark = pytest.mark.qml


def until(condition: Callable[[], bool]):
    for _ in range(30):
        if condition():
            return
        QTest.qWait(15)
    assert condition()


def rect(node):
    return (node.x(), node.y(), node.width(), node.height())


def test_move_loading_renders_before_seek_and_follows_each_tile(transport, monkeypatch):
    window, grid, (first, second), (one, two), _ = transport
    settings = window.property("settings")
    assert settings.update("start_mode", "from_start")
    assert settings.update("minutes", 1)
    button = item(window, "moveToStartButton")
    first_spinner = item(window, "tileMoveLoading_0")
    second_spinner = item(window, "tileMoveLoading_1")
    frames = QSignalSpy(window.afterFrameEnd)
    accepting_frame = []
    grid.changed.connect(lambda: accepting_frame.append(frames.count()) if grid.movePreview and not accepting_frame
                         else None)
    seek = one.setPosition
    seen = []

    def seek_after_preview(position):
        seen.append(frames.count())
        assert first_spinner.property("running") and second_spinner.property("running")
        seek(position)

    monkeypatch.setattr(one, "setPosition", seek_after_preview)
    click(window, "moveToStartButton")
    assert grid.movePreview and grid.moving
    assert first.state == second.state == "playing" and not seen
    assert not button.isEnabled() and button.property("text") == "移動中"
    assert not item(window, "openButton").isEnabled()
    assert not item(window, "allPlayPause").isEnabled()
    assert first_spinner.property("running") and second_spinner.property("running")
    assert item(window, "tileMoveLoading_0_status").property("text") == "移動中"
    assert item(window, "tileMoveLoading_1_status").property("text") == "移動中"
    assert not grid.request_move("from_start", "1")

    until(lambda: not grid.movePreview and first.state == "seeking")
    assert len(seen) == 1 and seen[0] > accepting_frame[0]
    assert second.state == "paused" and two.at == 0
    assert item(window, "tileMoveLoading_1_status").property("text") == "順番待ち"
    one.frame(60_000, 60_033)
    until(lambda: second.state == "seeking")
    assert not first_spinner.property("running") and second_spinner.property("running")
    assert item(window, "tileMoveLoading_1_status").property("text") == "移動中"
    two.frame(60_000, 60_033)
    until(lambda: not grid.moving)
    assert not second_spinner.property("running")
    assert first.state == second.state == "paused"
    assert button.isEnabled() and button.property("text") == "移動"


def test_end_all_cancels_move_before_its_first_frame(transport, monkeypatch):
    window, grid, _, players, _ = transport
    settings = window.property("settings")
    assert settings.update("start_mode", "from_start")
    assert settings.update("minutes", 1)
    sought = []
    for player in players:
        monkeypatch.setattr(player, "setPosition", sought.append)

    click(window, "moveToStartButton")
    assert grid.movePreview and item(window, "tileMoveLoading_0").property("running")
    assert item(window, "endAllButton").isEnabled()
    click(window, "endAllButton")
    until(lambda: not grid.moving and grid.occupied == 0)
    QTest.qWait(40)
    assert not sought
    assert not grid.movePreview
    assert item(window, "moveToStartButton").property("text") == "移動"


def test_old_move_frame_callback_cannot_start_a_new_preview(transport):
    window, grid, _, _, _ = transport
    settings = window.property("settings")
    assert grid.request_move("from_start", "1")
    old_generation = grid.move_preview_generation
    settings.close_all()

    assert settings.open_tiles("")
    first = grid.tile_at(0)
    player = first.findChild(FakePlayer)
    player.loaded()
    player.frame(0, 33)
    second = grid.tile_at(1).findChild(FakePlayer)
    second.loaded()
    second.frame(0, 33)
    assert grid.request_move("from_start", "1")
    assert grid.move_preview_generation != old_generation

    settings._finish_rendered_move(old_generation)
    assert grid.movePreview and first.state == "paused" and player.at == 0
    until(lambda: first.state == "seeking")
    assert player.at == 60_000


def test_moving_tile_can_close_below_the_unpinned_toolbar(transport):
    window, grid, (first, second), (_, two), _ = transport
    settings = window.property("settings")
    assert settings.update("start_mode", "from_start")
    assert settings.update("minutes", 1)
    assert not window.property("operationBarPinned")

    click(window, "moveToStartButton")
    until(lambda: first.state == "seeking")
    QTest.mouseMove(window, point(item(window, "playbackTile_0")))
    close_tile = item(window, "tileClose_0")
    until(close_tile.isVisible)
    assert point(close_tile).y() > item(window, "operationBar").height()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point(close_tile))
    until(lambda: grid.tile_at(0) is None and second.state == "seeking")
    assert grid.moving and item(window, "tileMoveLoading_1").property("running")
    two.frame(60_000, 60_033)
    until(lambda: not grid.moving)
    assert second.state == "paused"


def test_open_loading_waits_for_the_selected_frame_and_disables_open_actions(transport, monkeypatch):
    window, grid, _, _, _ = transport
    settings = window.property("settings")
    assert settings.update("start_mode", "from_start")
    assert settings.update("minutes", 1)
    grid.close_all()
    open_button = item(window, "openButton")
    initial_width = open_button.width()
    opening_feedback = []
    settings.openingChanged.connect(
        lambda: opening_feedback.append((settings.opening, open_button.property("text"), open_button.isEnabled()))
    )
    click(window, "openButton")
    assert opening_feedback[0] == (True, "読込中", False)
    first, second = grid.tile_at(0), grid.tile_at(1)
    first_spinner = item(window, "tileLoading_0")
    second_spinner = item(window, "tileLoading_1")
    assert first_spinner.property("running") and second_spinner.property("running")
    assert open_button.property("text") == "読込中"
    assert open_button.width() == initial_width
    assert not open_button.isEnabled()
    assert not item(window, "openMissingMenuItem").property("enabled")
    assert not item(window, "reopenAllMenuItem").property("enabled")
    assert not settings.open_tiles("") and not settings.reopen_tiles("")
    assert not item(window, "tileVideoOutput_0").isVisible()

    player = first.findChild(FakePlayer)
    player.loaded()
    click(window, "tileInput_0")
    assert not first.wants_playback()
    player.at = 59_000
    player.positionChanged.emit(player.at)
    player.frame(59_000, 59_033)
    assert first.state == "seeking" and first.positionMs == 59_000
    assert first_spinner.property("running") and not item(window, "tileVideoOutput_0").isVisible()
    monkeypatch.setattr(player, "playbackState", lambda: QMediaPlayer.PlaybackState.PlayingState)
    player.frame(60_000, 60_033)
    assert first.state == "seeking" and first_spinner.property("running")
    assert not item(window, "tileVideoOutput_0").isVisible()
    monkeypatch.setattr(player, "playbackState", lambda: QMediaPlayer.PlaybackState.PausedState)
    player.playbackStateChanged.emit(QMediaPlayer.PlaybackState.PausedState)
    until(lambda: not first_spinner.property("running"))
    assert first.state == "paused" and item(window, "tileVideoOutput_0").isVisible()
    assert second_spinner.property("running") and not open_button.isEnabled()

    second._timed_out()
    until(lambda: grid.tile_at(1) is None and open_button.isEnabled())
    assert not first_spinner.property("running")
    assert open_button.property("text") == "開く"
    assert "タイムアウト" in item(window, "applicationMessage").property("text")


def test_reopen_preview_renders_before_scan_and_close(transport, monkeypatch):
    window, grid, (first, second), _, _ = transport
    settings = window.property("settings")
    grid.close_tile(0)
    click(window, "openButton")
    assert item(window, "tileLoading_0").property("running")
    assert not item(window, "tileLoading_1").property("running")
    assert grid.tile_at(0) is not first and grid.tile_at(1) is second

    replacement = grid.tile_at(0).findChild(FakePlayer)
    replacement.loaded()
    replacement.frame(0, 33)
    QTest.mouseMove(window, QPoint(20, 2))
    QTest.mouseMove(window, point(item(window, "openButton")))
    until(item(window, "reopenAllMenuItem").isVisible)
    stages = []
    frames = QSignalSpy(window.afterFrameEnd)
    frames_at_acceptance = []
    settings.openingChanged.connect(
        lambda: frames_at_acceptance.append(frames.count()) if settings.reopenPreview else None,
    )
    scan = settings.open_candidates
    close_all = grid.close_all

    def observe(stage):
        stages.append(stage)
        assert frames.count() > frames_at_acceptance[0]
        assert item(window, "reopenLoading_0").property("running")
        assert item(window, "reopenLoading_1").property("running")
        assert grid.tile_at(1) is second
        assert not settings.request_reopen("")

    def scan_with_preview(expression):
        observe("scan")
        return scan(expression)

    def close_with_preview():
        observe("close")
        close_all()

    with monkeypatch.context() as patch:
        patch.setattr(settings, "open_candidates", scan_with_preview)
        patch.setattr(grid, "close_all", close_with_preview)
        click(window, "reopenAllMenuItem")
        assert not stages and settings.reopenPreview
        assert item(window, "reopenLoading_0").property("running")
        until(lambda: not settings.reopenPreview)
    assert stages == ["scan", "close"]
    assert item(window, "tileLoading_0").property("running")
    assert item(window, "tileLoading_1").property("running")
    assert grid.tile_at(1) is not second

    click(window, "endAllButton")
    assert grid.occupied == 0
    assert item(window, "openButton").property("text") == "開く"


def test_reopen_preview_clears_after_scan_error_or_cancellation(transport, monkeypatch):
    window, grid, (first, second), _, _ = transport
    settings = window.property("settings")
    scans = []

    def denied(*args):
        scans.append(True)
        raise PermissionError

    monkeypatch.setattr("multi_tile_player.app.scan_candidates", denied)
    assert settings.request_reopen("")
    until(lambda: not settings.opening)
    assert scans == [True] and not settings.reopenPreview
    assert (grid.tile_at(0), grid.tile_at(1)) == (first, second)
    assert "アクセスが拒否" in item(window, "applicationMessage").property("text")

    assert settings.request_reopen("")
    settings.close_all()
    QTest.qWait(50)
    assert not settings.reopenPreview and not settings.opening
    assert scans == [True] and not grid.occupied


def test_toolbar_pin_is_saved_and_restored(transport):
    window, _, _, _, store = transport
    videos = [item(window, f"tileVideoOutput_{index}") for index in (0, 1)]
    initial = tuple(rect(video) for video in videos)
    QTest.mouseMove(window, QPoint(20, 2))
    until(lambda: window.property("operationBarOpen"))
    click(window, "showOperationBarCheck")
    assert store.load().show_operation_bar
    QTest.mouseMove(window, QPoint(window.width() - 3, window.height() - 3))
    QTest.qWait(220)
    assert window.property("operationBarOpen")
    assert tuple(rect(video) for video in videos) == initial

    window.hide()
    engine, reopened = window_from(store.path)
    try:
        assert QTest.qWaitForWindowExposed(reopened, 3000)
        assert item(reopened, "showOperationBarCheck").property("checked")
        assert reopened.property("operationBarOpen")
        click(reopened, "showOperationBarCheck")
        assert not store.load().show_operation_bar
        QTest.mouseMove(reopened, QPoint(reopened.width() - 3, reopened.height() - 3))
        until(lambda: not reopened.property("operationBarOpen"))
    finally:
        close(engine, reopened)


def test_open_hover_offers_reopening_when_every_slot_is_filled(transport):
    window, grid, (first, second), _, _ = transport
    open_button = item(window, "openButton")
    direct = item(window, "openMissingMenuItem")
    reopen = item(window, "reopenAllMenuItem")
    QTest.mouseMove(window, QPoint(20, 2))
    until(lambda: window.property("operationBarOpen"))
    QTest.mouseMove(window, point(open_button))
    until(reopen.isVisible)
    assert not direct.isEnabled()
    QTest.mouseMove(window, QPoint(window.width() - 3, window.height() - 3))
    until(lambda: not reopen.isVisible())
    QTest.mouseMove(window, QPoint(20, 2))
    until(lambda: window.property("operationBarOpen"))
    QTest.mouseMove(window, point(open_button))
    until(reopen.isVisible)
    click(window, "openButton")
    assert (grid.tile_at(0), grid.tile_at(1)) == (first, second)
    QTest.mouseMove(window, point(reopen))
    QTest.qWait(220)
    assert reopen.isVisible()
    click(window, "reopenAllMenuItem")
    until(lambda: grid.tile_at(0) is not first)
    assert grid.occupied == 2
    assert grid.tile_at(0) is not first and grid.tile_at(1) is not second
    assert not reopen.isVisible()
    grid.close_all()
    QTest.mouseMove(window, point(open_button))
    QTest.qWait(220)
    assert not reopen.isVisible()


def test_open_menu_keyboard_space_activates_the_focused_action(transport):
    window, grid, (first, second), _, _ = transport
    QTest.mouseMove(window, QPoint(20, 2))
    until(lambda: window.property("operationBarOpen"))
    item(window, "openButton").forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Down)
    reopen = item(window, "reopenAllMenuItem")
    until(reopen.hasActiveFocus)
    QTest.keyClick(window, Qt.Key.Key_Space)
    until(lambda: grid.tile_at(0) is not first)
    assert grid.occupied == 2
    assert grid.tile_at(0) is not first and grid.tile_at(1) is not second


def test_open_menu_and_direct_click_only_fill_vacancies(transport):
    window, grid, (_, survivor), _, _ = transport
    for action in ("openMissingMenuItem", "openButton"):
        grid.close_tile(0)
        QTest.mouseMove(window, QPoint(20, 2))
        until(lambda: window.property("operationBarOpen"))
        QTest.mouseMove(window, point(item(window, "openButton")))
        until(item(window, "openMissingMenuItem").isVisible)
        click(window, action)
        replacement = grid.tile_at(0)
        assert replacement is not None and replacement is not survivor
        assert grid.tile_at(1) is survivor and survivor.state == "playing"
        player = replacement.findChild(FakePlayer)
        player.loaded()
        player.frame(0, 33)
        assert replacement.state == "paused"


def test_overlays_hover_touch_and_setting_leave_video_geometry_unchanged(transport):
    window, _, tiles, players, store = transport
    view = item(window, "tileGrid")
    first = item(window, "tileVideoOutput_0")
    second = item(window, "tileVideoOutput_1")
    initial = tuple(rect(node) for node in (view, first, second))
    assert view.width() == window.width() and view.height() == window.height()
    positions = [player.at for player in players]

    QTest.mouseMove(window, QPoint(window.width() // 2, 2))
    until(lambda: window.property("operationBarOpen"))
    assert item(window, "operationBar").property("background").property("color").alpha() < 0xB0
    assert not item(window, "tileSeek_0").isVisible() and not item(window, "tileSeek_1").isVisible()
    click(window, "showSeekBarsCheck")
    assert store.load().show_seek_bars
    assert all(item(window, f"tileInfo_{index}").isVisible() for index in (0, 1))
    assert item(window, "tileInfo_0").property("color").alpha() < 0xDC
    assert all(item(window, f"tileFileName_{index}").property("text") == tiles[index].name for index in (0, 1))
    assert "/" in item(window, "tileTime_0").property("text")
    assert not item(window, "tileClose_1").isVisible()
    click(window, "showSeekBarsCheck")
    QTest.mouseMove(window, point(item(window, "tileInput_0")))
    until(lambda: not window.property("operationBarOpen"))
    assert item(window, "tileSeek_0").isVisible() and not item(window, "tileSeek_1").isVisible()
    assert item(window, "tileClose_0").isVisible() and not item(window, "tileClose_1").isVisible()
    assert tuple(rect(node) for node in (view, first, second)) == initial
    assert [player.at for player in players] == positions

    window.setProperty("touchControls", True)
    QCoreApplication.processEvents()
    assert item(window, "revealControls").isVisible() and item(window, "tileClose_1").isVisible()
    QTest.mouseMove(window, QPoint(window.width() - 3, window.height() - 3))
    until(lambda: not window.property("operationBarOpen"))
    click(window, "revealControls")
    until(lambda: window.property("operationBarOpen"))
    assert item(window, "tileClose_0").parentItem().y() >= item(window, "operationBar").height()
    click(window, "settingsButton")
    assert item(window, "settingsPanel").isVisible()
    assert tuple(rect(node) for node in (view, first, second)) == initial


def test_toolbar_and_panel_share_start_position_and_read_only_display_metrics(transport):
    window, grid, (first, second), players, store = transport
    QTest.mouseMove(window, QPoint(30, 2))
    until(lambda: window.property("operationBarOpen"))
    click(window, "settingsButton")
    toolbar_mode = item(window, "toolbarStartMode")
    panel_mode = item(window, "startModeField")
    toolbar_minutes = item(window, "toolbarMinutesField")
    panel_minutes = item(window, "minutesField")
    assert not toolbar_minutes.isEnabled() and not panel_minutes.isEnabled()
    toolbar_mode.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Down)
    until(lambda: store.load().start_mode == "from_start")
    assert panel_mode.property("currentIndex") == 1 and panel_minutes.isEnabled()
    toolbar_minutes.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(window, Qt.Key.Key_1)
    QTest.keyClick(window, Qt.Key.Key_Return)
    assert store.load().minutes == 1 and panel_minutes.property("text") == "1"

    panel_mode.forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Down)
    until(lambda: toolbar_mode.property("currentIndex") == 2)
    assert store.load().start_mode == "from_end"
    assert grid.tile_at(0) is first and grid.tile_at(1) is second
    assert [player.at for player in players] == [0, 0]
    metrics = item(window, "displayArea")
    assert "1000" in metrics.property("text") and "680" in metrics.property("text")
    window.resize(740, 320)
    until(lambda: "740" in metrics.property("text") and "320" in metrics.property("text"))
    scroll = item(window, "settingsScroll")
    assert scroll.property("contentHeight") > scroll.height()
    assert not item(window, "columnsField").isEnabled()
    panel_minutes.forceActiveFocus()
    until(lambda: scroll.property("contentItem").property("contentY") > 0)
    click(window, "closeSettings")
    click(window, "tileClose_0")
    click(window, "openButton")
    replacement = grid.tile_at(0)
    assert replacement is not None and replacement is not first
    new_player = replacement.findChild(FakePlayer)
    new_player.loaded()
    assert new_player.at == 120_000
    assert grid.tile_at(1) is second and players[1].at == 0


def test_keyboard_focus_can_reveal_hidden_bar(transport):
    window, *_ = transport
    QTest.mouseMove(window, QPoint(window.width() - 3, window.height() - 3))
    until(lambda: not window.property("operationBarOpen"))
    item(window, "toolbarKeyboardEntry").forceActiveFocus()
    QTest.keyClick(window, Qt.Key.Key_Tab)
    until(lambda: window.property("operationBarOpen"))
    assert item(window, "openButton").isVisible()


def test_touch_reveal_does_not_cover_toolbar_actions_on_a_narrow_window(transport):
    window, *_ = transport
    window.resize(360, 320)
    window.setProperty("touchControls", True)
    QTest.mouseMove(window, QPoint(20, 2))
    until(lambda: window.property("operationBarOpen"))
    reveal = item(window, "revealControls")
    reveal_center = point(reveal)
    for name in ("toolbarStartMode", "toolbarMinutesField", "openButton", "fullscreenButton"):
        control = item(window, name)
        local = control.mapFromScene(reveal_center)
        assert not (0 <= local.x() < control.width() and 0 <= local.y() < control.height()), name



@pytest.mark.parametrize("source", [(160, 90), (160, 120), (90, 160)])
def test_video_aspect_ratio_is_centered_in_tile_and_survives_resize(transport, source):
    window, _, _, players, _ = transport
    tile = item(window, "playbackTile_0")
    video = item(window, "tileVideoOutput_0")
    width, height = source
    frame = QVideoFrame(QVideoFrameFormat(QSize(width, height), QVideoFrameFormat.PixelFormat.Format_YUV420P))
    players[0].videoSink().setVideoFrame(frame)

    def check():
        content = video.property("contentRect")
        scale = min(tile.width() / width, tile.height() / height)
        return (
            abs(content.width() - width * scale) < 1
            and abs(content.height() - height * scale) < 1
            and abs(content.center().x() - tile.width() / 2) < 1
            and abs(content.center().y() - tile.height() / 2) < 1
        )

    until(check)
    window.resize(740, 320)
    until(check)
