from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

DEVICE = Path(__file__).resolve().parents[1] / 'device/motorola/nice'


class PublicTarget(unittest.TestCase):
    def test_debug_trust(self):
        mk = (DEVICE / 'device.mk').read_text()
        self.assertIn('ro.adb.secure=1', mk)
        self.assertNotRegex(mk, r'(?m)^\s*PRODUCT_ADB_KEYS\s*[:+?]?=')
        self.assertFalse((DEVICE / 'adb_keys').exists())

    def test_interfaces(self):
        for suffix in ('nice', 'product'):
            root = ET.parse(DEVICE / f'compatibility_matrix.{suffix}.xml').getroot()
            self.assertEqual(root.get('type'), 'framework')
            self.assertTrue(root.findall('hal'))
            for hal in root.findall('hal'):
                self.assertTrue(hal.findtext('name'))

    def test_overlay(self):
        overlay = DEVICE / 'overlay/NiceFrameworkOverlay'
        target = ET.parse(overlay / 'AndroidManifest.xml').find('overlay')
        self.assertEqual(target.get('{http://schemas.android.com/apk/res/android}targetPackage'), 'android')
        xml = ET.parse(overlay / 'res/values/config.xml')
        sensor = xml.find("integer-array[@name='config_udfps_sensor_props']")
        self.assertEqual([int(item.text) for item in sensor], [610, 2436, 101])
