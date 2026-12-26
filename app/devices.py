"""DFU device discovery and identification."""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass

from . import paths

_PNP_CACHE = {"time": 0.0, "text": ""}

APPLE_VID = 0x05AC
DFU_PID = 0x1227


@dataclass
class DeviceInfo:
    serial: str
    cpid: int | None = None
    bdid: int | None = None
    ecid: int | None = None
    srtg: str = ""
    pwnd: str = ""

    @property
    def ecid_hex(self) -> str:
        if self.ecid is None:
            return ""
        return f"{self.ecid:X}"

    @property
    def ecid_display(self) -> str:
        if self.ecid is None:
            return "Unknown"
        return f"{self.ecid:016X}"


@dataclass
class DeviceIdentity:
    supported: bool
    model: str
    name: str
    family: str
    reason: str = ""


@dataclass
class DetectionResult:
    device: DeviceInfo | None
    identity: DeviceIdentity | None
    hint: str = ""
    driver_info: str = ""


@dataclass(frozen=True)
class ModelSpec:
    model: str
    name: str
    board: str
    ibss_family: str
    sep_file: str
    baseband: bool
    boardconfig: str | None = None


SUPPORTED_MODELS: dict[tuple[int, int], ModelSpec] = {
    (0x8960, 0x00): ModelSpec("iPhone6,1", "iPhone 5s (GSM)", "n51ap", "iphone6", "sep-firmware.n51.RELEASE.im4p", True),
    (0x8960, 0x02): ModelSpec("iPhone6,2", "iPhone 5s (Global)", "n53ap", "iphone6", "sep-firmware.n53.RELEASE.im4p", True),
    (0x8960, 0x10): ModelSpec("iPad4,1", "iPad Air (Wi-Fi)", "j71ap", "ipad4", "sep-firmware.j71.RELEASE.im4p", False),
    (0x8960, 0x12): ModelSpec("iPad4,2", "iPad Air (Cellular)", "j72ap", "ipad4", "sep-firmware.j72.RELEASE.im4p", True),
    (0x8960, 0x14): ModelSpec("iPad4,3", "iPad Air (China)", "j73ap", "ipad4", "sep-firmware.j73.RELEASE.im4p", True, "j73ap"),
    (0x8960, 0x0A): ModelSpec("iPad4,4", "iPad mini 2 (Wi-Fi)", "j85ap", "ipad4b", "sep-firmware.j85.RELEASE.im4p", False),
    (0x8960, 0x0C): ModelSpec("iPad4,5", "iPad mini 2 (Cellular)", "j86ap", "ipad4b", "sep-firmware.j86.RELEASE.im4p", True),
}

MODELS_BY_ID: dict[str, ModelSpec] = {spec.model: spec for spec in SUPPORTED_MODELS.values()}

# A7 models that exist but do not have a signed 10.3.3 OTA (or are handled as unsupported).
UNSUPPORTED_A7 = {
    (0x8960, 0x0E): ("iPad4,6", "iPad mini 2 (China)"),
    (0x8960, 0x32): ("iPad4,7", "iPad mini 3 (Wi-Fi)"),
    (0x8960, 0x34): ("iPad4,8", "iPad mini 3 (Cellular)"),
    (0x8960, 0x36): ("iPad4,9", "iPad mini 3 (China)"),
}

A6_MODELS = {
    (0x8950, 0x00): ("iPhone5,1", "iPhone 5 (GSM)"),
    (0x8950, 0x02): ("iPhone5,2", "iPhone 5 (Global)"),
    (0x8950, 0x0A): ("iPhone5,3", "iPhone 5c (GSM)"),
    (0x8950, 0x0E): ("iPhone5,4", "iPhone 5c (Global)"),
    (0x8955, 0x00): ("iPad3,4", "iPad 4 (Wi-Fi)"),
    (0x8955, 0x02): ("iPad3,5", "iPad 4 (GSM)"),
    (0x8955, 0x04): ("iPad3,6", "iPad 4 (Global)"),
}

CHIP_FAMILIES = {
    0x8940: "A5",
    0x8942: "A5",
    0x8945: "A5X",
    0x8947: "A5",
    0x7000: "A8",
    0x7001: "A8X",
    0x8000: "A9",
    0x8001: "A9X",
    0x8003: "A9",
    0x8010: "A10",
    0x8011: "A10X",
    0x8015: "A11",
    0x8002: "S1/S2/T1",
    0x8004: "S3/T1",
}

PART_RE = re.compile(r"([A-Za-z0-9_]+):(?:\[([^\]]*)\]|([^\s]+))")


def parse_dfu_serial(serial: str) -> DeviceInfo:
    info = DeviceInfo(serial=serial or "")
    for match in PART_RE.finditer(serial or ""):
        key = match.group(1).upper()
        value = match.group(2) if match.group(2) is not None else match.group(3)
        if value is None:
            continue
        if key == "CPID":
            try:
                info.cpid = int(value, 16)
            except ValueError:
                pass
        elif key == "BDID":
            try:
                info.bdid = int(value, 16)
            except ValueError:
                pass
        elif key == "ECID":
            try:
                info.ecid = int(value, 16)
            except ValueError:
                pass
        elif key == "SRTG":
            info.srtg = value
        elif key == "PWND":
            info.pwnd = value
    return info


def identify(info: DeviceInfo) -> DeviceIdentity:
    if info.cpid is None:
        return DeviceIdentity(False, "Unknown", "Unknown Apple device", "Unknown", "Could not read the chip ID from DFU mode.")
    cpid = info.cpid
    bdid = info.bdid if info.bdid is not None else -1
    key = (cpid, bdid)

    if cpid == 0x8960:
        spec = SUPPORTED_MODELS.get(key)
        if spec is not None:
            return DeviceIdentity(True, spec.model, spec.name, "A7")
        if key in UNSUPPORTED_A7:
            model, name = UNSUPPORTED_A7[key]
            return DeviceIdentity(
                False,
                model,
                name,
                "A7",
                "This A7 model does not have a signed iOS 10.3.3 OTA. The tool cannot downgrade it.",
            )
        return DeviceIdentity(
            False,
            "Unknown A7",
            "Unknown A7 device",
            "A7",
            f"Unrecognised A7 board ID 0x{bdid & 0xFF:02X}. Only iPhone 5s, iPad Air and iPad mini 2 have a signed 10.3.3 OTA.",
        )

    if cpid in (0x8950, 0x8955):
        model, name = A6_MODELS.get(key, ("Unknown A6", "Unknown A6/A6X device"))
        return DeviceIdentity(
            False,
            model,
            name,
            "A6/A6X",
            "A6/A6X is a 32-bit checkm8 target, but 32-bit OTA restores use a different custom-IPSW/kDFU flow. "
            "This release only supports the A7 iOS 10.3.3 path.",
        )

    family = CHIP_FAMILIES.get(cpid)
    if family in ("A5", "A5X"):
        return DeviceIdentity(
            False,
            f"Unknown {family}",
            f"Apple {family} device",
            family,
            "A5/A5X cannot be exploited from a normal PC USB port. It needs an external USB host (for example a Raspberry Pi Pico or Arduino + MAX3421E running checkm8-a5).",
        )

    if family in ("A8", "A8X", "A9", "A9X", "A10", "A10X", "A11"):
        return DeviceIdentity(
            False,
            f"Apple {family}",
            f"Apple {family} device",
            family,
            "No older OTA is still signed for A8-A11 devices. Apple only signs their current/latest firmware, so there is no OTA downgrade target. "
            "You can still dump SecureROM or use other checkm8 tools, but not an OTA downgrade.",
        )

    return DeviceIdentity(
        False,
        f"CPID 0x{cpid:04X}",
        "Unsupported checkm8 device",
        family or "Unknown",
        "This chip is not a supported checkm8 OTA downgrade target.",
    )


def _driver_diagnostic() -> str:
    if not paths.is_windows():
        return ""
    try:
        paths.ensure_vendor_path()
        import winusb  # type: ignore

        drivers = winusb.installed_drivers()
        if not drivers:
            return "DFU driver: not detected. Install WinUSB or libusbK with Zadig, and install Apple Mobile Device Support for recovery mode."
        good = any(winusb.good_driver(d) for d in drivers)
        joined = "; ".join(drivers)
        if good:
            return f"DFU driver: {joined}"
        return f"DFU driver: {joined} (not libusb compatible - replace it with WinUSB or libusbK using Zadig)"
    except Exception:
        return ""


def windows_pnp_apple_summary(force: bool = False) -> str:
    """Ask Windows PnP what Apple USB devices are present.

    libusb only sees devices bound to WinUSB/libusbK.  This independent check
    tells the user whether Windows sees a DFU device with the wrong driver, a
    device in Recovery/Normal mode, or no Apple USB device at all.
    """
    if not paths.is_windows():
        return ""
    now = time.monotonic()
    if not force and (now - _PNP_CACHE["time"]) < 4.0:
        return _PNP_CACHE["text"]
    ps = (
        "Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match 'VID_05AC' } | "
        "ForEach-Object { \"{0}|{1}|{2}\" -f $_.FriendlyName,$_.Status,$_.InstanceId }"
    )
    text = ""
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            creationflags=paths.creation_no_window_flag(),
        )
        entries = []
        for line in (completed.stdout or "").splitlines():
            line = line.strip()
            if not line or "|" not in line:
                continue
            parts = line.split("|")
            if len(parts) < 3:
                continue
            friendly, status, instance = parts[0].strip(), parts[1].strip(), parts[2].strip()
            pid_match = re.search(r"PID_([0-9A-Fa-f]{4})", instance)
            pid = pid_match.group(1).upper() if pid_match else ""
            if pid == "1227":
                mode = "DFU 05AC:1227"
            elif pid in ("1280", "1281", "1282", "1283"):
                mode = f"Recovery 05AC:{pid}"
            elif pid in ("12A8", "12AB"):
                mode = f"Normal 05AC:{pid}"
            else:
                mode = f"05AC:{pid}" if pid else "Apple USB"
            entries.append(f"{friendly} [{mode}, {status}]")
        if entries:
            # De-duplicate while preserving order.
            seen = set()
            unique = [e for e in entries if not (e in seen or seen.add(e))]
            text = "Windows PnP sees: " + "; ".join(unique[:4])
        else:
            text = "Windows PnP sees no Apple USB device (VID 05AC)."
    except Exception as exc:
        text = f"Windows PnP check unavailable: {exc}"
    _PNP_CACHE["time"] = now
    _PNP_CACHE["text"] = text
    return text


def _libusb_backend():
    import usb.backend.libusb1

    find_library = None
    try:
        import libusb_package
        from libusb_package import find_library as packaged_find

        find_library = packaged_find
    except Exception:
        find_library = None
    try:
        return usb.backend.libusb1.get_backend(find_library=find_library) if find_library else usb.backend.libusb1.get_backend()
    except Exception:
        return None


def detect_dfu() -> DetectionResult:
    """Look for an Apple device in DFU mode (VID 05AC, PID 1227)."""
    try:
        import usb.core
        import usb.util
    except Exception as exc:  # pragma: no cover - depends on environment
        return DetectionResult(None, None, hint=f"USB library unavailable: {exc}")

    backend = _libusb_backend()
    if backend is None:
        return DetectionResult(
            None,
            None,
            hint="No libusb backend found. Reinstall the app or run it from a complete build folder.",
            driver_info=_driver_diagnostic(),
        )

    try:
        devices = list(usb.core.find(find_all=True, idVendor=APPLE_VID, idProduct=DFU_PID, backend=backend))
    except Exception as exc:
        return DetectionResult(None, None, hint=f"USB enumeration failed: {exc}", driver_info=_driver_diagnostic())

    if not devices:
        driver_info = _driver_diagnostic()
        pnp = windows_pnp_apple_summary()
        hint = "No libusb-accessible Apple DFU device found (05AC:1227)."
        if pnp:
            hint += " " + pnp
            if "DFU 05AC:1227" in pnp:
                hint += (
                    " Windows sees DFU mode, so the driver is likely still Apple's driver. Replace the DFU driver "
                    "with WinUSB or libusbK using Zadig."
                )
            elif "Recovery 05AC:" in pnp:
                hint += " The device is in Recovery mode, not DFU mode. Put it into DFU mode."
            elif "Normal 05AC:" in pnp:
                hint += " The device is booted normally, not in DFU mode. Put it into DFU mode."
            else:
                hint += " Check the USB cable and port, then put the device into DFU mode."
        return DetectionResult(None, None, hint=hint, driver_info=driver_info)

    errors = []
    for dev in devices:
        serial = ""
        try:
            serial = dev.serial_number or ""
        except Exception as exc:
            errors.append(str(exc))
        finally:
            try:
                usb.util.dispose_resources(dev)
            except Exception:
                pass
        if serial:
            info = parse_dfu_serial(serial)
            return DetectionResult(info, identify(info), driver_info=_driver_diagnostic())

    detail = errors[0] if errors else "the device serial could not be read"
    pnp = windows_pnp_apple_summary()
    return DetectionResult(
        None,
        None,
        hint=(
            "An Apple DFU device was found, but Windows did not let libusb read it. "
            f"({detail}) Replace its driver with WinUSB or libusbK using Zadig."
            + (f" {pnp}" if pnp else "")
        ),
        driver_info=_driver_diagnostic(),
    )
