from __future__ import annotations

import argparse
import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from tkinter import messagebox

import customtkinter as ctk

from app.constants import APP_NAME
from app.models import VaultData, VaultMode
from app.paths import (
    ensure_directories,
    get_ipc_lock_path,
    get_log_path,
    get_state_path,
    get_vault_path,
)
from app.single_instance import SingleInstanceGuard
from app.state_store import StateStore
from app.ui.main_window import MainWindow
from app.ui.theme import init_ctk_theme
from app.ui.unlock_dialog import FirstRunVaultDialog, PasswordUnlockDialog
from app.vault import VaultError, VaultManager


class SecretRedactingFilter(logging.Filter):
    """Redacts Telegram tokens, tracking seeds, and JWTs from logs."""

    _RE_TG_TOKEN = re.compile(r"\b\d{7,12}:[A-Za-z0-9_-]{30,}\b")
    _RE_TRACKING = re.compile(r"\baZx[1-9A-HJ-NP-Za-km-z]{20,}:[0-9a-fA-F]{64}:\d+\b")
    _RE_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        msg = self._RE_TG_TOKEN.sub("[REDACTED_BOT_TOKEN]", msg)
        msg = self._RE_TRACKING.sub("[REDACTED_TRACKING_SEED]", msg)
        msg = self._RE_JWT.sub("[REDACTED_JWT]", msg)
        record.msg = msg
        record.args = ()
        return True


def setup_logging() -> None:
    log_path = get_log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_path, maxBytes=1_500_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    handler.addFilter(SecretRedactingFilter())

    root_logger = logging.getLogger("zanowatcher")
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(handler)


def _unlock_or_initialize_vault(
    vault_manager: VaultManager,
) -> tuple[VaultData, VaultMode, str | None] | None:
    if not vault_manager.exists():
        temp_root = ctk.CTk()
        temp_root.withdraw()
        dlg = FirstRunVaultDialog(temp_root, vault_manager)
        temp_root.wait_window(dlg)
        res = dlg.result
        temp_root.destroy()
        return res

    mode = vault_manager.peek_mode()
    if mode == VaultMode.DPAPI:
        data, loaded_mode = vault_manager.load()
        return data, loaded_mode, None

    temp_root = ctk.CTk()
    temp_root.withdraw()
    dlg = PasswordUnlockDialog(temp_root, vault_manager)
    temp_root.wait_window(dlg)
    res = dlg.result
    temp_root.destroy()
    return res


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME)
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start ZanoWatcher minimized in the Windows System Tray.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    ensure_directories()
    setup_logging()
    init_ctk_theme()

    guard = SingleInstanceGuard(get_ipc_lock_path())
    if not guard.acquire():
        guard.notify_existing_instance()
        return 0

    vault_manager = VaultManager(get_vault_path())
    try:
        unlocked = _unlock_or_initialize_vault(vault_manager)
    except VaultError as exc:
        err_root = ctk.CTk()
        err_root.withdraw()
        messagebox.showerror(f"{APP_NAME} Vault Error", str(exc))
        err_root.destroy()
        guard.release()
        return 1

    if unlocked is None:
        guard.release()
        return 0

    vault_data, vault_mode, master_pw = unlocked
    state_store = StateStore(get_state_path())

    app = MainWindow(
        vault_manager=vault_manager,
        state_store=state_store,
        vault_data=vault_data,
        vault_mode=vault_mode,
        master_password=master_pw,
        start_minimized=args.minimized or vault_data.settings.start_minimized,
        on_cleanup_complete=guard.release,
    )
    guard.start_wake_listener(lambda: app.after(0, app.restore_from_tray))

    try:
        app.mainloop()
    finally:
        guard.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
