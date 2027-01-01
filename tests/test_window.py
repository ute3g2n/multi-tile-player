import os
import subprocess
import sys

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest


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
def test_video_folder_picker_saves_selection_and_ignores_cancel(app, tmp_path):
    from multi_tile_player.settings import Settings, SettingsStore

    old = tmp_path / "以前のフォルダー"
    selected = tmp_path / "新しい # 動画フォルダー"
    old.mkdir()
    selected.mkdir()
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(video_folder=str(old)))
    engine, window = window_from(store.path)

    def click(name):
        item = child(window, name)
        center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, center)

    try:
        QTest.mouseMove(window, QPoint(20, 2))
        click("settingsButton")
        dialog = child(window, "videoFolderDialog")
        click("browseVideoFolder")
        assert dialog.property("visible")
        assert dialog.property("currentFolder").toLocalFile() == old.as_posix()
        assert QMetaObject.invokeMethod(dialog, "reject")
        assert store.load().video_folder == str(old)

        click("browseVideoFolder")
        assert dialog.property("visible")
        assert dialog.setProperty("selectedFolder", QUrl.fromLocalFile(str(selected)))
        assert QMetaObject.invokeMethod(dialog, "accept")
        assert store.load().video_folder == str(selected)
        assert child(window, "folderField").property("text") == str(selected)
    finally:
        close(engine, window)


@pytest.mark.qml
def test_grid_and_settings_editor_restore_on_restart(app, tmp_path):
    from multi_tile_player.settings import SettingsStore

    path = tmp_path / "settings.json"
    engine, window = window_from(path)
    try:
        assert child(window, "tileRepeater").property("count") == 16
        assert child(window, "tileGrid").property("gridRows") == 4
        assert child(window, "tileGrid").property("gridColumns") == 4
        button = child(window, "settingsButton")
        QTest.mouseMove(window, QPoint(20, 2))
        QTest.mouseClick(
            window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint(),
        )
        assert child(window, "settingsPanel").property("visible")
        filter_field = child(window, "filterField")
        filter_field.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_A)
        rows = child(window, "rowsField")
        rows.forceActiveFocus()
        assert SettingsStore(path).load().filter_history == ()
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(window, Qt.Key.Key_3)
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert child(window, "tileRepeater").property("count") == 12
        assert filter_field.property("text") == "a"
        assert SettingsStore(path).load().filter_history == ()
        filter_field.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert SettingsStore(path).load().filter_history == ("a",)

        rows.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(window, Qt.Key.Key_0)
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert child(window, "tileRepeater").property("count") == 12
        assert rows.property("text") == "3"

        visibility = child(window, "showSeekBarsCheck")
        assert not visibility.property("checked")
        visibility.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        assert visibility.property("checked")
    finally:
        close(engine, window)

    engine, window = window_from(path)
    try:
        assert child(window, "tileGrid").property("gridRows") == 3
        assert child(window, "tileRepeater").property("count") == 12
        assert child(window, "filterField").property("text") == "a"
        assert child(window, "showSeekBarsCheck").property("checked")
    finally:
        close(engine, window)


@pytest.mark.qml
def test_candidate_open_uses_editable_presets_and_history(app, tmp_path):
    from multi_tile_player.settings import Settings, SettingsStore

    media = tmp_path / "videos"
    media.mkdir()
    (media / "one+++.mp4").touch()
    (media / "two#.mp4").touch()
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.save(Settings(video_folder=str(media)))
    engine, window = window_from(path)

    def click(name):
        item = child(window, name)
        if not item.isVisible():
            QTest.mouseMove(window, QPoint(20, 2))
        QTest.mouseClick(
            window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint(),
        )

    try:
        click("settingsButton")
        field = child(window, "filterField")
        for button, expression in (
            ("hashPreset", "#"), ("plusPreset", r"\+\+\+"), ("eitherPreset", r"#|\+\+\+"),
        ):
            click(button)
            assert field.property("text") == expression
            assert not store.load().filter_history
        field.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(window, Qt.Key.Key_T)
        QTest.keyClick(window, Qt.Key.Key_W)
        QTest.keyClick(window, Qt.Key.Key_O)
        click("openButton")
        assert store.load().filter_history == ("two",)
        assert window.findChild(QObject, "candidateStatus") is None
        assert not child(window, "scanIssues").property("text")
        click("hashPreset")
        field.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert store.load().filter_history == ("#", "two")
        history = child(window, "filterHistory")
        assert history.property("count") == 2
        history.forceActiveFocus()
        QTest.keyClick(window, Qt.Key.Key_Space)
        QTest.keyClick(window, Qt.Key.Key_End)
        QTest.keyClick(window, Qt.Key.Key_Return)
        assert field.property("text") == "two"
        assert store.load().filter_history == ("#", "two")
    finally:
        close(engine, window)


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows desktop")
def test_windows_has_one_exposed_native_window(tmp_path):
    # Each platform plugin needs its own process. Qt cannot safely switch it
    # by tearing down and recreating QGuiApplication in the same test run.
    probe = """
import sys
from pathlib import Path
from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest
from multi_tile_player.app import create_engine, settings_store

app = QGuiApplication([])
engine = create_engine(settings_store(Path(sys.argv[1])))
assert app.platformName() == "windows"
window, = engine.rootObjects()
assert isinstance(window, QQuickWindow)
assert QTest.qWaitForWindowExposed(window, 3000)
assert window.winId()
assert [item for item in app.topLevelWindows() if item.isVisible()] == [window]
assert window.findChild(QObject, "tileRepeater").property("count") == 16
window.close()
"""
    environment = dict(os.environ, QT_QPA_PLATFORM="windows")
    environment.pop("QT_QUICK_BACKEND", None)
    result = subprocess.run(
        [sys.executable, "-c", probe, str(tmp_path / "settings.json")],
        env=environment, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
