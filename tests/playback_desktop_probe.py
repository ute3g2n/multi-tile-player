import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from multi_tile_player.app import create_engine
from multi_tile_player.settings import Settings, SettingsStore


def wait_for(signal, predicate, timeout=8000):
    if predicate():
        return True
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)

    def changed(*_args):
        if predicate():
            loop.quit()

    # A render notification can arrive while the scene graph is still working.
    # Observe pixels on the GUI thread after that notification has returned.
    signals = signal if isinstance(signal, tuple) else (signal,)
    for notification in signals:
        notification.connect(changed, Qt.ConnectionType.QueuedConnection)
    try:
        timer.start(timeout)
        if not predicate():
            loop.exec()
        return predicate()
    finally:
        for notification in signals:
            notification.disconnect(changed)


def child(window, name):
    item = window.findChild(QQuickItem, name)
    if item is not None:
        return item
    items = [window.contentItem()]
    while items:
        item = items.pop()
        if item.objectName() == name:
            return item
        items.extend(item.childItems())
    raise AssertionError(name)


def leave_bar(window):
    QTest.mouseMove(window, QPoint(window.width() - 4, window.height() - 4))
    for _ in range(36):
        if not window.property("operationBarOpen"):
            return
        QTest.qWait(10)
    raise AssertionError("toolbar did not hide")


def click(window, name):
    item = child(window, name)
    if name.startswith(("tileInput_", "tileClose_", "tileSeek_")):
        leave_bar(window)
        surface = child(window, "tileInput_" + name.rsplit("_", 1)[1])
        QTest.mouseMove(window, surface.mapToScene(QPointF(surface.width() / 2, surface.height() / 2)).toPoint())
    if not item.isVisible():
        QTest.mouseMove(window, QPoint(4, window.height() - 4))
        QTest.mouseMove(window, QPoint(20, 2))
        for _ in range(36):
            if item.isVisible():
                break
            QTest.qWait(10)
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseMove(window, point.toPoint())
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point.toPoint())


def color_at(window, item, x, y):
    position = item.mapToScene(QPointF(x, y))
    image = window.grabWindow()
    scale = image.devicePixelRatio()
    return image.pixelColor(round(position.x() * scale), round(position.y() * scale))


def main():
    media, config = map(Path, sys.argv[1:])
    store = SettingsStore(config)
    store.save(Settings(video_folder=str(media.parent), start_mode="from_start", minutes=1))
    app = QGuiApplication([])
    engine = create_engine(store)
    window, = engine.rootObjects()
    assert QTest.qWaitForWindowExposed(window, 3000)
    grid = window.property("grid")
    click(window, "openButton")
    leave_bar(window)
    playback = grid.tile_at(0)
    assert wait_for(playback.changed, lambda: playback.state == "paused"), playback.message
    video = child(window, "tileVideoOutput_0")
    tile = child(window, "playbackTile_0")
    assert 59_900 <= playback.positionMs < 62_000, playback.positionMs
    player = playback.findChild(QObject, "tileMediaPlayer")
    assert player.hasAudio() and player.audioOutput() is not None and not player.audioOutput().isMuted()
    assert playback.durationMs == 62_000

    def center():
        return color_at(window, tile, tile.width() / 2, tile.height() / 2)

    assert wait_for(window.frameSwapped, lambda: center().blue() > 170)
    assert video.property("contentRect").height() < tile.height()
    assert color_at(window, tile, tile.width() / 2, 2).value() < 25
    initial_position = playback.positionMs
    QTest.qWait(300)
    assert playback.state == "paused" and playback.positionMs == initial_position
    click(window, "tileInput_0")
    assert playback.state == "playing"
    assert wait_for(playback.changed, lambda: playback.state == "ended")
    assert playback.frameVisible and center().blue() > 170

    click(window, "tileInput_0")
    assert wait_for(playback.changed, lambda: playback.state == "playing"), playback.message
    assert playback.positionMs < 1000
    assert wait_for(window.frameSwapped, lambda: center().red() > 170)
    click(window, "moveToStartButton")
    assert wait_for(playback.changed, lambda: playback.state == "paused" and playback.positionMs >= 59_900)
    assert wait_for(window.frameSwapped, lambda: center().blue() > 170)
    slider = child(window, "tileSeek_0")
    handle_width = slider.property("handle").width()
    slider_position = (
        slider.property("leftPadding") + handle_width / 2
        + (slider.property("availableWidth") - handle_width) * 61_000 / playback.durationMs
    )
    target = slider.mapToScene(QPointF(slider_position, slider.height() / 2))
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target.toPoint())
    assert wait_for(
        playback.changed, lambda: playback.state == "paused" and 60_000 <= playback.positionMs < 62_000,
    ), (playback.state, playback.positionMs, playback.message)
    assert wait_for(window.frameSwapped, lambda: center().blue() > 170)
    assert playback.seek(playback.durationMs)
    assert wait_for(playback.changed, lambda: playback.state == "ended"), playback.message
    assert playback.frameVisible and center().blue() > 170

    click(window, "tileClose_0")
    assert grid.tile_at(0) is None
    settings = window.property("settings")
    assert settings.update("start_mode", "from_end")
    assert settings.update("minutes", "0")
    click(window, "openButton")
    leave_bar(window)
    playback = grid.tile_at(0)
    tile = child(window, "playbackTile_0")
    assert wait_for(playback.changed, lambda: playback.state == "ended"), playback.message
    assert wait_for(window.frameSwapped, lambda: center().blue() > 170)
    click(window, "tileClose_0")
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert grid.tile_at(0) is None
    media.rename(media.with_name("released.mp4"))
    window.close()
    app.processEvents()


if __name__ == "__main__":
    main()
