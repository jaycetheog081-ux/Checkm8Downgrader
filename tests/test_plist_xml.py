import unittest

from app import plist_xml


class PlistXmlTests(unittest.TestCase):
    def test_simple_document(self):
        text = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!-- comment -->
<plist version="1.0">
<dict>
  <key>Name</key><string>Checkm8 &amp; OTA</string>
  <key>Count</key><integer>42</integer>
  <key>Flag</key><true/>
  <key>Off</key><false/>
  <key>List</key><array><string>a</string><string>b</string></array>
  <key>Nested</key><dict><key>X</key><real>1.5</real></dict>
  <key>Blob</key><data>aGVsbG8=</data>
  <key>Empty</key><string/>
</dict>
</plist>"""
        value = plist_xml.loads(text)
        self.assertEqual(value["Name"], "Checkm8 & OTA")
        self.assertEqual(value["Count"], 42)
        self.assertIs(value["Flag"], True)
        self.assertIs(value["Off"], False)
        self.assertEqual(value["List"], ["a", "b"])
        self.assertEqual(value["Nested"]["X"], 1.5)
        self.assertEqual(value["Blob"], b"hello")
        self.assertEqual(value["Empty"], "")

    def test_malformed(self):
        with self.assertRaises(plist_xml.PlistError):
            plist_xml.loads("<plist><dict><key>X</key></plist>")
        with self.assertRaises(plist_xml.PlistError):
            plist_xml.loads("")


if __name__ == "__main__":
    unittest.main()
