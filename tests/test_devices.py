import unittest

from app import devices


class DeviceParsingTests(unittest.TestCase):
    def test_parse_supported_a7(self):
        info = devices.parse_dfu_serial(
            "CPID:8960 CPRV:11 CPFM:03 SCEP:01 BDID:00 ECID:1234567890ABCDEF IBFL:3C SRTG:[iBoot-1704.10]"
        )
        self.assertEqual(info.cpid, 0x8960)
        self.assertEqual(info.bdid, 0x00)
        self.assertEqual(info.ecid, 0x1234567890ABCDEF)
        self.assertEqual(info.srtg, "iBoot-1704.10")
        self.assertEqual(info.ecid_display, "1234567890ABCDEF")
        ident = devices.identify(info)
        self.assertTrue(ident.supported)
        self.assertEqual(ident.model, "iPhone6,1")
        self.assertEqual(ident.family, "A7")

    def test_all_supported_boards(self):
        expected = {
            0x00: "iPhone6,1",
            0x02: "iPhone6,2",
            0x10: "iPad4,1",
            0x12: "iPad4,2",
            0x14: "iPad4,3",
            0x0A: "iPad4,4",
            0x0C: "iPad4,5",
        }
        for bdid, model in expected.items():
            info = devices.DeviceInfo("", cpid=0x8960, bdid=bdid, ecid=1)
            ident = devices.identify(info)
            self.assertTrue(ident.supported, model)
            self.assertEqual(ident.model, model)

    def test_pwned_marker(self):
        info = devices.parse_dfu_serial("CPID:8960 BDID:00 ECID:AB PWND:[checkm8] SRTG:[iBoot-1704.10]")
        self.assertEqual(info.pwnd, "checkm8")
        self.assertEqual(info.ecid_hex, "AB")

    def test_unsupported_a7_models(self):
        ident = devices.identify(devices.DeviceInfo("", cpid=0x8960, bdid=0x0E, ecid=1))
        self.assertFalse(ident.supported)
        self.assertEqual(ident.model, "iPad4,6")
        self.assertIn("10.3.3", ident.reason)

        ident = devices.identify(devices.DeviceInfo("", cpid=0x8960, bdid=0x32, ecid=1))
        self.assertFalse(ident.supported)
        self.assertEqual(ident.model, "iPad4,7")

    def test_unsupported_families(self):
        ident = devices.identify(devices.DeviceInfo("", cpid=0x8950, bdid=0x00, ecid=1))
        self.assertFalse(ident.supported)
        self.assertEqual(ident.family, "A6/A6X")
        self.assertIn("32-bit", ident.reason)

        ident = devices.identify(devices.DeviceInfo("", cpid=0x8940, bdid=0x08, ecid=1))
        self.assertFalse(ident.supported)
        self.assertEqual(ident.family, "A5")
        self.assertIn("external USB host", ident.reason)

        ident = devices.identify(devices.DeviceInfo("", cpid=0x8010, bdid=0x08, ecid=1))
        self.assertFalse(ident.supported)
        self.assertEqual(ident.family, "A10")
        self.assertIn("No older OTA", ident.reason)

    def test_unknown_serial(self):
        info = devices.parse_dfu_serial("garbage")
        self.assertIsNone(info.cpid)
        self.assertFalse(devices.identify(info).supported)


if __name__ == "__main__":
    unittest.main()
