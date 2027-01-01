import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from ctypes import wintypes

import pytest


def interactive_desktop():
    user32 = ctypes.WinDLL("user32")
    open_input = user32.OpenInputDesktop
    open_input.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    open_input.restype = wintypes.HANDLE
    information = user32.GetUserObjectInformationW
    information.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
    user32.CloseDesktop.argtypes = (wintypes.HANDLE,)
    desktop = open_input(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not desktop:
        return False
    name = ctypes.create_unicode_buffer(64)
    try:
        return bool(information(desktop, 2, name, ctypes.sizeof(name), None)) and name.value == "Default"
    finally:
        user32.CloseDesktop(desktop)


@pytest.mark.desktop
@pytest.mark.skipif(sys.platform != "win32", reason="requires the Windows interactive desktop")
def test_fullscreen_exit_keeps_autohide_and_end_all_restores_taskbar(tmp_path):
    from multi_tile_player.taskbar import WindowsTaskbar

    if not interactive_desktop():
        pytest.skip("Windows interactive desktop is locked or unavailable")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is needed to generate synthetic media")
    taskbar = WindowsTaskbar()
    try:
        initial = taskbar.auto_hidden()
    except OSError:
        pytest.skip("Explorer taskbar unavailable in this session")
    media = tmp_path / "synthetic"
    media.mkdir()
    subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
        "color=blue:s=160x90:r=10:d=20", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(media / "fixture.mp4"),
    ], check=True, capture_output=True, timeout=20)
    environment = dict(os.environ, QT_QPA_PLATFORM="windows", QT_MEDIA_BACKEND="ffmpeg", PYTHONIOENCODING="utf-8")
    environment.pop("QT_QUICK_BACKEND", None)
    probe = Path(__file__).with_name("presentation_desktop_probe.py")
    try:
        result = subprocess.run([
            sys.executable, "-c", "import runpy, sys; runpy.run_path(sys.argv.pop(1), run_name='__main__')",
            str(probe), str(media), str(tmp_path / "settings.json"),
        ], env=environment, capture_output=True, encoding="utf-8", errors="replace", timeout=40)
        assert result.returncode == 0, result.stderr + result.stdout
        print(result.stdout.strip())
    finally:
        taskbar.set_autohide(initial)
        deadline = monotonic() + 3
        while taskbar.auto_hidden() != initial and monotonic() < deadline:
            sleep(0.05)
        assert taskbar.auto_hidden() == initial, "Could not restore the pre-test taskbar setting"
