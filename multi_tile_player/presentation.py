"""Window presentation and taskbar verification."""

from collections.abc import Callable
from math import floor
from typing import Protocol

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, Property, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QInputDevice, QKeyEvent, QWindow

TASKBAR_TIMEOUT_MS = 2000


class Taskbar(Protocol):
    def set_autohide(self, enabled: bool) -> None: ...
    def auto_hidden(self) -> bool: ...
    def visible(self) -> bool: ...


def physical_size(width: int, height: int, ratio: float) -> tuple[int, int]:
    return floor(width * ratio + 0.5), floor(height * ratio + 0.5)


class WindowPresentation(QObject):
    changed = Signal()
    inputModeChanged = Signal()

    def __init__(
        self, parent: QObject, close_players: Callable[[], None], taskbar: Taskbar | None,
    ) -> None:
        super().__init__(parent)
        self._close_players = close_players
        self._taskbar = taskbar
        self._window: QWindow | None = None
        self._return_maximized = False
        self._keyboard_navigation = False
        self._taskbar_pending = False
        self._taskbar_error = ""
        self._taskbar_requested = False
        self._elapsed = QElapsedTimer()
        self._verify_timer = QTimer(self)
        self._verify_timer.setSingleShot(True)
        self._verify_timer.timeout.connect(self._verify_taskbar)

    def attach(self, window: QWindow) -> None:
        self._window = window
        window.installEventFilter(self)
        window.widthChanged.connect(self._window_changed)
        window.heightChanged.connect(self._window_changed)
        window.screenChanged.connect(self._window_changed)
        window.visibilityChanged.connect(self._window_changed)
        self.changed.emit()

    @Slot()
    def _window_changed(self) -> None:
        self.changed.emit()

    @Property(bool, constant=True)
    def touchAvailable(self) -> bool:
        return any(device.type() == QInputDevice.DeviceType.TouchScreen for device in QInputDevice.devices())

    @Property(bool, notify=inputModeChanged)
    def keyboardNavigation(self) -> bool:
        return self._keyboard_navigation

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._window:
            kind = event.type()
            if kind == QEvent.Type.DevicePixelRatioChange:
                self.changed.emit()
            elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.TouchBegin):
                self._set_keyboard(False)
            elif kind == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
                if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                    self._set_keyboard(True)
        return False

    def _set_keyboard(self, keyboard: bool) -> None:
        if self._keyboard_navigation != keyboard:
            self._keyboard_navigation = keyboard
            self.inputModeChanged.emit()

    def _pixels(self) -> tuple[int, int]:
        if self._window is None:
            return (0, 0)
        return physical_size(self._window.width(), self._window.height(), self._window.devicePixelRatio())

    @Property(int, notify=changed)
    def pixelWidth(self) -> int:
        return self._pixels()[0]

    @Property(int, notify=changed)
    def pixelHeight(self) -> int:
        return self._pixels()[1]

    @Property(bool, notify=changed)
    def fullScreen(self) -> bool:
        return self._is_fullscreen()

    def _is_fullscreen(self) -> bool:
        return self._window is not None and self._window.windowState() == Qt.WindowState.WindowFullScreen

    @Slot()
    def toggle_fullscreen(self) -> None:
        window = self._window
        if window is None or self._taskbar_pending:
            return
        if self._is_fullscreen():
            self._exit_fullscreen()
        else:
            self._return_maximized = window.windowState() == Qt.WindowState.WindowMaximized
            window.showFullScreen()

    def _exit_fullscreen(self) -> None:
        window = self._window
        if window is None or not self._is_fullscreen():
            return
        if self._return_maximized:
            window.showMaximized()
        else:
            window.showNormal()

    @Property(bool, notify=changed)
    def taskbarPending(self) -> bool:
        return self._taskbar_pending

    @Property(str, notify=changed)
    def taskbarError(self) -> str:
        return self._taskbar_error

    @Slot()
    def end_all(self) -> None:
        self._close_players()
        self._exit_fullscreen()
        if self._taskbar is None or self._taskbar_pending:
            return
        self._taskbar_pending = True
        self._taskbar_requested = False
        self._taskbar_error = ""
        self._elapsed.start()
        self._verify_timer.start(0)
        self.changed.emit()

    @Slot()
    def _verify_taskbar(self) -> None:
        taskbar = self._taskbar
        if taskbar is None:
            return
        try:
            if not self._is_fullscreen():
                if not self._taskbar_requested:
                    taskbar.set_autohide(False)
                    self._taskbar_requested = True
                if not taskbar.auto_hidden() and taskbar.visible():
                    self._finish_taskbar("")
                    return
        except (OSError, RuntimeError) as error:
            self._finish_taskbar(f"タスクバーを復帰できませんでした。{error}")
            return
        if self._elapsed.elapsed() >= TASKBAR_TIMEOUT_MS:
            self._finish_taskbar("タスクバーの自動非表示解除または表示を確認できませんでした。")
        else:
            self._verify_timer.start(50)

    def _finish_taskbar(self, message: str) -> None:
        self._taskbar_pending = False
        self._taskbar_error = message
        self.changed.emit()
