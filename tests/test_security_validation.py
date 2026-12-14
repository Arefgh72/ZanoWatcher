from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import jwt
import pytest

from app.core.wallet_process import (
    WalletValidationError,
    build_zano_jwt_token,
    validate_tracking_seed,
)
from app.main import SecretRedactingFilter
from app.models import TelegramConfig, VaultData, VaultMode, WalletConfig, WalletSourceType
from app.vault import VaultDecryptionError, VaultError, VaultManager

VALID_TRACKING_SEED = (
    "aZxawtNNdH8CyS25PR7HseZwxPMdFiiDnD7w3wC8LbvNE3KbXTVsbRSTzKn1jW27fS1ySYhH77DeCYwMb6xKrevF3DzBr1cNGVv:"
    "a2cb567ff766fa92e1d3f8f48ed3bdd23a525fd71fca7dc2b57813ac835f0b0d:"
    "1785345370"
)


def test_tracking_seed_valid_accepted() -> None:
    cleaned = validate_tracking_seed(f"  {VALID_TRACKING_SEED}  ")
    assert cleaned == VALID_TRACKING_SEED


def test_mnemonic_spend_seed_strictly_blocked() -> None:
    fake_26_words = " ".join(["abandon"] * 26)
    with pytest.raises(WalletValidationError, match="strictly blocked"):
        validate_tracking_seed(fake_26_words)


def test_standard_address_without_view_key_rejected() -> None:
    addr_only = VALID_TRACKING_SEED.split(":")[0]
    with pytest.raises(WalletValidationError):
        validate_tracking_seed(addr_only)


def test_invalid_view_key_length_rejected() -> None:
    bad_seed = VALID_TRACKING_SEED.replace(
        "a2cb567ff766fa92e1d3f8f48ed3bdd23a525fd71fca7dc2b57813ac835f0b0d",
        "deadbeef",
    )
    with pytest.raises(WalletValidationError):
        validate_tracking_seed(bad_seed)


def test_zano_jwt_token_contains_body_hash_user_salt_exp() -> None:
    body = b'{"jsonrpc":"2.0","id":0,"method":"getaddress","params":{}}'
    secret = "a" * 64
    token = build_zano_jwt_token(body, secret)
    decoded = jwt.decode(token, secret, algorithms=["HS256"])

    assert decoded["body_hash"] == hashlib.sha256(body).hexdigest()
    assert decoded["user"] == "zano_watcher"
    assert isinstance(decoded["salt"], str) and len(decoded["salt"]) == 64
    assert isinstance(decoded["exp"], int)


def test_master_password_vault_roundtrip_and_tamper_protection(tmp_path: Path) -> None:
    vault_path = tmp_path / "vault.enc"
    vm = VaultManager(vault_path)

    original = VaultData(
        wallets=[
            WalletConfig(
                id="w_1",
                label="Treasury",
                source_type=WalletSourceType.TRACKING_SEED,
                wallet_filename="w_1.wallet",
                wallet_password="internal_secret_pw",
                address_preview="aZxawt...cNGVv",
            )
        ],
        telegram=TelegramConfig(
            enabled=True,
            bot_token="123456789:ABCDEFghijklmnopQRSTUVwxyz1234567890",
            bot_username="zano_test_bot",
            authorized_chat_id=987654321,
            authorized_username="alice",
        ),
    )

    vm.save(original, VaultMode.MASTER_PASSWORD, "StrongMasterPass!2026")
    assert vm.exists()
    assert vm.peek_mode() == VaultMode.MASTER_PASSWORD

    loaded, mode = vm.load("StrongMasterPass!2026")
    assert mode == VaultMode.MASTER_PASSWORD
    assert loaded.wallets[0].label == "Treasury"
    assert loaded.telegram.authorized_chat_id == 987654321
    assert loaded.telegram.bot_token == original.telegram.bot_token

    with pytest.raises(VaultDecryptionError):
        vm.load("WrongPassword")

    with pytest.raises(VaultDecryptionError):
        vm.load("")

    with pytest.raises(VaultError):
        vm.save(original, VaultMode.MASTER_PASSWORD, "")


def test_secret_redacting_filter() -> None:
    flt = SecretRedactingFilter()
    rec = logging.LogRecord(
        name="zanowatcher.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=(
            "Token=123456789:ABCDEFghijklmnopQRSTUVwxyz1234567890 "
            f"Seed={VALID_TRACKING_SEED} "
            "JWT=eyJhbGciOiJIUzI1NiJ9.eyJpYXQiOjF9.signaturePart123"
        ),
        args=(),
        exc_info=None,
    )
    assert flt.filter(rec) is True
    assert "123456789:ABCDEF" not in rec.msg
    assert "a2cb567f" not in rec.msg
    assert "signaturePart123" not in rec.msg
    assert "[REDACTED_BOT_TOKEN]" in rec.msg
    assert "[REDACTED_TRACKING_SEED]" in rec.msg
    assert "[REDACTED_JWT]" in rec.msg
