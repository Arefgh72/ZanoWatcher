from __future__ import annotations

import sys
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

from app.constants import APP_NAME
from app.models import VaultData, VaultMode
from app.ui.theme import (
    ACCENT_PRIMARY,
    BG_CARD,
    BG_INPUT,
    BG_PANEL,
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_SMALL,
    FONT_SUBTITLE,
    STATUS_RED,
    TEXT_SECONDARY,
)
from app.vault import VaultDecryptionError, VaultError, VaultManager


class FirstRunVaultDialog(ctk.CTkToplevel):
    """Guides the user to select DPAPI (Auto-Watch) or Portable Master Password."""

    def __init__(self, master: ctk.CTk, vault_manager: VaultManager):
        super().__init__(master)
        self.vault_manager = vault_manager
        self.result: tuple[VaultData, VaultMode, str | None] | None = None

        self.title(f"{APP_NAME} — Initial Security Setup")
        self.geometry("540x430")
        self.resizable(False, False)
        self.configure(fg_color=BG_PANEL)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.grab_set()

        default_mode = (
            VaultMode.DPAPI.value
            if sys.platform == "win32"
            else VaultMode.MASTER_PASSWORD.value
        )
        self._mode_var = tk.StringVar(value=default_mode)
        self._build_ui()
        self._center_window()

    def _center_window(self) -> None:
        self.update_idletasks()
        x = (self.winfo_screenwidth() - self.winfo_width()) // 2
        y = (self.winfo_screenheight() - self.winfo_height()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _build_ui(self) -> None:
        pad = {"padx": 20, "pady": (10, 0)}

        ctk.CTkLabel(
            self,
            text="Choose Vault Encryption Mode",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=20, pady=(18, 4))

        ctk.CTkLabel(
            self,
            text="ZanoWatcher encrypts your bot token, node list, and watch-only passwords locally.",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
            wraplength=490,
            justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 10))

        card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=8)
        card.pack(fill="x", **pad)

        dpapi_state = "normal" if sys.platform == "win32" else "disabled"
        ctk.CTkRadioButton(
            card,
            text="Windows Auto-Watch Mode (DPAPI — Recommended for 24/7 Tray)",
            variable=self._mode_var,
            value=VaultMode.DPAPI.value,
            font=FONT_BODY_BOLD,
            state=dpapi_state,
            command=self._toggle_pw_fields,
        ).pack(anchor="w", padx=14, pady=(12, 2))
        ctk.CTkLabel(
            card,
            text="Automatically unlocks at Windows login so monitoring resumes without typing a password. Bound to this Windows user account.",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
            wraplength=455,
            justify="left",
        ).pack(anchor="w", padx=36, pady=(0, 10))

        ctk.CTkRadioButton(
            card,
            text="Portable Master-Password Mode (AES-256-GCM)",
            variable=self._mode_var,
            value=VaultMode.MASTER_PASSWORD.value,
            font=FONT_BODY_BOLD,
            command=self._toggle_pw_fields,
        ).pack(anchor="w", padx=14, pady=(4, 2))
        ctk.CTkLabel(
            card,
            text="Fully portable across different PCs/USB drives. Prompts for your password on every launch.",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
            wraplength=455,
            justify="left",
        ).pack(anchor="w", padx=36, pady=(0, 12))

        self._pw_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._pw_frame.pack(fill="x", padx=20, pady=(12, 0))

        self._pw_entry = ctk.CTkEntry(
            self._pw_frame,
            placeholder_text="Enter Master Password (min 8 chars)",
            show="•",
            fg_color=BG_INPUT,
            font=FONT_BODY,
        )
        self._pw_entry.pack(fill="x", pady=(0, 8))

        self._pw_confirm = ctk.CTkEntry(
            self._pw_frame,
            placeholder_text="Confirm Master Password",
            show="•",
            fg_color=BG_INPUT,
            font=FONT_BODY,
        )
        self._pw_confirm.pack(fill="x")

        self._err_label = ctk.CTkLabel(
            self, text="", font=FONT_SMALL, text_color=STATUS_RED
        )
        self._err_label.pack(anchor="w", padx=20, pady=(6, 0))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=16, side="bottom")

        ctk.CTkButton(
            btn_row,
            text="Cancel",
            width=100,
            fg_color="#334155",
            command=self._on_cancel,
        ).pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="Initialize Vault & Continue",
            fg_color=ACCENT_PRIMARY,
            command=self._on_create,
        ).pack(side="right")

        self._toggle_pw_fields()

    def _toggle_pw_fields(self) -> None:
        is_pw = self._mode_var.get() == VaultMode.MASTER_PASSWORD.value
        state = "normal" if is_pw else "disabled"
        self._pw_entry.configure(state=state)
        self._pw_confirm.configure(state=state)
        if not is_pw:
            self._err_label.configure(text="")

    def _on_create(self) -> None:
        mode = VaultMode(self._mode_var.get())
        pw: str | None = None
        if mode == VaultMode.MASTER_PASSWORD:
            pw1 = self._pw_entry.get()
            pw2 = self._pw_confirm.get()
            if len(pw1) < 8:
                self._err_label.configure(
                    text="Master password must be at least 8 characters."
                )
                return
            if pw1 != pw2:
                self._err_label.configure(text="Passwords do not match.")
                return
            pw = pw1

        vault_data = VaultData()
        try:
            self.vault_manager.save(vault_data, mode, pw)
        except VaultError as exc:
            messagebox.showerror("Vault Error", str(exc), parent=self)
            return

        self.result = (vault_data, mode, pw)
        self.destroy()

    def _on_cancel(self) -> None:
        self.result = None
        self.destroy()


class PasswordUnlockDialog(ctk.CTkToplevel):
    """Prompts for the Master Password when vault.enc is in MASTER_PASSWORD mode."""

    def __init__(self, master: ctk.CTk, vault_manager: VaultManager):
        super().__init__(master)
        self.vault_manager = vault_manager
        self.result: tuple[VaultData, VaultMode, str] | None = None

        self.title(f"{APP_NAME} — Unlock Vault")
        self.geometry("420x230")
        self.resizable(False, False)
        self.configure(fg_color=BG_PANEL)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.grab_set()

        self._build_ui()
        self._center_window()

    def _center_window(self) -> None:
        self.update_idletasks()
        x = (self.winfo_screenwidth() - self.winfo_width()) // 2
        y = (self.winfo_screenheight() - self.winfo_height()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _build_ui(self) -> None:
        ctk.CTkLabel(
            self,
            text=f"Unlock {APP_NAME} Vault",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=20, pady=(20, 4))

        ctk.CTkLabel(
            self,
            text="Enter your Master Password to decrypt your wallets and start monitoring.",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
            wraplength=375,
            justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 12))

        self._pw_entry = ctk.CTkEntry(
            self,
            placeholder_text="Master Password",
            show="•",
            fg_color=BG_INPUT,
            font=FONT_BODY,
        )
        self._pw_entry.pack(fill="x", padx=20)
        self._pw_entry.bind("<Return>", lambda _e: self._on_unlock())
        self.after(100, self._pw_entry.focus_set)

        self._err_label = ctk.CTkLabel(
            self, text="", font=FONT_SMALL, text_color=STATUS_RED
        )
        self._err_label.pack(anchor="w", padx=20, pady=(6, 0))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=16, side="bottom")

        ctk.CTkButton(
            btn_row,
            text="Exit",
            width=90,
            fg_color="#334155",
            command=self._on_cancel,
        ).pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="Unlock",
            width=120,
            fg_color=ACCENT_PRIMARY,
            command=self._on_unlock,
        ).pack(side="right")

    def _on_unlock(self) -> None:
        pw = self._pw_entry.get()
        if not pw:
            self._err_label.configure(text="Please enter your password.")
            return
        try:
            data, mode = self.vault_manager.load(pw)
            self.result = (data, mode, pw)
            self.destroy()
        except VaultDecryptionError as exc:
            self._err_label.configure(text=str(exc))
            self._pw_entry.delete(0, "end")
        except VaultError as exc:
            messagebox.showerror("Vault Error", str(exc), parent=self)

    def _on_cancel(self) -> None:
        self.result = None
        self.destroy()
