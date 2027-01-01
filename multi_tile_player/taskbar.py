"""Windows Explorer taskbar integration."""

import ctypes
from ctypes import wintypes

ABM_GETSTATE = 0x00000004
ABM_SETSTATE = 0x0000000A
ABS_AUTOHIDE = 0x00000001


class AppBarData(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
        ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM),
    ]


def mostly_visible(rect: tuple[int, int, int, int], monitor: tuple[int, int, int, int]) -> bool:
    left, top, right, bottom = rect
    ml, mt, mr, mb = monitor
    area = (right - left) * (bottom - top)
    width = max(0, min(right, mr) - max(left, ml))
    height = max(0, min(bottom, mb) - max(top, mt))
    return area > 0 and width * height * 2 >= area


class WindowsTaskbar:
    def __init__(self) -> None:
        import pywintypes  # type: ignore[import-not-found, import-untyped]
        import win32api  # type: ignore[import-not-found, import-untyped]
        import win32gui  # type: ignore[import-not-found, import-untyped]

        self._win32api = win32api
        self._win32gui = win32gui
        self._winerror = pywintypes.error
        self._app_bar = ctypes.WinDLL("shell32").SHAppBarMessage
        self._app_bar.argtypes = (wintypes.DWORD, ctypes.POINTER(AppBarData))
        self._app_bar.restype = ctypes.c_size_t

    def _handle(self) -> int:
        try:
            handle = self._win32gui.FindWindow("Shell_TrayWnd", None)
        except self._winerror as error:
            raise OSError("Explorer のタスクバーを取得できません。") from error
        if not handle:
            raise OSError("Explorer のタスクバーを取得できません。")
        return handle

    def _send(self, message: int, flags: int = 0) -> int:
        data = AppBarData(cbSize=ctypes.sizeof(AppBarData), hWnd=self._handle(), lParam=flags)
        return int(self._app_bar(message, ctypes.byref(data)))

    def auto_hidden(self) -> bool:
        return bool(self._send(ABM_GETSTATE) & ABS_AUTOHIDE)

    def set_autohide(self, enabled: bool) -> None:
        state = self._send(ABM_GETSTATE)
        wanted = state | ABS_AUTOHIDE if enabled else state & ~ABS_AUTOHIDE
        if state != wanted:
            self._send(ABM_SETSTATE, wanted)

    def visible(self) -> bool:
        handle = self._handle()
        try:
            if not self._win32gui.IsWindowVisible(handle):
                return False
            rect = self._win32gui.GetWindowRect(handle)
            monitor = self._win32api.MonitorFromWindow(handle, 2)  # MONITOR_DEFAULTTONEAREST
            bounds = self._win32api.GetMonitorInfo(monitor)["Monitor"]
        except self._winerror as error:
            raise OSError("タスクバーの表示領域を取得できません。") from error
        return mostly_visible(rect, bounds)
