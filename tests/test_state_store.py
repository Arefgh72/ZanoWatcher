from __future__ import annotations

from pathlib import Path

from app.constants import MAX_SEEN_TXS_PER_WALLET
from app.models import TxAlertState
from app.state_store import StateStore


def test_initial_sync_and_tx_dedup_persistence(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    store = StateStore(state_path)

    assert store.is_initial_sync_done("w1") is False

    store.mark_initial_sync_done(
        "w1",
        {"old_tx_1": TxAlertState.CONFIRMED.value},
        current_balance_zano=12.5,
    )
    assert store.is_initial_sync_done("w1") is True
    assert store.get_tx_state("w1", "old_tx_1") == TxAlertState.CONFIRMED.value

    store.set_tx_state("w1", "new_tx_1", TxAlertState.PENDING.value)
    store.set_tx_state("w1", "new_tx_1", TxAlertState.CONFIRMED.value)

    reloaded = StateStore(state_path)
    assert reloaded.is_initial_sync_done("w1") is True
    assert reloaded.get_tx_state("w1", "old_tx_1") == TxAlertState.CONFIRMED.value
    assert reloaded.get_tx_state("w1", "new_tx_1") == TxAlertState.CONFIRMED.value


def test_seen_txs_trimming_cap(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.json")
    for idx in range(MAX_SEEN_TXS_PER_WALLET + 25):
        store.set_tx_state(
            "w1", f"tx_{idx}", TxAlertState.CONFIRMED.value, persist=False
        )
    store.save()

    rec = store.get_wallet_state("w1")
    assert len(rec.seen_txs) == MAX_SEEN_TXS_PER_WALLET
    assert "tx_0" not in rec.seen_txs
    assert f"tx_{MAX_SEEN_TXS_PER_WALLET + 24}" in rec.seen_txs


def test_corrupt_state_file_recovers_cleanly(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text("{not valid json", encoding="utf-8")

    store = StateStore(state_path)
    assert store.is_initial_sync_done("w1") is False
    corrupt_backups = list(tmp_path.glob("state.json.*.corrupt"))
    assert len(corrupt_backups) == 1
