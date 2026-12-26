"""SecureROM image-signature-check patches for A7 (iPhone 5s / iPad Air / mini 2).

Ported from Linus Henze's rmsigchks.py as used by the A7 10.3.3 OTA downgrade
projects.  The patches let the pwned SecureROM accept the patched iBSS without
an Apple signature.
"""

from __future__ import annotations

import time
from typing import Callable

# CPID 0x8960, SecureROM iBoot-1704.10
A7_PATCHES: dict[int, bytes] = {
    0x1000054E4: bytes.fromhex("1f2003d5"),
    0x1000054B4: bytes.fromhex(
        "21008052"
        "e19f0239"
        "1f2003d5"
        "e1a70239"
        "e1ab0239"
        "1f2003d5"
        "1f2003d5"
        "1f2003d5"
        "1f2003d5"
    ),
}


class RmsigError(RuntimeError):
    pass


def apply_a7_patches(log: Callable[[str], None] | None = None) -> bool:
    """Apply the A7 signature-check patches to a checkm8-pwned DFU device.

    Returns True when patches were written, False when the interface was
    already patched / closed (which is harmless on a retry).
    """
    log = log or (lambda _msg: None)
    import dfu  # type: ignore  (vendored wipwndfu)
    import usbexec  # type: ignore

    device = dfu.acquire_device()
    serial = device.serial_number or ""
    if "PWND:[checkm8]" not in serial:
        dfu.release_device(device)
        raise RmsigError("Device is not in checkm8 pwned DFU mode.")
    if "CPID:8960" not in serial:
        dfu.release_device(device)
        raise RmsigError("This signature patch only applies to the A7 (CPID 8960) SecureROM.")

    applied = False
    try:
        pdev = usbexec.PwnedUSBDevice()
        for address, patch in A7_PATCHES.items():
            pdev.write_memory(address, patch)
        applied = True
        log("SecureROM signature-check patches applied.")
    except BaseException as exc:  # usbexec uses sys.exit()/assert internally
        log(f"SecureROM patch interface not available ({exc}); assuming patches are already active.")

    try:
        device.ctrl_transfer(0x21, 6, 0, 0, 0, 1000)  # DFU_ABORT
    except Exception:
        pass
    try:
        dfu.usb_reset(device)
    finally:
        try:
            dfu.release_device(device)
        except Exception:
            pass
    time.sleep(0.3)
    return applied
