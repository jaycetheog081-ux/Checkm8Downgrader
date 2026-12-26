import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app import ipsw, paths

MANIFEST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>ProductVersion</key><string>{version}</string>
<key>ProductBuildVersion</key><string>{build}</string>
<key>SupportedProductTypes</key><array>{models}</array>
</dict></plist>"""


def make_fake_ipsw(directory: Path, version="10.3.3", build="14G60", models=("iPhone6,1", "iPhone6,2")) -> Path:
    manifest = MANIFEST_XML.format(
        version=version,
        build=build,
        models="".join(f"<string>{m}</string>" for m in models),
    )
    path = directory / "fake.ipsw"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("BuildManifest.plist", manifest)
        archive.writestr("Firmware/dfu/iBSS.iphone6.RELEASE.im4p", b"OLD-IBSS-DATA")
        archive.writestr("Firmware/dfu/iBEC.iphone6.RELEASE.im4p", b"OLD-IBEC-DATA")
        archive.writestr("Firmware/all_flash/sep-firmware.n51.RELEASE.im4p", b"SEP-DATA")
        archive.writestr("Firmware/Mav7Mav8-7.60.00.Release.bbfw", b"BASEBAND-DATA")
        archive.writestr("kernelcache.release.iphone6", b"KERNEL" * 1024)
        archive.writestr("Firmware/dfu/iBSS.iphone6.RELEASE.im4p.plist", b"metadata")
    return path


class IpswTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="checkm8ota-test-"))
        self.addCleanup(lambda: shutil.rmtree(self.temp, ignore_errors=True))

    def test_inspect_and_validate(self):
        path = make_fake_ipsw(self.temp)
        meta = ipsw.inspect_ipsw(path)
        self.assertEqual(meta.version, "10.3.3")
        self.assertEqual(meta.build, "14G60")
        self.assertIn("iPhone6,1", meta.supported_models)
        self.assertEqual(ipsw.validate_ipsw_for_model(path, "iPhone6,1"), meta)

        with self.assertRaises(ipsw.IpswError):
            ipsw.validate_ipsw_for_model(path, "iPad4,1")

    def test_wrong_version_rejected(self):
        path = make_fake_ipsw(self.temp, version="10.3.4", build="14G61")
        with self.assertRaises(ipsw.IpswError) as ctx:
            ipsw.validate_ipsw_for_model(path, "iPhone6,1")
        self.assertIn("10.3.4", str(ctx.exception))

    def test_not_a_zip(self):
        bad = self.temp / "bad.ipsw"
        bad.write_bytes(b"not a zip" * 20000)
        with self.assertRaises(ipsw.IpswError):
            ipsw.inspect_ipsw(bad)

    def test_prepare_workspace_replaces_bootloaders(self):
        path = make_fake_ipsw(self.temp)
        patches = self.temp / "patches"
        manifests = self.temp / "manifests"
        patches.mkdir()
        manifests.mkdir()
        for name in ("iBSS.iphone6.RELEASE.patch", "iBEC.iphone6.RELEASE.patch"):
            (patches / name).write_bytes(b"dummy")
        shutil.copyfile(
            paths.manifests_dir() / "BuildManifest_iPhone6,1_10.3.3.plist",
            manifests / "BuildManifest_iPhone6,1_10.3.3.plist",
        )
        work = self.temp / "work"
        progress_values = []
        with mock.patch.object(ipsw.bspatch, "apply_patch", side_effect=lambda old, _patch: b"PATCHED-" + old), \
             mock.patch.object(ipsw.paths, "patches_dir", return_value=patches), \
             mock.patch.object(ipsw.paths, "manifests_dir", return_value=manifests):
            prepared = ipsw.prepare_restore_workspace(path, "iPhone6,1", work, progress=progress_values.append)

        self.assertEqual(prepared.ibss_patched.read_bytes(), b"PATCHED-OLD-IBSS-DATA")
        self.assertEqual(prepared.ibec_patched.read_bytes(), b"PATCHED-OLD-IBEC-DATA")
        self.assertEqual(prepared.sep_im4p.read_bytes(), b"SEP-DATA")
        self.assertEqual(prepared.baseband_bbfw.read_bytes(), b"BASEBAND-DATA")
        self.assertTrue(prepared.manifest_path.is_file())
        self.assertEqual(progress_values[-1], 100)
        with zipfile.ZipFile(prepared.patched_ipsw) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read(prepared.target.ibss_entry), b"PATCHED-OLD-IBSS-DATA")
            self.assertEqual(archive.read(prepared.target.ibec_entry), b"PATCHED-OLD-IBEC-DATA")
            self.assertEqual(archive.read("Firmware/dfu/iBSS.iphone6.RELEASE.im4p.plist"), b"metadata")
            self.assertEqual(archive.read("kernelcache.release.iphone6"), b"KERNEL" * 1024)

    def test_wifi_model_has_no_baseband_file(self):
        path = make_fake_ipsw(self.temp, models=("iPad4,4",))
        # Add the iPad-specific file names but keep the test lightweight.
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("Firmware/dfu/iBSS.ipad4b.RELEASE.im4p", b"OLD-IBSS-DATA")
            archive.writestr("Firmware/dfu/iBEC.ipad4b.RELEASE.im4p", b"OLD-IBEC-DATA")
            archive.writestr("Firmware/all_flash/sep-firmware.j85.RELEASE.im4p", b"SEP-DATA")
        patches = self.temp / "patches"
        manifests = self.temp / "manifests"
        patches.mkdir(exist_ok=True)
        manifests.mkdir(exist_ok=True)
        for name in ("iBSS.ipad4b.RELEASE.patch", "iBEC.ipad4b.RELEASE.patch"):
            (patches / name).write_bytes(b"dummy")
        shutil.copyfile(
            paths.manifests_dir() / "BuildManifest_iPad4,4_10.3.3.plist",
            manifests / "BuildManifest_iPad4,4_10.3.3.plist",
        )
        with mock.patch.object(ipsw.bspatch, "apply_patch", side_effect=lambda old, _patch: b"PATCHED-" + old), \
             mock.patch.object(ipsw.paths, "patches_dir", return_value=patches), \
             mock.patch.object(ipsw.paths, "manifests_dir", return_value=manifests):
            prepared = ipsw.prepare_restore_workspace(path, "iPad4,4", self.temp / "work_wifi")
        self.assertIsNone(prepared.baseband_bbfw)
        self.assertFalse((prepared.workdir / "baseband.bbfw").exists())


@unittest.skipUnless(os.environ.get("CHECKM8OTA_TEST_IPSW"), "set CHECKM8OTA_TEST_IPSW to run on a real IPSW")
class RealIpswIntegrationTests(unittest.TestCase):
    def test_real_ipsw(self):
        path = Path(os.environ["CHECKM8OTA_TEST_IPSW"])
        meta = ipsw.inspect_ipsw(path)
        self.assertEqual(meta.version, "10.3.3")
        self.assertEqual(meta.build, "14G60")
        with zipfile.ZipFile(path) as archive:
            old_ibss = archive.read("Firmware/dfu/iBSS.iphone6.RELEASE.im4p")
            old_ibec = archive.read("Firmware/dfu/iBEC.iphone6.RELEASE.im4p")
        from app import bspatch

        patched_ibss = bspatch.apply_patch(old_ibss, (paths.patches_dir() / "iBSS.iphone6.RELEASE.patch").read_bytes())
        patched_ibec = bspatch.apply_patch(old_ibec, (paths.patches_dir() / "iBEC.iphone6.RELEASE.patch").read_bytes())
        self.assertEqual(len(patched_ibss), 164891)
        self.assertEqual(len(patched_ibec), 648219)


if __name__ == "__main__":
    unittest.main()
