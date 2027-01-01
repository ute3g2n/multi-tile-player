import sys
from pathlib import Path

from PySide6.QtCore import QEventLoop, QObject, QPointF, QTimer, Qt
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

    signal.connect(changed)
    try:
        timer.start(timeout)
        loop.exec()
        return predicate()
    finally:
        signal.disconnect(changed)


def child(window, name):
    item = window.findChild(QQuickItem, name)
    assert item is not None, name
    return item


def click(window, name):
    item = child(window, name)
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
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
    playback = window.property("playback")
    click(window, "openButton")
    assert wait_for(playback.changed, lambda: playback.state == "playing"), playback.message
    video = child(window, "tileVideoOutput")
    tile = child(window, "playbackTile")
    assert 59_900 <= playback.positionMs < 62_000, playback.positionMs
    player = playback.findChild(QObject, "tileMediaPlayer")
    assert player.hasAudio() and player.audioOutput() is not None and not player.audioOutput().isMuted()
    def center():
        return color_at(window, tile, tile.width() / 2, tile.height() / 2)

    assert wait_for(window.frameSwapped, lambda: center().blue() > 170)
    assert video.property("contentRect").height() < tile.height()
    assert color_at(window, tile, tile.width() / 2, 2).value() < 25
    assert wait_for(playback.changed, lambda: playback.state == "ended")
    assert playback.frameVisible and center().blue() > 170

    click(window, "tilePlayPause")
    assert wait_for(playback.changed, lambda: playback.state == "playing"), playback.message
    assert playback.positionMs < 1000
    assert wait_for(window.frameSwapped, lambda: center().red() > 170)
    click(window, "tilePlayPause")
    assert playback.state == "paused"
    assert playback.seek(61_000)
    assert wait_for(playback.changed, lambda: playback.state == "paused"), playback.message
    assert wait_for(window.frameSwapped, lambda: center().blue() > 170)
    assert playback.seek(playback.durationMs)
    assert wait_for(playback.changed, lambda: playback.state == "ended"), playback.message
    assert playback.frameVisible and center().blue() > 170

    click(window, "tileClose")
    assert playback.state == "empty" and not playback.frameVisible
    assert not video.property("visible")
    settings = window.property("settings")
    assert settings.update("start_mode", "from_end")
    assert settings.update("minutes", "0")
    click(window, "openButton")
    assert wait_for(playback.changed, lambda: playback.state == "ended"), playback.message
    assert wait_for(window.frameSwapped, lambda: center().blue() > 170)
    click(window, "tileClose")
    window.close()
    app.processEvents()


if __name__ == "__main__":
    main()
