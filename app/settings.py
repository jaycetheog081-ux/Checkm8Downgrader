"""Tiny JSON settings helper."""

from __future__ import annotations

import json
from pathlib import Path

from . import paths

DEFAULTS = {
    "ipsw_path": "",
    "download_dir": "",
    "geometry": "1180x840",
}


def load_settings() -> dict:
    data = dict(DEFAULTS)
    path = paths.settings_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key in DEFAULTS:
                if key in raw and isinstance(raw[key], str):
                    data[key] = raw[key]
    except Exception:
        pass
    return data


def save_settings(data: dict) -> None:
    path = paths.settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(path) + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass
