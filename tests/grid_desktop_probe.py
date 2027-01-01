import runpy
import sys
from pathlib import Path

from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from multi_tile_player.app import create_engine
from multi_tile_player.settings import Settings, SettingsStore


def main():
    helpers = runpy.run_path(str(Path(__file__).with_name("playback_desktop_probe.py")))
    wait_for, child, click = (helpers[name] for name in ("wait_for", "child", "click"))
    media, config = map(Path, sys.argv[1:3])
    side = int(sys.argv[3])
    count = side * side
    store = SettingsStore(config)
    store.save(Settings(video_folder=str(media), rows=side, cols=side))
    app = QGuiApplication([])
    engine = create_engine(store)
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
    assert all(tile.frameVisible and tile.state == "playing" for tile in old)
    assert not child(window, "openButton").property("enabled")

    old[1].toggle()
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
    assert all(grid.tile_at(index).state == "playing" for index in range(count))

    window.close()
    assert grid.occupied == 0
    app.processEvents()


if __name__ == "__main__":
    main()
