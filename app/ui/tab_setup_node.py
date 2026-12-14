from __future__ import annotations

import os
import sys
import threading
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

import customtkinter as ctk

from app.constants import (
    ZANO_DOWNLOADS_URL,
    ZANO_RELEASES_URL,
    ZANO_VERIFY_GUIDE_URL,
)
from app.core.binary_setup import (
    BINARY_SETUP_GUIDE_EN,
    get_binary_status,
    import_simplewallet_binary,
    probe_binary_version,
    scan_all_drives_for_simplewallet,
    verify_sha256,
)
from app.core.node_manager import NodeManager, test_node_connection
from app.models import VaultData, VaultMode
from app.paths import get_bin_dir, get_simplewallet_path
from app.startup_win import set_run_at_startup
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
    STATUS_GREEN,
    STATUS_RED,
    STATUS_YELLOW,
    TEXT_SECONDARY,
    style_card,
)


class _ScanBinaryDialog(ctk.CTkToplevel):
    """Background scanner across all Windows drives for simplewallet.exe."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        on_imported: Callable[[], None],
    ):
        super().__init__(master)
        self._on_imported = on_imported
        self._stop_event = threading.Event()

        self.title("Scan All Drives for simplewallet.exe")
        self.geometry("620x420")
        self.minsize(560, 360)
        self.configure(fg_color=BG_PANEL)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.grab_set()

        self._build_ui()
        self._start_scan()

    def _build_ui(self) -> None:
        ctk.CTkLabel(
            self,
            text="Scanning C:, D:, and all local drives for simplewallet.exe...",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=18, pady=(14, 4))

        self._prog_lbl = ctk.CTkLabel(
            self,
            text="Initializing drive scan...",
            font=FONT_SMALL,
            text_color=STATUS_YELLOW,
            wraplength=580,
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
            is_compat, ver_text, _ = probe_binary_version(path)
            self.after(
                0,
                lambda p=path, ok=is_compat, v=ver_text: self._add_candidate_row(p, ok, v),
            )

        def _worker() -> None:
            results = scan_all_drives_for_simplewallet(
                stop_event=self._stop_event,
                on_progress=_on_progress,
                on_found=_on_found,
            )

            def _done() -> None:
                if not self.winfo_exists():
                    return
                self._stop_btn.configure(state="disabled")
                if results:
                    self._prog_lbl.configure(
                        text=f"✅ Scan complete. Found {len(results)} candidate(s).",
                        text_color=STATUS_GREEN,
                    )
                else:
                    self._prog_lbl.configure(
                        text="No simplewallet.exe found on any drive. Please download it from Zano Releases.",
                        text_color=STATUS_RED,
                    )

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _add_candidate_row(self, path: Path, is_compat: bool, ver_text: str) -> None:
        if not self.winfo_exists():
            return
        card = ctk.CTkFrame(self._results_frame, fg_color=BG_CARD, corner_radius=6)
        card.pack(fill="x", padx=6, pady=4)

        info_col = ctk.CTkFrame(card, fg_color="transparent")
        info_col.pack(side="left", fill="x", expand=True, padx=10, pady=8)

        ctk.CTkLabel(
            info_col,
            text=str(path),
            font=FONT_MONO,
            wraplength=420,
            justify="left",
        ).pack(anchor="w")

        status_txt = f"✅ {ver_text}" if is_compat else f"⚠️ {ver_text}"
        ctk.CTkLabel(
            info_col,
            text=status_txt,
            font=FONT_SMALL,
            text_color=STATUS_GREEN if is_compat else STATUS_YELLOW,
        ).pack(anchor="w")

        ctk.CTkButton(
            card,
            text="Import",
            width=85,
            fg_color=ACCENT_PRIMARY if is_compat else "#334155",
            state="normal" if is_compat else "disabled",
            command=lambda p=path: self._import_path(p),
        ).pack(side="right", padx=10)

    def _import_path(self, path: Path) -> None:
        try:
            dest = import_simplewallet_binary(path)
            self._stop_event.set()
            self._on_imported()
            messagebox.showinfo(
                "Binary Imported",
                f"Official simplewallet.exe imported cleanly to:\n{dest}",
                parent=self,
            )
            self.destroy()
        except Exception as exc:
            messagebox.showerror("Import Failed", str(exc), parent=self)

    def _stop_scan(self) -> None:
        self._stop_event.set()
        self._stop_btn.configure(state="disabled")
        self._prog_lbl.configure(text="Scan stopped by user.", text_color=TEXT_SECONDARY)

    def _on_close(self) -> None:
        self._stop_event.set()
        self.destroy()


class TabSetupNode(ctk.CTkScrollableFrame):
    def __init__(
        self,
        master: ctk.CTkBaseClass,
        get_vault: Callable[[], VaultData],
        get_vault_mode: Callable[[], VaultMode],
        save_vault: Callable[[VaultData, VaultMode | None, str | None], None],
        on_node_or_settings_applied: Callable[[], None],
    ):
        super().__init__(master, fg_color="transparent")
        self._get_vault = get_vault
        self._get_vault_mode = get_vault_mode
        self._save_vault = save_vault
        self._on_applied = on_node_or_settings_applied

        self._build_ui()
        self.refresh_all()

    def _build_ui(self) -> None:
        # 1. Binary Setup Card
        bin_card = ctk.CTkFrame(self)
        style_card(bin_card)
        bin_card.pack(fill="x", padx=6, pady=(4, 10))

        ctk.CTkLabel(
            bin_card,
            text="1. Official Zano CLI Binary (simplewallet.exe)",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=14, pady=(12, 4))

        self._bin_status_lbl = ctk.CTkLabel(
            bin_card,
            text="Checking ./bin/simplewallet.exe...",
            font=FONT_BODY_BOLD,
            text_color=STATUS_YELLOW,
            justify="left",
            wraplength=760,
        )
        self._bin_status_lbl.pack(anchor="w", padx=14, pady=(0, 6))

        btn_bar = ctk.CTkFrame(bin_card, fg_color="transparent")
        btn_bar.pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkButton(
            btn_bar,
            text="Import simplewallet.exe",
            fg_color=ACCENT_PRIMARY,
            command=self._on_import_binary,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_bar,
            text="Scan All Drives (C:, D:, ...)",
            fg_color="#334155",
            command=self._on_scan_all_drives_binary,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_bar,
            text="Open ./bin/ Folder",
            fg_color="#334155",
            command=self._on_open_bin_dir,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_bar,
            text="Download Zano Releases",
            fg_color=ACCENT_TEAL,
            text_color="#0F172A",
            command=lambda: webbrowser.open(ZANO_RELEASES_URL),
        ).pack(side="right")

        sha_row = ctk.CTkFrame(bin_card, fg_color="transparent")
        sha_row.pack(fill="x", padx=14, pady=(0, 8))

        self._sha_entry = ctk.CTkEntry(
            sha_row,
            placeholder_text="Optional: Paste expected SHA-256 hex of simplewallet.exe to verify",
            fg_color=BG_INPUT,
            font=FONT_MONO,
        )
        self._sha_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            sha_row,
            text="Verify SHA-256",
            width=120,
            fg_color="#334155",
            command=self._on_verify_sha,
        ).pack(side="right")

        self._guide_box = ctk.CTkTextbox(
            bin_card,
            height=155,
            fg_color=BG_INPUT,
            font=FONT_MONO,
            wrap="word",
        )
        self._guide_box.pack(fill="x", padx=14, pady=(0, 12))
        self._guide_box.insert("1.0", BINARY_SETUP_GUIDE_EN)
        self._guide_box.configure(state="disabled")

        link_row = ctk.CTkFrame(bin_card, fg_color="transparent")
        link_row.pack(fill="x", padx=14, pady=(0, 10))
        ctk.CTkButton(
            link_row,
            text="zano.org/downloads",
            width=150,
            height=26,
            fg_color="#1E293B",
            border_width=1,
            border_color="#475569",
            command=lambda: webbrowser.open(ZANO_DOWNLOADS_URL),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            link_row,
            text="Build Verification Guide",
            width=165,
            height=26,
            fg_color="#1E293B",
            border_width=1,
            border_color="#475569",
            command=lambda: webbrowser.open(ZANO_VERIFY_GUIDE_URL),
        ).pack(side="left")

        # 2. Daemon Node Selector Card
        node_card = ctk.CTkFrame(self)
        style_card(node_card)
        node_card.pack(fill="x", padx=6, pady=(0, 10))

        ctk.CTkLabel(
            node_card,
            text="2. Zano Daemon Node Selection (Local, Public & Custom)",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=14, pady=(12, 6))

        sel_row = ctk.CTkFrame(node_card, fg_color="transparent")
        sel_row.pack(fill="x", padx=14, pady=(0, 6))

        self._node_dropdown = ctk.CTkOptionMenu(
            sel_row,
            values=["Loading..."],
            command=self._on_node_selected,
            font=FONT_BODY,
            fg_color=BG_INPUT,
        )
        self._node_dropdown.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            sel_row,
            text="Test Selected Node",
            width=145,
            fg_color=ACCENT_PRIMARY,
            command=self._on_test_selected_node,
        ).pack(side="left", padx=(0, 8))

        self._del_node_btn = ctk.CTkButton(
            sel_row,
            text="Delete Custom",
            width=115,
            fg_color="#7F1D1D",
            command=self._on_delete_custom_node,
        )
        self._del_node_btn.pack(side="right")

        self._node_test_lbl = ctk.CTkLabel(
            node_card,
            text="Click [Test Selected Node] to check height, sync status, and latency.",
            font=FONT_SMALL,
            text_color=TEXT_SECONDARY,
        )
        self._node_test_lbl.pack(anchor="w", padx=14, pady=(0, 10))

        add_row = ctk.CTkFrame(node_card, fg_color="transparent")
        add_row.pack(fill="x", padx=14, pady=(0, 10))

        self._custom_name_entry = ctk.CTkEntry(
            add_row,
            placeholder_text="Custom Node Label (e.g. My VPS Node)",
            width=220,
            fg_color=BG_INPUT,
            font=FONT_BODY,
        )
        self._custom_name_entry.pack(side="left", padx=(0, 8))

        self._custom_url_entry = ctk.CTkEntry(
            add_row,
            placeholder_text="http://192.168.1.50:11211 or https://node.example.com",
            fg_color=BG_INPUT,
            font=FONT_MONO,
        )
        self._custom_url_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            add_row,
            text="+ Add Node",
            width=105,
            fg_color="#334155",
            command=self._on_add_custom_node,
        ).pack(side="right")

        self._auto_fallback_chk = ctk.CTkCheckBox(
            node_card,
            text="Auto-Failover to next available node if primary node disconnects 3 times",
            font=FONT_BODY,
            command=self._on_save_system_prefs,
        )
        self._auto_fallback_chk.pack(anchor="w", padx=14, pady=(2, 12))

        # 3. Windows Background & Security Mode Card
        sys_card = ctk.CTkFrame(self)
        style_card(sys_card)
        sys_card.pack(fill="x", padx=6, pady=(0, 10))

        ctk.CTkLabel(
            sys_card,
            text="3. Windows Background & Security Settings",
            font=FONT_SUBTITLE,
        ).pack(anchor="w", padx=14, pady=(12, 6))

        self._startup_chk = ctk.CTkCheckBox(
            sys_card,
            text="Run ZanoWatcher automatically when Windows starts (minimized to tray)",
            font=FONT_BODY,
            command=self._on_save_system_prefs,
        )
        self._startup_chk.pack(anchor="w", padx=14, pady=4)

        self._tray_close_chk = ctk.CTkCheckBox(
            sys_card,
            text="Minimize to System Tray when clicking window Close (X) button",
            font=FONT_BODY,
            command=self._on_save_system_prefs,
        )
        self._tray_close_chk.pack(anchor="w", padx=14, pady=4)

        sec_row = ctk.CTkFrame(sys_card, fg_color="transparent")
        sec_row.pack(fill="x", padx=14, pady=(8, 14))

        self._sec_mode_lbl = ctk.CTkLabel(
            sec_row, text="Vault Mode: ...", font=FONT_BODY_BOLD
        )
        self._sec_mode_lbl.pack(side="left")

        ctk.CTkButton(
            sec_row,
            text="Switch Vault Mode / Change Password",
            fg_color="#334155",
            command=self._on_change_vault_mode,
        ).pack(side="right")

    def refresh_all(self) -> None:
        self._refresh_binary_status()
        self._refresh_nodes_ui()
        self._refresh_system_prefs_ui()

    def _refresh_binary_status(self) -> None:
        st = get_binary_status()
        if not st["exists"]:
            self._bin_status_lbl.configure(
                text=f"❌ Not Found: Expected at {st['path']}",
                text_color=STATUS_RED,
            )
        elif not st["is_compatible"]:
            self._bin_status_lbl.configure(
                text=f"⚠️ Incompatible Binary: {st['error']}\nSHA-256: {st['sha256']}",
                text_color=STATUS_YELLOW,
            )
        else:
            self._bin_status_lbl.configure(
                text=f"✅ Ready: {st['version_text']}\nSHA-256: {st['sha256']}",
                text_color=STATUS_GREEN,
            )

    def _refresh_nodes_ui(self) -> None:
        vault = self._get_vault()
        labels = [f"{n.name} [{n.url}]" for n in vault.nodes]
        self._node_label_to_id = {
            f"{n.name} [{n.url}]": n.id for n in vault.nodes
        }
        self._node_dropdown.configure(values=labels)
        active = vault.get_active_node()
        active_label = f"{active.name} [{active.url}]"
        if active_label in labels:
            self._node_dropdown.set(active_label)
        self._del_node_btn.configure(
            state="disabled" if active.is_builtin else "normal"
        )

    def _refresh_system_prefs_ui(self) -> None:
        vault = self._get_vault()
        if vault.settings.auto_fallback_node:
            self._auto_fallback_chk.select()
        else:
            self._auto_fallback_chk.deselect()

        if vault.settings.run_at_startup:
            self._startup_chk.select()
        else:
            self._startup_chk.deselect()

        if vault.settings.minimize_to_tray_on_close:
            self._tray_close_chk.select()
        else:
            self._tray_close_chk.deselect()

        mode = self._get_vault_mode()
        mode_str = (
            "Windows DPAPI (Unattended Auto-Watch)"
            if mode == VaultMode.DPAPI
            else "Portable Master Password (AES-256-GCM)"
        )
        self._sec_mode_lbl.configure(text=f"Vault Encryption: {mode_str}")

    def _on_import_binary(self) -> None:
        selected = filedialog.askopenfilename(
            title="Select official Zano simplewallet.exe",
            filetypes=[("Zano CLI Wallet", "simplewallet.exe"), ("Executables", "*.exe")],
        )
        if not selected:
            return
        try:
            dest = import_simplewallet_binary(Path(selected))
            self._refresh_binary_status()
            messagebox.showinfo(
                "Binary Imported",
                f"Official simplewallet.exe imported cleanly to:\n{dest}",
                parent=self,
            )
            self._on_applied()
        except Exception as exc:
            messagebox.showerror("Import Failed", str(exc), parent=self)

    def _on_scan_all_drives_binary(self) -> None:
        def _imported() -> None:
            self._refresh_binary_status()
            self._on_applied()

        _ScanBinaryDialog(self, _imported)

    def _on_open_bin_dir(self) -> None:
        bin_dir = get_bin_dir()
        bin_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(bin_dir))

    def _on_verify_sha(self) -> None:
        expected = self._sha_entry.get().strip()
        target = get_simplewallet_path()
        matched, detail = verify_sha256(target, expected)
        if matched:
            messagebox.showinfo(
                "SHA-256 Verified",
                f"Checksum MATCHES!\n\nSHA-256: {detail}",
                parent=self,
            )
        else:
            messagebox.showerror(
                "SHA-256 Verification Failed",
                f"Checksum mismatch or error:\n{detail}",
                parent=self,
            )

    def _on_node_selected(self, label: str) -> None:
        node_id = self._node_label_to_id.get(label)
        if not node_id:
            return
        vault = self._get_vault()
        vault.settings.active_node_id = node_id
        self._save_vault(vault, None, None)
        self._refresh_nodes_ui()
        self._on_applied()

    def _on_test_selected_node(self) -> None:
        vault = self._get_vault()
        active = vault.get_active_node()
        self._node_test_lbl.configure(
            text=f"Testing {active.url} ...", text_color=STATUS_YELLOW
        )

        def _worker() -> None:
            res = test_node_connection(active.url)

            def _update() -> None:
                if not self.winfo_exists():
                    return
                if res.ok:
                    sync_txt = "Synchronized" if res.synchronized else "Syncing"
                    self._node_test_lbl.configure(
                        text=(
                            f"✅ Online | Height: {res.height:,} | {sync_txt} | "
                            f"Latency: {res.latency_ms} ms | ver {res.version}"
                        ),
                        text_color=STATUS_GREEN,
                    )
                else:
                    self._node_test_lbl.configure(
                        text=f"❌ Failed: {res.error}", text_color=STATUS_RED
                    )

            self.after(0, _update)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_add_custom_node(self) -> None:
        name = self._custom_name_entry.get().strip()
        url = self._custom_url_entry.get().strip()
        vault = self._get_vault()
        nm = NodeManager(vault.nodes, vault.settings.active_node_id)
        try:
            node = nm.add_custom_node(name, url)
            vault.nodes = nm.nodes
            vault.settings.active_node_id = node.id
            self._save_vault(vault, None, None)
            self._custom_name_entry.delete(0, "end")
            self._custom_url_entry.delete(0, "end")
            self._refresh_nodes_ui()
            self._on_applied()
            self._on_test_selected_node()
        except Exception as exc:
            messagebox.showerror("Invalid Node", str(exc), parent=self)

    def _on_delete_custom_node(self) -> None:
        vault = self._get_vault()
        active = vault.get_active_node()
        if active.is_builtin:
            return
        if not messagebox.askyesno(
            "Delete Custom Node",
            f"Remove custom node '{active.name}'?",
            parent=self,
        ):
            return
        nm = NodeManager(vault.nodes, vault.settings.active_node_id)
        try:
            nm.remove_custom_node(active.id)
            vault.nodes = nm.nodes
            vault.settings.active_node_id = nm.active_node_id
            self._save_vault(vault, None, None)
            self._refresh_nodes_ui()
            self._on_applied()
        except Exception as exc:
            messagebox.showerror("Error", str(exc), parent=self)

    def _on_save_system_prefs(self) -> None:
        vault = self._get_vault()
        vault.settings.auto_fallback_node = bool(self._auto_fallback_chk.get())
        vault.settings.run_at_startup = bool(self._startup_chk.get())
        vault.settings.minimize_to_tray_on_close = bool(self._tray_close_chk.get())

        try:
            set_run_at_startup(
                vault.settings.run_at_startup, start_minimized=True
            )
        except Exception as exc:
            messagebox.showwarning("Startup Registry Warning", str(exc), parent=self)

        self._save_vault(vault, None, None)
        self._on_applied()

    def _on_change_vault_mode(self) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("Change Vault Encryption Mode")
        dlg.geometry("430x290")
        dlg.resizable(False, False)
        dlg.grab_set()

        cur_mode = self._get_vault_mode()
        mode_var = ctk.StringVar(value=cur_mode.value)

        ctk.CTkLabel(
            dlg, text="Select New Vault Encryption Mode", font=FONT_SUBTITLE
        ).pack(anchor="w", padx=18, pady=(16, 8))

        dpapi_state = "normal" if sys.platform == "win32" else "disabled"
        ctk.CTkRadioButton(
            dlg,
            text="Windows DPAPI (Unattended Auto-Watch)",
            variable=mode_var,
            value=VaultMode.DPAPI.value,
            state=dpapi_state,
        ).pack(anchor="w", padx=18, pady=4)
        ctk.CTkRadioButton(
            dlg,
            text="Portable Master Password (AES-256-GCM)",
            variable=mode_var,
            value=VaultMode.MASTER_PASSWORD.value,
        ).pack(anchor="w", padx=18, pady=4)

        pw1 = ctk.CTkEntry(
            dlg, placeholder_text="New Master Password (min 8 chars)", show="•", fg_color=BG_INPUT
        )
        pw1.pack(fill="x", padx=18, pady=(10, 6))
        pw2 = ctk.CTkEntry(
            dlg, placeholder_text="Confirm New Password", show="•", fg_color=BG_INPUT
        )
        pw2.pack(fill="x", padx=18, pady=(0, 8))

        def _apply() -> None:
            new_mode = VaultMode(mode_var.get())
            new_pw: str | None = None
            if new_mode == VaultMode.MASTER_PASSWORD:
                if len(pw1.get()) < 8 or pw1.get() != pw2.get():
                    messagebox.showerror(
                        "Invalid Password",
                        "Password must be >= 8 characters and match confirmation.",
                        parent=dlg,
                    )
                    return
                new_pw = pw1.get()
            self._save_vault(self._get_vault(), new_mode, new_pw)
            self._refresh_system_prefs_ui()
            dlg.destroy()

        ctk.CTkButton(
            dlg, text="Save New Encryption Mode", fg_color=ACCENT_PRIMARY, command=_apply
        ).pack(padx=18, pady=12, fill="x")
