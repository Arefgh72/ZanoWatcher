from __future__ import annotations

import ctypes
import os
import sys
import threading
from pathlib import Path
from typing import Callable

_DRIVE_REMOVABLE = 2
_DRIVE_FIXED = 3

SKIP_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "winsxs",
    "perflogs",
    "recovery",
    "msocache",
    "config.msi",
    "programdata",
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
}

SKIP_REL_SUBPATHS = {
    os.path.join("appdata", "local", "temp"),
    os.path.join("appdata", "local", "packages"),
    os.path.join("appdata", "local", "microsoft"),
    os.path.join("appdata", "locallow"),
}


def get_searchable_drives() -> list[Path]:
    """Return mounted local fixed & removable drives on Windows (C:\\, D:\\, ...)."""
    if sys.platform != "win32":
        return [Path.home()]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    bitmask = kernel32.GetLogicalDrives()
    drives: list[Path] = []
    for idx in range(26):
        if bitmask & (1 << idx):
            letter = chr(ord("A") + idx)
            root = f"{letter}:\\"
            try:
                dtype = kernel32.GetDriveTypeW(root)
                if dtype in (_DRIVE_FIXED, _DRIVE_REMOVABLE) and os.path.exists(root):
                    drives.append(Path(root))
            except OSError:
                continue
    return drives


def get_priority_roots() -> list[Path]:
    """High-probability directories scanned first before full-drive sweep."""
    home = Path.home()
    candidates = [
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        home / "AppData" / "Roaming" / "Zano",
        home / "AppData" / "Local" / "Programs",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
    ]
    roots: list[Path] = []
    for p in candidates:
        try:
            if p.exists() and p.is_dir():
                roots.append(p)
        except OSError:
            continue
    return roots


def _should_skip_dir(dir_path: str, dir_name: str, exclude_resolved: set[str]) -> bool:
    low_name = dir_name.lower()
    if low_name in SKIP_DIR_NAMES:
        return True
    norm_path = os.path.normcase(os.path.abspath(dir_path))
    if norm_path in exclude_resolved:
        return True
    for rel_sub in SKIP_REL_SUBPATHS:
        if norm_path.endswith(rel_sub):
            return True
    return False


def scan_for_files(
    *,
    target_filenames: set[str] | None = None,
    target_extensions: set[str] | None = None,
    exclude_dirs: set[Path] | None = None,
    roots: list[Path] | None = None,
    include_all_drives: bool = True,
    stop_event: threading.Event | None = None,
    on_progress: Callable[[str, int], None] | None = None,
    on_found: Callable[[Path], None] | None = None,
    max_results: int = 200,
) -> list[Path]:
    """Fast iterative os.scandir search across priority roots and all local drives."""
    norm_names = {n.lower() for n in target_filenames} if target_filenames else None
    norm_exts = {e.lower() for e in target_extensions} if target_extensions else None

    exclude_resolved: set[str] = set()
    if exclude_dirs:
        for d in exclude_dirs:
            try:
                exclude_resolved.add(os.path.normcase(str(d.resolve())))
            except OSError:
                exclude_resolved.add(os.path.normcase(os.path.abspath(str(d))))

    search_roots: list[Path] = []
    if roots:
        search_roots.extend(roots)
    else:
        search_roots.extend(get_priority_roots())
    if include_all_drives:
        search_roots.extend(get_searchable_drives())

    visited_dirs: set[str] = set()
    seen_files: set[str] = set()
    found_list: list[Path] = []
    scanned_count = 0

    for root in search_roots:
        if stop_event and stop_event.is_set():
            break
        if len(found_list) >= max_results:
            break
        try:
            root_str = str(root)
            if not os.path.exists(root_str):
                continue
        except OSError:
            continue

        stack: list[str] = [root_str]
        while stack:
            if stop_event and stop_event.is_set():
                break
            if len(found_list) >= max_results:
                break

            current_dir = stack.pop()
            norm_dir = os.path.normcase(os.path.abspath(current_dir))
            if norm_dir in visited_dirs or norm_dir in exclude_resolved:
                continue
            visited_dirs.add(norm_dir)

            scanned_count += 1
            if on_progress and (scanned_count == 1 or scanned_count % 150 == 0):
                try:
                    on_progress(current_dir, len(found_list))
                except Exception:
                    pass

            try:
                with os.scandir(current_dir) as it:
                    subdirs: list[str] = []
                    for entry in it:
                        if stop_event and stop_event.is_set():
                            break
                        try:
                            if entry.is_symlink():
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                if not _should_skip_dir(
                                    entry.path, entry.name, exclude_resolved
                                ):
                                    subdirs.append(entry.path)
                            elif entry.is_file(follow_symlinks=False):
                                low_file = entry.name.lower()
                                matched = False
                                if norm_names and low_file in norm_names:
                                    matched = True
                                if norm_exts:
                                    _, ext = os.path.splitext(low_file)
                                    if ext in norm_exts:
                                        matched = True
                                if matched:
                                    norm_file = os.path.normcase(
                                        os.path.abspath(entry.path)
                                    )
                                    if norm_file not in seen_files:
                                        seen_files.add(norm_file)
                                        p = Path(entry.path)
                                        found_list.append(p)
                                        if on_found:
                                            try:
                                                on_found(p)
                                            except Exception:
                                                pass
                                        if len(found_list) >= max_results:
                                            break
                        except OSError:
                            continue
                    # Push in reverse order for cleaner top-down traversal
                    for sub in reversed(subdirs):
                        stack.append(sub)
            except OSError:
                continue

    if on_progress:
        try:
            on_progress("Scan complete", len(found_list))
        except Exception:
            pass
    return found_list
