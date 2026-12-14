from __future__ import annotations

import secrets
import threading
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

import customtkinter as ctk

from app.core.wallet_process import (
    create_watch_wallet_from_tracking_seed,
    delete_wallet_files,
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
from app.paths import get_simplewallet_path, resolve_wallet_file
from app.state_store import StateStore
from app.ui.theme import (
    ACCENT_PRIMARY,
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


class _AddWalletDialog(ctk.CTkToplevel):
    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_wallet_created: Callable[[WalletConfig], None],
    ):
        super().__init__(master)
        self._on_created = on_wallet_created
        self.title("Add Watch-Only Wallet")
        self.geometry("540x430")
        self.resizable(False, False)
        self.configure(fg_color=BG_PANEL)
        self.grab_set()

        self._mode_var = ctk.StringVar(value=WalletSourceType.TRACKING_SEED.value)
        self._selected_file_path: Path | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        ctk.CTkLabel(
            self,
            text="Add Watch-Only Wallet (Strictly Non-Custodial)",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=18, pady=(16, 4))

        ctk.CTkLabel(
            self,
            text="Spend mnemonic seed phrases (24/25/26 words) are strictly blocked.",
            font=FONT_SMALL,
            text_color=STATUS_YELLOW,
        ).pack(anchor="w", padx=18, pady=(0, 10))

        self._label_entry = ctk.CTkEntry(
            self,
            placeholder_text="Wallet Label (e.g. Treasury, Mining Payouts)",
            fg_color=BG_INPUT,
            font=FONT_BODY,
        )
        self._label_entry.pack(fill="x", padx=18, pady=(0, 10))

        radio_row = ctk.CTkFrame(self, fg_color="transparent")
        radio_row.pack(fill="x", padx=18, pady=(0, 8))
        ctk.CTkRadioButton(
            radio_row,
            text="Auditable Tracking Seed (aZx...)",
            variable=self._mode_var,
            value=WalletSourceType.TRACKING_SEED.value,
            command=self._switch_inputs,
        ).pack(side="left", padx=(0, 16))
        ctk.CTkRadioButton(
            radio_row,
            text="Watch-Only .wallet File",
            variable=self._mode_var,
            value=WalletSourceType.WATCH_ONLY_FILE.value,
            command=self._switch_inputs,
        ).pack(side="left")

        # Tracking seed container
        self._seed_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=8)
        ctk.CTkLabel(
            self._seed_frame,
            text="Paste Auditable Tracking Seed (aZx...:<64-hex-view-key>:<timestamp>):",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
        ).pack(anchor="w", padx=12, pady=(10, 4))
        self._seed_text = ctk.CTkTextbox(
            self._seed_frame, height=90, fg_color=BG_INPUT, font=FONT_MONO, wrap="char"
        )
        self._seed_text.pack(fill="x", padx=12, pady=(0, 12))

        # Watch-only file container
        self._file_frame = ctk.CTkFrame(self, fg_color=BG_CARD, corner_radius=8)
        file_row = ctk.CTkFrame(self._file_frame, fg_color="transparent")
        file_row.pack(fill="x", padx=12, pady=(12, 8))
        self._file_lbl = ctk.CTkLabel(
            file_row, text="No .wallet file selected", font=FONT_SMALL, text_color=TEXT_SECONDARY
        )
        self._file_lbl.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(
            file_row, text="Browse .wallet", width=120, command=self._browse_wallet_file
        ).pack(side="right")

        self._file_pw_entry = ctk.CTkEntry(
            self._file_frame,
            placeholder_text="Watch-Only Wallet Password (leave blank if none)",
            show="•",
            fg_color=BG_INPUT,
        )
        self._file_pw_entry.pack(fill="x", padx=12, pady=(0, 12))

        self._status_lbl = ctk.CTkLabel(
            self, text="", font=FONT_SMALL, text_color=STATUS_RED, wraplength=500
        )
        self._status_lbl.pack(anchor="w", padx=18, pady=(6, 0))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=14, side="bottom")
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
        if self._mode_var.get() == WalletSourceType.TRACKING_SEED.value:
            self._seed_frame.pack(fill="x", padx=18, pady=4)
        else:
            self._file_frame.pack(fill="x", padx=18, pady=4)

    def _browse_wallet_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Zano Watch-Only Wallet File",
            filetypes=[("Zano Wallet", "*.wallet"), ("All Files", "*.*")],
        )
        if path:
            self._selected_file_path = Path(path)
            self._file_lbl.configure(text=self._selected_file_path.name)

    def _on_submit(self) -> None:
        label = self._label_entry.get().strip() or f"Wallet-{secrets.token_hex(2)}"
        wallet_id = f"w_{secrets.token_hex(6)}"
        wallet_filename = f"{wallet_id}.wallet"
        dest_wallet = resolve_wallet_file(wallet_filename)

        mode = WalletSourceType(self._mode_var.get())
        if mode == WalletSourceType.TRACKING_SEED:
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

            internal_pw = secrets.token_urlsafe(24)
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
                text="No watch-only wallets added yet.\nClick [+ Add Watch-Only Wallet] to import an Auditable Tracking Seed or Watch-Only .wallet file.",
                font=FONT_BODY,
                text_color=TEXT_SECONDARY,
                justify="center",
            ).pack(pady=28)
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
