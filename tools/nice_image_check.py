"""Read the finished nice EROFS images. Static layout only, no mount or extraction.

Usage: python3 -I -B nice_image_check.py PRODUCT_OUT SOURCE_DIR
The standalone script needs only erofs.py beside it. This does not validate
signatures, merge VINTF manifests, start services or establish bootability.
"""
import argparse
from contextlib import ExitStack
import io
import os
from pathlib import Path
import stat
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile

if __package__:
    from .erofs import EROFS, EROFSError
else:
    # Python -I omits the script directory from the search path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from erofs import EROFS, EROFSError


ALLOC = 'android.hidl.allocator@1.0-service'
BINARY = 'bin/hw/' + ALLOC
LIMIT = 64 * 1024 * 1024
# No theme in Android.bp, so Soong installs directly in overlay/ (build/soong/java/rro.go).
OVERLAY = 'overlay/NiceFrameworkOverlay.apk'
BLUETOOTH = sorted(('product', 'etc/build.prop', f'bluetooth.profile.{name}.enabled=true')
                   for name in ('a2dp.source', 'avrcp.target', 'hfp.ag', 'hid.host', 'opp', 'pan.nap',
                                'pan.panu', 'pbap.server', 'map.server', 'bas.client'))
NETWORK = ('product', 'etc/build.prop', 'ro.telephony.default_network=26,26')
ADB = ('product', 'etc/build.prop', 'ro.adb.secure=1')


def require(ok, message):
    if not ok:
        raise ValueError(message)


class RawImage:
    def __init__(self, path, stack):
        self.path = path
        self.st = path.lstat()
        require(stat.S_ISREG(self.st.st_mode), f'{path.name}: expected regular file')
        self.fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        stack.callback(os.close, self.fd)
        self.unchanged()

    def unchanged(self):
        for st in (self.path.lstat(), os.fstat(self.fd)):
            require(os.path.samestat(self.st, st) and self.st.st_size == st.st_size
                    and self.st.st_ctime_ns == st.st_ctime_ns
                    and self.st.st_mtime_ns == st.st_mtime_ns,
                    f'{self.path.name}: image changed during check')

    def read(self, offset, length):
        require(0 <= length <= LIMIT and 0 <= offset <= self.st.st_size - length,
                f'{self.path.name}: out-of-bounds read')
        data = os.pread(self.fd, length, offset)
        require(len(data) == length, f'{self.path.name}: short read')
        return data


def inventory(image):
    fs = EROFS(image)
    require(9 <= fs.blkszbits <= 16 and 0 < fs.blocks_lo * fs.blksz <= image.st.st_size,
            f'{image.path.name}: invalid EROFS geometry')
    nodes, seen = {}, set()
    pending = [('', fs.root_nid)]
    while pending:
        prefix, nid = pending.pop()
        require(nid not in seen, 'repeated directory')
        seen.add(nid)
        directory = fs.inode(nid)
        require(directory.is_dir and 0 < directory.size <= LIMIT, 'invalid directory')
        for child, name, _ in fs.listdir(nid):
            if name in ('.', '..'):
                continue
            path = prefix + name
            require(path not in nodes and name.isprintable() and '\ufffd' not in name
                    and len(nodes) < 500000 and len(path) <= 4096, 'invalid or duplicate entry')
            node = nodes[path] = fs.inode(child)
            if node.is_dir:
                pending.append((path + '/', child))
    require(nodes, f'{image.path.name}: empty image')
    return nodes


def contents(nodes, path, limit, *, link=False):
    node = nodes.get(path)
    require(node is not None and (node.is_link if link else node.is_reg)
            and 0 < node.size <= limit, f'missing or invalid {path}')
    data = node.read_data()
    require(len(data) == node.size, f'short data for {path}')
    return data


def allocator_hal(hal):
    def values(node, tag):
        return [(e.text or '').strip() for e in node.findall(tag)]
    if (hal.get('format', 'hidl') != 'hidl'
            or values(hal, 'name') != ['android.hidl.allocator']
            or values(hal, 'transport') != ['hwbinder']):
        return False
    if '@1.0::IAllocator/ashmem' in values(hal, 'fqname'):
        return True
    return '1.0' in values(hal, 'version') and any(
        values(iface, 'name') == ['IAllocator'] and 'ashmem' in values(iface, 'instance')
        for iface in hal.findall('interface'))


def check_manifests(framework):
    found_allocator = found_ndk = False
    for nodes, prefix in framework:
        base = prefix + 'etc/vintf/manifest'
        for path in nodes:
            if not (path == base + '.xml' or
                    (path.startswith(base + '/') and path.endswith('.xml')
                     and path.rsplit('/', 1)[0] == base)):
                continue
            text = contents(nodes, path, 4 * 1024**2).decode('utf-8')
            require('<!DOCTYPE' not in text, f'unexpected DOCTYPE in {path}')
            root = ET.fromstring(text)
            require(root.tag == 'manifest' and root.get('type') == 'framework',
                    f'unexpected VINTF manifest {path}')
            found_allocator |= any(allocator_hal(h) for h in root.findall('hal'))
            found_ndk |= any((v.text or '').strip() == '34'
                             for v in root.findall('vendor-ndk/version'))
    require(found_allocator, 'missing framework HIDL @1.0::IAllocator/ashmem')
    require(found_ndk, 'missing framework vendor-ndk 34')


def check_allocator(ext, system=None):
    data = contents(ext, BINARY, 16 * 1024**2)
    require(ext[BINARY].mode & 0o111 and len(data) >= 64 and data[:6] == b'\x7fELF\x02\x01'
            and data[18:20] == b'\xb7\x00', 'expected executable AArch64 allocator')
    text = contents(ext, 'etc/init/' + ALLOC + '.rc', 256 * 1024).decode('utf-8')
    services = [line.split('#', 1)[0].split() for line in text.splitlines()]
    matches = [s for s in services if s[:2] == ['service', 'hidl_memory']]
    require(len(matches) == 1 and len(matches[0]) >= 3,
            'missing or ambiguous hidl_memory service in allocator rc')
    path = matches[0][2]
    if path == '/system/system_ext/' + BINARY:
        require(system is not None and contents(system, 'system/system_ext', 4096, link=True)
                in (b'/system_ext', b'../system_ext'), 'wrong /system/system_ext link target')
    else:
        require(path == '/system_ext/' + BINARY, 'unexpected hidl_memory executable')


def check_apex(framework):
    paths = [(nodes, prefix + 'apex/com.android.vndk.v34.apex')
             for nodes, prefix in framework]
    hits = [(nodes, path) for nodes, path in paths if path in nodes]
    require(len(hits) == 1, 'expected a single com.android.vndk.v34.apex')
    data = contents(*hits[0], LIMIT)
    # Check the container contents by name. No extraction, decompression or execution.
    with zipfile.ZipFile(io.BytesIO(data)) as apex:
        for name in ('apex_manifest.pb', 'apex_payload.img'):
            entries = [entry for entry in apex.infolist() if entry.filename == name]
            require(len(entries) == 1 and entries[0].file_size > 0,
                    f'VNDK 34 APEX lacks a unique nonempty {name}')


def declared(text):
    require('<!DOCTYPE' not in text, 'unexpected DOCTYPE in matrix')
    root = ET.fromstring(text)
    require(root.tag == 'compatibility-matrix' and root.get('type') == 'framework', 'unexpected matrix')
    # Versions are left out: the build tool may write defaults differently. checkvintf covers them.
    return {(hal.get('format', 'hidl'), hal.findtext('name'), iface.findtext('name'), entry.tag, entry.text)
            for hal in root.findall('hal') for iface in hal.findall('interface')
            for entry in iface if entry.tag in ('instance', 'regex-instance')}


def check_matrices(source, ext, product):
    for nodes, path, name in ((ext, 'etc/vintf/compatibility_matrix.nice.xml', 'nice'),
                              (product, 'etc/vintf/compatibility_matrix.xml', 'product')):
        wanted = declared((source / f'compatibility_matrix.{name}.xml').read_text('utf-8'))
        found = declared(contents(nodes, path, 4 * 1024**2).decode('utf-8'))
        require(wanted and found == wanted, f'{path}: HAL entries differ from the source')


def check_bluetooth(partitions):
    found = []
    for part, nodes in partitions:
        for path, node in nodes.items():
            if path.endswith('.prop') and node.is_reg and node.size:
                for line in contents(nodes, path, 4 * 1024**2).decode('utf-8').splitlines():
                    if line.strip().startswith('bluetooth.profile.'):
                        found.append((part, path, line))
    require(sorted(found) == BLUETOOTH, 'Bluetooth profile defaults are not exactly the ten in product')


def check_property(partitions, wanted):
    key = wanted[2].partition('=')[0]
    found = [(part, path, line) for part, nodes in partitions for path, node in nodes.items()
             if path.endswith('.prop') and node.is_reg and node.size
             for line in contents(nodes, path, 4 * 1024**2).decode('utf-8').splitlines()
             if line.partition('=')[0].strip() == key]
    require(found == [wanted], f'{key} is not exactly the one product line')


def check_overlay(system, ext, product):
    # shortcut: name, place and APK members only. The four values rest on the source pins in
    # build_nice.sh; decode the APK (aapt2 on the build host) before trusting them in the image.
    hits = [(part, path) for part, nodes in (('system', system), ('system_ext', ext), ('product', product))
            for path in nodes if path.rsplit('/', 1)[-1].startswith('NiceFrameworkOverlay')
            and path.endswith('.apk')]
    require(hits == [('product', OVERLAY)], f'expected only product/{OVERLAY}')
    with zipfile.ZipFile(io.BytesIO(contents(product, OVERLAY, LIMIT))) as apk:
        for name in ('AndroidManifest.xml', 'resources.arsc'):
            entries = [entry for entry in apk.infolist() if entry.filename == name]
            require(len(entries) == 1 and entries[0].file_size > 0,
                    f'overlay lacks a unique nonempty {name}')


def check(folder, source):
    require(folder.is_dir() and not folder.is_symlink(), 'expected a real image directory')
    with ExitStack() as stack:
        images = [RawImage(folder / (p + '.img'), stack)
                  for p in ('system', 'system_ext', 'product')]
        system, ext, product = map(inventory, images)
        for path in ('vendor', 'metadata'):
            require(path in system and system[path].is_dir, f'expected directory /{path}')
        target = contents(system, 'system/vendor', 4096, link=True)
        require(target in (b'/vendor', b'../vendor'), 'wrong /system/vendor link target')
        check_allocator(ext, system)
        framework = ((system, 'system/'), (ext, ''), (product, ''))
        check_manifests(framework)
        check_apex(framework)
        check_matrices(source, ext, product)
        check_bluetooth((('system', system), ('system_ext', ext), ('product', product)))
        check_property((('system', system), ('system_ext', ext), ('product', product)), ADB)
        for nodes in (system, ext, product):
            for path, node in nodes.items():
                if path.rsplit('/', 1)[-1] == 'adb_keys':
                    require(node.is_link, 'bundled adb_keys file')
        check_property((('system', system), ('system_ext', ext), ('product', product)), NETWORK)
        check_overlay(system, ext, product)
        for image in images:
            image.unchanged()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('source', type=Path)
    args = parser.parse_args(argv)
    try:
        check(args.folder, args.source)
    except (OSError, EROFSError, ValueError, ET.ParseError, struct.error, zipfile.BadZipFile) as exc:
        print(f'G86_NICE_IMAGE_CHECK_FAILED {exc}', file=sys.stderr)
        return 1
    print('G86_NICE_IMAGE_CHECK_PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
