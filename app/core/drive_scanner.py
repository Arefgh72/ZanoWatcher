from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable

_DRIVE_REMOVABLE = 2
_DRIVE_FIXED = 3

# Noisy OS/developer directories pruned during full-drive scan for speed
_PRUNED_DIR_NAMES = frozenset(
    {
        "windows",
        "$recycle.bin",
        "$windows.~bt",
        "$windows.~ws",
        "system volume information",
        "winsxs",
        "recovery",
        "perflogs",
        "config.msi",
        "msocache",
        "node_modules",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        "site-packages",
        "temp",
        "tmp",
        "cache",
        "code cache",
        "gpucache",
        "shadercache",
        "crashdumps",
        "inetcache",
    }
)

_PRUNED_PATH_PARTS = (
    "\\programdata\\microsoft\\",
    "\\appdata\\local\\microsoft\\",
    "\\appdata\\local\\temp\\",
    "\\appdata\\local\\packages\\",
    "\\appdata\\local\\google\\chrome\\user data\\",
)


def get_searchable_drives() -> list[Path]:
    """Return all fixed and removable local drives (C:\\, D:\\, E:\\, ...)."""
    if sys.platform != "win32":
        return [Path.home()]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetLogicalDriveStringsW.argtypes = [wintypes.DWORD, wintypes.LPWSTR]
    kernel32.GetLogicalDriveStringsW.restype = wintypes.DWORD
    kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetDriveTypeW.restype = wintypes.UINT

    buf_len = kernel32.GetLogicalDriveStringsW(0, None)
    if buf_len <= 0:
        return [Path("C:\\")]

    buf = ctypes.create_unicode_buffer(buf_len + 1)
    kernel32.GetLogicalDriveStringsW(buf_len, buf)
    raw = ctypes.wstring_at(buf, buf_len)
    drive_strs = [d for d in raw.split("\x00") if d]

    drives: list[Path] = []
    for d in drive_strs:
        dtype = kernel32.GetDriveTypeW(d)
        if dtype in (_DRIVE_FIXED, _DRIVE_REMOVABLE):
            p = Path(d)
            if p.exists():
                drives.append(p)
    return drives or [Path("C:\\")]


def get_priority_user_dirs() -> list[Path]:
    """High-probability directories scanned first for near-instant results."""
    home = Path.home()
    candidates = [
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        home / "AppData" / "Roaming" / "Zano",
        home / "AppData" / "Local" / "Zano",
        home / "AppData" / "Local" / "Programs",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Zano",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Zano",
    ]
    seen: set[str] = set()
    existing: list[Path] = []
    for p in candidates:
        if p.exists() and p.is_dir():
            norm = os.path.normcase(str(p.resolve()))
            if norm not in seen:
                seen.add(norm)
                existing.append(p)
    return existing


def _should_skip_dir(dir_path: Path, dir_name_lower: str, exclude_norm: set[str]) -> bool:
    if dir_name_lower in _PRUNED_DIR_NAMES:
        return True
    full_lower = os.path.normcase(str(dir_path))
    if full_lower in exclude_norm:
        return True
    full_with_sep = full_lower if full_lower.endswith(("\\", "/")) else f"{full_lower}\\"
    for part in _PRUNED_PATH_PARTS:
        if part in full_with_sep:
            return True
    return False


def scan_roots_for_files(
    roots: list[Path],
    extensions: tuple[str, ...] = (),
    exact_names: tuple[str, ...] = (),
    exclude_dirs: set[Path] | None = None,
    stop_event: threading.Event | None = None,
    on_found: Callable[[Path], None] | None = None,
    on_progress: Callable[[str], None] | None = None,
    max_results: int = 120,
    seen_files: set[str] | None = None,
) -> list[Path]:
    """Recursively scan given root directories cleanly without following NTFS junctions."""
    ext_set = tuple(e.lower() for e in extensions)
    name_set = frozenset(n.lower() for n in exact_names)
    exclude_norm = {
        os.path.normcase(str(p.resolve())) for p in (exclude_dirs or set()) if p.exists()
    }
    found_seen = seen_files if seen_files is not None else set()
    results: list[Path] = []
    last_progress_ts = 0.0

    def _walk(current_dir: Path) -> None:
        nonlocal last_progress_ts
        if stop_event and stop_event.is_set():
            return
        if len(results) >= max_results:
            return

        now = time.monotonic()
        if on_progress and (now - last_progress_ts) >= 0.15:
            last_progress_ts = now
            on_progress(str(current_dir))

        try:
            with os.scandir(current_dir) as it:
                subdirs: list[Path] = []
                for entry in it:
                    if stop_event and stop_event.is_set():
                        return
                    if len(results) >= max_results:
                        return
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            sub_path = Path(entry.path)
                            if not _should_skip_dir(
                                sub_path, entry.name.lower(), exclude_norm
                            ):
                                subdirs.append(sub_path)
                        elif entry.is_file(follow_symlinks=False):
                            fname_lower = entry.name.lower()
                            matched = (name_set and fname_lower in name_set) or (
                                ext_set and fname_lower.endswith(ext_set)
                            )
                            if matched:
                                fpath = Path(entry.path)
                                norm = os.path.normcase(str(fpath.resolve()))
                                if norm not in found_seen:
                                    found_seen.add(norm)
                                    results.append(fpath)
                                    if on_found:
                                        on_found(fpath)
                    except OSError:
                        continue

                for sub in subdirs:
                    if stop_event and stop_event.is_set():
                        return
                    if len(results) >= max_results:
                        return
                    _walk(sub)
        except OSError:
            return

    for root in roots:
        if stop_event and stop_event.is_set():
            break
        if len(results) >= max_results:
            break
        if root.exists() and root.is_dir():
            root_norm = os.path.normcase(str(root.resolve()))
            if root_norm not in exclude_norm:
                _walk(root)

    return results


def scan_all_drives(
    extensions: tuple[str, ...] = (),
    exact_names: tuple[str, ...] = (),
    exclude_dirs: set[Path] | None = None,
    stop_event: threading.Event | None = None,
    on_found: Callable[[Path], None] | None = None,
    on_progress: Callable[[str], None] | None = None,
    max_results: int = 120,
) -> list[Path]:
    """Two-phase scan: fast user directories first, then all C:, D:, E:, ... drives."""
    seen_files: set[str] = set()
    all_found: list[Path] = []

    priority_roots = get_priority_user_dirs()
    all_found.extend(
        scan_roots_for_files(
            roots=priority_roots,
            extensions=extensions,
            exact_names=exact_names,
            exclude_dirs=exclude_dirs,
            stop_event=stop_event,
            on_found=on_found,
            on_progress=on_progress,
            max_results=max_results,
            seen_files=seen_files,
        )
    )

    if (stop_event and stop_event.is_set()) or len(all_found) >= max_results:
        return all_found

    drives = get_searchable_drives()
    all_found.extend(
        scan_roots_for_files(
            roots=drives,
            extensions=extensions,
            exact_names=exact_names,
            exclude_dirs=exclude_dirs,
            stop_event=stop_event,
            on_found=on_found,
            on_progress=on_progress,
            max_results=max_results - len(all_found),
            seen_files=seen_files,
        )
    )
    return all_found
