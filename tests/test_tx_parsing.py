from __future__ import annotations

from app.constants import ZANO_ATOMIC_UNITS, ZANO_DECIMAL_PLACES, ZANO_NATIVE_ASSET_ID
from app.core.notifier import Notifier
from app.core.watcher_engine import extract_incoming_transfers
from app.models import AlertEvent

FUSD_ASSET_ID = "86143388bd056a8f0bab669f78f14873fac8e2dd8d57898cdb725a2d5e2e4f8f"


def test_extract_incoming_native_zano_multiple_pids() -> None:
    tx = {
        "tx_hash": "abc123",
        "height": 3900000,
        "unlock_time": 0,
        "subtransfers_by_pid": [
            {
                "payment_id": "0000000000000001",
                "subtransfers": [
                    {
                        "amount": 2 * ZANO_ATOMIC_UNITS,
                        "asset_id": ZANO_NATIVE_ASSET_ID,
                        "is_income": True,
                    },
                    {
                        "amount": 5 * ZANO_ATOMIC_UNITS,
                        "asset_id": ZANO_NATIVE_ASSET_ID,
                        "is_income": False,
                    },
                ],
            },
            {
                "payment_id": "0000000000000002",
                "subtransfers": [
                    {
                        "amount": int(1.5 * ZANO_ATOMIC_UNITS),
                        "asset_id": ZANO_NATIVE_ASSET_ID,
                        "is_income": True,
                    }
                ],
            },
        ],
    }

    incomes = extract_incoming_transfers(tx, {}, watch_confidential_assets=True)
    assert len(incomes) == 1
    assert incomes[0]["ticker"] == "ZANO"
    assert incomes[0]["amount"] == 3.5


def test_extract_ignores_locked_transactions() -> None:
    tx = {
        "tx_hash": "locked_tx",
        "height": 3900005,
        "unlock_time": 3900500,
        "subtransfers_by_pid": [
            {
                "payment_id": "",
                "subtransfers": [
                    {
                        "amount": 10 * ZANO_ATOMIC_UNITS,
                        "asset_id": ZANO_NATIVE_ASSET_ID,
                        "is_income": True,
                    }
                ],
            }
        ],
    }
    assert extract_incoming_transfers(tx, {}, watch_confidential_assets=True) == []


def test_extract_confidential_asset_and_filter_toggle() -> None:
    asset_meta = {
        ZANO_NATIVE_ASSET_ID: {"ticker": "ZANO", "decimal_point": ZANO_DECIMAL_PLACES},
        FUSD_ASSET_ID: {"ticker": "fUSD", "decimal_point": 6},
    }
    tx = {
        "tx_hash": "asset_tx",
        "height": 3900010,
        "unlock_time": 0,
        "subtransfers_by_pid": [
            {
                "payment_id": "",
                "subtransfers": [
                    {
                        "amount": 25_500_000,
                        "asset_id": FUSD_ASSET_ID,
                        "is_income": True,
                    }
                ],
            }
        ],
    }

    incomes_on = extract_incoming_transfers(
        tx, asset_meta, watch_confidential_assets=True
    )
    assert len(incomes_on) == 1
    assert incomes_on[0]["ticker"] == "fUSD"
    assert incomes_on[0]["amount"] == 25.5

    incomes_off = extract_incoming_transfers(
        tx, asset_meta, watch_confidential_assets=False
    )
    assert incomes_off == []


def test_telegram_html_escaping_prevents_injection() -> None:
    ev = AlertEvent(
        wallet_id="w1",
        wallet_label="Test <script> & Co",
        event_type="deposit_confirmed",
        title="Deposit <Confirmed>",
        message="Balance > 10 & safe",
        tx_hash="deadbeef",
        amount_display="+1.0000 ZANO",
    )
    html_text = Notifier.format_telegram_event(ev)
    assert "<script>" not in html_text
    assert "&lt;script&gt; &amp; Co" in html_text
    assert "&lt;Confirmed&gt;" in html_text
