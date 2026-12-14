from __future__ import annotations

import threading
import time
from tkinter import messagebox
from typing import Callable

import customtkinter as ctk

from app.constants import TELEGRAM_PAIRING_TTL_SEC
from app.core.telegram_bot import TelegramBotClient
from app.models import VaultData
from app.ui.theme import (
    ACCENT_PRIMARY,
    ACCENT_TEAL,
    BG_INPUT,
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_CODE_BIG,
    FONT_MONO,
    FONT_SUBTITLE,
    STATUS_GREEN,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    style_card,
)


class TabTelegram(ctk.CTkScrollableFrame):
    def __init__(
        self,
        master: ctk.CTkBaseClass,
        get_vault: Callable[[], VaultData],
        save_vault: Callable[[VaultData], None],
        on_telegram_changed: Callable[[], None],
    ):
        super().__init__(master, fg_color="transparent")
        self._get_vault = get_vault
        self._save_vault = save_vault
        self._on_changed = on_telegram_changed

        self._pairing_stop = threading.Event()
        self._pairing_thread: threading.Thread | None = None
        self._token_visible = False

        self._build_ui()
        self.refresh_ui()

    def _build_ui(self) -> None:
        # 1. Bot Token & Pairing Card
        card1 = ctk.CTkFrame(self)
        style_card(card1)
        card1.pack(fill="x", padx=6, pady=(4, 10))

        ctk.CTkLabel(
            card1,
            text="1. Telegram Bot Token & User Pairing Lock",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=14, pady=(12, 4))

        ctk.CTkLabel(
            card1,
            text="Create a bot via @BotFather, paste the token below, then verify ownership with a one-time pairing code so ONLY your Telegram account receives alerts.",
            font=("Segoe UI", 11),
            text_color=TEXT_SECONDARY,
            wraplength=760,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 10))

        tok_row = ctk.CTkFrame(card1, fg_color="transparent")
        tok_row.pack(fill="x", padx=14, pady=(0, 8))

        self._token_entry = ctk.CTkEntry(
            tok_row,
            placeholder_text="123456789:ABCdefGHIjklMNOpqrsTUVwxyz...",
            show="•",
            fg_color=BG_INPUT,
            font=FONT_MONO,
        )
        self._token_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self._eye_btn = ctk.CTkButton(
            tok_row,
            text="Show",
            width=65,
            fg_color="#334155",
            command=self._toggle_token_visibility,
        )
        self._eye_btn.pack(side="left", padx=(0, 8))

        self._pair_btn = ctk.CTkButton(
            tok_row,
            text="Verify & Generate Pairing Code",
            fg_color=ACCENT_PRIMARY,
            command=self._start_pairing,
        )
        self._pair_btn.pack(side="right")

        # Pairing code display panel
        self._pair_box = ctk.CTkFrame(card1, fg_color=BG_INPUT, corner_radius=8)
        self._pair_box.pack(fill="x", padx=14, pady=(4, 10))

        self._pair_instr_lbl = ctk.CTkLabel(
            self._pair_box,
            text="No active pairing session.",
            font=FONT_BODY,
            text_color=TEXT_SECONDARY,
        )
        self._pair_instr_lbl.pack(anchor="w", padx=12, pady=(10, 4))

        code_row = ctk.CTkFrame(self._pair_box, fg_color="transparent")
        code_row.pack(fill="x", padx=12, pady=(0, 10))

        self._code_lbl = ctk.CTkLabel(
            code_row, text="----", font=FONT_CODE_BIG, text_color=ACCENT_TEAL
        )
        self._code_lbl.pack(side="left")

        self._copy_code_btn = ctk.CTkButton(
            code_row,
            text="Copy Code",
            width=95,
            fg_color="#334155",
            state="disabled",
            command=self._copy_pairing_code,
        )
        self._copy_code_btn.pack(side="right", padx=(8, 0))

        self._cancel_pair_btn = ctk.CTkButton(
            code_row,
            text="Cancel",
            width=80,
            fg_color="#7F1D1D",
            state="disabled",
            command=self._cancel_pairing,
        )
        self._cancel_pair_btn.pack(side="right")

        # 2. Paired User & Controls Card
        card2 = ctk.CTkFrame(self)
        style_card(card2)
        card2.pack(fill="x", padx=6, pady=(0, 10))

        ctk.CTkLabel(
            card2, text="2. Authorization & Alert Controls", font=FONT_SUBTITLE
        ).pack(anchor="w", padx=14, pady=(12, 6))

        self._paired_status_lbl = ctk.CTkLabel(
            card2, text="Status: Not paired", font=FONT_BODY_BOLD, text_color=STATUS_RED
        )
        self._paired_status_lbl.pack(anchor="w", padx=14, pady=(0, 8))

        self._enable_chk = ctk.CTkCheckBox(
            card2,
            text="Enable Telegram Notifications",
            font=FONT_BODY,
            command=self._save_toggles,
        )
        self._enable_chk.pack(anchor="w", padx=14, pady=4)

        self._remote_cmd_chk = ctk.CTkCheckBox(
            card2,
            text="Allow paired user to send /status, /balances, /check commands to bot",
            font=FONT_BODY,
            command=self._save_toggles,
        )
        self._remote_cmd_chk.pack(anchor="w", padx=14, pady=4)

        btn_row = ctk.CTkFrame(card2, fg_color="transparent")
        btn_row.pack(fill="x", padx=14, pady=(10, 14))

        self._test_btn = ctk.CTkButton(
            btn_row,
            text="Send Test Message",
            fg_color=ACCENT_PRIMARY,
            command=self._send_test_message,
        )
        self._test_btn.pack(side="left", padx=(0, 10))

        self._unpair_btn = ctk.CTkButton(
            btn_row,
            text="Unpair / Clear Telegram Lock",
            fg_color="#7F1D1D",
            command=self._unpair,
        )
        self._unpair_btn.pack(side="right")

    def refresh_ui(self) -> None:
        tg = self._get_vault().telegram
        self._token_entry.delete(0, "end")
        if tg.bot_token:
            self._token_entry.insert(0, tg.bot_token)

        if tg.enabled:
            self._enable_chk.select()
        else:
            self._enable_chk.deselect()

        if tg.allow_remote_commands:
            self._remote_cmd_chk.select()
        else:
            self._remote_cmd_chk.deselect()

        if tg.is_paired:
            uname = f"@{tg.authorized_username}" if tg.authorized_username else "Private User"
            bot_tag = f"@{tg.bot_username}" if tg.bot_username else "bot"
            self._paired_status_lbl.configure(
                text=f"🔒 Paired & Locked to {uname} (Chat ID: {tg.authorized_chat_id}) via {bot_tag}",
                text_color=STATUS_GREEN,
            )
            self._test_btn.configure(state="normal")
            self._unpair_btn.configure(state="normal")
        else:
            self._paired_status_lbl.configure(
                text="🔓 Not Paired — Generate a pairing code and send it to your bot.",
                text_color=STATUS_YELLOW,
            )
            self._test_btn.configure(state="disabled")
            self._unpair_btn.configure(state="disabled")

    def _toggle_token_visibility(self) -> None:
        self._token_visible = not self._token_visible
        self._token_entry.configure(show="" if self._token_visible else "•")
        self._eye_btn.configure(text="Hide" if self._token_visible else "Show")

    def _start_pairing(self) -> None:
        token = self._token_entry.get().strip()
        if not token:
            messagebox.showerror("Missing Token", "Please enter your Telegram Bot Token.", parent=self)
            return

        # Cancel any prior session cleanly using a fresh per-session Event
        self._pairing_stop.set()
        stop_evt = threading.Event()
        self._pairing_stop = stop_evt

        self._pair_btn.configure(state="disabled")
        self._pair_instr_lbl.configure(
            text="Verifying bot token with Telegram...", text_color=STATUS_YELLOW
        )

        def _worker() -> None:
            client = TelegramBotClient(token)
            try:
                bot_info = client.verify_token()
                bot_username = str(bot_info.get("username") or "")
                code = client.generate_pairing_code()
                offset = client.flush_updates()
            except Exception as exc:
                def _err() -> None:
                    if stop_evt.is_set() or not self.winfo_exists():
                        return
                    self._pair_btn.configure(state="normal")
                    self._pair_instr_lbl.configure(
                        text=f"❌ Token verification failed: {exc}",
                        text_color=STATUS_RED,
                    )

                self.after(0, _err)
                return

            if stop_evt.is_set():
                return

            deadline = time.time() + TELEGRAM_PAIRING_TTL_SEC

            def _show_code() -> None:
                if stop_evt.is_set() or not self.winfo_exists():
                    return
                self._code_lbl.configure(text=code)
                self._copy_code_btn.configure(state="normal")
                self._cancel_pair_btn.configure(state="normal")

            self.after(0, _show_code)

            while not stop_evt.is_set() and time.time() < deadline:
                remaining = max(0, int(deadline - time.time()))
                self.after(
                    0,
                    lambda r=remaining, b=bot_username: self._pair_instr_lbl.configure(
                        text=f"Send this exact code to @{b} in a private Telegram chat ({r}s remaining):",
                        text_color=STATUS_YELLOW,
                    )
                    if (not stop_evt.is_set() and self.winfo_exists())
                    else None,
                )
                auth_info, offset = client.poll_for_pairing(code, offset, poll_timeout=3)
                if auth_info is not None and not stop_evt.is_set():
                    def _paired() -> None:
                        if stop_evt.is_set() or not self.winfo_exists():
                            return
                        vault = self._get_vault()
                        vault.telegram.bot_token = token
                        vault.telegram.bot_username = bot_username
                        vault.telegram.authorized_chat_id = auth_info["chat_id"]
                        vault.telegram.authorized_username = auth_info["username"]
                        vault.telegram.enabled = True
                        self._save_vault(vault)
                        self._on_changed()
                        self._reset_pair_box(
                            f"✅ Locked to @{auth_info['username'] or auth_info['chat_id']}!",
                            STATUS_GREEN,
                        )
                        self.refresh_ui()

                    self.after(0, _paired)
                    return

            if not stop_evt.is_set():
                self.after(
                    0,
                    lambda: self._reset_pair_box(
                        "⏱️ Pairing timed out. Click [Verify & Generate Pairing Code] to try again.",
                        STATUS_RED,
                    ),
                )

        self._pairing_thread = threading.Thread(target=_worker, daemon=True)
        self._pairing_thread.start()

    def _reset_pair_box(self, message: str, color: str) -> None:
        if not self.winfo_exists():
            return
        self._pair_btn.configure(state="normal")
        self._copy_code_btn.configure(state="disabled")
        self._cancel_pair_btn.configure(state="disabled")
        self._code_lbl.configure(text="----")
        self._pair_instr_lbl.configure(text=message, text_color=color)

    def _cancel_pairing(self) -> None:
        self._pairing_stop.set()
        self._reset_pair_box("No active pairing session.", TEXT_SECONDARY)

    def _copy_pairing_code(self) -> None:
        code = self._code_lbl.cget("text")
        if code and code != "----":
            self.clipboard_clear()
            self.clipboard_append(code)

    def _save_toggles(self) -> None:
        vault = self._get_vault()
        vault.telegram.enabled = bool(self._enable_chk.get())
        vault.telegram.allow_remote_commands = bool(self._remote_cmd_chk.get())
        self._save_vault(vault)
        self._on_changed()

    def _send_test_message(self) -> None:
        tg = self._get_vault().telegram
        if not tg.is_paired or tg.authorized_chat_id is None:
            return
        self._test_btn.configure(state="disabled")

        def _worker() -> None:
            ok = TelegramBotClient(tg.bot_token).send_message(
                tg.authorized_chat_id,
                "🔔 <b>ZanoWatcher Test Alert</b>\nYour Telegram notifications are working properly.",
            )

            def _done() -> None:
                if not self.winfo_exists():
                    return
                self._test_btn.configure(state="normal")
                if ok:
                    messagebox.showinfo("Sent", "Test message delivered to Telegram!", parent=self)
                else:
                    messagebox.showerror("Failed", "Could not send test message.", parent=self)

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _unpair(self) -> None:
        if not messagebox.askyesno(
            "Unpair Telegram",
            "Remove Telegram authorization lock and clear saved bot token?",
            parent=self,
        ):
            return
        self._cancel_pairing()
        vault = self._get_vault()
        vault.telegram.enabled = False
        vault.telegram.bot_token = ""
        vault.telegram.bot_username = ""
        vault.telegram.authorized_chat_id = None
        vault.telegram.authorized_username = ""
        self._save_vault(vault)
        self._on_changed()
        self.refresh_ui()
