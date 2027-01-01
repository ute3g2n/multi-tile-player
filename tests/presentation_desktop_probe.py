import runpy
import sys
from pathlib import Path

import win32gui
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from multi_tile_player.app import create_engine
from multi_tile_player.settings import Settings, SettingsStore
from multi_tile_player.taskbar import WindowsTaskbar


def main():
    helpers = runpy.run_path(str(Path(__file__).with_name("playback_desktop_probe.py")))
    click, wait_for = helpers["click"], helpers["wait_for"]
    media, config = map(Path, sys.argv[1:])
    taskbar = WindowsTaskbar()
    store = SettingsStore(config)
    store.save(Settings(video_folder=str(media), rows=1, cols=1))
    app = QGuiApplication([])
    engine = create_engine(store, taskbar=taskbar)
    window, = engine.rootObjects()
    assert QTest.qWaitForWindowExposed(window, 3000)
    controls = window.property("presentation")
    grid = window.property("grid")
    normal_position = (window.x(), window.y(), window.width(), window.height())

    taskbar.set_autohide(True)
    assert taskbar.auto_hidden()
    click(window, "openButton")
    tile = grid.tile_at(0)
    assert wait_for(tile.changed, lambda: tile.state == "paused"), tile.message
    position = tile.positionMs

    click(window, "fullscreenButton")
    assert wait_for(controls.changed, lambda: controls.fullScreen)
    assert taskbar.auto_hidden()
    client = win32gui.GetClientRect(window.winId())
    assert (controls.pixelWidth, controls.pixelHeight) == (client[2], client[3])
    print(f"Fullscreen {client[2]}x{client[3]}, device pixel ratio {window.devicePixelRatio():g}", flush=True)
    click(window, "fullscreenButton")
    assert wait_for(controls.changed, lambda: not controls.fullScreen)
    assert window.windowState() == Qt.WindowState.WindowNoState
    assert wait_for(controls.changed, lambda: (window.x(), window.y(), window.width(), window.height()) == normal_position)
    assert grid.tile_at(0) is tile and tile.state == "paused" and tile.positionMs == position
    assert taskbar.auto_hidden()

    click(window, "fullscreenButton")
    assert wait_for(controls.changed, lambda: controls.fullScreen)
    click(window, "showOperationBarCheck")
    QTest.mouseMove(window, QPoint(window.width() - 10, window.height() - 10))
    QTest.qWait(240)
    assert window.property("operationBarOpen") and store.load().show_operation_bar
    open_button = helpers["child"](window, "openButton")
    QTest.mouseMove(window, open_button.mapToScene(QPointF(open_button.width() / 2, open_button.height() / 2)).toPoint())
    reopen = helpers["child"](window, "reopenAllMenuItem")
    assert wait_for(reopen.visibleChanged, reopen.isVisible)
    click(window, "reopenAllMenuItem")
    settings = window.property("settings")
    assert wait_for((settings.openingChanged, grid.changed), lambda: not settings.opening and not grid.busy)
    assert grid.occupied == 1 and grid.tile_at(0) is not tile
    assert grid.tile_at(0).state == "paused" and controls.fullScreen and taskbar.auto_hidden()
    click(window, "endAllButton")
    assert wait_for(controls.changed, lambda: not controls.taskbarPending)
    assert not controls.taskbarError, controls.taskbarError
    assert not controls.fullScreen and window.isVisible() and grid.occupied == 0
    assert not taskbar.auto_hidden() and taskbar.visible()
    taskbar.set_autohide(True)
    assert taskbar.auto_hidden()
    click(window, "endAllButton")
    assert wait_for(controls.changed, lambda: not controls.taskbarPending)
    assert not controls.taskbarError and not taskbar.auto_hidden() and taskbar.visible()
    window.close()
    app.processEvents()


if __name__ == "__main__":
    main()
