"""In-memory synthetic EROFS controls. No image extraction or host paths.

payloads() defines known contents independently of the reader. synthetic_image()
is a minimal hand-packed reader fixture, not a mountable filesystem guarantee.
verify_image() can also check independently prepared synthetic bytes containing
the same files. Coverage records successful decodes, not inferred capabilities.
"""
from collections import Counter
import struct

from .erofs import EROFS, EROFSError

BLOCK = 4096
REQUIRED = frozenset({'flat', 'inline', 'compact', 'lz4', 'partial_tail',
                      'inline_tail', 'multiblock_directory'})
LAYOUTS = {0: 'flat', 1: 'full', 2: 'inline', 3: 'compact', 4: 'chunked'}


def payloads():
    """Return a fresh relative path -> exact bytes map. Directories are implied."""
    return {
        'empty': b'',
        'flat': bytes(range(256)) * 17 + b'flat-end',
        'nested/inline': bytes(range(256)) * 16 + b'\0inline-tail\xff',
        'nested/mixed': b'abcd' * 3072 + b'Z' * 337 + bytes(range(251)) * 12 + b'end',
        'nested/tiny': b'tiny\0',
    }


def _directory(rows):
    table, names = bytearray(), bytearray()
    for name, nid, kind in rows:
        table.extend(struct.pack('<QHBB', nid, len(rows)*12 + len(names), kind, 0))
        names.extend(name.encode('ascii'))
    return table + names


def synthetic_image():
    """Assemble fixed metadata and extents without calling reader helpers."""
    data = bytearray(11 * BLOCK)
    files = payloads()
    struct.pack_into('<I', data, 1024, 0xe0f5e1e2)
    data[1036] = 12
    struct.pack_into('<II', data, 1060, 11, 1)

    def put(pos, blob):
        data[pos:pos+len(blob)] = blob

    def node(nid, layout, size, blk=0, directory=False):
        pos = BLOCK + 32*nid
        struct.pack_into('<HHHHI4xI', data, pos, layout*2, 0,
                         0o40755 if directory else 0o100644, 1, size, blk)
        return pos + 32

    first = _directory([('.', 0, 2), ('..', 0, 2), ('empty', 4, 1), ('flat', 8, 1)])
    second = _directory([('nested', 12, 2)])
    node(0, 0, BLOCK+len(second), 2, True)
    put(2*BLOCK, first)
    put(3*BLOCK, second)
    node(4, 0, 0)
    node(8, 0, len(files['flat']), 4)
    put(4*BLOCK, files['flat'])
    inner = _directory([('.', 12, 2), ('..', 0, 2), ('inline', 16, 1),
                        ('mixed', 20, 1), ('tiny', 24, 1)])
    put(node(12, 2, len(inner), directory=True), inner)
    inline = files['nested/inline']
    put(node(16, 2, len(inline), 6), inline[BLOCK:])
    put(6*BLOCK, inline[:BLOCK])
    mixed = files['nested/mixed']
    pos = node(20, 3, len(mixed))
    # HEAD at logical 0, two NONHEADs, PLAIN beginning 337 bytes into lcn 3.
    # Each pack contains two indexes and a physical base. The second NONHEAD
    # points back across the pack boundary to the first HEAD.
    put(pos, struct.pack('<4xH2xHHIHHI', 1, 0x1000, 0x2002, 6, 0x2002, 337, 7))
    # Encode the two runs in one stream, ending with five literal Zs.
    repeats, extra = divmod(12288-4-19, 255)
    stream = (b'\x4fabcd\x04\0' + b'\xff'*repeats + bytes([extra]) +
              b'\x1fZ\x01\x00\xff\x39\x50ZZZZZ')
    put(7*BLOCK, stream.rjust(BLOCK, b'\0'))
    put(8*BLOCK, mixed[12625:])
    put(node(24, 2, len(files['nested/tiny'])), files['nested/tiny'])
    return bytes(data)


class _Image:
    def __init__(self, data):
        if not isinstance(data, bytes):
            raise TypeError('expected synthetic image bytes')
        self.data = data

    def read(self, offset, length):
        if offset < 0 or length < 0 or offset + length > len(self.data):
            raise EROFSError('synthetic read outside image')
        return self.data[offset:offset+length]


class _Observed(EROFS):
    def __init__(self, image):
        super().__init__(image)
        self.lz4 = set()

    def inode(self, nid):
        inode = super().inode(nid)
        decode = inode._decompress

        def observed(blkaddr, nblocks, alg, max_output):
            decoded = decode(blkaddr, nblocks, alg, max_output)
            if alg == 0 and decoded:
                self.lz4.add(nid)
            return decoded

        inode._decompress = observed
        return inode


def verify_reader(fs, *, required=REQUIRED):
    """Compare a synthetic reader against payloads. A mismatch raises ValueError."""
    files = payloads()
    dirs = {path.rsplit('/', 1)[0] for path in files if '/' in path}
    seen, observed = set(), set()
    layouts = Counter()
    root = fs.inode(fs.root_nid)
    if not root.is_dir:
        raise ValueError('root is not a directory')
    wide = root.size > fs.blksz
    for path, nid, node in fs.walk():
        if path in seen:
            raise ValueError(f'duplicate path: {path}')
        seen.add(path)
        if node is None or node.nid != nid:
            raise ValueError(f'missing or wrong inode: {path}')
        if path in dirs:
            if not node.is_dir:
                raise ValueError(f'expected directory: {path}')
            wide |= node.size > fs.blksz
            continue
        if path not in files or not node.is_reg:
            raise ValueError(f'unexpected entry: {path}')
        expected = files[path]
        actual = node.read_data()
        if node.size != len(expected) or len(actual) != len(expected):
            raise ValueError(f'length mismatch: {path}')
        if actual != expected:
            raise ValueError(f'byte mismatch: {path}')
        layout = LAYOUTS[node.datalayout]
        layouts[layout] += 1
        if actual:
            observed.add(layout)
            if nid in getattr(fs, 'lz4', ()):
                observed.add('lz4')
            if len(actual) % fs.blksz and len(actual) > fs.blksz:
                observed.add('partial_tail')
                if layout == 'inline':
                    observed.add('inline_tail')
    missing = (set(files) | dirs) - seen
    if missing:
        raise ValueError(f'missing paths: {sorted(missing)}')
    if wide:
        observed.add('multiblock_directory')
    unexercised = sorted(set(required) - observed)
    return dict(files=len(files), directories=len(dirs)+1, bytes=sum(map(len, files.values())),
                layouts=dict(layouts), observed=sorted(observed), unexercised=unexercised,
                status='partial' if unexercised else 'ok')


def verify_image(image, *, required=REQUIRED):
    """Check synthetic image bytes only. No external commands or path I/O."""
    return verify_reader(_Observed(_Image(image)), required=required)
