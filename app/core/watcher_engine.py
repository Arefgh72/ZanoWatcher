from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from app.constants import (
    ERROR_ALERT_COOLDOWN_SEC,
    NODE_FAILOVER_THRESHOLD,
    ZANO_ATOMIC_UNITS,
    ZANO_DECIMAL_PLACES,
    ZANO_NATIVE_ASSET_ID,
)
from app.core.explorer_api import ExplorerApiClient
from app.core.node_manager import (
    NodeManager,
    fetch_asset_info_from_daemon,
    test_node_connection,
)
from app.core.notifier import Notifier
from app.core.telegram_bot import TelegramBotClient
from app.core.wallet_process import (
    WalletProcess,
    WalletRpcError,
    format_address_preview,
)
from app.models import (
    AlertEvent,
    TxAlertState,
    VaultData,
    WalletConfig,
    WalletRuntimeState,
    WalletRuntimeStatus,
)
from app.paths import get_simplewallet_path, resolve_wallet_file
from app.state_store import StateStore

logger = logging.getLogger("zanowatcher.engine")


def extract_incoming_transfers(
    tx: dict[str, Any],
    asset_meta_map: dict[str, dict[str, Any]],
    watch_confidential_assets: bool = True,
) -> list[dict[str, Any]]:
    """Aggregate incoming subtransfers per asset_id from get_recent_txs_and_info3."""
    if int(tx.get("unlock_time", 0) or 0) != 0:
        return []

    by_asset: dict[str, int] = {}
    for pid_group in tx.get("subtransfers_by_pid") or []:
        for sub in pid_group.get("subtransfers") or []:
            if not sub.get("is_income"):
                continue
            asset_id = str(sub.get("asset_id") or ZANO_NATIVE_ASSET_ID)
            if not watch_confidential_assets and asset_id != ZANO_NATIVE_ASSET_ID:
                continue
            amount = int(sub.get("amount", 0) or 0)
            if amount > 0:
                by_asset[asset_id] = by_asset.get(asset_id, 0) + amount

    if not by_asset and tx.get("subtransfers"):
        for sub in tx.get("subtransfers") or []:
            if not sub.get("is_income"):
                continue
            asset_id = str(sub.get("asset_id") or ZANO_NATIVE_ASSET_ID)
            if not watch_confidential_assets and asset_id != ZANO_NATIVE_ASSET_ID:
                continue
            amount = int(sub.get("amount", 0) or 0)
            if amount > 0:
                by_asset[asset_id] = by_asset.get(asset_id, 0) + amount

    results: list[dict[str, Any]] = []
    for asset_id, atomic_amount in by_asset.items():
        if asset_id == ZANO_NATIVE_ASSET_ID:
            ticker = "ZANO"
            decimals = ZANO_DECIMAL_PLACES
        else:
            meta = asset_meta_map.get(asset_id) or {}
            ticker = str(meta.get("ticker") or f"ASSET-{asset_id[:6]}")
            decimals = int(meta.get("decimal_point", ZANO_DECIMAL_PLACES))

        human_amount = atomic_amount / (10**decimals)
        results.append(
            {
                "asset_id": asset_id,
                "ticker": ticker,
                "decimals": decimals,
                "atomic_amount": atomic_amount,
                "amount": human_amount,
            }
        )
    return results


class WatcherEngine:
    def __init__(
        self,
        vault_data: VaultData,
        state_store: StateStore,
        on_status_update: Callable[[list[WalletRuntimeStatus], str], None] | None = None,
        on_alert: Callable[[AlertEvent], None] | None = None,
        on_vault_changed: Callable[[VaultData], None] | None = None,
    ):
        self._lock = threading.RLock()
        self._vault_data = vault_data
        self._state_store = state_store
        self._on_status_update = on_status_update
        self._on_vault_changed = on_vault_changed

        self._node_manager = NodeManager(
            vault_data.nodes, vault_data.settings.active_node_id
        )
        self._explorer = ExplorerApiClient()
        self._notifier = Notifier(
            get_telegram_config=lambda: self.get_vault_snapshot().telegram,
            on_alert_recorded=on_alert,
        )

        self._processes: dict[str, WalletProcess] = {}
        self._statuses: dict[str, WalletRuntimeStatus] = {}
        self._asset_cache: dict[str, dict[str, Any]] = {
            ZANO_NATIVE_ASSET_ID: {
                "ticker": "ZANO",
                "decimal_point": ZANO_DECIMAL_PLACES,
            }
        }

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._paused = False
        self._worker_thread: threading.Thread | None = None
        self._tg_thread: threading.Thread | None = None
        self._consecutive_node_failures = 0

    def get_vault_snapshot(self) -> VaultData:
        with self._lock:
            return self._vault_data

    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def is_running(self) -> bool:
        return self._worker_thread is not None and self._worker_thread.is_alive()

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            for st in self._statuses.values():
                if st.state != WalletRuntimeState.STOPPED:
                    st.state = WalletRuntimeState.PAUSED
        self._emit_status()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
        self._wake_event.set()
        self._emit_status()

    def trigger_check_now(self) -> None:
        self._wake_event.set()

    def get_statuses(self) -> list[WalletRuntimeStatus]:
        with self._lock:
            return list(self._statuses.values())

    def get_overall_health(self) -> str:
        with self._lock:
            if self._paused:
                return "paused"
            states = [st.state for st in self._statuses.values()]
            if not states:
                return "watching"
            if any(
                s in (WalletRuntimeState.ERROR, WalletRuntimeState.RECONNECTING)
                for s in states
            ):
                return "error"
            if any(
                s in (WalletRuntimeState.SYNCING_INITIAL, WalletRuntimeState.STARTING)
                for s in states
            ):
                return "syncing"
            return "watching"

    def start(self) -> None:
        if self.is_running():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._sync_process_pool()

        logger.info("WatcherEngine started.")
        self._worker_thread = threading.Thread(
            target=self._run_loop, name="ZanoWatcherLoop", daemon=True
        )
        self._worker_thread.start()

        self._tg_thread = threading.Thread(
            target=self._telegram_command_loop, name="ZanoTelegramCmdLoop", daemon=True
        )
        self._tg_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=8.0)
        if self._tg_thread and self._tg_thread.is_alive():
            self._tg_thread.join(timeout=3.0)

        self.stop_all_wallets()
        try:
            self._state_store.save()
        except Exception:
            pass
        logger.info("WatcherEngine stopped.")

    def stop_all_wallets(self) -> None:
        with self._lock:
            procs = list(self._processes.values())
            self._processes.clear()
        for proc in procs:
            try:
                proc.stop()
                self._state_store.update_last_store_ts(proc.wallet_id, persist=False)
            except Exception as exc:
                logger.warning("Failed stopping wallet %s cleanly: %s", proc.label, exc)
        with self._lock:
            for st in self._statuses.values():
                st.state = WalletRuntimeState.STOPPED
                st.rpc_port = None
        self._emit_status()

    def flush_all_wallets_store(self) -> None:
        with self._lock:
            procs = list(self._processes.values())
        for proc in procs:
            if proc.is_running():
                if proc.store(timeout=5.0):
                    self._state_store.update_last_store_ts(proc.wallet_id, persist=False)
        try:
            self._state_store.save()
        except Exception:
            pass

    def on_system_resume(self) -> None:
        logger.info("System resume detected; scheduling reconnect check.")
        threading.Timer(3.0, self.trigger_check_now).start()

    def reload_vault(self, vault_data: VaultData) -> None:
        with self._lock:
            old_node_url = self._node_manager.get_active_node().url
            self._vault_data = vault_data
            self._node_manager = NodeManager(
                vault_data.nodes, vault_data.settings.active_node_id
            )
            new_node_url = self._node_manager.get_active_node().url
            node_changed = old_node_url != new_node_url

        if node_changed:
            logger.info("Active daemon node changed to %s; restarting wallet processes.", new_node_url)
            self.stop_all_wallets()

        self._sync_process_pool()
        self._wake_event.set()

    def _sync_process_pool(self) -> None:
        with self._lock:
            wallets = list(self._vault_data.wallets)
            active_ids = {w.id for w in wallets if w.enabled}

            to_stop = [wid for wid in self._processes if wid not in active_ids]
            for wid in to_stop:
                proc = self._processes.pop(wid)
                proc.stop()

            new_statuses: dict[str, WalletRuntimeStatus] = {}
            for w in wallets:
                existing = self._statuses.get(w.id)
                if existing:
                    existing.label = w.label
                    if not w.enabled:
                        existing.state = WalletRuntimeState.PAUSED
                        existing.rpc_port = None
                    new_statuses[w.id] = existing
                else:
                    new_statuses[w.id] = WalletRuntimeStatus(
                        wallet_id=w.id,
                        label=w.label,
                        address=w.address_preview,
                        state=(
                            WalletRuntimeState.STOPPED
                            if w.enabled
                            else WalletRuntimeState.PAUSED
                        ),
                    )
            self._statuses = new_statuses

    def _emit_status(self) -> None:
        if self._on_status_update is not None:
            try:
                self._on_status_update(self.get_statuses(), self.get_overall_health())
            except Exception:
                pass

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.clear()
            if not self.is_paused():
                self._run_single_cycle()
            interval = self.get_vault_snapshot().settings.poll_interval_sec
            self._wake_event.wait(timeout=max(10, interval))

    def _run_single_cycle(self) -> None:
        simplewallet_exe = get_simplewallet_path()
        if not simplewallet_exe.exists():
            with self._lock:
                for st in self._statuses.values():
                    st.state = WalletRuntimeState.ERROR
                    st.last_error = "simplewallet.exe missing in ./bin/"
            self._emit_status()
            return

        vault = self.get_vault_snapshot()
        if not any(w.enabled for w in vault.wallets):
            self._emit_status()
            return

        active_node = self._node_manager.get_active_node()
        node_health = test_node_connection(active_node.url, timeout=6.0)

        if not node_health.ok:
            self._consecutive_node_failures += 1
            logger.warning(
                "Node %s unreachable (%d/%d): %s",
                active_node.name,
                self._consecutive_node_failures,
                NODE_FAILOVER_THRESHOLD,
                node_health.error,
            )
            if (
                vault.settings.auto_fallback_node
                and self._consecutive_node_failures >= NODE_FAILOVER_THRESHOLD
            ):
                if self._try_node_failover(active_node.id):
                    return

            with self._lock:
                for w in vault.wallets:
                    if w.enabled and w.id in self._statuses:
                        self._statuses[w.id].state = WalletRuntimeState.RECONNECTING
                        self._statuses[w.id].last_error = f"Node offline: {node_health.error}"
            self._emit_status()

            cooldown_key = f"node_down_{active_node.id}"
            if self._state_store.can_send_cooldown_alert(
                cooldown_key, ERROR_ALERT_COOLDOWN_SEC
            ):
                self._state_store.record_cooldown_alert(cooldown_key)
                self._notifier.dispatch(
                    AlertEvent(
                        wallet_id="system",
                        wallet_label="System / Node",
                        event_type="error",
                        title="⚠️ Zano Node Unreachable",
                        message=f"Node '{active_node.name}' failed: {node_health.error}",
                        notify_windows=True,
                        notify_telegram=True,
                    )
                )
            return

        self._consecutive_node_failures = 0
        daemon_height = node_health.height

        for wallet in vault.wallets:
            if self._stop_event.is_set() or self.is_paused():
                break
            if not wallet.enabled:
                continue
            self._check_single_wallet(
                wallet, simplewallet_exe, active_node.url, daemon_height
            )

        self._emit_status()

    def _try_node_failover(self, failed_node_id: str) -> bool:
        for candidate in self._node_manager.get_fallback_candidates(failed_node_id):
            health = test_node_connection(candidate.url, timeout=5.0)
            if health.ok:
                logger.info("Failing over from %s to %s", failed_node_id, candidate.name)
                with self._lock:
                    self._vault_data.settings.active_node_id = candidate.id
                    self._node_manager.set_active_node(candidate.id)
                    self._consecutive_node_failures = 0
                    updated_vault = self._vault_data
                self.stop_all_wallets()
                if self._on_vault_changed is not None:
                    try:
                        self._on_vault_changed(updated_vault)
                    except Exception:
                        pass
                self._notifier.dispatch(
                    AlertEvent(
                        wallet_id="system",
                        wallet_label="Node Failover",
                        event_type="node_failover",
                        title="🔄 Switched Zano Node",
                        message=f"Primary node failed; switched automatically to '{candidate.name}' (height {health.height}).",
                        notify_windows=True,
                        notify_telegram=True,
                    )
                )
                return True
        return False

    def _ensure_wallet_process(
        self, wallet: WalletConfig, simplewallet_exe: Path, node_url: str
    ) -> WalletProcess:
        with self._lock:
            proc = self._processes.get(wallet.id)

        if proc and proc.is_running():
            return proc

        with self._lock:
            if wallet.id in self._statuses:
                self._statuses[wallet.id].state = WalletRuntimeState.STARTING
                self._statuses[wallet.id].last_error = ""
        self._emit_status()

        wallet_path = resolve_wallet_file(wallet.wallet_filename)
        proc = WalletProcess(
            wallet_id=wallet.id,
            label=wallet.label,
            wallet_path=wallet_path,
            wallet_password=wallet.wallet_password,
        )
        proc.start(simplewallet_exe, node_url)
        logger.info(
            "Starting simplewallet RPC for '%s' on 127.0.0.1:%s -> %s",
            wallet.label,
            proc.rpc_port,
            node_url,
        )
        if not proc.wait_until_ready(timeout_sec=45.0):
            err_detail = proc.last_start_error or "Wallet RPC failed to become ready."
            proc.stop()
            raise WalletRpcError(err_detail)

        proc.ensure_watch_only()
        addr = proc.get_address()
        logger.info(
            "Wallet '%s' RPC ready (%s)",
            wallet.label,
            format_address_preview(addr) if addr else "unknown address",
        )
        with self._lock:
            self._processes[wallet.id] = proc
            if wallet.id in self._statuses:
                self._statuses[wallet.id].rpc_port = proc.rpc_port
                if addr:
                    self._statuses[wallet.id].address = addr
        return proc

    def _check_single_wallet(
        self,
        wallet: WalletConfig,
        simplewallet_exe: Path,
        node_url: str,
        daemon_height: int,
    ) -> None:
        try:
            proc = self._ensure_wallet_process(wallet, simplewallet_exe, node_url)
            bal_res = proc.get_balance()
            tx_res = proc.get_recent_txs(count=25, offset=0, exclude_unconfirmed=False)

            total_zano = int(bal_res.get("balance", 0) or 0) / ZANO_ATOMIC_UNITS
            unlocked_zano = (
                int(bal_res.get("unlocked_balance", 0) or 0) / ZANO_ATOMIC_UNITS
            )
            other_assets: list[dict[str, Any]] = []
            for entry in bal_res.get("balances") or []:
                info = entry.get("asset_info") or {}
                aid = str(info.get("asset_id") or "")
                if aid:
                    self._asset_cache[aid] = info
                if aid and aid != ZANO_NATIVE_ASSET_ID:
                    dec = int(info.get("decimal_point", ZANO_DECIMAL_PLACES))
                    other_assets.append(
                        {
                            "asset_id": aid,
                            "ticker": str(info.get("ticker") or aid[:6]),
                            "total": int(entry.get("total", 0) or 0) / (10**dec),
                            "unlocked": int(entry.get("unlocked", 0) or 0) / (10**dec),
                        }
                    )

            wallet_height = int((tx_res.get("pi") or {}).get("curent_height", 0) or 0)
            transfers = tx_res.get("transfers") or []

            if wallet.targets.watch_confidential_assets:
                for tx in transfers:
                    for pid_g in tx.get("subtransfers_by_pid") or []:
                        for sub in pid_g.get("subtransfers") or []:
                            aid = str(sub.get("asset_id") or "")
                            if aid and aid not in self._asset_cache:
                                desc = fetch_asset_info_from_daemon(node_url, aid)
                                if desc:
                                    self._asset_cache[aid] = desc

            synced_to_tip = daemon_height > 0 and wallet_height >= max(
                0, daemon_height - 2
            )
            if not self._state_store.is_initial_sync_done(wallet.id):
                with self._lock:
                    st = self._statuses[wallet.id]
                    st.state = (
                        WalletRuntimeState.WATCHING
                        if synced_to_tip
                        else WalletRuntimeState.SYNCING_INITIAL
                    )
                    st.wallet_height = wallet_height
                    st.daemon_height = daemon_height
                    st.balance_zano = total_zano
                    st.unlocked_zano = unlocked_zano
                    st.other_assets = other_assets
                    st.last_checked_ts = time.time()
                    st.last_error = ""

                if synced_to_tip:
                    existing_map: dict[str, str] = {}
                    for tx in transfers:
                        txh = str(tx.get("tx_hash") or "")
                        if txh:
                            tx_h = int(tx.get("height", 0) or 0)
                            existing_map[txh] = (
                                TxAlertState.CONFIRMED.value
                                if tx_h > 0
                                else TxAlertState.PENDING.value
                            )
                    self._state_store.mark_initial_sync_done(
                        wallet.id, existing_map, total_zano
                    )
                    proc.store(timeout=5.0)
                    self._state_store.update_last_store_ts(wallet.id, persist=True)
                    logger.info(
                        "Initial sync complete for '%s' (height %d, balance %.4f ZANO).",
                        wallet.label,
                        wallet_height,
                        total_zano,
                    )
                    self._notifier.dispatch(
                        AlertEvent(
                            wallet_id=wallet.id,
                            wallet_label=wallet.label,
                            event_type="sync_complete",
                            title="✅ Wallet Synced & Watching",
                            message=f"Initial sync complete (height {wallet_height}). Balance: {total_zano:.4f} ZANO.",
                            notify_windows=wallet.targets.notify_windows,
                            notify_telegram=wallet.targets.notify_telegram,
                        )
                    )
                else:
                    logger.info(
                        "Syncing '%s': %d / %d",
                        wallet.label,
                        wallet_height,
                        daemon_height,
                    )
                return

            with self._lock:
                st = self._statuses[wallet.id]
                st.state = WalletRuntimeState.WATCHING
                st.wallet_height = wallet_height
                st.daemon_height = daemon_height
                st.balance_zano = total_zano
                st.unlocked_zano = unlocked_zano
                st.other_assets = other_assets
                st.last_checked_ts = time.time()
                st.last_error = ""

            self._evaluate_transfers(
                wallet, transfers, daemon_height, wallet_height, total_zano, proc
            )
            self._evaluate_balance_target(wallet, total_zano)

            store_interval = self.get_vault_snapshot().settings.store_interval_sec
            last_store = self._state_store.get_last_store_ts(wallet.id)
            if (time.time() - last_store) >= store_interval:
                if proc.store(timeout=5.0):
                    self._state_store.update_last_store_ts(wallet.id, persist=True)

        except Exception as exc:
            logger.error("Error checking wallet %s: %s", wallet.label, exc)
            with self._lock:
                if wallet.id in self._statuses:
                    self._statuses[wallet.id].state = WalletRuntimeState.ERROR
                    self._statuses[wallet.id].last_error = str(exc)

    def _evaluate_transfers(
        self,
        wallet: WalletConfig,
        transfers: list[dict[str, Any]],
        daemon_height: int,
        wallet_height: int,
        total_zano: float,
        proc: WalletProcess,
    ) -> None:
        if not wallet.targets.notify_on_deposit:
            return

        ref_height = max(daemon_height, wallet_height)
        new_confirmed_found = False

        for tx in transfers:
            tx_hash = str(tx.get("tx_hash") or "")
            if not tx_hash:
                continue

            prev_state = self._state_store.get_tx_state(wallet.id, tx_hash)
            if prev_state == TxAlertState.CONFIRMED.value:
                continue

            incomes = extract_incoming_transfers(
                tx,
                self._asset_cache,
                watch_confidential_assets=wallet.targets.watch_confidential_assets,
            )
            if not incomes:
                continue

            tx_height = int(tx.get("height", 0) or 0)
            confs = max(0, ref_height - tx_height + 1) if tx_height > 0 else 0
            req_confs = wallet.targets.required_confirmations

            for inc in incomes:
                is_native = inc["asset_id"] == ZANO_NATIVE_ASSET_ID
                if is_native and inc["amount"] < wallet.targets.min_deposit_zano:
                    continue

                amt_str = f"+{inc['amount']:.4f} {inc['ticker']}"
                usd_str = ""
                if is_native:
                    price = self._explorer.get_asset_price_usd(ZANO_NATIVE_ASSET_ID)
                    if price > 0:
                        usd_str = f"~${inc['amount'] * price:,.2f}"

                if req_confs > 0 and (tx_height == 0 or confs < req_confs):
                    if (
                        wallet.targets.notify_mempool_pending
                        and prev_state != TxAlertState.PENDING.value
                    ):
                        self._state_store.set_tx_state(
                            wallet.id, tx_hash, TxAlertState.PENDING.value
                        )
                        status_txt = (
                            "Pending in Mempool (0 confs)"
                            if tx_height == 0
                            else f"Confirming ({confs}/{req_confs} confs)"
                        )
                        self._notifier.dispatch(
                            AlertEvent(
                                wallet_id=wallet.id,
                                wallet_label=wallet.label,
                                event_type="deposit_pending",
                                title="⏳ Incoming Zano Deposit (Pending)",
                                message=f"{status_txt} | Balance: {total_zano:.4f} ZANO",
                                tx_hash=tx_hash,
                                amount_display=amt_str,
                                usd_display=usd_str,
                                notify_windows=wallet.targets.notify_windows,
                                notify_telegram=wallet.targets.notify_telegram,
                            )
                        )
                else:
                    self._state_store.set_tx_state(
                        wallet.id, tx_hash, TxAlertState.CONFIRMED.value
                    )
                    new_confirmed_found = True
                    conf_label = (
                        "Mempool (0 conf threshold)"
                        if tx_height == 0
                        else f"Confirmed ({confs} confs)"
                    )
                    self._notifier.dispatch(
                        AlertEvent(
                            wallet_id=wallet.id,
                            wallet_label=wallet.label,
                            event_type="deposit_confirmed",
                            title="💰 Deposit Received",
                            message=f"{conf_label} | Total Balance: {total_zano:.4f} ZANO",
                            tx_hash=tx_hash,
                            amount_display=amt_str,
                            usd_display=usd_str,
                            notify_windows=wallet.targets.notify_windows,
                            notify_telegram=wallet.targets.notify_telegram,
                        )
                    )

        if new_confirmed_found:
            if proc.store(timeout=5.0):
                self._state_store.update_last_store_ts(wallet.id, persist=True)

    def _evaluate_balance_target(
        self, wallet: WalletConfig, total_zano: float
    ) -> None:
        rec = self._state_store.get_wallet_state(wallet.id)
        if not wallet.targets.notify_balance_target:
            self._state_store.update_balance_state(
                wallet.id, total_zano, rec.balance_target_hit
            )
            return

        threshold = wallet.targets.target_balance_zano
        if threshold <= 0:
            return

        if total_zano >= threshold and not rec.balance_target_hit:
            self._state_store.update_balance_state(wallet.id, total_zano, True)
            price = self._explorer.get_asset_price_usd(ZANO_NATIVE_ASSET_ID)
            usd_str = f"~${total_zano * price:,.2f}" if price > 0 else ""
            self._notifier.dispatch(
                AlertEvent(
                    wallet_id=wallet.id,
                    wallet_label=wallet.label,
                    event_type="balance_target",
                    title="🎯 Balance Target Reached!",
                    message=f"Target >= {threshold:.4f} ZANO reached (Current: {total_zano:.4f} ZANO).",
                    amount_display=f"{total_zano:.4f} ZANO",
                    usd_display=usd_str,
                    notify_windows=wallet.targets.notify_windows,
                    notify_telegram=wallet.targets.notify_telegram,
                )
            )
        elif total_zano < threshold * 0.99 and rec.balance_target_hit:
            self._state_store.update_balance_state(wallet.id, total_zano, False)
        else:
            self._state_store.update_balance_state(
                wallet.id, total_zano, rec.balance_target_hit
            )

    def _telegram_command_loop(self) -> None:
        offset = 0
        initialized_token = ""

        while not self._stop_event.is_set():
            tg = self.get_vault_snapshot().telegram
            if (
                not tg.enabled
                or not tg.is_paired
                or not tg.allow_remote_commands
                or tg.authorized_chat_id is None
            ):
                self._stop_event.wait(timeout=5.0)
                continue

            client = TelegramBotClient(tg.bot_token)
            if initialized_token != tg.bot_token:
                offset = client.flush_updates()
                initialized_token = tg.bot_token

            commands, offset = client.poll_authorized_commands(
                tg.authorized_chat_id, offset
            )
            for cmd in commands:
                reply = self.handle_remote_command(cmd)
                if reply:
                    client.send_message(tg.authorized_chat_id, reply)

            self._stop_event.wait(timeout=4.0)

    def handle_remote_command(self, cmd: str) -> str:
        esc = TelegramBotClient.escape
        if cmd in ("/start", "/help"):
            return (
                "<b>ZanoWatcher Commands</b>\n"
                "/status — Watcher & node status\n"
                "/balances — Current balances of all watch-only wallets\n"
                "/check — Trigger an immediate wallet check"
            )
        if cmd == "/check":
            self.trigger_check_now()
            return "🔄 Immediate check triggered."
        if cmd == "/status":
            vault = self.get_vault_snapshot()
            node = self._node_manager.get_active_node()
            health = self.get_overall_health()
            statuses = self.get_statuses()
            return (
                f"<b>ZanoWatcher Status:</b> <code>{esc(health.upper())}</code>\n"
                f"Active Node: <code>{esc(node.name)}</code>\n"
                f"Interval: <code>{vault.settings.poll_interval_sec}s</code>\n"
                f"Wallets Configured: <code>{len(statuses)}</code>"
            )
        if cmd == "/balances":
            statuses = self.get_statuses()
            if not statuses:
                return "No watch-only wallets configured."
            price = self._explorer.get_asset_price_usd(ZANO_NATIVE_ASSET_ID)
            lines = ["<b>Watch-Only Wallet Balances</b>"]
            for st in statuses:
                usd = (
                    f" (~${st.balance_zano * price:,.2f})"
                    if price > 0
                    else ""
                )
                lines.append(
                    f"• <b>{esc(st.label)}</b> [{esc(st.state.value)}]\n"
                    f"  <code>{st.balance_zano:.4f} ZANO</code>{esc(usd)} "
                    f"(Unlocked: {st.unlocked_zano:.4f})"
                )
                for asset in st.other_assets:
                    lines.append(
                        f"  + <code>{asset['total']:.4f} {esc(asset['ticker'])}</code>"
                    )
            return "\n".join(lines)
        return ""
