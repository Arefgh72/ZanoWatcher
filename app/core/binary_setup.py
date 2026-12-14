from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from app.constants import (
    SHA256_HEX_RE,
    ZANO_DOWNLOADS_URL,
    ZANO_MIN_CLI_VERSION,
    ZANO_PGP_FINGERPRINT,
    ZANO_RELEASES_URL,
    ZANO_VERIFY_GUIDE_URL,
)
from app.core.file_scanner import scan_for_files
from app.paths import get_bin_dir, get_simplewallet_path

BINARY_SETUP_GUIDE_EN = f"""Zano Watch-Only Monitor — Official Binary Setup Guide

For your security, ZanoWatcher does NOT bundle third-party binaries.
Please obtain the official Zano CLI wallet (`simplewallet.exe`) directly from Zano:

1. Download the official Windows x64 CLI archive (`zano-win-x64-cli-release-v*.zip`):
   - GitHub Releases: {ZANO_RELEASES_URL}
   - Official Website: {ZANO_DOWNLOADS_URL}

2. Verify the archive checksum / PGP signature (Strongly Recommended):
   - PowerShell SHA-256 command:
     Get-FileHash .\\zano-win-x64-cli-release-*.zip -Algorithm SHA256
   - Official Zano Build Signer PGP Fingerprint:
     {ZANO_PGP_FINGERPRINT}
   - Guide: {ZANO_VERIFY_GUIDE_URL}

3. Extract the archive and locate `simplewallet.exe` (you do NOT need `zanod.exe`
   unless you want to run your own local full node).
   Click [Scan All Drives] below to auto-locate it anywhere on C:, D:, etc.,
   or copy it into `./bin/simplewallet.exe` / click [Import simplewallet.exe].

Note: Zano v2.2.0+ (v2.2.3+ recommended) is required for compact sync and HF6 RPC support."""

_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_sha256(file_path: Path, expected_sha256: str) -> tuple[bool, str]:
    cleaned = expected_sha256.strip().lower()
    if not SHA256_HEX_RE.match(cleaned):
        return False, "Expected SHA-256 must be a valid 64-character hex string."
    if not file_path.exists():
        return False, f"File not found: {file_path}"
    actual = compute_sha256(file_path)
    matched = secrets.compare_digest(actual, cleaned)
    return matched, actual


def probe_binary_version(
    exe_path: Path, timeout_sec: float = 8.0
) -> tuple[bool, str, tuple[int, int, int] | None]:
    if not exe_path.exists() or not exe_path.is_file():
        return False, "File does not exist.", None

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [str(exe_path), "--version"],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            creationflags=creationflags,
        )
        output = (proc.stdout or proc.stderr or "").strip()
        first_line = output.splitlines()[0].strip() if output else ""
        match = _VERSION_RE.search(output)
        if not match:
            return False, first_line or "Unable to parse version output.", None
        ver_tuple = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        is_compat = ver_tuple >= ZANO_MIN_CLI_VERSION
        return is_compat, first_line, ver_tuple
    except subprocess.TimeoutExpired:
        return False, "Binary --version check timed out.", None
    except OSError as exc:
        return False, f"Failed to execute binary: {exc}", None


def detect_candidate_binaries() -> list[Path]:
    candidates: list[Path] = []
    target = get_simplewallet_path()
    if target.exists():
        candidates.append(target)

    env_paths = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Zano" / "simplewallet.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Zano" / "simplewallet.exe",
        Path(os.environ.get("LocalAppData", "")) / "Programs" / "Zano" / "simplewallet.exe",
        Path.home() / "Downloads" / "simplewallet.exe",
    ]
    for p in env_paths:
        if p.exists() and p.is_file() and p not in candidates:
            candidates.append(p)
    return candidates


def scan_all_drives_for_simplewallet(
    stop_event: threading.Event | None = None,
    on_progress: Callable[[str, int], None] | None = None,
    on_found: Callable[[Path], None] | None = None,
) -> list[Path]:
    return scan_for_files(
        target_filenames={"simplewallet.exe"},
        roots=[get_bin_dir(), *detect_candidate_binaries()],
        include_all_drives=True,
        stop_event=stop_event,
        on_progress=on_progress,
        on_found=on_found,
        max_results=50,
    )


def import_simplewallet_binary(source_path: Path) -> Path:
    src = source_path.resolve()
    if not src.exists() or not src.is_file():
        raise FileNotFoundError(f"Binary not found: {src}")
    if src.name.lower() != "simplewallet.exe":
        raise ValueError("Selected file must be named 'simplewallet.exe'.")

    is_compat, version_str, ver_tuple = probe_binary_version(src)
    if ver_tuple is None:
        raise ValueError(f"File does not appear to be a valid Zano CLI binary ({version_str}).")
    if not is_compat:
        min_ver = ".".join(map(str, ZANO_MIN_CLI_VERSION))
        raise ValueError(
            f"Unsupported Zano CLI version ({version_str}). Minimum required: v{min_ver}."
        )

    dest = get_simplewallet_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src != dest.resolve():
        shutil.copy2(src, dest)
    return dest


def get_binary_status() -> dict[str, Any]:
    target = get_simplewallet_path()
    if not target.exists():
        return {
            "exists": False,
            "path": str(target),
            "sha256": "",
            "version_text": "",
            "version_tuple": None,
            "is_compatible": False,
            "error": "simplewallet.exe not found in ./bin/",
        }

    sha256 = compute_sha256(target)
    is_compat, version_text, ver_tuple = probe_binary_version(target)
    return {
        "exists": True,
        "path": str(target),
        "sha256": sha256,
        "version_text": version_text,
        "version_tuple": ver_tuple,
        "is_compatible": is_compat,
        "error": "" if is_compat else f"Incompatible version: {version_text}",
    }
