#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Based on code from ipwndfu by axi0mX (GPL-3.0).
"""Low-level asynchronous USB control transfers used by the bootrom exploits.

Both checkm8 and limera1n need to keep an unfinished control transfer alive
while the device heap is groomed, so the request/transfer/device objects are
kept in module globals to prevent garbage collection.
"""

from __future__ import annotations

import array
import ctypes
import struct
import sys
import time

import usb
import usb.core
import usb.backend.libusb1

request = None
transfer_ptr = None
never_free_device = None


def _lib():
    lib = getattr(usb.backend.libusb1, "_lib", None)
    if lib is None:
        raise RuntimeError("libusb1 backend is not loaded; call winusb.get_backend() first")
    return lib


def create_ctrl_transfer(device, data: array.array, timeout: int):
    """Build a libusb_transfer for an EP0 control OUT request."""
    lib = _lib()
    ptr = lib.libusb_alloc_transfer(0)
    assert ptr is not None

    transfer = ptr.contents
    transfer.dev_handle = device._ctx.handle.handle
    transfer.endpoint = 0  # EP0
    transfer.type = 0  # LIBUSB_TRANSFER_TYPE_CONTROL
    transfer.timeout = timeout
    transfer.buffer = data.buffer_info()[0]
    transfer.length = len(data)
    transfer.user_data = None
    transfer.callback = usb.backend.libusb1._libusb_transfer_cb_fn_p(0)  # NULL
    transfer.flags = 1 << 1  # LIBUSB_TRANSFER_FREE_BUFFER
    return ptr


def async_ctrl_transfer(device, bmRequestType, bRequest, wValue, wIndex, data, timeout, spin=False):
    """Submit a control transfer and cancel it after ``timeout`` milliseconds."""
    lib = _lib()
    if lib is not device._ctx.backend.lib:
        print("ERROR: This exploit requires libusb1 backend, but another backend is being used. Exiting.")
        sys.exit(1)

    if isinstance(data, str):
        data = data.encode("latin-1")
    elif not isinstance(data, (bytes, bytearray)):
        data = bytes(data)

    global request, transfer_ptr, never_free_device
    request_timeout = int(timeout) if timeout >= 1 else 0
    start = time.time()
    never_free_device = device
    request = array.array("B", struct_pack_setup(bmRequestType, bRequest, wValue, wIndex, len(data)) + bytes(data))
    transfer_ptr = create_ctrl_transfer(device, request, request_timeout)
    assert lib.libusb_submit_transfer(transfer_ptr) == 0

    # checkm8 relies on a very short, busy-wait stall; limera1n sleeps.
    if spin:
        while time.time() - start < timeout / 1000.0:
            pass
    else:
        time.sleep(timeout / 1000.0)

    # Prototype of libusb_cancel_transfer is missing from pyusb.
    lib.libusb_cancel_transfer.argtypes = [ctypes.POINTER(usb.backend.libusb1._libusb_transfer)]
    result = lib.libusb_cancel_transfer(transfer_ptr)
    if result != 0:
        # The transfer may already have completed - libusb then returns
        # LIBUSB_ERROR_NOT_FOUND.  This is harmless for the exploit.
        print("WARNING: libusb_cancel_transfer returned %s (transfer likely completed)." % result)


def struct_pack_setup(bmRequestType, bRequest, wValue, wIndex, length):
    return struct.pack("<BBHHH", bmRequestType, bRequest, wValue, wIndex, length)


def no_error_ctrl_transfer(device, bmRequestType, bRequest, wValue, wIndex, data_or_wLength, timeout):
    try:
        device.ctrl_transfer(bmRequestType, bRequest, wValue, wIndex, data_or_wLength, timeout)
    except usb.core.USBError:
        pass
