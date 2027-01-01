import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from test_presentation_desktop import interactive_desktop

pytestmark = [
    pytest.mark.packaged,
    pytest.mark.skipif(sys.platform != "win32", reason="requires Windows x64"),
]

BUNDLE = Path(__file__).resolve().parents[1] / "dist" / "MultiTilePlayer"
EXECUTABLE = BUNDLE / "MultiTilePlayer.exe"


def test_distribution_contains_windows_runtime():
    internal = BUNDLE / "_internal"
    pyside = internal / "PySide6"
    required = (
        EXECUTABLE,
        internal / "python312.dll",
        internal / "multi_tile_player" / "Main.qml",
        internal / "multi_tile_player" / "MultiTilePlayer.ico",
        pyside / "plugins" / "platforms" / "qwindows.dll",
        pyside / "plugins" / "multimedia" / "ffmpegmediaplugin.dll",
        pyside / "qml" / "QtMultimedia" / "quickmultimediaplugin.dll",
        pyside / "qml" / "QtQuick" / "qtquick2plugin.dll",
    )
    missing = [str(path.relative_to(BUNDLE)) for path in required if not path.is_file()]
    assert not missing, f"Missing distribution files: {', '.join(missing)}"
    for library in ("avcodec", "avformat", "avutil", "swresample", "swscale"):
        assert any(pyside.glob(f"{library}-*.dll")), f"Missing bundled FFmpeg library: {library}"


def wait_for(predicate, timeout=12):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if result := predicate():
            return result
        QTest.qWait(40)
    return None


def clean_environment():
    blocked = ("PYTHON", "QT_", "QML", "VIRTUAL_ENV", "CONDA", "_PYI")
    environment = {key: value for key, value in os.environ.items() if not key.upper().startswith(blocked)}
    windows = Path(os.environ["SystemRoot"])
    environment["PATH"] = os.pathsep.join((str(windows / "System32"), str(windows)))
    return environment


def test_frozen_window_migrates_and_draws_in_a_relocated_folder(tmp_path):
    assert EXECUTABLE.is_file(), "Windows x64 distribution has not been built"
    if not interactive_desktop():
        pytest.skip("Windows interactive desktop is locked or unavailable")
    if not (ffmpeg := shutil.which("ffmpeg")):
        pytest.skip("FFmpeg is required to create synthetic test media")

    import pythoncom
    import win32api
    import win32con
    import win32gui
    import win32process
    from pywinauto import Desktop
    from win32com.shell import shell

    distribution = tmp_path / "配布 フォルダー"
    shutil.copytree(BUNDLE, distribution)
    relocated_exe = distribution / EXECUTABLE.name
    large, small = win32gui.ExtractIconEx(str(relocated_exe), 0, 1)
    try:
        assert large and small, "Expected an embedded application icon"
    finally:
        for handle in large + small:
            win32gui.DestroyIcon(handle)
    media = tmp_path / "試験 動画"
    media.mkdir()
    movie = media / "合成映像.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=magenta:s=320x180:r=12:d=30",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(movie)],
        check=True, capture_output=True, timeout=20,
    )
    shortcut = media / "試験用リンク.lnk"
    pythoncom.CoInitialize()
    try:
        link = pythoncom.CoCreateInstance(
            shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink,
        )
        link.SetPath(str(movie))
        link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(shortcut), True)
    finally:
        pythoncom.CoUninitialize()
    shortcut_bytes = shortcut.read_bytes()
    working = tmp_path / "別の作業場所"
    working.mkdir()
    legacy = working / "config.json"
    legacy.write_text(
        json.dumps({
            "video_folder": str(media), "rows": "1", "cols": "1",
            "start_mode": "from_start", "show_seek_bars": True,
            "filter_text": rf"\A{re.escape(shortcut.name)}\Z",
        }),
        encoding="utf-8",
    )
    original_legacy = legacy.read_bytes()
    settings = tmp_path / "試験設定.json"
    environment = clean_environment()
    assert not shutil.which("python", path=environment["PATH"])

    application = QGuiApplication.instance()
    owns_application = application is None
    if application is None:
        application = QGuiApplication([])
    hwnd = None
    process = None
    cursor = win32api.GetCursorPos()
    try:
        process = subprocess.Popen(
            [str(relocated_exe), "--settings", str(settings), "--legacy-settings", str(legacy)],
            cwd=working, env=environment, creationflags=subprocess.CREATE_NO_WINDOW,
        )

        def windows():
            handles = []

            def collect(handle, _):
                if (win32process.GetWindowThreadProcessId(handle)[1] == process.pid
                        and win32gui.IsWindowVisible(handle) and win32gui.GetWindowText(handle)):
                    handles.append(handle)
                return True

            win32gui.EnumWindows(collect, None)
            assert process.poll() is None, f"Packaged player exited with {process.returncode}"
            return handles

        handles = wait_for(windows)
        assert handles and len(handles) == 1, "Expected one visible window owned by the executable"
        hwnd = handles[0]
        assert win32gui.GetWindowText(hwnd) == "Multi-Tile Player"
        assert wait_for(settings.is_file), "Legacy settings were not migrated"
        migrated = json.loads(settings.read_text(encoding="utf-8"))
        assert migrated["rows"] == migrated["cols"] == 1
        assert Path(migrated["video_folder"]) == media
        assert legacy.read_bytes() == original_legacy

        dpi_scale = ctypes.windll.user32.GetDpiForWindow(hwnd) / 96
        win32gui.SetWindowPos(
            hwnd, win32con.HWND_TOPMOST, 60, 80, round(1140 * dpi_scale), round(690 * dpi_scale),
            win32con.SWP_SHOWWINDOW,
        )
        if win32gui.GetForegroundWindow() != hwnd:
            left, top = win32gui.ClientToScreen(hwnd, (0, 0))
            title_point = (left + 60, top - 12)
            assert win32gui.GetAncestor(win32gui.WindowFromPoint(title_point), win32con.GA_ROOT) == hwnd
            win32api.SetCursorPos(title_point)
            QTest.qWait(35)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
            QTest.qWait(45)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            assert wait_for(lambda: win32gui.GetForegroundWindow() == hwnd, 3)
        def point(x, y):
            return win32gui.ClientToScreen(hwnd, (round(x * dpi_scale), round(y * dpi_scale)))

        controls = Desktop(backend="uia").window(handle=hwnd).wrapper_object()

        def find_control(name):
            return next((item for item in controls.descendants()
                         if item.element_info.name == name and item.is_enabled()), None)

        def control_named(name):
            win32api.SetCursorPos(point(65, 94))
            QTest.qWait(75)
            win32api.SetCursorPos(point(65, 3))
            QTest.qWait(300)
            win32api.SetCursorPos(point(65, 18))

            control = wait_for(lambda: find_control(name), 4)
            assert control is not None, f"Packaged QML control missing: {name}"
            return control

        control_named("開く").invoke()

        def drew_fixture():
            _, _, width, height = win32gui.GetClientRect(hwnd)
            center = win32gui.ClientToScreen(hwnd, (width // 2, height // 2))
            if win32gui.GetAncestor(win32gui.WindowFromPoint(center), win32con.GA_ROOT) != hwnd:
                return False
            logical = QPoint(round(center[0] / dpi_scale), round(center[1] / dpi_scale))
            screen = application.screenAt(logical)
            if screen is None:
                return False
            relative = logical - screen.geometry().topLeft()
            image = screen.grabWindow(0, relative.x(), relative.y(), 1, 1).toImage()
            if image.isNull():
                return False
            color = image.pixelColor(0, 0)
            return color.red() > 175 and color.green() < 85 and color.blue() > 175

        assert wait_for(drew_fixture, 22), "The packaged QML window did not draw the synthetic video"
        QTest.qWait(1200)
        assert any(
            item.element_info.name == "00:00:00 / 00:00:30"
            for item in controls.descendants(control_type="Text")
        ), "The packaged player advanced before a play command"
        control_named("全て再生／一時停止").invoke()
        assert wait_for(lambda: any(
            item.element_info.name == "00:00:01 / 00:00:30"
            for item in controls.descendants(control_type="Text")
        )), "The packaged player did not start playback"
        control_named("開いている動画を指定の開始位置へ移動").invoke()
        QTest.qWait(1200)
        assert any(
            item.element_info.name == "00:00:00 / 00:00:30"
            for item in controls.descendants(control_type="Text")
        ), "The move button did not return to the start and pause"
        control_named("上部バーを常時表示").click_input()
        assert wait_for(lambda: json.loads(settings.read_text(encoding="utf-8"))["show_operation_bar"])
        control_named("全て再生／一時停止").invoke()
        assert wait_for(lambda: any(
            item.element_info.name == "00:00:01 / 00:00:30"
            for item in controls.descendants(control_type="Text")
        ))
        bounds = control_named("開く").rectangle()
        win32api.SetCursorPos(((bounds.left + bounds.right) // 2, (bounds.top + bounds.bottom) // 2))
        reopen = wait_for(lambda: find_control("全て開き直す"), 4)
        assert reopen, "The full grid is missing the reopen action"
        reopen.click_input()
        assert wait_for(drew_fixture)
        QTest.qWait(1200)
        assert any(
            item.element_info.name == "00:00:00 / 00:00:30"
            for item in controls.descendants(control_type="Text")
        ), "Reopening did not reset playback to a paused start"
        assert len(windows()) == 1
        assert shortcut.read_bytes() == shortcut_bytes
        control_named("シークバー").click_input()
        assert wait_for(lambda: not json.loads(settings.read_text(encoding="utf-8"))["show_seek_bars"])
    finally:
        if process is not None and process.poll() is None:
            if hwnd:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if owns_application:
            application.shutdown()
        win32api.SetCursorPos(cursor)
