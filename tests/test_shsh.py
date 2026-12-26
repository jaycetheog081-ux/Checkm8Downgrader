import base64
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from app import shsh_restore

MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>ProductVersion</key><string>10.3.3</string>
<key>ProductBuildVersion</key><string>14G60</string>
<key>SupportedProductTypes</key><array><string>iPhone6,1</string></array>
<key>BuildIdentities</key><array><dict>
  <key>Info</key><dict>
    <key>DeviceClass</key><string>n51ap</string>
    <key>Variant</key><string>Customer Erase Install (IPSW)</string>
  </dict>
  <key>Manifest</key><dict>
    <key>SEP</key><dict><key>Info</key><dict><key>Path</key><string>Firmware/all_flash/sep-firmware.n51.RELEASE.im4p</string></dict></dict>
    <key>BasebandFirmware</key><dict><key>Info</key><dict><key>Path</key><string>Firmware/Mav7Mav8-7.60.00.Release.bbfw</string></dict></dict>
  </dict>
</dict></array>
</dict></plist>"""

BLOB = """<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>ApNonce</key><data>{nonce}</data>
<key>ApImg4Ticket</key><data>{ticket}</data>
<key>generator</key><string>0x1111111111111111</string>
</dict></plist>"""


class ShshRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="checkm8ota-shsh-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))
        self.blob = self.temp / "blob.shsh2"
        self.blob.write_text(
            BLOB.format(
                nonce=base64.b64encode(bytes.fromhex("11" * 20)).decode(),
                ticket=base64.b64encode(b"TICKET" * 100).decode(),
            )
        )
        self.ipsw = self.temp / "fake.ipsw"
        with zipfile.ZipFile(self.ipsw, "w") as archive:
            archive.writestr("BuildManifest.plist", MANIFEST)
            archive.writestr("Firmware/all_flash/sep-firmware.n51.RELEASE.im4p", b"SEP")
            archive.writestr("Firmware/Mav7Mav8-7.60.00.Release.bbfw", b"BB")

    def test_parse_blob(self):
        info = shsh_restore.parse_shsh_blob(self.blob)
        self.assertEqual(info.generator, "0x1111111111111111")
        self.assertEqual(info.apnonce, "11" * 20)
        self.assertGreater(info.size, 200)

    def test_invalid_blob(self):
        bad = self.temp / "bad.shsh2"
        bad.write_text("<plist><dict><key>generator</key><string>0x1</string></dict></plist>")
        with self.assertRaises(shsh_restore.ShshError):
            shsh_restore.parse_shsh_blob(bad)

    def test_prepare_and_commands(self):
        prepared = shsh_restore.prepare_shsh_inputs(self.ipsw, self.blob, "iPhone6,1", self.temp / "work")
        self.assertEqual(prepared.sep_path.read_bytes(), b"SEP")
        self.assertEqual(prepared.baseband_path.read_bytes(), b"BB")
        self.assertTrue(prepared.blob_path.is_file())
        self.assertTrue(prepared.manifest_path.is_file())
        cmd = shsh_restore.build_futurerestore_command(Path("futurerestore.exe"), prepared)
        self.assertIn("-b", cmd)
        self.assertIn("-p", cmd)
        self.assertEqual(cmd[cmd.index("-t") + 1], str(prepared.blob_path))
        self.assertEqual(cmd[-1], str(self.ipsw))

    def test_wifi_only(self):
        prepared = shsh_restore.prepare_shsh_inputs(
            self.ipsw, self.blob, "iPhone6,1", self.temp / "work2", wifi_only=True
        )
        self.assertIsNone(prepared.baseband_path)
        cmd = shsh_restore.build_futurerestore_command(Path("futurerestore.exe"), prepared)
        self.assertIn("--no-baseband", cmd)
        self.assertNotIn("-b", cmd)

    def test_wrong_model_rejected(self):
        with self.assertRaises(shsh_restore.ShshError):
            shsh_restore.prepare_shsh_inputs(self.ipsw, self.blob, "iPhone9,1", self.temp / "work3")


if __name__ == "__main__":
    unittest.main()
