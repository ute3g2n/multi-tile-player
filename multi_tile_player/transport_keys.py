"""Route unmodified playback keys before item-specific key handlers."""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtQuick import QQuickWindow

from .grid import TileGrid


class TransportKeys(QObject):
    def __init__(self, window: QQuickWindow, grid: TileGrid):
        super().__init__(window)
        self._window = window
        self._grid = grid
        window.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is not self._window or not isinstance(event, QKeyEvent):
            return False
        key, event_type = event.key(), event.type()
        if key not in (Qt.Key.Key_Space, Qt.Key.Key_Left, Qt.Key.Key_Right):
            return False
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        if not self._window.isActive() or self._editor_active():
            return False
        if event_type == QEvent.Type.KeyPress:
            if key == Qt.Key.Key_Space:
                if not event.isAutoRepeat():
                    self._grid.toggle_all()
            else:
                seconds = self._window.property("transportSeekSeconds")
                self._grid.seek_all(seconds, 1 if key == Qt.Key.Key_Right else -1)
        elif event_type not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyRelease):
            return False
        event.accept()
        return True

    def _editor_active(self) -> bool:
        if self._window.property("transportPickerOpen"):
            return True
        item = self._window.activeFocusItem()
        while item is not None:
            if item.property("localTransportKeys") or item.property("inputMethodComposing"):
                return True
            item = item.parentItem()
        return False
