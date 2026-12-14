from __future__ import annotations

import base64
import collections
import hashlib
import hmac
import json
import logging
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import requests

from app.constants import TRACKING_SEED_RE
from app.core.node_manager import to_simplewallet_daemon_arg

logger = logging.getLogger("zanowatcher.wallet")

# Required by simplewallet v2.2.3+ wallet_rpc_server::auth_http_request
ZANO_RPC_ORIGIN = "chrome-extension://akcgnllhhhkcpmlenfpicmcpgfpindlb"

_OPENED_ADDR_RE = re.compile(
    r"((?:aZx|Zx|iZx|aiZx|gwZ|gwiZ)[1-9A-HJ-NP-Za-km-z]{85,130})"
)


class WalletValidationError(ValueError):
    pass


class WalletRpcError(RuntimeError):
    pass


def validate_tracking_seed(raw_seed: str) -> str:
    cleaned = raw_seed.strip()
    if not cleaned:
        raise WalletValidationError("Tracking seed cannot be empty.")

    words = cleaned.split()
    if len(words) >= 12 or (" " in cleaned and ":" not in cleaned):
        raise WalletValidationError(
            "Security Alert: Full mnemonic spend seeds are strictly blocked. "
            "Only Auditable Tracking Seeds (aZx...:<64-hex-view-key>:<timestamp>) are permitted."
        )

    if not TRACKING_SEED_RE.match(cleaned):
        raise WalletValidationError(
            "Invalid Auditable Tracking Seed format. Expected: "
            "aZx...:<64-hex-view-key>:<creation_timestamp>"
        )
    return cleaned


def extract_address_from_tracking_seed(tracking_seed: str) -> str:
    return tracking_seed.strip().split(":", 1)[0]


def format_address_preview(address: str) -> str:
    if len(address) <= 18:
        return address
    return f"{address[:9]}...{address[-6:]}"


def find_free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def create_watch_wallet_from_tracking_seed(
    simplewallet_exe: Path,
    wallet_dest: Path,
    internal_password: str,
    tracking_seed: str,
) -> str:
    cleaned_seed = validate_tracking_seed(tracking_seed)
    if not simplewallet_exe.exists():
        raise FileNotFoundError(f"simplewallet.exe not found: {simplewallet_exe}")

    wallet_dest.parent.mkdir(parents=True, exist_ok=True)
    if wallet_dest.exists():
        raise FileExistsError(f"Destination wallet file already exists: {wallet_dest}")

    cmd = [
        str(simplewallet_exe),
        "--offline-mode",
        f"--restore-wallet={wallet_dest}",
        f"--password={internal_password}",
        "--log-level=0",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    try:
        output, _ = proc.communicate(input=f"{cleaned_seed}\nexit\n", timeout=35)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise WalletRpcError("Timed out while creating watch-only wallet from tracking seed.")

    if not wallet_dest.exists():
        tail = (output or "").strip()[-300:]
        raise WalletRpcError(f"Failed to create wallet from tracking seed. {tail}")

    return extract_address_from_tracking_seed(cleaned_seed)


def export_watch_only_from_existing_wallet(
    simplewallet_exe: Path,
    source_wallet: Path,
    source_password: str,
    dest_watch_wallet: Path,
    new_watch_password: str,
) -> str:
    """Export a read-only copy via offline save_watch_only without storing the source file/password."""
    src = source_wallet.resolve()
    if not simplewallet_exe.exists():
        raise FileNotFoundError(f"simplewallet.exe not found: {simplewallet_exe}")
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Source wallet file not found: {src}")
    if any(ch.isspace() for ch in new_watch_password):
        raise ValueError("Internal watch-only password must not contain spaces.")

    dest_watch_wallet.parent.mkdir(parents=True, exist_ok=True)
    if dest_watch_wallet.exists():
        raise FileExistsError(f"Destination file already exists: {dest_watch_wallet}")

    cmd = [
        str(simplewallet_exe),
        "--offline-mode",
        f"--wallet-file={src}",
        f"--password={source_password}",
        "--log-level=0",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        cmd,
        cwd=str(dest_watch_wallet.parent),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    stdin_script = f"save_watch_only {dest_watch_wallet.name} {new_watch_password}\nexit\n"
    try:
        output, _ = proc.communicate(input=stdin_script, timeout=40)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise WalletRpcError("Timed out while exporting watch-only wallet.")

    if not dest_watch_wallet.exists():
        out_text = (output or "").strip()
        low = out_text.lower()
        if "invalid password" in low or "wrong password" in low or "failed to load wallet" in low:
            raise WalletValidationError(
                "Could not open wallet file. Verify the password is correct and the file is a valid Zano wallet."
            )
        raise WalletRpcError(f"Watch-only export failed. {out_text[-350:]}")

    match = _OPENED_ADDR_RE.search(output or "")
    return match.group(1) if match else ""


def import_watch_only_wallet_files(source_wallet: Path, dest_wallet: Path) -> None:
    src = source_wallet.resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Wallet file not found: {src}")

    dest_wallet.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest_wallet)

    for suffix in (".outkey2ki", ".keys"):
        sidecar_src = Path(f"{src}{suffix}")
        if sidecar_src.exists() and sidecar_src.is_file():
            shutil.copy2(sidecar_src, Path(f"{dest_wallet}{suffix}"))


def delete_wallet_files(wallet_path: Path) -> None:
    candidates = [
        wallet_path,
        Path(f"{wallet_path}.outkey2ki"),
        Path(f"{wallet_path}.keys"),
        Path(f"{wallet_path}.bkp"),
        wallet_path.with_suffix(".cli.log"),
    ]
    for p in candidates:
        if p.exists() and p.is_file():
            try:
                p.unlink()
            except OSError:
                pass


def build_zano_jwt_token(body_bytes: bytes, jwt_secret: str) -> str:
    """Build Zano's exact standard-Base64 HS256 token (verified against simplewallet v2.2.3)."""
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    header_json = json.dumps(
        {"alg": "HS256", "typ": "JWT"}, separators=(",", ":")
    ).encode("utf-8")
    payload_json = json.dumps(
        {
            "body_hash": body_hash,
            "user": "zano_extension",
            "salt": secrets.token_hex(32),
            "exp": int(time.time()) + 60,
        },
        separators=(",", ":"),
    ).encode("utf-8")

    encoded_header = base64.b64encode(header_json).decode("ascii").rstrip("=")
    encoded_payload = base64.b64encode(payload_json).decode("ascii").rstrip("=")
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")

    sig_digest = hmac.new(
        jwt_secret.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    encoded_signature = base64.b64encode(sig_digest).decode("ascii").rstrip("=")
    return f"{encoded_header}.{encoded_payload}.{encoded_signature}"


class WalletProcess:
    """Manages an isolated simplewallet.exe RPC instance protected by ephemeral JWT."""

    def __init__(
        self,
        wallet_id: str,
        label: str,
        wallet_path: Path,
        wallet_password: str,
    ):
        self.wallet_id = wallet_id
        self.label = label
        self.wallet_path = wallet_path
        self.wallet_password = wallet_password
        self.cli_log_path = wallet_path.with_suffix(".cli.log")
        self.rpc_port: int | None = None
        self.last_start_error: str = ""
        self._jwt_secret: str = secrets.token_hex(32)
        self._proc: subprocess.Popen[str] | None = None
        self._daemon_url: str = ""
        self._recent_logs: collections.deque[str] = collections.deque(maxlen=60)
        self._log_lock = threading.Lock()
        self._reader_thread: threading.Thread | None = None

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def get_recent_logs_tail(self, count: int = 10) -> str:
        lines: list[str] = []
        if self.cli_log_path.exists():
            try:
                raw_lines = self.cli_log_path.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
                lines = [ln.strip() for ln in raw_lines if ln.strip()][-count:]
            except OSError:
                pass
        if not lines:
            with self._log_lock:
                lines = list(self._recent_logs)[-count:]
        return " | ".join(lines)

    def _drain_stdout(self, proc: subprocess.Popen[str]) -> None:
        if proc.stdout is None:
            return
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                with self._log_lock:
                    self._recent_logs.append(line)
        except Exception:
            pass

    def start(self, simplewallet_exe: Path, daemon_url: str) -> None:
        if self.is_running():
            return
        if not simplewallet_exe.exists():
            raise FileNotFoundError(f"simplewallet.exe missing: {simplewallet_exe}")
        if not self.wallet_path.exists():
            raise FileNotFoundError(f"Wallet file missing: {self.wallet_path}")

        self.last_start_error = ""
        with self._log_lock:
            self._recent_logs.clear()

        if self.cli_log_path.exists():
            try:
                if self.cli_log_path.stat().st_size > 2_000_000:
                    self.cli_log_path.unlink()
            except OSError:
                pass

        self.rpc_port = find_free_local_port()
        self._jwt_secret = secrets.token_hex(32)
        self._daemon_url = daemon_url
        daemon_arg = to_simplewallet_daemon_arg(daemon_url)

        cmd = [
            str(simplewallet_exe),
            f"--wallet-file={self.wallet_path}",
            f"--password={self.wallet_password}",
            "--rpc-bind-ip=127.0.0.1",
            f"--rpc-bind-port={self.rpc_port}",
            f"--daemon-address={daemon_arg}",
            f"--jwt-secret={self._jwt_secret}",
            f"--log-file={self.cli_log_path}",
            "--log-level=1",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        self._reader_thread = threading.Thread(
            target=self._drain_stdout,
            args=(self._proc,),
            name=f"WalletStdout-{self.wallet_id}",
            daemon=True,
        )
        self._reader_thread.start()

    def _build_auth_headers(self, body_bytes: bytes) -> dict[str, str]:
        token = build_zano_jwt_token(body_bytes, self._jwt_secret)
        return {
            "Origin": ZANO_RPC_ORIGIN,
            "Zano-Access-Token": token,
            "Content-Type": "application/json",
        }

    def rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        if not self.is_running() or self.rpc_port is None:
            raise WalletRpcError("Wallet RPC process is not running.")

        url = f"http://127.0.0.1:{self.rpc_port}/json_rpc"
        payload = {
            "jsonrpc": "2.0",
            "id": 0,
            "method": method,
            "params": params if params is not None else {},
        }
        body_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        try:
            resp = requests.post(
                url,
                data=body_bytes,
                headers=self._build_auth_headers(body_bytes),
                timeout=timeout,
            )
            if not resp.ok:
                snippet = resp.text.strip()[:250]
                raise WalletRpcError(
                    f"HTTP {resp.status_code} on '{method}': {snippet}"
                )
            body = resp.json()
        except WalletRpcError:
            raise
        except Exception as exc:
            raise WalletRpcError(f"RPC call '{method}' failed: {exc}") from exc

        if "error" in body:
            err = body["error"]
            raise WalletRpcError(f"RPC '{method}' error: {err}")
        return body.get("result") or {}

    def wait_until_ready(self, timeout_sec: float = 45.0) -> bool:
        deadline = time.time() + timeout_sec
        last_rpc_err = ""
        while time.time() < deadline:
            if not self.is_running():
                exit_code = self._proc.poll() if self._proc else None
                tail = self.get_recent_logs_tail()
                self.last_start_error = (
                    f"simplewallet.exe exited (code {exit_code}). {tail}"
                ).strip()
                return False
            try:
                self.get_address()
                self.last_start_error = ""
                return True
            except WalletRpcError as exc:
                last_rpc_err = str(exc)
                if "HTTP 401" in last_rpc_err or "HTTP 403" in last_rpc_err:
                    time.sleep(0.2)
                    tail = self.get_recent_logs_tail(12)
                    self.last_start_error = f"{last_rpc_err} | CLI Log: {tail}".strip()
                    logger.error("[%s] %s", self.label, self.last_start_error)
                    return False
                time.sleep(0.6)

        tail = self.get_recent_logs_tail()
        self.last_start_error = (
            f"Timed out after {int(timeout_sec)}s waiting for RPC. "
            f"Last RPC status: {last_rpc_err}. CLI log: {tail}"
        ).strip()
        return False

    def get_address(self) -> str:
        res = self.rpc("getaddress", timeout=8.0)
        return str(res.get("address", ""))

    def get_wallet_info_safe(self) -> dict[str, Any]:
        try:
            return self.rpc("get_wallet_info", timeout=8.0)
        except WalletRpcError:
            return {}

    def ensure_watch_only(self) -> None:
        """Reject spend-capable wallet files if opened via watch-only file import."""
        info = self.get_wallet_info_safe()
        for key in ("is_watch_only", "is_whatch_only", "watch_only"):
            if key in info and info[key] is False:
                raise WalletValidationError(
                    "Security Alert: Selected .wallet file is NOT watch-only (contains spend key)."
                )
        try:
            restore = self.rpc("get_restore_info", timeout=5.0)
            if restore.get("seed_phrase"):
                raise WalletValidationError(
                    "Security Alert: Selected .wallet file exposes a mnemonic spend seed."
                )
        except WalletRpcError:
            pass

    def get_balance(self) -> dict[str, Any]:
        return self.rpc("getbalance", timeout=15.0)

    def get_recent_txs(
        self, count: int = 25, offset: int = 0, exclude_unconfirmed: bool = False
    ) -> dict[str, Any]:
        return self.rpc(
            "get_recent_txs_and_info3",
            params={
                "count": count,
                "offset": offset,
                "order": "FROM_END_TO_BEGIN",
                "exclude_mining_txs": False,
                "exclude_unconfirmed": exclude_unconfirmed,
                "update_provision_info": True,
            },
            timeout=20.0,
        )

    def store(self, timeout: float = 8.0) -> bool:
        if not self.is_running():
            return False
        try:
            self.rpc("store", timeout=timeout)
            return True
        except WalletRpcError:
            return False

    def stop(self) -> None:
        if self._proc is None:
            return
        if self.is_running():
            self.store(timeout=6.0)
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                try:
                    self._proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
        self._proc = None
        self.rpc_port = None
