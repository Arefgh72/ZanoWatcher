from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Callable

from app.constants import WIN_RUN_REG_PATH, WIN_RUN_REG_VALUE
from app.paths import get_app_root, is_frozen

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]


_WM_QUERYENDSESSION = 0x0011
_WM_ENDSESSION = 0x0016
_WM_POWERBROADCAST = 0x0218
_PBT_APMSUSPEND = 0x0004
_PBT_APMRESUMEAUTOMATIC = 0x0012
_GWLP_WNDPROC = -4


def build_startup_command(start_minimized: bool = True) -> str:
    flag = " --minimized" if start_minimized else ""
    if is_frozen():
        return f'"{sys.executable}"{flag}'
    app_root = get_app_root()
    return f'cmd /c cd /d "{app_root}" && "{sys.executable}" -m app.main{flag}'


def is_run_at_startup_enabled() -> bool:
    if sys.platform != "win32" or winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, WIN_RUN_REG_PATH, 0, winreg.KEY_READ
        ) as key:
            val, _ = winreg.QueryValueEx(key, WIN_RUN_REG_VALUE)
            return bool(val)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_run_at_startup(enabled: bool, start_minimized: bool = True) -> None:
    if sys.platform != "win32" or winreg is None:
        return
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, WIN_RUN_REG_PATH, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            cmd = build_startup_command(start_minimized=start_minimized)
            winreg.SetValueEx(key, WIN_RUN_REG_VALUE, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, WIN_RUN_REG_VALUE)
            except FileNotFoundError:
                pass


class WindowsLifecycleHook:
    """Subclasses a Tk window WndProc to handle Windows Shutdown and Sleep/Wake."""

    def __init__(
        self,
        on_system_shutdown: Callable[[], None],
        on_system_suspend: Callable[[], None] | None = None,
        on_system_resume: Callable[[], None] | None = None,
    ):
        self._on_system_shutdown = on_system_shutdown
        self._on_system_suspend = on_system_suspend
        self._on_system_resume = on_system_resume
        self._hwnd: int | None = None
        self._old_wndproc: int | None = None
        self._new_wndproc_ref = None
        self._user32 = None
        self._shutdown_handled = False

    def install(self, tk_window_id: int) -> None:
        if sys.platform != "win32":
            return

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32 = user32
        is_64bit = ctypes.sizeof(ctypes.c_void_p) == 8
        long_ptr_t = ctypes.c_ssize_t

        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND

        user32.CallWindowProcW.argtypes = [
            long_ptr_t,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.CallWindowProcW.restype = long_ptr_t

        set_fn = user32.SetWindowLongPtrW if is_64bit else user32.SetWindowLongW
        set_fn.argtypes = [wintypes.HWND, ctypes.c_int, long_ptr_t]
        set_fn.restype = long_ptr_t

        parent_hwnd = user32.GetParent(tk_window_id)
        target_hwnd = int(parent_hwnd) if parent_hwnd else int(tk_window_id)
        self._hwnd = target_hwnd

        wndproc_type = ctypes.WINFUNCTYPE(
            long_ptr_t,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        )

        def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == _WM_QUERYENDSESSION:
                self._trigger_shutdown()
                return 1
            if msg == _WM_ENDSESSION:
                if wparam:
                    self._trigger_shutdown()
                return 0
            if msg == _WM_POWERBROADCAST:
                if wparam == _PBT_APMSUSPEND and self._on_system_suspend:
                    try:
                        self._on_system_suspend()
                    except Exception:
                        pass
                elif wparam == _PBT_APMRESUMEAUTOMATIC and self._on_system_resume:
                    try:
                        self._on_system_resume()
                    except Exception:
                        pass

            if self._old_wndproc:
                return user32.CallWindowProcW(
                    self._old_wndproc, hwnd, msg, wparam, lparam
                )
            return 0

        self._new_wndproc_ref = wndproc_type(_wndproc)
        new_ptr = ctypes.cast(self._new_wndproc_ref, ctypes.c_void_p).value
        self._old_wndproc = set_fn(target_hwnd, _GWLP_WNDPROC, new_ptr)

    def _trigger_shutdown(self) -> None:
        if self._shutdown_handled:
            return
        self._shutdown_handled = True
        try:
            self._on_system_shutdown()
        except Exception:
            pass

    def uninstall(self) -> None:
        if (
            sys.platform != "win32"
            or not self._user32
            or not self._hwnd
            or not self._old_wndproc
        ):
            return
        is_64bit = ctypes.sizeof(ctypes.c_void_p) == 8
        set_fn = (
            self._user32.SetWindowLongPtrW
            if is_64bit
            else self._user32.SetWindowLongW
        )
        try:
            set_fn(self._hwnd, _GWLP_WNDPROC, self._old_wndproc)
        except Exception:
            pass
        self._old_wndproc = None
        self._new_wndproc_ref = None
