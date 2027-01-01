import sys

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest


@pytest.fixture
def app(request):
    platform = "windows" if request.node.get_closest_marker("desktop") else "offscreen"
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("QT_QPA_PLATFORM", platform)
        if platform == "offscreen":
            patch.setenv("QT_QUICK_BACKEND", "software")
        application = QGuiApplication([])
        yield application
        application.shutdown()


def window_from(path, legacy_path=None):
    from multi_tile_player.app import create_engine
    from multi_tile_player.settings import SettingsStore

    engine = create_engine(SettingsStore(path, legacy_path))
    roots = engine.rootObjects()
    assert len(roots) == 1
    window = roots[0]
    assert isinstance(window, QQuickWindow)
    assert window.objectName() == "mainWindow"
    assert window.isVisible()
    return engine, window


def child(window, name):
    result = window.findChild(QObject, name)
    assert result is not None, name
    return result


def close(engine, window):
    window.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.qml
def test_grid_and_settings_editor_restore_on_restart(app, tmp_path):
    path = tmp_path / "settings.json"
    engine, window = window_from(path)
    try:
        assert child(window, "tileRepeater").property("count") == 16
        assert child(window, "tileGrid").property("gridRows") == 4
        assert child(window, "tileGrid").property("gridColumns") == 4
        button = child(window, "settingsButton")
        QTest.mouseClick(
            window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint(),
        )
        assert child(window, "settingsPanel").property("visible")
        rows = child(window, "rowsField")
        rows.forceActiveFocus()
        rows.setProperty("text", "3")
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert child(window, "tileRepeater").property("count") == 12
        rows.setProperty("text", "0")
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert child(window, "tileRepeater").property("count") == 12
    finally:
        close(engine, window)

    engine, window = window_from(path)
    try:
        assert child(window, "tileGrid").property("gridRows") == 3
        assert child(window, "tileRepeater").property("count") == 12
    finally:
        close(engine, window)


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows desktop")
def test_windows_has_one_exposed_native_window(app, tmp_path):
    engine, window = window_from(tmp_path / "settings.json")
    try:
        assert app.platformName() == "windows"
        assert QTest.qWaitForWindowExposed(window, 3000)
        assert window.winId()
        assert [item for item in app.topLevelWindows() if item.isVisible()] == [window]
        assert child(window, "tileRepeater").property("count") == 16
    finally:
        close(engine, window)
