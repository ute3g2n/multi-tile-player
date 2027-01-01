import runpy
import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QWheelEvent
from PySide6.QtTest import QTest

from multi_tile_player.app import create_engine
from multi_tile_player.settings import Settings, SettingsStore


class TestTaskbar:
    def set_autohide(self, enabled):
        pass

    def auto_hidden(self):
        return False

    def visible(self):
        return True


def main():
    helpers = runpy.run_path(str(Path(__file__).with_name("playback_desktop_probe.py")))
    wait_for, child, click = (helpers[name] for name in ("wait_for", "child", "click"))
    media, config = map(Path, sys.argv[1:3])
    side = int(sys.argv[3])
    count = side * side
    store = SettingsStore(config)
    store.save(Settings(video_folder=str(media), rows=side, cols=side, seek_seconds=1, wheel_seconds=2))
    app = QGuiApplication([])
    engine = create_engine(store, taskbar=TestTaskbar())
    window, = engine.rootObjects()
    assert QTest.qWaitForWindowExposed(window, 3000)
    grid = window.property("grid")
    click(window, "openButton")
    assert wait_for(grid.changed, lambda: not grid.busy), grid.message
    assert grid.occupied == count and len(app.topLevelWindows()) == 1
    old = [grid.tile_at(index) for index in range(count)]
    players = [tile.findChild(QObject, "tileMediaPlayer") for tile in old]
    audio = [player.audioOutput() for player in players]
    assert len(set(audio)) == count
    assert len({player.source().toLocalFile() for player in players}) == count
    assert all(player.hasAudio() and not output.isMuted() for player, output in zip(players, audio))
    assert all(tile.frameVisible and tile.state == "paused" for tile in old)
    assert not child(window, "openButton").property("canFillVacancies")

    QTest.keyClick(window, Qt.Key.Key_Space)
    assert all(tile.state == "playing" for tile in old)
    assert wait_for(old[3].positionChanged, lambda: all(tile.positionMs >= 500 for tile in old))
    click(window, "tileInput_1")
    assert old[1].state == "paused" and old[3].state == "playing"
    previous = old[1].positionMs
    surface = child(window, "tileInput_1")
    local = surface.mapToScene(QPointF(surface.width() / 2, surface.height() / 2))
    event = QWheelEvent(
        local, QPointF(window.mapToGlobal(local.toPoint())), QPoint(), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QCoreApplication.sendEvent(window, event)
    assert wait_for(
        (old[1].changed, old[1].positionChanged),
        lambda: old[1].state == "paused" and old[1].positionMs > previous,
    ), (event.isAccepted(), old[1].state, previous, old[1].positionMs, grid.message, grid.transportMessage)
    assert abs(old[1].positionMs - previous - 2000) < 250
    assert old[3].state == "playing"
    if side == 2:
        # Confirm the actual backends keep their respective states while
        # one paused tile and one running tile process the same command.
        seen_seeking = set()

        def record_seek(index):
            if old[index].state == "seeking":
                seen_seeking.add(index)

        old[1].changed.connect(lambda: record_seek(1))
        old[3].changed.connect(lambda: record_seek(3))
        paused_before, playing_before = old[1].positionMs, old[3].positionMs
        QTest.keyClick(window, Qt.Key.Key_Right)
        assert wait_for(old[3].changed, lambda: seen_seeking == {1, 3} and old[3].state == "playing")
        assert old[1].state == "paused" and abs(old[1].positionMs - paused_before - 1000) < 250
        assert wait_for(old[3].positionChanged, lambda: old[3].positionMs >= playing_before + 750)
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert old[1].state == old[3].state == "paused"
    before_seek = [old[index].positionMs for index in (1, 3)]
    QTest.keyClick(window, Qt.Key.Key_Right)
    for index, before in zip((1, 3), before_seek, strict=True):
        tile = old[index]
        assert wait_for((tile.changed, tile.positionChanged), lambda: tile.state == "paused" and tile.positionMs > before), (
            index, before, tile.state, tile.positionMs, grid.message, grid.transportMessage,
            window.isActive(), window.activeFocusItem().objectName(),
            [request.number for request in grid._group_seeks],
            grid._active_seek.number if grid._active_seek else None,
        )
        assert abs(tile.positionMs - before - 1000) < 250, (index, before, tile.positionMs)
    QTest.keyClick(window, Qt.Key.Key_Space)
    assert old[1].state == old[3].state == "playing"
    click(window, "tileInput_1")
    paused_position = old[1].positionMs
    survivor_output = child(window, "tileVideoOutput_1")
    old_width = survivor_output.width()
    window.resize(740, 540)
    assert wait_for(window.frameSwapped, lambda: survivor_output.width() < old_width)
    assert child(window, "tileVideoOutput_1") is survivor_output
    assert players[1].videoOutput() is survivor_output
    assert old[1].state == "paused" and old[1].positionMs == paused_position
    moving_position = old[3].positionMs
    click(window, "tileClose_0")
    click(window, "tileClose_2")
    assert grid.occupied == count - 2 and child(window, "openButton").property("enabled")
    click(window, "openButton")
    assert wait_for(grid.changed, lambda: not grid.busy), grid.message
    assert grid.occupied == count
    assert grid.tile_at(0) is not old[0] and grid.tile_at(2) is not old[2]
    assert grid.tile_at(0).state == grid.tile_at(2).state == "paused"
    assert grid.tile_at(1) is old[1] and grid.tile_at(3) is old[3]
    assert child(window, "tileVideoOutput_1") is survivor_output
    assert old[1].state == "paused" and old[1].positionMs == paused_position
    assert wait_for(old[3].positionChanged, lambda: old[3].positionMs > moving_position)
    assert old[3].state == "playing"
    assert players[1].audioOutput() is audio[1] and players[3].audioOutput() is audio[3]
    click(window, "endAllButton")
    assert grid.occupied == 0 and window.isVisible()

    click(window, "openButton")
    assert grid.occupied == count and grid.busy
    assert not child(window, "openButton").property("enabled")
    click(window, "tileClose_0")
    assert grid.tile_at(0) is None and grid.occupied == count - 1
    click(window, "endAllButton")
    assert grid.occupied == 0 and not grid.busy
    click(window, "openButton")
    assert wait_for(grid.changed, lambda: not grid.busy), grid.message
    assert grid.occupied == count
    assert all(grid.tile_at(index).state == "paused" for index in range(count))

    window.close()
    assert grid.occupied == 0
    app.processEvents()


if __name__ == "__main__":
    main()
