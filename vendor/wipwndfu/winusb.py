#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# wipwndfu: Windows USB/libusb helpers.
# Original ipwndfu: Copyright (C) 2017-2019 axi0mX.
"""libusb backend discovery and Windows driver diagnostics.

On Windows libusb needs a generic driver (WinUSB, libusbK or libusb-win32)
bound to the Apple DFU device.  Use Zadig to install one:
https://zadig.akeo.ie/
"""

from __future__ import annotations

import os
import sys

import usb.backend.libusb1

_BACKEND = None
ZADIG_URL = "https://zadig.akeo.ie/"
DOWNLOAD_URL = "https://zadig.akeo.ie/downloads/"


def is_windows() -> bool:
    return os.name == "nt"


def is_admin() -> bool:
    """Return True when the process has administrator privileges."""
    if not is_windows():
        return True
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def require_admin() -> None:
    """Warn (do not abort) when running unprivileged on Windows."""
    if is_windows() and not is_admin():
        print("WARNING: Not running as Administrator. USB access may fail.")


def bundled_library_path():
    """Path to the libusb DLL shipped by the ``libusb-package`` wheel."""
    try:
        import libusb_package

        return str(libusb_package.get_library_path())
    except Exception:
        return None


def get_backend(force_reload: bool = False):
    """Return a pyusb libusb1 backend.

    Preference order: the DLL bundled in ``libusb-package`` (no system-wide
    installation needed), then libusb found in PATH/System32 by pyusb.
    """
    global _BACKEND
    if _BACKEND is not None and not force_reload:
        return _BACKEND

    finders = []
    try:
        import libusb_package

        finders.append(libusb_package.find_library)
    except ImportError:
        pass
    finders.append(None)  # pyusb default discovery

    errors = []
    for finder in finders:
        try:
            backend = usb.backend.libusb1.get_backend(find_library=finder)
        except Exception as exc:  # pragma: no cover - depends on host setup
            errors.append(str(exc))
            continue
        if backend is not None:
            _BACKEND = backend
            return backend

    raise RuntimeError(
        "No libusb-1.0 library found. Install dependencies with "
        "'pip install -r requirements.txt'.\n" + "\n".join(errors)
    )


def _driver_description(driver: str) -> str:
    """Resolve a ``{class-guid}\\NNNN`` driver reference to its display name."""
    if not driver.startswith("{"):
        return driver
    try:
        import winreg

        guid, _, instance = driver.partition("\\")
        path = r"SYSTEM\CurrentControlSet\Control\Class\%s\%s" % (guid, instance)
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            description, _ = winreg.QueryValueEx(key, "DriverDesc")
        return "%s (%s)" % (description, driver)
    except (ImportError, OSError):
        return driver


def installed_drivers(vid: int = 0x5AC, pid: int = 0x1227):
    """List driver names currently bound to VID/PID in Windows."""
    if not is_windows():
        return []
    try:
        import winreg
    except ImportError:  # pragma: no cover
        return []

    target = "VID_%04X&PID_%04X" % (vid, pid)
    found = []
    base = r"SYSTEM\CurrentControlSet\Enum\USB"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            index = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(root, index)
                    index += 1
                except OSError:
                    break
                if target.lower() not in subkey_name.lower():
                    continue
                with winreg.OpenKey(root, subkey_name) as device_key:
                    serial_index = 0
                    while True:
                        try:
                            instance = winreg.EnumKey(device_key, serial_index)
                            serial_index += 1
                        except OSError:
                            break
                        try:
                            with winreg.OpenKey(device_key, instance) as instance_key:
                                driver, _ = winreg.QueryValueEx(instance_key, "Driver")
                                if driver:
                                    resolved = _driver_description(driver)
                                    if resolved not in found:
                                        found.append(resolved)
                        except OSError:
                            continue
    except OSError:
        pass
    return found


def good_driver(driver: str) -> bool:
    name = driver.lower()
    return ("winusb" in name) or ("libusbk" in name) or ("libusb-win32" in name) or ("libusb0" in name)


def print_diagnostics() -> None:
    """Print information that usually explains 'No device found' on Windows."""
    print("--- USB diagnostics ---")
    print("Platform: %s" % sys.platform)
    print("Python: %s" % sys.version.split()[0])
    print("Administrator: %s" % ("yes" if is_admin() else "no"))
    print("Bundled libusb: %s" % (bundled_library_path() or "not available"))
    try:
        backend = get_backend()
        print("Backend: %s" % backend)
        print("libusb library: %s" % getattr(backend, "lib", None))
    except Exception as exc:
        print("Backend error: %s" % exc)

    if is_windows():
        drivers = installed_drivers()
        if drivers:
            for driver in drivers:
                print("DFU driver: %s%s" % (driver, "" if good_driver(driver) else " (INCOMPATIBLE)"))
            if not any(good_driver(d) for d in drivers):
                print("ERROR: Apple DFU device is bound to a driver libusb cannot use.")
        else:
            print("DFU driver: not found (is the device connected and in DFU mode?)")
        print("Install a WinUSB/libusbK driver with Zadig: %s" % ZADIG_URL)
        print("If Zadig does not list the device, enable 'List All Devices' in its Options menu.")
    print("----------------------")


def diagnose(argv=None) -> int:
    """CLI entry point for diagnostics."""
    print_diagnostics()
    return 0
