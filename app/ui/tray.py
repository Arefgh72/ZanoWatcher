from __future__ import annotations

import threading
from typing import Callable

import pystray
from PIL import Image, ImageDraw

from app.constants import APP_NAME

_HEALTH_COLORS = {
    "watching": "#10B981",  # Green
    "syncing": "#F59E0B",   # Yellow
    "error": "#EF4444",     # Red
    "paused": "#64748B",    # Gray
}


def build_tray_image(health: str = "watching", size: int = 64) -> Image.Image:
    color = _HEALTH_COLORS.get(health, "#10B981")
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark circular shield background
    draw.ellipse((2, 2, size - 2, size - 2), fill="#0F172A", outline="#334155", width=3)

    # Stylized "Z" mark inside
    pad = size // 4
    draw.line(
        [
            (pad, pad + 3),
            (size - pad, pad + 3),
            (pad, size - pad - 3),
            (size - pad, size - pad - 3),
        ],
        fill="#38BDF8",
        width=6,
    )

    # Live status dot at bottom-right
    dot_r = size // 6
    cx, cy = size - dot_r - 3, size - dot_r - 3
    draw.ellipse(
        (cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r),
        fill=color,
        outline="#0F172A",
        width=2,
    )
    return img


class TrayManager:
    def __init__(
        self,
        on_open: Callable[[], None],
        on_check_now: Callable[[], None],
        on_toggle_pause: Callable[[], None],
        on_exit: Callable[[], None],
        is_paused_fn: Callable[[], bool],
    ):
        self._on_open = on_open
        self._on_check_now = on_check_now
        self._on_toggle_pause = on_toggle_pause
        self._on_exit = on_exit
        self._is_paused_fn = is_paused_fn

        self._health = "watching"
        self._tooltip = f"{APP_NAME} — Starting..."
        self._icon: pystray.Icon | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._icon is not None:
            return
        menu = pystray.Menu(
            pystray.MenuItem(
                f"Open {APP_NAME}",
                lambda icon, item: self._on_open(),
                default=True,
            ),
            pystray.MenuItem(
                "Check Now",
                lambda icon, item: self._on_check_now(),
            ),
            pystray.MenuItem(
                lambda item: (
                    "Resume Watching" if self._is_paused_fn() else "Pause Watching"
                ),
                lambda icon, item: self._on_toggle_pause(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                f"Exit {APP_NAME}",
                lambda icon, item: self._on_exit(),
            ),
        )
        self._icon = pystray.Icon(
            name=APP_NAME,
            icon=build_tray_image(self._health),
            title=self._tooltip,
            menu=menu,
        )
        self._thread = threading.Thread(
            target=self._icon.run, name="SystemTrayThread", daemon=True
        )
        self._thread.start()

    def update_status(self, health: str, tooltip: str) -> None:
        if self._icon is None:
            return
        if health != self._health:
            self._health = health
            try:
                self._icon.icon = build_tray_image(health)
            except Exception:
                pass
        safe_tip = tooltip[:120]
        if safe_tip != self._tooltip:
            self._tooltip = safe_tip
            try:
                self._icon.title = safe_tip
            except Exception:
                pass

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
