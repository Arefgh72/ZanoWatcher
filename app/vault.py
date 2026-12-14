from __future__ import annotations

import base64
import ctypes
import json
import os
import secrets
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from app.constants import PBKDF2_ITERATIONS, VAULT_SCHEMA_VERSION
from app.models import VaultData, VaultMode


class VaultError(Exception):
    pass


class VaultDecryptionError(VaultError):
    pass


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_DPAPI_ENTROPY = b"ZanoWatcher-Portable-Vault-v1"


def _dpapi_protect(plaintext: bytes) -> bytes:
    if sys.platform != "win32":
        raise VaultError("Windows DPAPI mode is only available on Windows.")

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL

    in_buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))

    blob_in = _DATA_BLOB(
        len(plaintext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte))
    )
    blob_ent = _DATA_BLOB(
        len(_DPAPI_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_byte))
    )
    blob_out = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        "ZanoWatcherVault",
        ctypes.byref(blob_ent),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise VaultError(f"DPAPI CryptProtectData failed (WinError {err}).")

    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    if sys.platform != "win32":
        raise VaultError("Windows DPAPI mode is only available on Windows.")

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL

    in_buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))

    blob_in = _DATA_BLOB(
        len(ciphertext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte))
    )
    blob_ent = _DATA_BLOB(
        len(_DPAPI_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_byte))
    )
    blob_out = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        ctypes.byref(blob_ent),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise VaultDecryptionError(
            f"Unable to unlock DPAPI vault (WinError {err}). "
            "It may have been created on a different Windows user or machine."
        )

    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


class VaultManager:
    def __init__(self, vault_path: Path):
        self.vault_path = vault_path

    def exists(self) -> bool:
        return self.vault_path.exists()

    def peek_mode(self) -> VaultMode:
        if not self.exists():
            raise FileNotFoundError(f"Vault file not found: {self.vault_path}")
        try:
            raw = json.loads(self.vault_path.read_text(encoding="utf-8"))
            return VaultMode(raw["mode"])
        except Exception as exc:
            raise VaultError(f"Invalid vault header: {exc}") from exc

    @staticmethod
    def _derive_key(master_password: str, salt: bytes, iterations: int) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=iterations,
        )
        return kdf.derive(master_password.encode("utf-8"))

    def save(
        self,
        vault_data: VaultData,
        mode: VaultMode,
        master_password: str | None = None,
    ) -> None:
        plaintext = json.dumps(vault_data.to_dict(), ensure_ascii=False).encode("utf-8")

        if mode == VaultMode.DPAPI:
            ciphertext = _dpapi_protect(plaintext)
            envelope: dict[str, Any] = {
                "v": VAULT_SCHEMA_VERSION,
                "mode": VaultMode.DPAPI.value,
                "data": base64.b64encode(ciphertext).decode("ascii"),
            }
        elif mode == VaultMode.MASTER_PASSWORD:
            if not master_password:
                raise VaultError("Master password cannot be empty.")
            salt = secrets.token_bytes(16)
            nonce = secrets.token_bytes(12)
            key = self._derive_key(master_password, salt, PBKDF2_ITERATIONS)
            ciphertext = AESGCM(key).encrypt(nonce, plaintext, b"ZanoWatcherVault-v1")
            envelope = {
                "v": VAULT_SCHEMA_VERSION,
                "mode": VaultMode.MASTER_PASSWORD.value,
                "kdf": "pbkdf2-hmac-sha256",
                "iterations": PBKDF2_ITERATIONS,
                "salt": base64.b64encode(salt).decode("ascii"),
                "nonce": base64.b64encode(nonce).decode("ascii"),
                "data": base64.b64encode(ciphertext).decode("ascii"),
            }
        else:
            raise VaultError(f"Unsupported vault mode: {mode}")

        _atomic_write_text(self.vault_path, json.dumps(envelope, indent=2))

    def load(self, master_password: str | None = None) -> tuple[VaultData, VaultMode]:
        if not self.exists():
            raise FileNotFoundError(f"Vault file not found: {self.vault_path}")

        try:
            envelope = json.loads(self.vault_path.read_text(encoding="utf-8"))
            mode = VaultMode(envelope["mode"])
        except Exception as exc:
            raise VaultError(f"Corrupted vault file: {exc}") from exc

        if mode == VaultMode.DPAPI:
            try:
                ciphertext = base64.b64decode(envelope["data"])
            except Exception as exc:
                raise VaultError("Malformed DPAPI vault payload.") from exc
            plaintext = _dpapi_unprotect(ciphertext)
        elif mode == VaultMode.MASTER_PASSWORD:
            if not master_password:
                raise VaultDecryptionError("Master password is required.")
            try:
                salt = base64.b64decode(envelope["salt"])
                nonce = base64.b64decode(envelope["nonce"])
                ciphertext = base64.b64decode(envelope["data"])
                iterations = int(envelope.get("iterations", PBKDF2_ITERATIONS))
            except Exception as exc:
                raise VaultError("Malformed Master-Password vault payload.") from exc

            key = self._derive_key(master_password, salt, iterations)
            try:
                plaintext = AESGCM(key).decrypt(
                    nonce, ciphertext, b"ZanoWatcherVault-v1"
                )
            except InvalidTag as exc:
                raise VaultDecryptionError("Incorrect master password.") from exc
        else:
            raise VaultError(f"Unsupported vault mode: {mode}")

        try:
            raw_dict = json.loads(plaintext.decode("utf-8"))
            return VaultData.from_dict(raw_dict), mode
        except Exception as exc:
            raise VaultError(f"Failed to deserialize vault data: {exc}") from exc
