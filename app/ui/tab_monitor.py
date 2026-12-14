from __future__ import annotations

import time
from tkinter import messagebox
from typing import Callable

import customtkinter as ctk

from app.constants import MAX_POLL_INTERVAL_SEC, MIN_POLL_INTERVAL_SEC
from app.models import VaultData
from app.ui.theme import (
    ACCENT_PRIMARY,
    ACCENT_TEAL,
    BG_INPUT,
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_MONO,
    FONT_SMALL,
    FONT_SUBTITLE,
    STATUS_GRAY,
    STATUS_GREEN,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    style_card,
)


class TabMonitor(ctk.CTkFrame):
    def __init__(
        self,
        master: ctk.CTkBaseClass,
        get_vault: Callable[[], VaultData],
        save_vault: Callable[[VaultData], None],
        is_paused_fn: Callable[[], bool],
        on_toggle_pause: Callable[[], None],
        on_check_now: Callable[[], None],
        on_minimize_to_tray: Callable[[], None],
        on_interval_changed: Callable[[], None],
    ):
        super().__init__(master, fg_color="transparent")
        self._get_vault = get_vault
        self._save_vault = save_vault
        self._is_paused_fn = is_paused_fn
        self._on_toggle_pause = on_toggle_pause
        self._on_check_now = on_check_now
        self._on_minimize_to_tray = on_minimize_to_tray
        self._on_interval_changed = on_interval_changed

        self._build_ui()
        self.refresh_controls()

    def _build_ui(self) -> None:
        ctrl_card = ctk.CTkFrame(self)
        style_card(ctrl_card)
        ctrl_card.pack(fill="x", padx=6, pady=(4, 10))

        ctk.CTkLabel(
            ctrl_card, text="Live Watcher Controls & Timer", font=FONT_SUBTITLE
        ).pack(anchor="w", padx=14, pady=(12, 8))

        row1 = ctk.CTkFrame(ctrl_card, fg_color="transparent")
        row1.pack(fill="x", padx=14, pady=(0, 10))

        ctk.CTkLabel(row1, text="Check Interval (seconds):", font=FONT_BODY).pack(
            side="left", padx=(0, 8)
        )
        self._interval_entry = ctk.CTkEntry(
            row1, width=90, fg_color=BG_INPUT, font=FONT_BODY
        )
        self._interval_entry.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            row1,
            text="Apply Timer",
            width=105,
            fg_color="#334155",
            command=self._apply_interval,
        ).pack(side="left", padx=(0, 16))

        for preset in (15, 30, 60, 300):
            ctk.CTkButton(
                row1,
                text=f"{preset}s",
                width=48,
                height=26,
                fg_color="#1E293B",
                border_width=1,
                border_color="#475569",
                command=lambda p=preset: self._set_preset_interval(p),
            ).pack(side="left", padx=2)

        row2 = ctk.CTkFrame(ctrl_card, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=(0, 12))

        self._pause_btn = ctk.CTkButton(
            row2,
            text="Pause Monitoring",
            width=155,
            fg_color=STATUS_YELLOW,
            text_color="#0F172A",
            command=self._handle_pause_click,
        )
        self._pause_btn.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            row2,
            text="Check Now",
            width=120,
            fg_color=ACCENT_PRIMARY,
            command=self._on_check_now,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            row2,
            text="Minimize to System Tray",
            fg_color=ACCENT_TEAL,
            text_color="#0F172A",
            command=self._on_minimize_to_tray,
        ).pack(side="right")

        # Live Activity Log Card
        log_card = ctk.CTkFrame(self)
        style_card(log_card)
        log_card.pack(fill="both", expand=True, padx=6, pady=(0, 4))

        log_hdr = ctk.CTkFrame(log_card, fg_color="transparent")
        log_hdr.pack(fill="x", padx=14, pady=(10, 6))

        ctk.CTkLabel(
            log_hdr, text="Activity & Alert Log (Secrets Redacted)", font=FONT_BODY_BOLD
        ).pack(side="left")

        ctk.CTkButton(
            log_hdr,
            text="Clear View",
            width=90,
            height=26,
            fg_color="#334155",
            command=self._clear_logs,
        ).pack(side="right")

        self._log_box = ctk.CTkTextbox(
            log_card, fg_color=BG_INPUT, font=FONT_MONO, wrap="word"
        )
        self._log_box.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self._log_box.configure(state="disabled")

    def refresh_controls(self) -> None:
        vault = self._get_vault()
        self._interval_entry.delete(0, "end")
        self._interval_entry.insert(0, str(vault.settings.poll_interval_sec))

        if self._is_paused_fn():
            self._pause_btn.configure(
                text="Resume Monitoring", fg_color=STATUS_GREEN, text_color="#0F172A"
            )
        else:
            self._pause_btn.configure(
                text="Pause Monitoring", fg_color=STATUS_YELLOW, text_color="#0F172A"
            )

    def append_log(self, text: str) -> None:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {text}\n"
        self._log_box.configure(state="normal")
        self._log_box.insert("end", line)
        # Keep UI log bounded to ~400 lines
        line_count = int(self._log_box.index("end-1c").split(".")[0])
        if line_count > 400:
            self._log_box.delete("1.0", f"{line_count - 400}.0")
        self._log_box.see("end")
        self._log_box.configure(state="disabled")

    def _clear_logs(self) -> None:
        self._log_box.configure(state="normal")
        self._log_box.delete("1.0", "end")
        self._log_box.configure(state="disabled")

    def _handle_pause_click(self) -> None:
        self._on_toggle_pause()
        self.refresh_controls()

    def _set_preset_interval(self, seconds: int) -> None:
        self._interval_entry.delete(0, "end")
        self._interval_entry.insert(0, str(seconds))
        self._apply_interval()

    def _apply_interval(self) -> None:
        try:
            sec = int(self._interval_entry.get().strip())
        except ValueError:
            messagebox.showerror(
                "Invalid Timer", "Interval must be a whole number in seconds.", parent=self
            )
            return

        if sec < MIN_POLL_INTERVAL_SEC or sec > MAX_POLL_INTERVAL_SEC:
            messagebox.showerror(
                "Out of Range",
                f"Interval must be between {MIN_POLL_INTERVAL_SEC} and {MAX_POLL_INTERVAL_SEC} seconds.",
                parent=self,
            )
            return

        vault = self._get_vault()
        vault.settings.poll_interval_sec = sec
        self._save_vault(vault)
        self._on_interval_changed()
        self.append_log(f"Timer interval updated to {sec} seconds.")
