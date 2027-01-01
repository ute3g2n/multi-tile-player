import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QTimer, Qt
from PySide6.QtGui import QWindow
from PySide6.QtTest import QSignalSpy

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


def test_window_metrics_follow_resize_and_device_pixel_ratio_changes(app):
    from multi_tile_player.presentation import WindowPresentation

    class ScaledWindow(QWindow):
        ratio = 1.0

        def devicePixelRatio(self):
            return self.ratio

    window = ScaledWindow()
    window.resize(800, 400)
    window.show()
    controls = WindowPresentation(window, lambda: None, None)
    controls.attach(window)
    try:
        assert (controls.pixelWidth, controls.pixelHeight) == (800, 400)
        changed = QSignalSpy(controls.changed)
        window.ratio = 1.5
        QCoreApplication.sendEvent(window, QEvent(QEvent.Type.DevicePixelRatioChange))
        assert changed.count() > 0
        assert (controls.pixelWidth, controls.pixelHeight) == (1200, 600)
        window.resize(640, 320)
        assert (controls.pixelWidth, controls.pixelHeight) == (960, 480)
    finally:
        window.close()


@pytest.mark.parametrize(("rectangle", "visible"), [
    ((-1920, 1020, 0, 1080), True),
    ((-1920, 1078, 0, 1138), False),
    ((0, 1020, 1920, 1080), False),
])
def test_taskbar_rectangle_requires_on_screen_area(rectangle, visible):
    from multi_tile_player.taskbar import mostly_visible

    assert mostly_visible(rectangle, (-1920, 0, 0, 1080)) == visible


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
        controls.toggle_fullscreen()
        assert window.windowState() == Qt.WindowState.WindowMaximized
        assert wait_for(controls.changed, lambda: not controls.taskbarPending)
        assert taskbar.writes == [False]
        assert bool(controls.taskbarError) is not success
    finally:
        window.close()
