from __future__ import annotations

import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from app.constants import MAX_SEEN_TXS_PER_WALLET
from app.models import WalletStateRecord


class StateStore:
    def __init__(self, state_path: Path):
        self.state_path = state_path
        self._lock = threading.RLock()
        self._wallets: dict[str, WalletStateRecord] = {}
        self._cooldowns: dict[str, float] = {}
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self.state_path.exists():
                self._wallets = {}
                self._cooldowns = {}
                return

            try:
                raw = json.loads(self.state_path.read_text(encoding="utf-8"))
                wallets_raw = raw.get("wallets") or {}
                self._wallets = {
                    str(wid): WalletStateRecord.from_dict(wdata)
                    for wid, wdata in wallets_raw.items()
                }
                cooldowns_raw = raw.get("cooldowns") or {}
                self._cooldowns = {
                    str(k): float(v) for k, v in cooldowns_raw.items()
                }
            except Exception:
                backup = self.state_path.with_name(
                    f"{self.state_path.name}.{int(time.time())}.corrupt"
                )
                try:
                    os.replace(self.state_path, backup)
                except OSError:
                    pass
                self._wallets = {}
                self._cooldowns = {}

    def save(self) -> None:
        with self._lock:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            payload: dict[str, Any] = {
                "schema_version": 1,
                "wallets": {
                    wid: rec.to_dict() for wid, rec in self._wallets.items()
                },
                "cooldowns": self._cooldowns,
            }
            content = json.dumps(payload, indent=2, ensure_ascii=False)
            tmp_path = self.state_path.with_name(
                f"{self.state_path.name}.{secrets.token_hex(4)}.tmp"
            )
            try:
                with open(tmp_path, "w", encoding="utf-8") as f:
                    f.write(content)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, self.state_path)
            except Exception:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
                raise

    def get_wallet_state(self, wallet_id: str) -> WalletStateRecord:
        with self._lock:
            if wallet_id not in self._wallets:
                self._wallets[wallet_id] = WalletStateRecord()
            return self._wallets[wallet_id]

    def is_initial_sync_done(self, wallet_id: str) -> bool:
        with self._lock:
            return self.get_wallet_state(wallet_id).initial_sync_done

    def mark_initial_sync_done(
        self,
        wallet_id: str,
        existing_tx_states: dict[str, str],
        current_balance_zano: float,
    ) -> None:
        with self._lock:
            rec = self.get_wallet_state(wallet_id)
            rec.initial_sync_done = True
            for tx_hash, state in existing_tx_states.items():
                rec.seen_txs[tx_hash] = state
            self._trim_seen_txs(rec)
            rec.last_known_balance_zano = current_balance_zano
            self.save()

    def get_tx_state(self, wallet_id: str, tx_hash: str) -> str | None:
        with self._lock:
            return self.get_wallet_state(wallet_id).seen_txs.get(tx_hash)

    def set_tx_state(
        self, wallet_id: str, tx_hash: str, tx_state: str, persist: bool = True
    ) -> None:
        with self._lock:
            rec = self.get_wallet_state(wallet_id)
            if tx_hash in rec.seen_txs:
                del rec.seen_txs[tx_hash]
            rec.seen_txs[tx_hash] = tx_state
            self._trim_seen_txs(rec)
            if persist:
                self.save()

    @staticmethod
    def _trim_seen_txs(rec: WalletStateRecord) -> None:
        excess = len(rec.seen_txs) - MAX_SEEN_TXS_PER_WALLET
        if excess > 0:
            keys_to_drop = list(rec.seen_txs.keys())[:excess]
            for k in keys_to_drop:
                del rec.seen_txs[k]

    def update_balance_state(
        self,
        wallet_id: str,
        balance_zano: float,
        target_hit: bool,
        persist: bool = True,
    ) -> None:
        with self._lock:
            rec = self.get_wallet_state(wallet_id)
            changed = (
                rec.balance_target_hit != target_hit
                or abs(rec.last_known_balance_zano - balance_zano) > 1e-12
            )
            rec.last_known_balance_zano = balance_zano
            rec.balance_target_hit = target_hit
            if persist and changed:
                self.save()

    def get_last_store_ts(self, wallet_id: str) -> float:
        with self._lock:
            return self.get_wallet_state(wallet_id).last_store_ts

    def update_last_store_ts(
        self, wallet_id: str, ts: float | None = None, persist: bool = False
    ) -> None:
        with self._lock:
            rec = self.get_wallet_state(wallet_id)
            rec.last_store_ts = ts if ts is not None else time.time()
            if persist:
                self.save()

    def remove_wallet_state(self, wallet_id: str) -> None:
        with self._lock:
            if wallet_id in self._wallets:
                del self._wallets[wallet_id]
                self.save()

    def can_send_cooldown_alert(self, key: str, cooldown_sec: int) -> bool:
        with self._lock:
            last_ts = self._cooldowns.get(key, 0.0)
            return (time.time() - last_ts) >= cooldown_sec

    def record_cooldown_alert(self, key: str, persist: bool = True) -> None:
        with self._lock:
            self._cooldowns[key] = time.time()
            if persist:
                self.save()
