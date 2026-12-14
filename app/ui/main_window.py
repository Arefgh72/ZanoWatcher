from __future__ import annotations

import logging
import re
import threading
from tkinter import messagebox
from typing import Callable

import customtkinter as ctk

from app.constants import APP_NAME, APP_TITLE
from app.core.watcher_engine import WatcherEngine
from app.models import AlertEvent, VaultData, VaultMode, WalletRuntimeStatus
from app.paths import get_icon_path
from app.startup_win import WindowsLifecycleHook
from app.state_store import StateStore
from app.ui.tab_monitor import TabMonitor
from app.ui.tab_setup_node import TabSetupNode
from app.ui.tab_telegram import TabTelegram
from app.ui.tab_wallets import TabWallets
from app.ui.theme import (
    BG_APP,
    BG_PANEL,
    FONT_BODY_BOLD,
    FONT_SMALL,
    FONT_TITLE,
    STATUS_GRAY,
    STATUS_GREEN,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
)
from app.ui.tray import TrayManager
from app.vault import VaultManager


class _UiSecretFilter(logging.Filter):
    _RE_TG = re.compile(r"\b\d{7,12}:[A-Za-z0-9_-]{30,}\b")
    _RE_SEED = re.compile(r"\baZx[1-9A-HJ-NP-Za-km-z]{20,}:[0-9a-fA-F]{64}:\d+\b")
    _RE_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        msg = self._RE_TG.sub("[REDACTED_BOT_TOKEN]", msg)
        msg = self._RE_SEED.sub("[REDACTED_TRACKING_SEED]", msg)
        msg = self._RE_JWT.sub("[REDACTED_JWT]", msg)
        record.msg = msg
        record.args = ()
        return True


class _UiLogHandler(logging.Handler):
    def __init__(self, emit_fn: Callable[[str], None]):
        super().__init__(level=logging.INFO)
        self._emit_fn = emit_fn
        self.addFilter(_UiSecretFilter())

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = f"[{record.levelname}] {record.getMessage()}"
            self._emit_fn(text)
        except Exception:
            pass


class MainWindow(ctk.CTk):
    def __init__(
        self,
        vault_manager: VaultManager,
        state_store: StateStore,
        vault_data: VaultData,
        vault_mode: VaultMode,
        master_password: str | None,
        start_minimized: bool = False,
        on_cleanup_complete: Callable[[], None] | None = None,
    ):
        super().__init__()
        if start_minimized:
            self.withdraw()

        self._vault_lock = threading.RLock()
        self._vault_manager = vault_manager
        self._state_store = state_store
        self._vault_data = vault_data
        self._vault_mode = vault_mode
        self._master_password = master_password
        self._on_cleanup_complete = on_cleanup_complete
        self._exiting = False
        self._first_tray_hint_shown = False

        self.title(APP_TITLE)
        self.geometry("920x660")
        self.minsize(820, 560)
        self.configure(fg_color=BG_APP)
        self._apply_window_icon()

        self._engine = WatcherEngine(
            vault_data=self._vault_data,
            state_store=self._state_store,
            on_status_update=self._handle_engine_status_bg,
            on_alert=self._handle_engine_alert_bg,
            on_vault_changed=self._handle_engine_vault_changed_bg,
        )

        self._tray = TrayManager(
            on_open=lambda: self.after(0, self.restore_from_tray),
            on_check_now=self._engine.trigger_check_now,
            on_toggle_pause=lambda: self.after(0, self.toggle_pause),
            on_exit=lambda: self.after(0, self.exit_application),
            is_paused_fn=self._engine.is_paused,
        )

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_window_close_button)

        # Forward logger output safely to Live Monitor tab
        self._ui_log_handler = _UiLogHandler(self.append_ui_log)
        logging.getLogger("zanowatcher").addHandler(self._ui_log_handler)

        self.update_idletasks()
        self._lifecycle_hook = WindowsLifecycleHook(
            on_system_shutdown=self._on_windows_shutdown,
            on_system_suspend=self._engine.flush_all_wallets_store,
            on_system_resume=self._engine.on_system_resume,
        )
        self._lifecycle_hook.install(self.winfo_id())

        self._tray.start()
        self._engine.start()

        if start_minimized:
            self.withdraw()
            self._tray.update_status("watching", f"{APP_NAME} — Watching in background")
        else:
            self._center_window()

    def _apply_window_icon(self) -> None:
        ico = get_icon_path()
        if ico.exists():
            try:
                self.iconbitmap(str(ico))
            except Exception:
                pass

    def _center_window(self) -> None:
        self.update_idletasks()
        x = (self.winfo_screenwidth() - self.winfo_width()) // 2
        y = (self.winfo_screenheight() - self.winfo_height()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _build_ui(self) -> None:
        header = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=0, height=58)
        header.pack(fill="x")
        header.pack_propagate(False)

        ctk.CTkLabel(header, text=f"  {APP_NAME}", font=FONT_TITLE).pack(
            side="left", padx=12
        )
        ctk.CTkLabel(
            header,
            text="Strictly Non-Custodial Watch-Only Monitor",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
        ).pack(side="left", padx=6)

        self._header_health_lbl = ctk.CTkLabel(
            header,
            text="● STARTING",
            font=FONT_BODY_BOLD,
            text_color=STATUS_YELLOW,
        )
        self._header_health_lbl.pack(side="right", padx=18)

        self._tabs = ctk.CTkTabview(self, fg_color=BG_APP)
        self._tabs.pack(fill="both", expand=True, padx=10, pady=(6, 10))

        t_wallets = self._tabs.add("Wallets & Targets")
        t_monitor = self._tabs.add("Live Monitor")
        t_telegram = self._tabs.add("Telegram Bot")
        t_setup = self._tabs.add("Setup & Node")

        self._tab_wallets = TabWallets(
            t_wallets,
            get_vault=self.get_vault_copy,
            save_vault=lambda v: self.save_vault(v, None, None),
            state_store=self._state_store,
            on_wallets_changed=self._reload_engine_from_vault,
        )
        self._tab_wallets.pack(fill="both", expand=True)

        self._tab_monitor = TabMonitor(
            t_monitor,
            get_vault=self.get_vault_copy,
            save_vault=lambda v: self.save_vault(v, None, None),
            is_paused_fn=self._engine.is_paused,
            on_toggle_pause=self.toggle_pause,
            on_check_now=self._engine.trigger_check_now,
            on_minimize_to_tray=self.minimize_to_tray,
            on_interval_changed=self._reload_engine_from_vault,
        )
        self._tab_monitor.pack(fill="both", expand=True)

        self._tab_telegram = TabTelegram(
            t_telegram,
            get_vault=self.get_vault_copy,
            save_vault=lambda v: self.save_vault(v, None, None),
            on_telegram_changed=self._reload_engine_from_vault,
        )
        self._tab_telegram.pack(fill="both", expand=True)

        self._tab_setup = TabSetupNode(
            t_setup,
            get_vault=self.get_vault_copy,
            get_vault_mode=lambda: self._vault_mode,
            save_vault=self.save_vault,
            on_node_or_settings_applied=self._reload_engine_from_vault,
        )
        self._tab_setup.pack(fill="both", expand=True)

        if not self._vault_data.wallets:
            self._tabs.set("Setup & Node")

    def get_vault_copy(self) -> VaultData:
        with self._vault_lock:
            return VaultData.from_dict(self._vault_data.to_dict())

    def save_vault(
        self,
        vault_data: VaultData,
        new_mode: VaultMode | None = None,
        new_password: str | None = None,
    ) -> None:
        with self._vault_lock:
            if new_mode is not None:
                self._vault_mode = new_mode
                self._master_password = new_password
            self._vault_data = vault_data
            self._vault_manager.save(
                self._vault_data, self._vault_mode, self._master_password
            )

    def _reload_engine_from_vault(self) -> None:
        self._engine.reload_vault(self.get_vault_copy())
        self._tab_monitor.refresh_controls()

    def _handle_engine_status_bg(
        self, statuses: list[WalletRuntimeStatus], health: str
    ) -> None:
        if self._exiting:
            return
        self.after(0, lambda: self._apply_status_ui(statuses, health))

    def _apply_status_ui(
        self, statuses: list[WalletRuntimeStatus], health: str
    ) -> None:
        if self._exiting or not self.winfo_exists():
            return

        color_map = {
            "watching": STATUS_GREEN,
            "syncing": STATUS_YELLOW,
            "error": STATUS_RED,
            "paused": STATUS_GRAY,
        }
        self._header_health_lbl.configure(
            text=f"● {health.upper()}",
            text_color=color_map.get(health, STATUS_GRAY),
        )
        self._tab_wallets.update_runtime_statuses(statuses)
        self._tab_monitor.refresh_controls()

        active_count = sum(1 for s in statuses if s.state.value != "paused")
        tip = f"{APP_NAME} ({health.upper()}) — {active_count} active wallet(s)"
        self._tray.update_status(health, tip)

    def _handle_engine_alert_bg(self, event: AlertEvent) -> None:
        if self._exiting:
            return
        line = f"[{event.wallet_label}] {event.title}: {event.amount_display} {event.message}".strip()
        self.append_ui_log(line)

    def _handle_engine_vault_changed_bg(self, updated_vault: VaultData) -> None:
        self.save_vault(updated_vault, None, None)
        self.after(
            0,
            lambda: self._tab_setup.refresh_all() if self.winfo_exists() else None,
        )

    def append_ui_log(self, message: str) -> None:
        if self._exiting:
            return
        try:
            self.after(
                0,
                lambda m=message: self._tab_monitor.append_log(m)
                if (not self._exiting and self.winfo_exists())
                else None,
            )
        except Exception:
            pass

    def toggle_pause(self) -> None:
        if self._engine.is_paused():
            self._engine.resume()
            self._tab_monitor.append_log("Monitoring resumed.")
        else:
            self._engine.pause()
            self._tab_monitor.append_log("Monitoring paused.")
        self._tab_monitor.refresh_controls()

    def minimize_to_tray(self) -> None:
        self.withdraw()
        if not self._first_tray_hint_shown:
            self._first_tray_hint_shown = True
            from app.core.notifier import show_windows_toast

            show_windows_toast(
                f"{APP_NAME} Minimized",
                "Still watching your wallets in the Windows System Tray.",
            )

    def restore_from_tray(self) -> None:
        if self._exiting:
            return
        self.deiconify()
        self.lift()
        self.focus_force()

    def _on_window_close_button(self) -> None:
        if self.get_vault_copy().settings.minimize_to_tray_on_close:
            self.minimize_to_tray()
        else:
            if messagebox.askyesno(
                f"Exit {APP_NAME}",
                "Stop watching wallets and exit ZanoWatcher?",
                parent=self,
            ):
                self.exit_application()

    def _on_windows_shutdown(self) -> None:
        self._exiting = True
        try:
            logging.getLogger("zanowatcher").removeHandler(self._ui_log_handler)
        except Exception:
            pass
        self._engine.stop()
        self._tray.stop()

    def exit_application(self) -> None:
        if self._exiting:
            return
        self._exiting = True
        try:
            logging.getLogger("zanowatcher").removeHandler(self._ui_log_handler)
        except Exception:
            pass
        try:
            self._lifecycle_hook.uninstall()
        except Exception:
            pass
        self._engine.stop()
        self._tray.stop()
        if self._on_cleanup_complete is not None:
            try:
                self._on_cleanup_complete()
            except Exception:
                pass
        self.destroy()
