import struct
import tempfile
import unittest
from pathlib import Path

from app import catalog, ipsw, usb_dfu, workflow
from app.devices import DeviceInfo


class FakeDfuDevice:
    def __init__(self):
        self.state = usb_dfu.DFU_IDLE
        self.calls = []
        self.reset_called = False

    def ctrl_transfer(self, bmRequestType, bRequest, wValue, wIndex, data_or_wLength, timeout=None):
        if bmRequestType == 0xA1 and bRequest == usb_dfu.DFU_GETSTATUS:
            return bytes([0, 0, 0, 0, self.state, 0])
        if bmRequestType == 0x21 and bRequest == usb_dfu.DFU_DNLOAD:
            data = bytes(data_or_wLength) if not isinstance(data_or_wLength, int) else b""
            self.calls.append((wValue, data))
            if data:
                self.state = usb_dfu.DFU_DNLOAD_IDLE
            return len(data)
        if bmRequestType == 0x21 and bRequest in (usb_dfu.DFU_CLRSTATUS, usb_dfu.DFU_ABORT):
            self.state = usb_dfu.DFU_IDLE
            return 0
        raise AssertionError(f"Unexpected control transfer {bmRequestType:#x} {bRequest}")

    def reset(self):
        self.reset_called = True


class UsbDfuTests(unittest.TestCase):
    def test_suffix_and_crc(self):
        suffix = usb_dfu.build_dfu_suffix(b"abc")
        self.assertEqual(len(suffix), 16)
        self.assertEqual(suffix[:12], bytes.fromhex("ffffffffac05000155464410"))
        import zlib

        expected = zlib.crc32(b"abc" + suffix[:12]) ^ 0xFFFFFFFF
        self.assertEqual(struct.unpack("<I", suffix[12:])[0], expected)

    def _run_upload(self, payload: bytes):
        device = FakeDfuDevice()
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(payload)
            path = Path(handle.name)
        try:
            sent = usb_dfu.send_dfu_image(device, path)
        finally:
            path.unlink(missing_ok=True)
        return device, sent

    def test_upload_with_suffix_in_last_packet(self):
        payload = bytes(range(256)) * 8 + b"hello"  # 2053 bytes => 2 packets, last=5
        device, sent = self._run_upload(payload)
        self.assertTrue(device.reset_called)
        self.assertEqual(sent, len(payload))
        # two data packets + zero-length finish
        self.assertEqual([value for value, _ in device.calls], [0, 1, 2])
        self.assertEqual(device.calls[0][1], payload[:0x800])
        self.assertEqual(device.calls[1][1][:5], payload[0x800:])
        self.assertEqual(device.calls[1][1][5:], usb_dfu.build_dfu_suffix(payload))
        self.assertEqual(device.calls[2][1], b"")

    def test_upload_suffix_overflow_packet(self):
        payload = bytes(range(256)) * 8  # exactly 0x800 bytes => suffix gets its own packet
        device, sent = self._run_upload(payload)
        self.assertTrue(device.reset_called)
        self.assertEqual(sent, len(payload))
        self.assertEqual([value for value, _ in device.calls], [0, 0, 1])
        self.assertEqual(device.calls[0][1], payload)
        self.assertEqual(device.calls[1][1], usb_dfu.build_dfu_suffix(payload))
        self.assertEqual(device.calls[2][1], b"")

    def test_not_idle(self):
        device = FakeDfuDevice()
        device.state = 7
        with tempfile.NamedTemporaryFile(delete=False) as handle:
            handle.write(b"x" * 64)
            path = Path(handle.name)
        try:
            with self.assertRaises(usb_dfu.DfuUploadError):
                usb_dfu.send_dfu_image(device, path)
        finally:
            path.unlink(missing_ok=True)


class WorkflowCommandTests(unittest.TestCase):
    def test_parse_irecovery_query(self):
        text = (
            "CPID: 0x8960\nBDID: 0x00\nECID: 0000000012345678\n"
            "NONC: 03011429dca6e0e1e71cc99716f27d94131d8128\n"
            "MODE: Recovery\nPRODUCT: iPhone6,1\n"
        )
        info = workflow.parse_irecovery_query(text)
        self.assertEqual(info["nonce"], "03011429dca6e0e1e71cc99716f27d94131d8128")
        self.assertEqual(info["mode"], "Recovery")
        self.assertEqual(info["product"], "iPhone6,1")
        self.assertTrue(workflow._nonce_valid(info["nonce"]))
        self.assertFalse(workflow._nonce_valid("N/A"))
        self.assertFalse(workflow._nonce_valid("0" * 40))

    def test_tsschecker_command(self):
        device = DeviceInfo("", cpid=0x8960, bdid=0x14, ecid=0xABCD)
        target = catalog.target_for("iPad4,3")
        cmd = workflow.tsschecker_command(Path("tsschecker.exe"), target, device, Path("BuildManifest.plist"), "aa" * 20)
        self.assertIn("-o", cmd)
        self.assertIn("-d", cmd)
        self.assertEqual(cmd[cmd.index("-d") + 1], "iPad4,3")
        self.assertEqual(cmd[cmd.index("-e") + 1], "0xABCD")
        self.assertEqual(cmd[cmd.index("--apnonce") + 1], "aa" * 20)
        self.assertEqual(cmd[cmd.index("--boardconfig") + 1], "j73ap")
        self.assertEqual(cmd[-1], "-s")

    def test_tsschecker_command_iphone_has_no_boardconfig(self):
        device = DeviceInfo("", cpid=0x8960, bdid=0x00, ecid=0x1)
        target = catalog.target_for("iPhone6,1")
        cmd = workflow.tsschecker_command(Path("tsschecker.exe"), target, device, Path("m.plist"), "bb" * 20)
        self.assertNotIn("--boardconfig", cmd)

    def _prepared(self, model):
        target = catalog.target_for(model)
        return ipsw.PreparedRestore(
            workdir=Path("work"),
            target=target,
            source_ipsw=Path("source.ipsw"),
            patched_ipsw=Path("work/downgrade.ipsw"),
            manifest_path=Path("work/BuildManifest.plist"),
            ibss_patched=Path("work/iBSS.patched.im4p"),
            ibec_patched=Path("work/iBEC.patched.im4p"),
            sep_im4p=Path("work/sep.im4p"),
            baseband_bbfw=Path("work/baseband.bbfw") if target.baseband else None,
            ibss_size=1,
            ibec_size=1,
        )

    def test_futurerestore_command_cellular(self):
        prepared = self._prepared("iPhone6,1")
        cmd = workflow.futurerestore_command(Path("futurerestore.exe"), prepared.target, prepared, Path("work/shsh/apnonce.shsh2"))
        self.assertEqual(Path(cmd[-1]), Path("work/downgrade.ipsw"))
        self.assertIn("-b", cmd)
        self.assertIn("-p", cmd)
        self.assertNotIn("--no-baseband", cmd)
        self.assertEqual(Path(cmd[cmd.index("-s") + 1]), Path("work/sep.im4p"))
        self.assertEqual(Path(cmd[cmd.index("-m") + 1]), Path("work/BuildManifest.plist"))

    def test_futurerestore_command_wifi(self):
        prepared = self._prepared("iPad4,4")
        cmd = workflow.futurerestore_command(Path("futurerestore.exe"), prepared.target, prepared, Path("work/shsh/apnonce.shsh2"))
        self.assertIn("--no-baseband", cmd)
        self.assertNotIn("-b", cmd)


if __name__ == "__main__":
    unittest.main()
