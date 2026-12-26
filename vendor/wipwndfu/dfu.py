#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Original ipwndfu: Copyright (C) 2017-2019 axi0mX.
"""DFU mode USB helpers."""

import sys
import time

import usb.core
import usb.util

import winusb

MAX_PACKET_SIZE = 0x800


def acquire_device(timeout=5.0, match=None, fatal=True):
    """Wait up to ``timeout`` seconds for an Apple device in DFU mode."""
    backend = winusb.get_backend()
    start = time.time()
    once = False
    while not once or time.time() - start < timeout:
        once = True
        try:
            devices = usb.core.find(find_all=True, idVendor=0x5AC, idProduct=0x1227, backend=backend)
            for device in devices:
                serial_number = device.serial_number or ""
                if match is not None and match not in serial_number:
                    continue
                return device
        except usb.core.USBError as exc:
            if fatal:
                print("ERROR: USB enumeration failed: %s" % exc)
                winusb.print_diagnostics()
                sys.exit(1)
            return None
        time.sleep(0.001)
    if fatal:
        print("ERROR: No Apple device in DFU Mode 0x1227 detected after %0.2f second timeout. Exiting." % timeout)
        winusb.print_diagnostics()
        sys.exit(1)
    return None


def release_device(device):
    usb.util.dispose_resources(device)


def reset_counters(device):
    assert device.ctrl_transfer(0x21, 4, 0, 0, 0, 1000) == 0


def usb_reset(device):
    try:
        device.reset()
    except usb.core.USBError:
        # OK: does not happen on macOS Mavericks but happens on newer systems.
        pass


def send_data(device, data):
    if isinstance(data, str):
        data = data.encode("latin-1")
    index = 0
    while index < len(data):
        amount = min(len(data) - index, MAX_PACKET_SIZE)
        assert device.ctrl_transfer(0x21, 1, 0, 0, data[index:index + amount], 5000) == amount
        index += amount


def get_data(device, amount):
    data = bytearray()
    while amount > 0:
        part = min(amount, MAX_PACKET_SIZE)
        ret = device.ctrl_transfer(0xA1, 2, 0, 0, part, 5000)
        assert len(ret) == part
        data.extend(bytes(ret))
        amount -= part
    return bytes(data)


def request_image_validation(device):
    assert device.ctrl_transfer(0x21, 1, 0, 0, b"", 1000) == 0
    device.ctrl_transfer(0xA1, 3, 0, 0, 6, 1000)
    device.ctrl_transfer(0xA1, 3, 0, 0, 6, 1000)
    device.ctrl_transfer(0xA1, 3, 0, 0, 6, 1000)
