from __future__ import annotations

import secrets
import threading
import time
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

import customtkinter as ctk

from app.core.file_scanner import scan_for_files
from app.core.wallet_process import (
    create_watch_wallet_from_tracking_seed,
    delete_wallet_files,
    export_watch_only_from_existing_wallet,
    format_address_preview,
    import_watch_only_wallet_files,
    validate_tracking_seed,
)
from app.models import (
    TargetRule,
    VaultData,
    WalletConfig,
    WalletRuntimeState,
    WalletRuntimeStatus,
    WalletSourceType,
)
from app.paths import get_simplewallet_path, get_wallets_dir, resolve_wallet_file
from app.state_store import StateStore
from app.ui.theme import (
    ACCENT_PRIMARY,
    ACCENT_TEAL,
    BG_CARD,
    BG_INPUT,
    BG_PANEL,
    FONT_BODY,
    FONT_BODY_BOLD,
    FONT_MONO,
    FONT_SMALL,
    FONT_SUBTITLE,
    STATUS_GRAY,
    STATUS_GREEN,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    style_card,
)

DOCS_AUDITABLE_URL = "https://docs.zano.org/docs/use/wallet-features/auditable-wallets"
DOCS_CLI_WALLET_URL = "https://docs.zano.org/docs/use/wallets/cli-wallet/using-cli-wallet"

CMD_CREATE_AUDITABLE = (
    ".\\bin\\simplewallet.exe --offline-mode --generate-new-auditable-wallet=my_auditable.wallet"
)
CMD_EXPORT_WATCH_ONLY = (
    '.\\bin\\simplewallet.exe --offline-mode --wallet-file="C:\\path\\to\\your_wallet.zan"'
)

WATCH_ONLY_FULL_GUIDE_EN = """ZanoWatcher — How to Get a Watch-Only Wallet or Tracking Seed

WHY CAN'T I JUST PASTE MY NORMAL `Zx...` ADDRESS?
Zano is private-by-default: sender, receiver, and amounts are encrypted on-chain.
A normal public address (`Zx...`) cannot be queried on an explorer without your
private View Key.

===============================================================================
OPTION 1: Convert Your Existing Wallet (.zan / .wallet) Automatically  [Easiest]
===============================================================================
If you already use Zano Desktop GUI (`.zan`) or CLI (`.wallet`), you don't need
to open PowerShell at all:
1. Click [+ Add Watch-Only Wallet] -> select [Convert Existing Wallet (.zan/.wallet)].
2. Click [Scan All Drives (C:, D:, ...)] to automatically find your wallet file
   anywhere on your PC, or click [Browse].
3. Enter your wallet password ONCE (kept in RAM only, never saved to disk).
4. ZanoWatcher runs `simplewallet.exe --offline-mode` locally to extract a
   read-only copy (with ZERO spend keys) into `./data/wallets/`.

===============================================================================
OPTION 2: Auditable Wallet Tracking Seed (`aZx...`)  [Tracks Deposits + Spends]
===============================================================================
Tracks BOTH incoming deposits AND outgoing spends accurately.
(Standard `Zx...` wallets cannot be converted to auditable; create a new
auditable wallet and send funds to its `aZx...` address.)

Run in PowerShell inside the ZanoWatcher folder:
  .\\bin\\simplewallet.exe --offline-mode --generate-new-auditable-wallet=my_auditable.wallet
- Copy the printed `tracking seed` (`aZx...:<64-hex-view-key>:<timestamp>`).
- Paste ONLY the tracking seed into ZanoWatcher.

===============================================================================
OPTION 3: Import an Already-Exported Watch-Only `.wallet` File
===============================================================================
If you previously exported a watch-only file via `save_watch_only`, select
[Import Watch-Only File] and browse to it."""

SEED_INLINE_HELP_EN = (
    "Auditable Tracking Seed (`aZx...`) tracks BOTH deposits & spends accurately:\n"
    "• To create one, run in PowerShell inside ZanoWatcher:\n"
    f"  {CMD_CREATE_AUDITABLE}\n"
    "• Copy the printed `tracking seed` (`aZx...:<64-hex-view-key>:<timestamp>`)\n"
    "  or run `tracking_seed` inside an existing auditable wallet."
)

CONVERT_INLINE_HELP_EN = (
    "No PowerShell needed! Click [Scan All Drives] to find any `.zan` or `.wallet`\n"
    "file across C:, D:, and other drives. ZanoWatcher converts a read-only copy\n"
    "offline in ./data/wallets/ and NEVER saves your original wallet or password."
)

WATCHFILE_INLINE_HELP_EN = (
    "Choose this if you ALREADY exported a watch-only `.wallet` file via\n"
    "`save_watch_only`. Click [Scan All Drives] or [Browse] to locate it."
)


class _WatchOnlyGuideDialog(ctk.CTkToplevel):
    def __init__(self, master: ctk.CTkBaseClass):
        super().__init__(master)
        self.title("How to Get a Watch-Only Wallet or Tracking Seed")
        self.geometry("720x560")
        self.minsize(640, 480)
        self.configure(fg_color=BG_PANEL)
        self.grab_set()
        self._build_ui()

    def _build_ui(self) -> None:
        ctk.CTkLabel(
            self,
            text="Watch-Only Setup Guide",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=18, pady=(14, 6))

        box = ctk.CTkTextbox(self, fg_color=BG_INPUT, font=FONT_MONO, wrap="word")
        box.pack(fill="both", expand=True, padx=18, pady=(0, 10))
        box.insert("1.0", WATCH_ONLY_FULL_GUIDE_EN)
        box.configure(state="disabled")

        cmd_bar = ctk.CTkFrame(self, fg_color="transparent")
        cmd_bar.pack(fill="x", padx=18, pady=(0, 14))

        ctk.CTkButton(
            cmd_bar,
            text="Copy Auditable Wallet Cmd",
            fg_color="#334155",
            command=lambda: self._copy_cmd(CMD_CREATE_AUDITABLE),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            cmd_bar,
            text="Zano Auditable Docs",
            fg_color=ACCENT_TEAL,
            text_color="#0F172A",
            command=lambda: webbrowser.open(DOCS_AUDITABLE_URL),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            cmd_bar,
            text="Close",
            width=85,
            fg_color=ACCENT_PRIMARY,
            command=self.destroy,
        ).pack(side="right")

    def _copy_cmd(self, cmd: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(cmd)
        messagebox.showinfo("Copied", f"Command copied:\n\n{cmd}", parent=self)


class _ScanWalletFilesDialog(ctk.CTkToplevel):
    """Searches C:, D:, and all local drives for *.zan and *.wallet files."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_selected: Callable[[Path], None],
    ):
        super().__init__(master)
        self._on_selected = on_selected
        self._stop_event = threading.Event()

        self.title("Scan All Drives for Zano Wallets (.zan / .wallet)")
        self.geometry("650x440")
        self.minsize(580, 380)
        self.configure(fg_color=BG_PANEL)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.grab_set()

        self._build_ui()
        self._start_scan()

    def _build_ui(self) -> None:
        ctk.CTkLabel(
            self,
            text="Searching all local drives (C:, D:, ...) for .zan & .wallet files...",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=18, pady=(14, 4))

        self._prog_lbl = ctk.CTkLabel(
            self,
            text="Starting drive scan...",
            font=FONT_SMALL,
            text_color=STATUS_YELLOW,
            wraplength=610,
            justify="left",
        )
        self._prog_lbl.pack(anchor="w", padx=18, pady=(0, 8))

        self._results_frame = ctk.CTkScrollableFrame(self, fg_color=BG_INPUT)
        self._results_frame.pack(fill="both", expand=True, padx=18, pady=(0, 10))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=(0, 14))

        self._stop_btn = ctk.CTkButton(
            btn_row, text="Stop Scan", width=105, fg_color="#7F1D1D", command=self._stop_scan
        )
        self._stop_btn.pack(side="left")

        ctk.CTkButton(
            btn_row, text="Close", width=95, fg_color="#334155", command=self._on_close
        ).pack(side="right")

    def _start_scan(self) -> None:
        def _on_progress(current_dir: str, found_count: int) -> None:
            if not self.winfo_exists() or self._stop_event.is_set():
                return
            short = current_dir if len(current_dir) <= 68 else f"...{current_dir[-65:]}"
            self.after(
                0,
                lambda s=short, c=found_count: self._prog_lbl.configure(
                    text=f"Scanning: {s}   |   Found: {c}"
                )
                if self.winfo_exists()
                else None,
            )

        def _on_found(path: Path) -> None:
            self.after(0, lambda p=path: self._add_row(p))

        def _worker() -> None:
            results = scan_for_files(
                target_extensions={".zan", ".wallet"},
                exclude_dirs={get_wallets_dir()},
                include_all_drives=True,
                stop_event=self._stop_event,
                on_progress=_on_progress,
                on_found=_on_found,
                max_results=120,
            )

            def _done() -> None:
                if not self.winfo_exists():
                    return
                self._stop_btn.configure(state="disabled")
                if results:
                    self._prog_lbl.configure(
                        text=f"✅ Scan complete. Found {len(results)} wallet file(s).",
                        text_color=STATUS_GREEN,
                    )
                else:
                    self._prog_lbl.configure(
                        text="No .zan or .wallet files found on any drive.",
                        text_color=STATUS_RED,
                    )

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _add_row(self, path: Path) -> None:
        if not self.winfo_exists():
            return
        card = ctk.CTkFrame(self._results_frame, fg_color=BG_CARD, corner_radius=6)
        card.pack(fill="x", padx=6, pady=4)

        info_col = ctk.CTkFrame(card, fg_color="transparent")
        info_col.pack(side="left", fill="x", expand=True, padx=10, pady=8)

        ctk.CTkLabel(
            info_col, text=path.name, font=FONT_BODY_BOLD
        ).pack(anchor="w")

        try:
            stat = path.stat()
            size_kb = stat.st_size / 1024.0
            mtime_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime))
            meta = f"{path}   ({size_kb:.1f} KB, modified {mtime_str})"
        except OSError:
            meta = str(path)

        ctk.CTkLabel(
            info_col,
            text=meta,
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
            wraplength=460,
            justify="left",
        ).pack(anchor="w")

        ctk.CTkButton(
            card,
            text="Select",
            width=85,
            fg_color=ACCENT_PRIMARY,
            command=lambda p=path: self._choose(p),
        ).pack(side="right", padx=10)

    def _choose(self, path: Path) -> None:
        self._stop_event.set()
        self._on_selected(path)
        self.destroy()

    def _stop_scan(self) -> None:
        self._stop_event.set()
        self._stop_btn.configure(state="disabled")
        self._prog_lbl.configure(text="Scan stopped by user.", text_color=TEXT_SECONDARY)

    def _on_close(self) -> None:
        self._stop_event.set()
        self.destroy()


class _AddWalletDialog(ctk.CTkToplevel):
    _MODE_SEED = "seed"
    _MODE_CONVERT = "convert_existing"
    _MODE_WATCH_FILE = "import_watch"

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_wallet_created: Callable[[WalletConfig], None],
    ):
        super().__init__(master)
        self._on_created = on_wallet_created
        self.title("Add Watch-Only Wallet")
        self.geometry("630x615")
        self.minsize(580, 560)
        self.configure(fg_color=BG_PANEL)
        self.grab_set()

        self._mode_var = ctk.StringVar(value=self._MODE_CONVERT)
        self._selected_file_path: Path | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 4))

        ctk.CTkLabel(
            hdr,
            text="Add Watch-Only Wallet (Strictly Non-Custodial)",
            font=FONT_SUBTITLE,
        ).pack(side="left")

        ctk.CTkButton(
            hdr,
            text="? Full Guide",
            width=95,
            height=26,
            fg_color="#334155",
            command=lambda: _WatchOnlyGuideDialog(self),
        ).pack(side="right")

        ctk.CTkLabel(
            self,
            text="Spend mnemonic seed phrases (12/24/25/26 words) are strictly blocked.",
            font=FONT_SMALL,
            text_color=STATUS_YELLOW,
        ).pack(anchor="w", padx=18, pady=(0, 8))

        self._label_entry = ctk.CTkEntry(
            self,
            placeholder_text="Wallet Label (e.g. Treasury, Mining Payouts)",
            fg_color=BG_INPUT,
            font=FONT_BODY,
        )
        self._label_entry.pack(fill="x", padx=18, pady=(0, 8))

        radio_row = ctk.CTkFrame(self, fg_color="transparent")
        radio_row.pack(fill="x", padx=18, pady=(0, 6))
        ctk.CTkRadioButton(
            radio_row,
            text="Convert Existing (.zan/.wallet)",
            variable=self._mode_var,
            value=self._MODE_CONVERT,
            command=self._switch_inputs,
        ).pack(side="left", padx=(0, 12))
        ctk.CTkRadioButton(
            radio_row,
            text="Tracking Seed (aZx...)",
            variable=self._mode_var,
            value=self._MODE_SEED,
            command=self._switch_inputs,
        ).pack(side="left", padx=(0, 12))
        ctk.CTkRadioButton(
            radio_row,
            text="Watch-Only File",
            variable=self._mode_var,
            value=self._MODE_WATCH_FILE,
            command=self._switch_inputs,
        ).pack(side="left")

        # Contextual Step-by-Step Help Box
        help_card = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=8)
        help_card.pack(fill="x", padx=18, pady=(2, 8))

        help_hdr = ctk.CTkFrame(help_card, fg_color="transparent")
        help_hdr.pack(fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(
            help_hdr,
            text="How this works:",
            font=FONT_BODY_BOLD,
            text_color=ACCENT_TEAL,
        ).pack(side="left")
        self._copy_cmd_btn = ctk.CTkButton(
            help_hdr,
            text="Copy Auditable CLI Cmd",
            width=145,
            height=24,
            fg_color="#334155",
            command=self._copy_auditable_command,
        )
        self._copy_cmd_btn.pack(side="right")

        self._help_box = ctk.CTkTextbox(
            help_card, height=85, fg_color=BG_INPUT, font=FONT_MONO, wrap="word"
        )
        self._help_box.pack(fill="x", padx=10, pady=(2, 10))

        # Tracking seed container
        self._seed_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=8)
        ctk.CTkLabel(
            self._seed_frame,
            text="Paste Auditable Tracking Seed (aZx...:<64-hex-view-key>:<timestamp>):",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", padx=12, pady=(10, 4))
        self._seed_text = ctk.CTkTextbox(
            self._seed_frame, height=95, fg_color=BG_INPUT, font=FONT_MONO, wrap="char"
        )
        self._seed_text.pack(fill="x", padx=12, pady=(0, 12))

        # File selection container (used by both Convert Existing & Import Watch-Only)
        self._file_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=8)
        file_btn_row = ctk.CTkFrame(self._file_frame, fg_color="transparent")
        file_btn_row.pack(fill="x", padx=12, pady=(12, 6))

        ctk.CTkButton(
            file_btn_row,
            text="Scan All Drives (C:, D:, ...)",
            fg_color=ACCENT_TEAL,
            text_color="#0F172A",
            command=self._scan_all_drives_wallets,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            file_btn_row,
            text="Browse (.zan / .wallet)",
            fg_color="#334155",
            command=self._browse_wallet_file,
        ).pack(side="left")

        self._file_lbl = ctk.CTkLabel(
            self._file_frame,
            text="No wallet file selected yet.",
            font=FONT_MONO,
            text_color=TEXT_SECONDARY,
            wraplength=560,
            justify="left",
        )
        self._file_lbl.pack(anchor="w", padx=12, pady=(2, 8))

        self._file_pw_entry = ctk.CTkEntry(
            self._file_frame,
            placeholder_text="Wallet Password (leave blank if none)",
            show="•",
            fg_color=BG_INPUT,
        )
        self._file_pw_entry.pack(fill="x", padx=12, pady=(0, 12))

        self._status_lbl = ctk.CTkLabel(
            self, text="", font=FONT_SMALL, text_color=STATUS_RED, wraplength=580
        )
        self._status_lbl.pack(anchor="w", padx=18, pady=(4, 0))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=12, side="bottom")
        ctk.CTkButton(
            btn_row, text="Cancel", width=95, fg_color="#334155", command=self.destroy
        ).pack(side="left")
        self._add_btn = ctk.CTkButton(
            btn_row, text="Add Watch Wallet", fg_color=ACCENT_PRIMARY, command=self._on_submit
        )
        self._add_btn.pack(side="right")

        self._switch_inputs()

    def _switch_inputs(self) -> None:
        self._seed_frame.pack_forget()
        self._file_frame.pack_forget()
        mode = self._mode_var.get()

        self._help_box.configure(state="normal")
        self._help_box.delete("1.0", "end")
        if mode == self._MODE_SEED:
            self._help_box.insert("1.0", SEED_INLINE_HELP_EN)
            self._copy_cmd_btn.pack(side="right")
            self._seed_frame.pack(fill="x", padx=18, pady=4)
            self._add_btn.configure(text="Create Watch Wallet")
        elif mode == self._MODE_CONVERT:
            self._help_box.insert("1.0", CONVERT_INLINE_HELP_EN)
            self._copy_cmd_btn.pack_forget()
            self._file_frame.pack(fill="x", padx=18, pady=4)
            self._file_pw_entry.configure(
                placeholder_text="Existing Wallet Password (used in RAM once, never saved)"
            )
            self._add_btn.configure(text="Export Watch-Only & Add")
        else:
            self._help_box.insert("1.0", WATCHFILE_INLINE_HELP_EN)
            self._copy_cmd_btn.pack_forget()
            self._file_frame.pack(fill="x", padx=18, pady=4)
            self._file_pw_entry.configure(
                placeholder_text="Watch-Only Wallet Password (leave blank if none)"
            )
            self._add_btn.configure(text="Import Watch-Only File")
        self._help_box.configure(state="disabled")

    def _copy_auditable_command(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(CMD_CREATE_AUDITABLE)
        self._status_lbl.configure(
            text="Auditable CLI command copied to clipboard.", text_color=STATUS_GREEN
        )

    def _scan_all_drives_wallets(self) -> None:
        def _picked(path: Path) -> None:
            self._selected_file_path = path
            self._file_lbl.configure(text=str(path), text_color=STATUS_GREEN)
            if not self._label_entry.get().strip():
                self._label_entry.insert(0, path.stem)

        _ScanWalletFilesDialog(self, _picked)

    def _browse_wallet_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Zano Wallet File",
            filetypes=[
                ("Zano Wallets", "*.zan *.wallet"),
                ("Zano GUI Wallet", "*.zan"),
                ("Zano CLI Wallet", "*.wallet"),
                ("All Files", "*.*"),
            ],
        )
        if path:
            p = Path(path)
            self._selected_file_path = p
            self._file_lbl.configure(text=str(p), text_color=STATUS_GREEN)
            if not self._label_entry.get().strip():
                self._label_entry.insert(0, p.stem)

    def _on_submit(self) -> None:
        label = self._label_entry.get().strip() or f"Wallet-{secrets.token_hex(2)}"
        wallet_id = f"w_{secrets.token_hex(6)}"
        wallet_filename = f"{wallet_id}.wallet"
        dest_wallet = resolve_wallet_file(wallet_filename)
        mode = self._mode_var.get()

        if mode == self._MODE_SEED:
            raw_seed = self._seed_text.get("1.0", "end").strip()
            try:
                validate_tracking_seed(raw_seed)
            except Exception as exc:
                self._status_lbl.configure(text=str(exc), text_color=STATUS_RED)
                return

            exe_path = get_simplewallet_path()
            if not exe_path.exists():
                self._status_lbl.configure(
                    text="simplewallet.exe is missing in ./bin/. Set it up in Setup & Node first.",
                    text_color=STATUS_RED,
                )
                return

            internal_pw = secrets.token_hex(16)
            self._add_btn.configure(state="disabled")
            self._status_lbl.configure(
                text="Creating offline watch-only wallet file...",
                text_color=STATUS_YELLOW,
            )

            def _worker() -> None:
                try:
                    full_addr = create_watch_wallet_from_tracking_seed(
                        exe_path, dest_wallet, internal_pw, raw_seed
                    )
                    cfg = WalletConfig(
                        id=wallet_id,
                        label=label,
                        source_type=WalletSourceType.TRACKING_SEED,
                        wallet_filename=wallet_filename,
                        wallet_password=internal_pw,
                        address_preview=format_address_preview(full_addr),
                        enabled=True,
                    )

                    def _done() -> None:
                        self._on_created(cfg)
                        self.destroy()

                    self.after(0, _done)
                except Exception as exc:
                    def _err() -> None:
                        self._add_btn.configure(state="normal")
                        self._status_lbl.configure(text=str(exc), text_color=STATUS_RED)

                    self.after(0, _err)

            threading.Thread(target=_worker, daemon=True).start()

        elif mode == self._MODE_CONVERT:
            if not self._selected_file_path or not self._selected_file_path.exists():
                self._status_lbl.configure(
                    text="Please click [Scan All Drives] or [Browse] to select a .zan / .wallet file.",
                    text_color=STATUS_RED,
                )
                return
            exe_path = get_simplewallet_path()
            if not exe_path.exists():
                self._status_lbl.configure(
                    text="simplewallet.exe is missing in ./bin/. Set it up in Setup & Node first.",
                    text_color=STATUS_RED,
                )
                return

            src_path = self._selected_file_path
            src_pw = self._file_pw_entry.get()
            internal_watch_pw = secrets.token_hex(16)
            self._add_btn.configure(state="disabled")
            self._status_lbl.configure(
                text="Exporting offline watch-only copy (original file & password are not saved)...",
                text_color=STATUS_YELLOW,
            )

            def _convert_worker() -> None:
                try:
                    addr = export_watch_only_from_existing_wallet(
                        exe_path, src_path, src_pw, dest_wallet, internal_watch_pw
                    )
                    preview = (
                        format_address_preview(addr)
                        if addr
                        else "(syncing address...)"
                    )
                    cfg = WalletConfig(
                        id=wallet_id,
                        label=label,
                        source_type=WalletSourceType.WATCH_ONLY_FILE,
                        wallet_filename=wallet_filename,
                        wallet_password=internal_watch_pw,
                        address_preview=preview,
                        enabled=True,
                    )

                    def _done() -> None:
                        self._on_created(cfg)
                        self.destroy()

                    self.after(0, _done)
                except Exception as exc:
                    def _err() -> None:
                        self._add_btn.configure(state="normal")
                        self._status_lbl.configure(text=str(exc), text_color=STATUS_RED)

                    self.after(0, _err)

            threading.Thread(target=_convert_worker, daemon=True).start()

        else:
            if not self._selected_file_path or not self._selected_file_path.exists():
                self._status_lbl.configure(
                    text="Please select a valid watch-only .wallet file.",
                    text_color=STATUS_RED,
                )
                return
            try:
                import_watch_only_wallet_files(self._selected_file_path, dest_wallet)
                cfg = WalletConfig(
                    id=wallet_id,
                    label=label,
                    source_type=WalletSourceType.WATCH_ONLY_FILE,
                    wallet_filename=wallet_filename,
                    wallet_password=self._file_pw_entry.get(),
                    address_preview="(syncing address...)",
                    enabled=True,
                )
                self._on_created(cfg)
                self.destroy()
            except Exception as exc:
                self._status_lbl.configure(text=str(exc), text_color=STATUS_RED)


class _EditTargetsDialog(ctk.CTkToplevel):
    def __init__(
        self,
        master: ctk.CTkBaseClass,
        wallet: WalletConfig,
        on_saved: Callable[[str, TargetRule], None],
    ):
        super().__init__(master)
        self._wallet = wallet
        self._on_saved = on_saved
        self.title(f"Targets & Alerts — {wallet.label}")
        self.geometry("460x470")
        self.resizable(False, False)
        self.configure(fg_color=BG_PANEL)
        self.grab_set()
        self._build_ui()

    def _build_ui(self) -> None:
        t = self._wallet.targets
        ctk.CTkLabel(
            self, text=f"Alert Targets for '{self._wallet.label}'", font=FONT_SUBTITLE
        ).pack(anchor="w", padx=18, pady=(16, 10))

        self._label_entry = ctk.CTkEntry(self, fg_color=BG_INPUT, font=FONT_BODY)
        self._label_entry.insert(0, self._wallet.label)
        self._label_entry.pack(fill="x", padx=18, pady=(0, 10))

        self._deposit_chk = ctk.CTkCheckBox(
            self, text="Notify on incoming deposits"
        )
        self._deposit_chk.pack(anchor="w", padx=18, pady=4)
        if t.notify_on_deposit:
            self._deposit_chk.select()

        row1 = ctk.CTkFrame(self, fg_color="transparent")
        row1.pack(fill="x", padx=18, pady=4)
        ctk.CTkLabel(row1, text="Min Deposit (ZANO):", font=FONT_BODY).pack(side="left")
        self._min_dep_entry = ctk.CTkEntry(row1, width=130, fg_color=BG_INPUT)
        self._min_dep_entry.insert(0, str(t.min_deposit_zano))
        self._min_dep_entry.pack(side="right")

        row2 = ctk.CTkFrame(self, fg_color="transparent")
        row2.pack(fill="x", padx=18, pady=4)
        ctk.CTkLabel(row2, text="Required Confirmations:", font=FONT_BODY).pack(side="left")
        self._confs_entry = ctk.CTkEntry(row2, width=130, fg_color=BG_INPUT)
        self._confs_entry.insert(0, str(t.required_confirmations))
        self._confs_entry.pack(side="right")

        self._mempool_chk = ctk.CTkCheckBox(
            self, text="Send early pending alert when seen in Mempool (0 conf)"
        )
        self._mempool_chk.pack(anchor="w", padx=18, pady=4)
        if t.notify_mempool_pending:
            self._mempool_chk.select()

        self._assets_chk = ctk.CTkCheckBox(
            self, text="Also alert on Confidential Assets (tokens)"
        )
        self._assets_chk.pack(anchor="w", padx=18, pady=4)
        if t.watch_confidential_assets:
            self._assets_chk.select()

        self._bal_target_chk = ctk.CTkCheckBox(
            self, text="Notify when total ZANO balance reaches threshold"
        )
        self._bal_target_chk.pack(anchor="w", padx=18, pady=(10, 4))
        if t.notify_balance_target:
            self._bal_target_chk.select()

        row3 = ctk.CTkFrame(self, fg_color="transparent")
        row3.pack(fill="x", padx=18, pady=4)
        ctk.CTkLabel(row3, text="Target Balance (ZANO):", font=FONT_BODY).pack(side="left")
        self._bal_thresh_entry = ctk.CTkEntry(row3, width=130, fg_color=BG_INPUT)
        self._bal_thresh_entry.insert(0, str(t.target_balance_zano))
        self._bal_thresh_entry.pack(side="right")

        self._win_chk = ctk.CTkCheckBox(self, text="Send Windows Desktop Toast")
        self._win_chk.pack(anchor="w", padx=18, pady=(10, 4))
        if t.notify_windows:
            self._win_chk.select()

        self._tg_chk = ctk.CTkCheckBox(self, text="Send Telegram Bot Message")
        self._tg_chk.pack(anchor="w", padx=18, pady=4)
        if t.notify_telegram:
            self._tg_chk.select()

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=16, side="bottom")
        ctk.CTkButton(
            btn_row, text="Cancel", width=95, fg_color="#334155", command=self.destroy
        ).pack(side="left")
        ctk.CTkButton(
            btn_row, text="Save Targets", fg_color=ACCENT_PRIMARY, command=self._save
        ).pack(side="right")

    def _save(self) -> None:
        try:
            min_dep = max(0.0, float(self._min_dep_entry.get().strip() or 0.0))
            confs = max(0, int(self._confs_entry.get().strip() or 0))
            bal_t = max(0.0, float(self._bal_thresh_entry.get().strip() or 0.0))
        except ValueError:
            messagebox.showerror(
                "Invalid Number", "Please enter valid numeric thresholds.", parent=self
            )
            return

        new_label = self._label_entry.get().strip() or self._wallet.label
        new_rules = TargetRule(
            notify_on_deposit=bool(self._deposit_chk.get()),
            min_deposit_zano=min_dep,
            required_confirmations=confs,
            notify_mempool_pending=bool(self._mempool_chk.get()),
            watch_confidential_assets=bool(self._assets_chk.get()),
            notify_balance_target=bool(self._bal_target_chk.get()),
            target_balance_zano=bal_t,
            notify_windows=bool(self._win_chk.get()),
            notify_telegram=bool(self._tg_chk.get()),
        )
        self._on_saved(new_label, new_rules)
        self.destroy()


class TabWallets(ctk.CTkFrame):
    def __init__(
        self,
        master: ctk.CTkBaseClass,
        get_vault: Callable[[], VaultData],
        save_vault: Callable[[VaultData], None],
        state_store: StateStore,
        on_wallets_changed: Callable[[], None],
    ):
        super().__init__(master, fg_color="transparent")
        self._get_vault = get_vault
        self._save_vault = save_vault
        self._state_store = state_store
        self._on_wallets_changed = on_wallets_changed
        self._statuses_by_id: dict[str, WalletRuntimeStatus] = {}

        self._build_ui()
        self.render_wallets()

    def _build_ui(self) -> None:
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=6, pady=(4, 8))

        ctk.CTkLabel(
            top, text="Watch-Only Wallets & Alert Targets", font=FONT_SUBTITLE
        ).pack(side="left")

        ctk.CTkButton(
            top,
            text="+ Add Watch-Only Wallet",
            fg_color=ACCENT_PRIMARY,
            command=self._open_add_dialog,
        ).pack(side="right")

        ctk.CTkButton(
            top,
            text="? Watch-Only Guide",
            width=145,
            fg_color="#334155",
            command=self._open_guide_dialog,
        ).pack(side="right", padx=(0, 8))

        self._list_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self._list_frame.pack(fill="both", expand=True, padx=4, pady=(0, 4))

    def update_runtime_statuses(self, statuses: list[WalletRuntimeStatus]) -> None:
        self._statuses_by_id = {st.wallet_id: st for st in statuses}
        self.render_wallets()

    def render_wallets(self) -> None:
        for child in self._list_frame.winfo_children():
            child.destroy()

        vault = self._get_vault()
        if not vault.wallets:
            empty_card = ctk.CTkFrame(self._list_frame)
            style_card(empty_card)
            empty_card.pack(fill="x", pady=10, padx=4)

            ctk.CTkLabel(
                empty_card,
                text="No Watch-Only Wallets Added Yet",
                font=FONT_SUBTITLE,
            ).pack(pady=(20, 6))

            ctk.CTkLabel(
                empty_card,
                text=(
                    "Because Zano encrypts addresses and balances on-chain, you cannot watch a plain Zx... address.\n"
                    "Click [+ Add Watch-Only Wallet] to either:\n"
                    "  1) Scan all drives (C:, D:, ...) for your existing .zan / .wallet file and convert a read-only copy automatically, OR\n"
                    "  2) Paste an Auditable Tracking Seed (aZx...), OR\n"
                    "  3) Import an already-exported Watch-Only .wallet file."
                ),
                font=FONT_BODY,
                text_color=TEXT_SECONDARY,
                justify="left",
                wraplength=730,
            ).pack(padx=20, pady=(0, 14))

            btn_bar = ctk.CTkFrame(empty_card, fg_color="transparent")
            btn_bar.pack(pady=(0, 20))

            ctk.CTkButton(
                btn_bar,
                text="Open Step-by-Step Guide",
                fg_color="#334155",
                command=self._open_guide_dialog,
            ).pack(side="left", padx=(0, 10))

            ctk.CTkButton(
                btn_bar,
                text="+ Add Watch-Only Wallet",
                fg_color=ACCENT_PRIMARY,
                command=self._open_add_dialog,
            ).pack(side="left")

            links_bar = ctk.CTkFrame(empty_card, fg_color="transparent")
            links_bar.pack(pady=(0, 16))
            ctk.CTkButton(
                links_bar,
                text="Official Docs: Auditable Wallets",
                height=26,
                fg_color="#1E293B",
                border_width=1,
                border_color="#475569",
                command=lambda: webbrowser.open(DOCS_AUDITABLE_URL),
            ).pack(side="left", padx=4)
            ctk.CTkButton(
                links_bar,
                text="Official Docs: CLI Wallet Guide",
                height=26,
                fg_color="#1E293B",
                border_width=1,
                border_color="#475569",
                command=lambda: webbrowser.open(DOCS_CLI_WALLET_URL),
            ).pack(side="left", padx=4)
            return

        for w in vault.wallets:
            st = self._statuses_by_id.get(w.id)
            self._render_wallet_card(w, st)

    def _render_wallet_card(
        self, wallet: WalletConfig, status: WalletRuntimeStatus | None
    ) -> None:
        card = ctk.CTkFrame(self._list_frame)
        style_card(card)
        card.pack(fill="x", pady=(0, 8), padx=4)

        row1 = ctk.CTkFrame(card, fg_color="transparent")
        row1.pack(fill="x", padx=14, pady=(10, 4))

        state_val = status.state if status else WalletRuntimeState.STOPPED
        state_color = {
            WalletRuntimeState.WATCHING: STATUS_GREEN,
            WalletRuntimeState.SYNCING_INITIAL: STATUS_YELLOW,
            WalletRuntimeState.STARTING: STATUS_YELLOW,
            WalletRuntimeState.RECONNECTING: STATUS_YELLOW,
            WalletRuntimeState.ERROR: STATUS_RED,
            WalletRuntimeState.PAUSED: STATUS_GRAY,
            WalletRuntimeState.STOPPED: STATUS_GRAY,
        }.get(state_val, STATUS_GRAY)

        ctk.CTkLabel(
            row1,
            text=f"● {wallet.label}",
            font=FONT_BODY_BOLD,
            text_color=state_color,
        ).pack(side="left")

        badge_text = state_val.value.upper()
        if state_val == WalletRuntimeState.SYNCING_INITIAL and status:
            badge_text = f"SYNCING {status.sync_percent:.1f}%"

        ctk.CTkLabel(
            row1,
            text=f"[{badge_text}]",
            font=FONT_SMALL,
            text_color=state_color,
        ).pack(side="left", padx=(8, 0))

        addr_show = (
            format_address_preview(status.address)
            if status and status.address
            else wallet.address_preview
        )
        ctk.CTkLabel(
            row1, text=addr_show, font=FONT_MONO, text_color=TEXT_SECONDARY
        ).pack(side="right")

        row2 = ctk.CTkFrame(card, fg_color="transparent")
        row2.pack(fill="x", padx=14, pady=(0, 6))

        bal_txt = (
            f"Balance: {status.balance_zano:.4f} ZANO (Unlocked: {status.unlocked_zano:.4f})"
            if status
            else "Balance: --"
        )
        if status and status.other_assets:
            extra = ", ".join(
                f"{a['total']:.4f} {a['ticker']}" for a in status.other_assets[:3]
            )
            bal_txt += f"  |  Assets: {extra}"
        ctk.CTkLabel(row2, text=bal_txt, font=FONT_BODY).pack(side="left")

        t = wallet.targets
        target_summary = f"Min Dep: {t.min_deposit_zano} | Confs: {t.required_confirmations}"
        if t.notify_balance_target:
            target_summary += f" | Goal: {t.target_balance_zano} ZANO"
        ctk.CTkLabel(
            row2, text=target_summary, font=FONT_SMALL, text_color=TEXT_SECONDARY
        ).pack(side="right")

        if status and status.last_error:
            ctk.CTkLabel(
                card,
                text=f"Error: {status.last_error}",
                font=FONT_SMALL,
                text_color=STATUS_RED,
                wraplength=760,
                justify="left",
            ).pack(anchor="w", padx=14, pady=(0, 4))

        row3 = ctk.CTkFrame(card, fg_color="transparent")
        row3.pack(fill="x", padx=14, pady=(0, 10))

        toggle_txt = "Pause" if wallet.enabled else "Enable"
        ctk.CTkButton(
            row3,
            text=toggle_txt,
            width=75,
            height=28,
            fg_color="#334155",
            command=lambda wid=wallet.id: self._toggle_wallet(wid),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            row3,
            text="Edit Targets",
            width=105,
            height=28,
            fg_color=ACCENT_PRIMARY,
            command=lambda wid=wallet.id: self._open_edit_targets(wid),
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            row3,
            text="Remove",
            width=80,
            height=28,
            fg_color="#7F1D1D",
            command=lambda wid=wallet.id: self._remove_wallet(wid),
        ).pack(side="right")

    def _open_guide_dialog(self) -> None:
        _WatchOnlyGuideDialog(self)

    def _open_add_dialog(self) -> None:
        def _added(cfg: WalletConfig) -> None:
            vault = self._get_vault()
            vault.wallets.append(cfg)
            self._save_vault(vault)
            self._on_wallets_changed()
            self.render_wallets()

        _AddWalletDialog(self, _added)

    def _open_edit_targets(self, wallet_id: str) -> None:
        vault = self._get_vault()
        wallet = next((w for w in vault.wallets if w.id == wallet_id), None)
        if not wallet:
            return

        def _saved(new_label: str, new_rules: TargetRule) -> None:
            wallet.label = new_label
            wallet.targets = new_rules
            self._save_vault(vault)
            self._on_wallets_changed()
            self.render_wallets()

        _EditTargetsDialog(self, wallet, _saved)

    def _toggle_wallet(self, wallet_id: str) -> None:
        vault = self._get_vault()
        for w in vault.wallets:
            if w.id == wallet_id:
                w.enabled = not w.enabled
                break
        self._save_vault(vault)
        self._on_wallets_changed()
        self.render_wallets()

    def _remove_wallet(self, wallet_id: str) -> None:
        vault = self._get_vault()
        wallet = next((w for w in vault.wallets if w.id == wallet_id), None)
        if not wallet:
            return
        if not messagebox.askyesno(
            "Remove Watch Wallet",
            f"Remove '{wallet.label}' and delete its local watch-only files?",
            parent=self,
        ):
            return

        vault.wallets = [w for w in vault.wallets if w.id != wallet_id]
        self._save_vault(vault)
        self._on_wallets_changed()
        self._state_store.remove_wallet_state(wallet_id)
        delete_wallet_files(resolve_wallet_file(wallet.wallet_filename))
        self.render_wallets()
```

**`tests/test_file_scanner.py`** *(تست واحد جدید برای اسکنر)*
```python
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
