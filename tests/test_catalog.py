import unittest

from app import catalog, paths, plist_xml


class CatalogTests(unittest.TestCase):
    def test_all_seven_models(self):
        targets = catalog.all_targets()
        self.assertEqual(len(targets), 7)
        models = {t.model for t in targets}
        self.assertEqual(models, {"iPhone6,1", "iPhone6,2", "iPad4,1", "iPad4,2", "iPad4,3", "iPad4,4", "iPad4,5"})

    def test_manifests_and_patches_exist(self):
        for target in catalog.all_targets():
            manifest = paths.manifests_dir() / target.manifest_name
            self.assertTrue(manifest.is_file(), manifest)
            self.assertTrue((paths.patches_dir() / target.ibss_patch_name).is_file(), target.ibss_patch_name)
            self.assertTrue((paths.patches_dir() / target.ibec_patch_name).is_file(), target.ibec_patch_name)

    def test_manifest_metadata(self):
        for target in catalog.all_targets():
            manifest = plist_xml.load_file(paths.manifests_dir() / target.manifest_name)
            self.assertEqual(manifest["ProductVersion"], target.version)
            self.assertEqual(manifest["ProductBuildVersion"], target.build)
            self.assertIn(target.model, manifest["SupportedProductTypes"])

    def test_model_specifics(self):
        iphone = catalog.target_for("iPhone6,1")
        self.assertEqual(iphone.ibss_family, "iphone6")
        self.assertEqual(iphone.sep_file, "sep-firmware.n51.RELEASE.im4p")
        self.assertTrue(iphone.baseband)
        self.assertIsNone(iphone.boardconfig)

        ipad_cn = catalog.target_for("iPad4,3")
        self.assertEqual(ipad_cn.boardconfig, "j73ap")
        self.assertTrue(ipad_cn.baseband)
        self.assertEqual(ipad_cn.sep_file, "sep-firmware.j73.RELEASE.im4p")

        wifi = catalog.target_for("iPad4,4")
        self.assertFalse(wifi.baseband)
        self.assertEqual(wifi.ibss_family, "ipad4b")
        self.assertEqual(wifi.sep_file, "sep-firmware.j85.RELEASE.im4p")

    def test_ota_signed_entry_matching(self):
        self.assertTrue(catalog.ota_entry_is_target("10.3.3", "14G60", True))
        self.assertTrue(catalog.ota_entry_is_target("9.9.10.3.3", "14G60", True))
        self.assertTrue(catalog.ota_entry_is_target("9.9.10.3.3", "14G6060", True))
        self.assertFalse(catalog.ota_entry_is_target("10.3.3", "14G60", False))
        self.assertFalse(catalog.ota_entry_is_target("10.3.4", "14G61", True))
        self.assertFalse(catalog.ota_entry_is_target("12.5.8", "16H88", True))


if __name__ == "__main__":
    unittest.main()
