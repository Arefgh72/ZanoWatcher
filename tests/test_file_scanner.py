from __future__ import annotations

import threading
from pathlib import Path

from app.core.file_scanner import scan_for_files


def test_scan_finds_zan_wallet_and_simplewallet_across_roots(tmp_path: Path) -> None:
    drive_c = tmp_path / "DriveC"
    drive_d = tmp_path / "DriveD"
    excluded_dir = tmp_path / "InternalWallets"
    win_noise = drive_c / "Windows" / "System32"

    (drive_c / "Users" / "Alice" / "Zano").mkdir(parents=True)
    (drive_d / "Crypto" / "ZanoCLI").mkdir(parents=True)
    excluded_dir.mkdir(parents=True)
    win_noise.mkdir(parents=True)

    gui_wallet = drive_c / "Users" / "Alice" / "Zano" / "main_gui.zan"
    cli_wallet = drive_d / "Crypto" / "cli_watch.wallet"
    cli_exe = drive_d / "Crypto" / "ZanoCLI" / "simplewallet.exe"
    internal_copy = excluded_dir / "w_123.wallet"
    fake_win_file = win_noise / "ignored.wallet"

    gui_wallet.write_bytes(b"zan")
    cli_wallet.write_bytes(b"wallet")
    cli_exe.write_bytes(b"exe")
    internal_copy.write_bytes(b"internal")
    fake_win_file.write_bytes(b"sys")

    wallets = scan_for_files(
        target_extensions={".zan", ".wallet"},
        exclude_dirs={excluded_dir},
        roots=[drive_c, drive_d],
        include_all_drives=False,
    )
    wallet_names = {p.name for p in wallets}
    assert "main_gui.zan" in wallet_names
    assert "cli_watch.wallet" in wallet_names
    assert "w_123.wallet" not in wallet_names
    assert "ignored.wallet" not in wallet_names

    bins = scan_for_files(
        target_filenames={"simplewallet.exe"},
        roots=[drive_c, drive_d],
        include_all_drives=False,
    )
    assert bins == [cli_exe]


def test_scan_respects_stop_event(tmp_path: Path) -> None:
    root = tmp_path / "Root"
    root.mkdir()
    (root / "a.zan").write_bytes(b"1")

    stop_evt = threading.Event()
    stop_evt.set()
    res = scan_for_files(
        target_extensions={".zan"},
        roots=[root],
        include_all_drives=False,
        stop_event=stop_evt,
    )
    assert res == []
