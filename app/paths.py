"""Filesystem helpers that work both from source and from a PyInstaller bundle."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .version import APP_NAME


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """Root folder containing bundled read-only resources."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


def tools_dir() -> Path:
    return resource_dir() / "tools" / "windows"


def tool_path(name: str) -> Path:
    return tools_dir() / name


def vendor_wipwndfu_dir() -> Path:
    return resource_dir() / "vendor" / "wipwndfu"


def manifests_dir() -> Path:
    return resource_dir() / "resources" / "manifests"


def patches_dir() -> Path:
    return resource_dir() / "resources" / "patches" / "1033"


def ensure_vendor_path() -> None:
    """Add the vendored wipwndfu folder to sys.path (used only by worker mode)."""
    vendor = str(vendor_wipwndfu_dir())
    if vendor not in sys.path:
        sys.path.insert(0, vendor)


def _windows_local_appdata() -> Path | None:
    if os.name != "nt":
        return None
    value = os.environ.get("LOCALAPPDATA")
    return Path(value) if value else None


def _windows_roaming_appdata() -> Path | None:
    if os.name != "nt":
        return None
    value = os.environ.get("APPDATA")
    return Path(value) if value else None


def local_data_dir() -> Path:
    """Writable per-user data directory (work folders, logs)."""
    base = _windows_local_appdata()
    if base is None:
        base = Path.home() / ".local" / "share"
    return base / APP_NAME


def config_dir() -> Path:
    base = _windows_roaming_appdata()
    if base is None:
        base = Path.home() / ".config"
    return base / APP_NAME


def settings_path() -> Path:
    return config_dir() / "settings.json"


def logs_dir() -> Path:
    return local_data_dir() / "logs"


def work_dir() -> Path:
    return local_data_dir() / "work"


def cache_dir() -> Path:
    return local_data_dir() / "cache"


def default_download_dir() -> Path:
    return Path.home() / "Downloads" / APP_NAME


def ensure_runtime_dirs() -> None:
    for folder in (local_data_dir(), config_dir(), logs_dir(), cache_dir(), default_download_dir()):
        folder.mkdir(parents=True, exist_ok=True)


def worker_command(args: list[str]) -> list[str]:
    """Build a command line that launches this application in worker mode."""
    if is_frozen():
        return [sys.executable, "--worker", *args]
    entry = resource_dir() / "run.py"
    return [sys.executable, "-u", str(entry), "--worker", *args]


def is_windows() -> bool:
    return os.name == "nt"


def creation_no_window_flag() -> int:
    if not is_windows():
        return 0
    import subprocess

    return getattr(subprocess, "CREATE_NO_WINDOW", 0)
