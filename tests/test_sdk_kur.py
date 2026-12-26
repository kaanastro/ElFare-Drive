"""The one-time Android SDK download picks the right archives and license."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sdk_kur", ROOT/"android"/"sdk_kur.py")
sdk_kur = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sdk_kur)

INDEX = """<?xml version='1.0' encoding='utf-8'?>
<sdk:sdk-repository xmlns:sdk="http://schemas.android.com/sdk/android/repo/repository2/03"
    xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <license id="android-sdk-license" type="text">Terms and Conditions

This is the Android Software Development Kit License Agreement</license>
  <license id="android-sdk-preview-license" type="text">Preview terms</license>
  <channel id="channel-0">stable</channel>
  <remotePackage path="platforms;android-35">
    <type-details xsi:type="sdk:platformDetailsType"><api-level>35</api-level></type-details>
    <revision><major>2</major></revision>
    <uses-license ref="android-sdk-license"/>
    <channelRef ref="channel-0"/>
    <archives>
      <archive>
        <complete>
          <size>64273788</size>
          <checksum type="sha1">0bb560a90a7a2cbd0dd8348224d518b638fe7949</checksum>
          <url>platform-35_r02.zip</url>
        </complete>
      </archive>
    </archives>
  </remotePackage>
  <remotePackage path="platforms;android-34-ext12">
    <uses-license ref="android-sdk-license"/>
    <archives><archive><complete><size>1</size>
      <checksum type="sha1">ba80ccbcc29b29f25ac926a08c0b2777f0bce842</checksum>
      <url>platform-34-ext12_r01.zip</url></complete></archive></archives>
  </remotePackage>
  <remotePackage path="build-tools;35.0.0">
    <uses-license ref="android-sdk-license"/>
    <channelRef ref="channel-0"/>
    <archives>
      <archive>
        <complete><size>59878107</size>
          <checksum type="sha1">af059bb67cf7786f45ee0db85e2d24985df1b4b6</checksum>
          <url>build-tools_r35_windows.zip</url></complete>
        <host-os>windows</host-os>
      </archive>
      <archive>
        <complete><size>61958799</size>
          <checksum type="sha1">2cfaa0bbb2336e9ec18ed3ecea84fa2e2af607bc</checksum>
          <url>build-tools_r35_linux.zip</url></complete>
        <host-os>linux</host-os>
      </archive>
    </archives>
  </remotePackage>
</sdk:sdk-repository>
"""


class Index(unittest.TestCase):
    def test_finds_both_archives(self):
        found = sdk_kur.find_archives(INDEX)
        self.assertEqual(set(found), {"platforms;android-35", "build-tools;35.0.0"})
        platform = found["platforms;android-35"]
        self.assertEqual(platform.url, "https://dl.google.com/android/repository/platform-35_r02.zip")
        self.assertEqual(platform.sha1, "0bb560a90a7a2cbd0dd8348224d518b638fe7949")
        self.assertEqual(platform.size, 64273788)
        tools = found["build-tools;35.0.0"]
        self.assertTrue(tools.url.endswith("build-tools_r35_linux.zip"))
        self.assertEqual(tools.sha1, "2cfaa0bbb2336e9ec18ed3ecea84fa2e2af607bc")

    def test_license_text_is_shown(self):
        text = sdk_kur.license_text(INDEX)
        self.assertIn("Android Software Development Kit License Agreement", text)
        self.assertNotIn("Preview", text)


if __name__ == "__main__":
    unittest.main()
