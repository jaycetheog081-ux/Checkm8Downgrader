#!/usr/bin/env python3
"""Download the pinned Windows restore tools into tools/windows/.

tsschecker 1.3.376.0 (DanTheMann15 Windows static build)
futurerestore 245 (s0uthwest Windows x64 build)

irecovery.exe is taken from MSYS2's mingw-w64-ucrt-x86_64-libirecovery package
(the build workflow does this automatically; see scripts/copy_irecovery_msys2.sh).
"""

from __future__ import annotations

import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tools" / "windows"

TOOLS = [
    {
        "name": "tsschecker.exe",
        "url": "https://github.com/DanTheMann15/tsschecker/releases/download/1.3.376.0/tsschecker_v1.3.376.0-1412203_win64.zip",
        "sha256": "5b1948261f8b41b9aa9eff9df63d22b2aac8914364dd3ebbaf2a2c5bac2d0568",
    },
    {
        "name": "futurerestore.exe",
        "url": "https://github.com/s0uthwest/futurerestore/releases/download/245/futurerestore_win64_v245.zip",
        "sha256": "be3890b8e55c4a90851efadb219d782b1f20bace247614b6a5b8dd579742a123",
    },
]


def fetch(tool: dict) -> None:
    dest = OUT / tool["name"]
    if dest.is_file():
        digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        if digest == tool["sha256"]:
            print(f"[ok] {tool['name']} already present")
            return
    print(f"[..] downloading {tool['name']}")
    request = urllib.request.Request(tool["url"], headers={"User-Agent": "Checkm8Downgrader-build/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response:
        archive = response.read()
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        members = [m for m in zf.namelist() if m.lower().endswith(".exe")]
        if not members:
            raise SystemExit(f"No .exe found in {tool['url']}")
        exe_bytes = zf.read(members[0])
    digest = hashlib.sha256(exe_bytes).hexdigest()
    if digest != tool["sha256"]:
        raise SystemExit(f"SHA256 mismatch for {tool['name']}: got {digest}, expected {tool['sha256']}")
    dest.write_bytes(exe_bytes)
    print(f"[ok] {tool['name']} ({dest.stat().st_size:,} bytes)")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for tool in TOOLS:
        fetch(tool)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
