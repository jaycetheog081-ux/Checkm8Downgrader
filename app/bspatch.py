"""Pure-Python bspatch (BSDIFF40) implementation.

The iOS 10.3.3 A7 bootloader patches are small BSDIFF40 files.  A tiny
implementation avoids shipping a separate bsdiff binary and works identically
in the test-suite and the frozen Windows executable.
"""

from __future__ import annotations

import bz2
import struct

MAGIC = b"BSDIFF40"
HEADER_SIZE = 32


class BspatchError(ValueError):
    pass


def _apply(old: bytes, patch: bytes) -> bytes:
    if len(patch) < HEADER_SIZE or patch[:8] != MAGIC:
        raise BspatchError("Not a BSDIFF40 patch file.")
    ctrl_len, diff_len, new_size = struct.unpack("<3q", patch[8:HEADER_SIZE])
    if ctrl_len <= 0 or diff_len < 0 or new_size < 0:
        raise BspatchError("Corrupt BSDIFF40 header.")
    if new_size > 512 * 1024 * 1024:
        raise BspatchError("Patched output is unexpectedly large.")

    ctrl_start = HEADER_SIZE
    diff_start = ctrl_start + ctrl_len
    extra_start = diff_start + diff_len
    if extra_start > len(patch):
        raise BspatchError("Truncated BSDIFF40 patch.")

    try:
        ctrl = bz2.decompress(patch[ctrl_start:diff_start])
        diff = bz2.decompress(patch[diff_start:extra_start])
        extra = bz2.decompress(patch[extra_start:]) if extra_start < len(patch) else b""
    except OSError as exc:
        raise BspatchError(f"Could not decompress BSDIFF40 blocks: {exc}") from exc

    out = bytearray(new_size)
    old_len = len(old)
    old_pos = new_pos = ctrl_pos = diff_pos = extra_pos = 0

    while new_pos < new_size:
        if ctrl_pos + 24 > len(ctrl):
            raise BspatchError("Truncated BSDIFF40 control block.")
        x, y, z = struct.unpack("<3q", ctrl[ctrl_pos:ctrl_pos + 24])
        ctrl_pos += 24
        if x < 0 or y < 0:
            raise BspatchError("Invalid BSDIFF40 control entry.")
        if new_pos + x + y > new_size:
            raise BspatchError("BSDIFF40 output overruns declared size.")
        if diff_pos + x > len(diff):
            raise BspatchError("Truncated BSDIFF40 diff block.")
        if extra_pos + y > len(extra):
            raise BspatchError("Truncated BSDIFF40 extra block.")

        for i in range(x):
            old_byte = old[old_pos + i] if 0 <= old_pos + i < old_len else 0
            out[new_pos + i] = (diff[diff_pos + i] + old_byte) & 0xFF
        diff_pos += x
        old_pos += x
        new_pos += x

        out[new_pos:new_pos + y] = extra[extra_pos:extra_pos + y]
        extra_pos += y
        new_pos += y
        old_pos += z

    return bytes(out)


def apply_patch(old: bytes, patch: bytes) -> bytes:
    """Return the patched output for *old* using BSDIFF40 *patch*."""
    try:
        return _apply(old, patch)
    except BspatchError:
        raise
    except (ValueError, struct.error, IndexError) as exc:
        raise BspatchError(f"Invalid BSDIFF40 patch: {exc}") from exc


def apply_patch_file(old_path, patch_path, output_path) -> int:
    old = open(old_path, "rb").read()
    patch = open(patch_path, "rb").read()
    result = apply_patch(old, patch)
    with open(output_path, "wb") as handle:
        handle.write(result)
    return len(result)
