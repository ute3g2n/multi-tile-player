import pytest
from PySide6.QtCore import QEventLoop, QObject, QTimer, Qt
from PySide6.QtGui import QWindow

pytestmark = pytest.mark.unit


class Taskbar:
    def __init__(self, *, refuses=False, visible=True):
        self.autohide = True
        self.shown = visible
        self.refuses = refuses
        self.writes = []

    def set_autohide(self, enabled):
        self.writes.append(enabled)
        if not self.refuses:
            self.autohide = enabled

    def auto_hidden(self):
        return self.autohide

    def visible(self):
        return self.shown


@pytest.mark.parametrize(("width", "height", "scale", "expected"), [
    (2560, 1440, 1.5, (3840, 2160)),
    (1280, 720, 1.0, (1280, 720)),
    (801, 451, 1.25, (1001, 564)),
    (700, 301, 1.5, (1050, 452)),
])
def test_display_area_uses_physical_pixels(width, height, scale, expected):
    from multi_tile_player.presentation import physical_size

    assert physical_size(width, height, scale) == expected


def wait_for(signal, predicate):
    if predicate():
        return True
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)

    def check():
        if predicate():
            loop.quit()

    signal.connect(check)
    try:
        timer.start(3500)
        loop.exec()
        return predicate()
    finally:
        signal.disconnect(check)


@pytest.mark.parametrize(("refuses", "visible", "success"), [
    (False, True, True),
    (True, True, False),
    (False, False, False),
])
def test_only_end_all_changes_taskbar_and_always_releases_players(app, refuses, visible, success):
    from multi_tile_player.presentation import WindowPresentation

    operations = []
    taskbar = Taskbar(refuses=refuses, visible=visible)
    owner = QObject()
    controls = WindowPresentation(owner, lambda: operations.append("released"), taskbar)
    window = QWindow()
    window.resize(540, 320)
    window.show()
    controls.attach(window)
    try:
        window.showMaximized()
        controls.toggle_fullscreen()
        assert window.windowState() == Qt.WindowState.WindowFullScreen
        controls.toggle_fullscreen()
        assert window.windowState() == Qt.WindowState.WindowMaximized
        assert operations == taskbar.writes == []

        controls.toggle_fullscreen()
        controls.end_all()
        assert operations == ["released"]
        assert window.isVisible() and window.windowState() == Qt.WindowState.WindowMaximized
        assert wait_for(controls.changed, lambda: not controls.taskbarPending)
        assert taskbar.writes == [False]
        assert bool(controls.taskbarError) is not success
    finally:
        window.close()
