#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Original ipwndfu: Copyright (C) 2017-2019 axi0mX.
"""Small helpers shared by the wipwndfu modules.

The original tool shelled out to ``openssl`` and ``xxd``; those commands are
not available on a stock Windows installation, so both operations are now
implemented in pure Python (AES via the ``cryptography`` package).
"""

from __future__ import annotations

import os
import sys
from typing import Iterable, List, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INVALID_FILENAME_CHARS = '<>:"/\\|?*'


def resource_path(relative_path: str) -> str:
    """Return an absolute path to a bundled resource (works from any CWD)."""
    return os.path.join(BASE_DIR, *relative_path.replace("/", os.sep).split(os.sep))


def safe_filename(name: str) -> str:
    """Sanitize a string so it can be used as a Windows file name."""
    cleaned = "".join("_" if c in INVALID_FILENAME_CHARS or ord(c) < 32 else c for c in name)
    return cleaned.rstrip(" .")


def apply_patches(binary: bytes, patches: Iterable[Tuple[int, bytes]]) -> bytes:
    for offset, data in patches:
        binary = binary[:offset] + data + binary[offset + len(data):]
    return binary


def _unhex(value) -> bytes:
    if isinstance(value, bytes):
        value = value.decode("ascii")
    return bytes.fromhex(value)


def aes_decrypt(data: bytes, iv, key) -> bytes:
    """AES-CBC decrypt; iv and key are hex strings (str or bytes)."""
    key_bytes = _unhex(key)
    iv_bytes = _unhex(iv)
    if len(key_bytes) not in (16, 24, 32):
        print("ERROR: Bad AES key given to aes_decrypt. Exiting.")
        sys.exit(1)
    if len(data) % 16 != 0:
        print("ERROR: AES data length must be a multiple of 16 bytes. Exiting.")
        sys.exit(1)
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        print("ERROR: The 'cryptography' package is required. Run: pip install -r requirements.txt")
        sys.exit(1)

    decryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes)).decryptor()
    return decryptor.update(data) + decryptor.finalize()


def hex_dump(data: bytes, address: int = 0) -> str:
    """Return an xxd-style hex dump without requiring the xxd utility."""
    lines: List[str] = []
    for offset in range(0, len(data), 16):
        chunk = data[offset:offset + 16]
        cells = ["%02x" % byte for byte in chunk]
        cells += ["  "] * (16 - len(cells))
        hex_part = " ".join(cells[:8]) + "  " + " ".join(cells[8:])
        ascii_part = "".join(chr(byte) if 32 <= byte < 127 else "." for byte in chunk)
        lines.append("%08x: %s  %s" % (address + offset, hex_part, ascii_part))
    return "\n".join(lines)
