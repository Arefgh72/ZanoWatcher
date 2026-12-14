from __future__ import annotations

import ctypes
import json
import secrets
import socket
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from app.constants import APP_MUTEX_NAME

_ERROR_ALREADY_EXISTS = 183


class SingleInstanceGuard:
    """Enforces one portable instance and wakes existing tray window on re-launch."""

    def __init__(self, lock_file_path: Path, mutex_name: str = APP_MUTEX_NAME):
        self.lock_file_path = lock_file_path
        self.mutex_name = mutex_name
        self._mutex_handle: wintypes.HANDLE | None = None
        self._kernel32 = None
        self._server_sock: socket.socket | None = None
        self._listener_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._wake_token = secrets.token_hex(16)
        self._on_wake: Callable[[], None] | None = None

    def acquire(self) -> bool:
        if sys.platform == "win32":
            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._kernel32.CreateMutexW.argtypes = [
                wintypes.LPVOID,
                wintypes.BOOL,
                wintypes.LPCWSTR,
            ]
            self._kernel32.CreateMutexW.restype = wintypes.HANDLE
            self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            self._kernel32.CloseHandle.restype = wintypes.BOOL

            handle = self._kernel32.CreateMutexW(None, False, self.mutex_name)
            last_err = ctypes.get_last_error()
            if not handle:
                return True
            self._mutex_handle = handle
            if last_err == _ERROR_ALREADY_EXISTS:
                return False
            return True

        # Non-Windows fallback for dev/tests: probe existing wake port
        if self._try_connect_existing():
            return False
        return True

    def start_wake_listener(self, on_wake: Callable[[], None]) -> None:
        self._on_wake = on_wake
        self._stop_event.clear()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(4)
        sock.settimeout(0.5)
        self._server_sock = sock

        port = sock.getsockname()[1]
        self.lock_file_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_file_path.write_text(
            json.dumps({"port": port, "token": self._wake_token}),
            encoding="utf-8",
        )

        self._listener_thread = threading.Thread(
            target=self._listen_loop, name="SingleInstanceWakeListener", daemon=True
        )
        self._listener_thread.start()

    def _listen_loop(self) -> None:
        while not self._stop_event.is_set() and self._server_sock is not None:
            try:
                conn, _ = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            with conn:
                try:
                    conn.settimeout(1.0)
                    raw = conn.recv(256).decode("utf-8", errors="ignore").strip()
                    if secrets.compare_digest(raw, f"WAKE:{self._wake_token}"):
                        conn.sendall(b"OK\n")
                        if self._on_wake is not None:
                            self._on_wake()
                except OSError:
                    pass

    def _try_connect_existing(self) -> bool:
        if not self.lock_file_path.exists():
            return False
        try:
            info = json.loads(self.lock_file_path.read_text(encoding="utf-8"))
            port = int(info["port"])
            token = str(info["token"])
            with socket.create_connection(("127.0.0.1", port), timeout=1.5) as s:
                s.sendall(f"WAKE:{token}\n".encode("utf-8"))
                resp = s.recv(32).decode("utf-8", errors="ignore").strip()
                return resp == "OK"
        except Exception:
            return False

    def notify_existing_instance(self) -> bool:
        return self._try_connect_existing()

    def release(self) -> None:
        self._stop_event.set()
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None

        if self.lock_file_path.exists():
            try:
                self.lock_file_path.unlink()
            except OSError:
                pass

        if self._mutex_handle is not None and self._kernel32 is not None:
            try:
                self._kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None
