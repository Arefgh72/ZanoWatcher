from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_app_root() -> Path:
    """Return portable root folder containing ZanoWatcher.exe (or repo root in dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bundle_root() -> Path:
    """Return read-only PyInstaller bundle directory for packaged static assets."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).resolve()
    return get_app_root()


def get_bin_dir() -> Path:
    return get_app_root() / "bin"


def get_simplewallet_path() -> Path:
    return get_bin_dir() / "simplewallet.exe"


def get_data_dir() -> Path:
    return get_app_root() / "data"


def get_wallets_dir() -> Path:
    return get_data_dir() / "wallets"


def get_vault_path() -> Path:
    return get_data_dir() / "vault.enc"


def get_state_path() -> Path:
    return get_data_dir() / "state.json"


def get_log_path() -> Path:
    return get_data_dir() / "watcher.log"


def get_ipc_lock_path() -> Path:
    return get_data_dir() / ".instance.lock"


def get_assets_dir() -> Path:
    bundled = get_bundle_root() / "assets"
    if bundled.exists():
        return bundled
    return get_app_root() / "assets"


def get_icon_path() -> Path:
    return get_assets_dir() / "icon.ico"


def ensure_directories() -> None:
    get_bin_dir().mkdir(parents=True, exist_ok=True)
    get_data_dir().mkdir(parents=True, exist_ok=True)
    get_wallets_dir().mkdir(parents=True, exist_ok=True)


def resolve_wallet_file(wallet_filename: str) -> Path:
    """Resolve a relative wallet filename strictly inside data/wallets/."""
    safe_name = Path(wallet_filename).name
    return get_wallets_dir() / safe_name
