"""Send an iBSS image to a pwned DFU device directly over libusb.

The vendored checkm8 port uses pyusb (WinUSB/libusbK) while libirecovery on
Windows talks to Apple's native USB driver.  To bridge the two, this module
implements the small DFU upload handshake from libirecovery: DFU_DNLOAD
packets, the Apple DFU suffix + CRC, GETSTATUS polling and a USB reset.  Once
iBSS runs, the device re-enumerates in recovery mode under Apple's driver and
the normal irecovery tool can send iBEC and read the live ApNonce.
"""

from __future__ import annotations

import struct
import time
import zlib
from pathlib import Path

DFU_DNLOAD = 1
DFU_GETSTATUS = 3
DFU_CLRSTATUS = 4
DFU_ABORT = 6
DFU_IDLE = 2
DFU_DNLOAD_IDLE = 5
DFU_ERROR = 10
PACKET_SIZE = 0x800
DFU_SUFFIX_PREFIX = bytes.fromhex("ffffffffac05000155464410")


class DfuUploadError(RuntimeError):
    pass


def _crc32_internal(data: bytes) -> int:
    """Same variant as libirecovery's crc32_step (no final XOR)."""
    return zlib.crc32(data) ^ 0xFFFFFFFF


def build_dfu_suffix(payload: bytes) -> bytes:
    suffix = DFU_SUFFIX_PREFIX
    crc = _crc32_internal(payload + suffix)
    return suffix + struct.pack("<I", crc & 0xFFFFFFFF)


def _get_status(device, timeout_ms: int = 5000) -> int:
    raw = device.ctrl_transfer(0xA1, DFU_GETSTATUS, 0, 0, 6, timeout_ms)
    if raw is None or len(raw) < 6:
        raise DfuUploadError("DFU GETSTATUS returned a short response.")
    return int(raw[4])


def _wait_dnload_idle(device, attempts: int = 20) -> None:
    state = _get_status(device)
    tries = 0
    while state != DFU_DNLOAD_IDLE and tries < attempts:
        time.sleep(0.25)
        state = _get_status(device)
        tries += 1
    if state != DFU_DNLOAD_IDLE:
        raise DfuUploadError(f"DFU device did not return to DNLOAD-IDLE (state {state}).")


def _prepare_idle(device) -> None:
    state = _get_status(device)
    if state == DFU_IDLE:
        return
    if state == DFU_ERROR:
        device.ctrl_transfer(0x21, DFU_CLRSTATUS, 0, 0, 0, 5000)
        state = _get_status(device)
        if state == DFU_IDLE:
            return
    if state == 8:  # DFU WAIT RESET from an earlier partial upload
        device.ctrl_transfer(0x21, DFU_ABORT, 0, 0, 0, 5000)
        state = _get_status(device)
        if state == DFU_IDLE:
            return
    if state != DFU_IDLE:
        raise DfuUploadError(f"DFU device is not idle (state {state}). Re-enter DFU mode and try again.")


def send_dfu_image(device, image_path: str | Path) -> int:
    """Upload *image_path* to a DFU-mode pyusb device, then reset it.

    Returns the number of bytes uploaded.  The device normally disconnects and
    re-enumerates in recovery mode right after the reset.
    """
    payload = Path(image_path).read_bytes()
    if len(payload) < 32:
        raise DfuUploadError("iBSS image is unexpectedly small.")
    suffix = build_dfu_suffix(payload)
    length = len(payload)
    last = length % PACKET_SIZE
    packets = length // PACKET_SIZE
    if last:
        packets += 1
    else:
        last = PACKET_SIZE

    _prepare_idle(device)
    for index in range(packets):
        chunk_size = PACKET_SIZE if index + 1 < packets else last
        chunk = payload[index * PACKET_SIZE:index * PACKET_SIZE + chunk_size]
        if index + 1 == packets and chunk_size + len(suffix) > PACKET_SIZE:
            written = device.ctrl_transfer(0x21, DFU_DNLOAD, index, 0, chunk, 5000)
            if written != len(chunk):
                raise DfuUploadError(f"Short DFU write at packet {index}: {written}/{len(chunk)}")
            chunk = b""
            chunk_size = 0
        if index + 1 == packets:
            out = chunk + suffix
        else:
            out = chunk
        written = device.ctrl_transfer(0x21, DFU_DNLOAD, index, 0, out, 5000)
        if written != len(out):
            raise DfuUploadError(f"Short DFU write at packet {index}: {written}/{len(out)}")
        _wait_dnload_idle(device)

    # Zero-length DNLOAD marks the end of the image (libirecovery's NOTIFY_FINISH path).
    try:
        device.ctrl_transfer(0x21, DFU_DNLOAD, packets, 0, 0, 5000)
    except Exception:
        # Some libusb/WinUSB versions report an error for the zero-length control
        # transfer even though the device received it.  Status polling below is
        # the authoritative check.
        pass
    _get_status(device)
    _get_status(device)

    try:
        device.reset()
    except Exception:
        # The device often disappears before libusb finishes the reset request.
        pass
    return length
