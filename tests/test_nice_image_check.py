"""Independent handcrafted raw EROFS fixtures for the nice post-build check."""
import hashlib
import io
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zipfile

from tools import nice_image_check as checker


BIN = 'bin/hw/android.hidl.allocator@1.0-service'
RC = 'etc/init/android.hidl.allocator@1.0-service.rc'
XML = 'etc/vintf/manifest/android.hidl.allocator@1.0-service.xml'
APEX = 'apex/com.android.vndk.v34.apex'
SERVICE = b'service hidl_memory /system/system_ext/bin/hw/android.hidl.allocator@1.0-service\n    class hal\n'
DECL = b'''<manifest version="9.0" type="framework">
<hal format="hidl" max-level="8"><name>android.hidl.allocator</name>
<transport>hwbinder</transport><fqname>@1.0::IAllocator/ashmem</fqname></hal></manifest>'''
NDK = b'<manifest type="framework"><vendor-ndk><version>34</version></vendor-ndk></manifest>'
MATRIX = b'''<compatibility-matrix version="9.0" type="framework"><hal format="aidl"><name>vendor.x.y</name>
<version>1</version><interface><name>IThing</name><instance>one</instance><instance>two</instance>
</interface></hal></compatibility-matrix>'''
PROPS = (b'# header\nro.x=1\nbluetooth.profile.a2dp.source.enabled=true\n'
         b'bluetooth.profile.avrcp.target.enabled=true\nbluetooth.profile.hfp.ag.enabled=true\n'
         b'bluetooth.profile.hid.host.enabled=true\n'
         b'bluetooth.profile.opp.enabled=true\n'
         b'bluetooth.profile.pan.nap.enabled=true\n'
         b'bluetooth.profile.pan.panu.enabled=true\n'
         b'bluetooth.profile.pbap.server.enabled=true\n'
         b'bluetooth.profile.map.server.enabled=true\n'
         b'bluetooth.profile.bas.client.enabled=true\n')
PRODUCT_MATRIX = MATRIX.replace(b'vendor.x.y', b'vendor.p.q')
PROPS += b'ro.telephony.default_network=26,26\n'
PROPS += b'ro.adb.secure=1\n'
KEYS = 'etc/security/adb_keys'
DIR, LINK, FILE, EXEC = 0o40755, 0o120777, 0o100644, 0o100755


def raw(files):
    """Compact inodes at block 1, flat data blocks from 2 onwards."""
    entries = {'': (DIR, b'')}
    for path, value in files.items():
        for parent in reversed(Path(path).parents):
            if parent != Path('.'):
                entries.setdefault(str(parent), (DIR, b''))
        entries[path] = value
    ids = {name: i for i, name in enumerate(entries)}
    image = bytearray(4096 * (len(entries) + 2))
    struct.pack_into('<I', image, 1024, 0xe0f5e1e2)
    image[1036] = 12
    struct.pack_into('<II', image, 1060, len(entries) + 2, 1)
    for path, (mode, data) in entries.items():
        nid = ids[path]
        if mode == DIR:
            rows = [('.', nid, 2), ('..', ids[path.rpartition('/')[0]], 2)]
            for child, (m, _) in entries.items():
                if child and child.rpartition('/')[0] == path:
                    rows.append((child.rpartition('/')[2], ids[child],
                                 2 if m == DIR else 7 if m == LINK else 1))
            table, names = bytearray(), bytearray()
            for name, number, kind in rows:
                table.extend(struct.pack('<QHBB', number, len(rows)*12 + len(names), kind, 0))
                names.extend(name.encode())
            data = table + names
        assert len(data) <= 4096
        struct.pack_into('<HHHHI4xI', image, 4096 + 32*nid, 0, 0, mode, 1, len(data), nid + 2)
        start = 4096 * (nid + 2)
        image[start:start + len(data)] = data
    return image


def apex(payload=True):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, 'w') as z:
        z.writestr('apex_manifest.pb', b'manifest')
        if payload:
            z.writestr('apex_payload.img', b'payload')
    return blob.getvalue()


def overlay_apk(*names):
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, 'w') as z:
        for name in names or ('AndroidManifest.xml', 'resources.arsc'):
            z.writestr(name, b'x')
    return blob.getvalue()


APK = 'overlay/NiceFrameworkOverlay.apk'


class NiceImageCheck(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.system = {'vendor': (DIR, b''), 'metadata': (DIR, b''),
                       'system/vendor': (LINK, b'/vendor'),
                       'system/system_ext': (LINK, b'/system_ext'),
                       'system/build.prop': (FILE, b'ro.y=1\n')}
        self.ext = {BIN: (EXEC, b'\x7fELF\x02\x01' + bytes(12) + b'\xb7\0' + bytes(44)),
                    RC: (FILE, SERVICE), XML: (FILE, DECL), APEX: (FILE, apex()),
                    'etc/vintf/manifest.xml': (FILE, NDK)}
        self.product = {'etc/build.prop': (FILE, PROPS), 'etc/vintf/compatibility_matrix.xml': (FILE, PRODUCT_MATRIX)}
        self.product[APK] = FILE, overlay_apk()
        self.ext['etc/build.prop'] = FILE, b'ro.z=1\n'
        self.ext['etc/vintf/compatibility_matrix.nice.xml'] = FILE, MATRIX
        self.source = self.root / 'nice'
        self.source.mkdir()
        for name, matrix in (('nice', MATRIX), ('product', PRODUCT_MATRIX)):
            (self.source / f'compatibility_matrix.{name}.xml').write_bytes(matrix)
        self.write()

    def write(self):
        for part, rows in [('system', self.system), ('system_ext', self.ext), ('product', self.product)]:
            (self.root / (part + '.img')).write_bytes(raw(rows))

    def run_script(self, *args):
        tools = Path(checker.__file__).parent
        for filename in ('erofs.py', 'nice_image_check.py'):
            shutil.copyfile(tools / filename, self.root / filename)
        return subprocess.run([sys.executable, '-I', '-B', 'nice_image_check.py', '.', 'nice', *args],
                              cwd=self.root, text=True, capture_output=True, timeout=10)

    def test_standalone(self):
        files = {f.name: f.read_bytes() for f in self.root.glob('*.img')}
        proc = self.run_script()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), 'G86_NICE_IMAGE_CHECK_PASSED')
        self.assertEqual(files, {f.name: f.read_bytes() for f in self.root.glob('*.img')})
        self.assertEqual(self.run_script('extra').returncode, 2)

    def test_old_layout_fails_cli(self):
        self.system = {'vendor': (LINK, b'/system/vendor'), 'system/vendor': (DIR, b'')}
        self.write()
        proc = self.run_script()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('G86_NICE_IMAGE_CHECK_FAILED', proc.stderr)
        self.assertNotIn('PASSED', proc.stdout)

    def test_mount_points(self):
        for path, replacement in [('vendor', (LINK, b'/system/vendor')), ('metadata', None),
                                  ('system/system_ext', None), ('system/system_ext', (LINK, b'/vendor')),
                                  ('metadata', (FILE, b'x')), ('system/vendor', (DIR, b'')),
                                  ('system/vendor', (LINK, b'vendor')),
                                  ('system/vendor', (LINK, b'/vendor\x00'))]:
            with self.subTest(path=path, value=replacement):
                old = self.system.pop(path)
                if replacement:
                    self.system[path] = replacement
                self.write()
                with self.assertRaises(ValueError):
                    checker.check(self.root, self.source)
                self.system[path] = old

    def test_direct_service_path(self):
        self.ext[RC] = (FILE, SERVICE.replace(b'/system/system_ext/', b'/system_ext/'))
        self.write()
        checker.check(self.root, self.source)

    def test_artifacts(self):
        for path, replacement in [
            (BIN, None), (BIN, (FILE, self.ext[BIN][1])), (BIN, (EXEC, b'x')),
            (RC, None), (RC, (LINK, SERVICE)), (RC, (FILE, b'#' + SERVICE)),
            (RC, (FILE, SERVICE.replace(b'/system_ext/', b'/vendor/'))),
            (XML, None), (XML, (FILE, DECL.replace(b'ashmem', b'default'))),
            (XML, (FILE, DECL.replace(b'hidl"', b'aidl"'))),
            (XML, (FILE, DECL.replace(b'framework', b'device'))),
            (XML, (FILE, DECL.replace(b'@1.0', b'@1.1'))),
            ('etc/vintf/manifest.xml', (FILE, NDK.replace(b'34', b'33'))),
            (APEX, None), (APEX, (FILE, apex(False))), (APEX, (FILE, b'bad'))]:
            with self.subTest(path=path, value=replacement):
                old = self.ext.pop(path)
                if replacement:
                    self.ext[path] = replacement
                self.write()
                with self.assertRaises((ValueError, zipfile.BadZipFile)):
                    checker.check(self.root, self.source)
                self.ext[path] = old

    def test_matrices(self):
        for rows, path in ((self.ext, 'etc/vintf/compatibility_matrix.nice.xml'),
                           (self.product, 'etc/vintf/compatibility_matrix.xml')):
            data = rows[path][1]
            other = PRODUCT_MATRIX if data == MATRIX else MATRIX
            hal = data[data.index(b'<hal'):data.index(b'</compat')]
            for bad in (None, b'<bad', other, data.replace(b'framework', b'device'),
                        data.replace(b'<instance>two</instance>', b''),
                        data.replace(b'>two<', b'>three<'), data.replace(b'aidl', b'hidl'),
                        data.replace(hal, hal + hal.replace(b'vendor.', b'extra.'))):
                with self.subTest(path=path, bad=bad):
                    good = rows.pop(path)
                    if bad: rows[path] = FILE, bad
                    self.write()
                    with self.assertRaises((ValueError, checker.ET.ParseError)):
                        checker.check(self.root, self.source)
                    rows[path] = good
        self.write()
        checker.check(self.root, self.source)

    def test_bluetooth_defaults(self):
        line = b'bluetooth.profile.hfp.ag.enabled=true\n'
        cases = [(self.product, 'etc/build.prop', bad) for bad in (
            None, PROPS.replace(line, b''), PROPS + line, PROPS.replace(line, b'#' + line),
            PROPS.replace(line, line.replace(b'true', b'false')), PROPS.replace(line, line.replace(b'true', b'fasle')),
            PROPS.replace(line, line.replace(b'hfp', b'xhfp')),
            PROPS + b'bluetooth.profile.hfp.ag.enabled = false\n',
            PROPS + b'bluetooth.profile.hid.device.enabled=true\n')]
        cases += [(self.product, 'etc/build.prop', PROPS.replace(one, b'')) for one in PROPS.splitlines(True)
                  if one.startswith(b'bluetooth.')]
        cases += [(rows, path, rows[path][1] + line) for rows, path in (
            (self.system, 'system/build.prop'), (self.ext, 'etc/build.prop'))]
        cases += [(self.product, 'etc/other.prop', line)]
        for rows, path, bad in cases:
            with self.subTest(path=path, bad=bad):
                good = rows.pop(path, None)
                if bad: rows[path] = FILE, bad
                self.write()
                with self.assertRaises(ValueError):
                    checker.check(self.root, self.source)
                rows.pop(path, None)
                if good: rows[path] = good
        self.write()
        checker.check(self.root, self.source)

    def test_network_property(self):
        line = b'ro.telephony.default_network=26,26\n'
        rows, path = self.product, 'etc/build.prop'
        cases = [(rows, path, bad) for bad in (
            PROPS.replace(line, b''), PROPS + line, PROPS.replace(line, b'#' + line),
            PROPS.replace(line, line[:-2] + b'0\n'))]
        cases += [(self.system, 'system/build.prop', b'ro.y=1\n' + line), (self.ext, 'etc/build.prop', line),
                  (self.product, 'etc/other.prop', line)]
        for rows, path, bad in cases:
            with self.subTest(path=path, bad=bad):
                good = rows.pop(path, None)
                rows[path] = FILE, bad
                self.write()
                with self.assertRaisesRegex(ValueError, 'ro.telephony.default_network'):
                    checker.check(self.root, self.source)
                rows.pop(path)
                if good: rows[path] = good
        self.write()
        checker.check(self.root, self.source)

    def test_no_bundled_adb_keys(self):
        for rows, name in ((self.product, KEYS), (self.system, 'adb_keys'),
                           (self.ext, 'etc/security/adb_keys')):
            rows[name] = FILE, b'untrusted fixture'
            self.write()
            with self.assertRaisesRegex(ValueError, 'adb_keys'):
                checker.check(self.root, self.source)
            del rows[name]

    def test_adb_property(self):
        line = b'ro.adb.secure=1\n'
        rows, path = self.product, 'etc/build.prop'
        cases = [(rows, path, bad) for bad in (
            PROPS.replace(line, b''), PROPS + line, PROPS.replace(line, b'#' + line),
            PROPS.replace(line, line[:-2] + b'0\n'))]
        cases += [(self.system, 'system/build.prop', b'ro.y=1\n' + line), (self.ext, 'etc/build.prop', line),
                  (self.product, 'etc/other.prop', line)]
        for rows, path, bad in cases:
            with self.subTest(path=path, bad=bad):
                good = rows.pop(path, None)
                rows[path] = FILE, bad
                self.write()
                with self.assertRaisesRegex(ValueError, 'ro.adb.secure'):
                    checker.check(self.root, self.source)
                rows.pop(path)
                if good: rows[path] = good
        self.write()
        checker.check(self.root, self.source)

    def test_overlay(self):
        good = self.product[APK]
        for rows, path, value in ((None, None, None), (self.product, APK, (FILE, b'bad')),
                                  (self.product, APK, (LINK, b'x')),
                                  (self.product, APK, (FILE, overlay_apk('AndroidManifest.xml'))),
                                  (self.product, 'app/NiceFrameworkOverlay.apk', good),
                                  (self.ext, APK, good), (self.system, 'system/' + APK, good)):
            with self.subTest(path=path, value=value):
                old = self.product.pop(APK) if rows is None else rows.get(path)
                if rows is not None:
                    rows[path] = value
                self.write()
                with self.assertRaises((ValueError, zipfile.BadZipFile)):
                    checker.check(self.root, self.source)
                if rows is None:
                    self.product[APK] = old
                elif old:
                    rows[path] = old
                else:
                    del rows[path]
        self.write()
        checker.check(self.root, self.source)

    def test_explicit_interface(self):
        self.ext[XML] = FILE, DECL.replace(b'<fqname>@1.0::IAllocator/ashmem</fqname>',
            b'<version>1.0</version><interface><name>IAllocator</name>'
            b'<instance>ashmem</instance></interface>')
        self.system['system/vendor'] = LINK, b'../vendor'
        self.write()
        checker.check(self.root, self.source)

    def test_images_must_be_real_and_complete(self):
        target = self.root / 'product.img'
        target.unlink()
        with self.assertRaises(FileNotFoundError):
            checker.check(self.root, self.source)
        target.symlink_to('system.img')
        with self.assertRaises(ValueError):
            checker.check(self.root, self.source)
        target.unlink()
        target.write_bytes(raw(self.product)[:-1])
        with self.assertRaises(ValueError):
            checker.check(self.root, self.source)
        target.write_bytes(bytes(8192))
        with self.assertRaises(checker.EROFSError):
            checker.check(self.root, self.source)


if __name__ == '__main__':
    unittest.main()
