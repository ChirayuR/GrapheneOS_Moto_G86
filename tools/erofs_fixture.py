"""Generate a new synthetic source tree or verify a synthetic mkfs.erofs image.

Use Python 3.11+ with the standard library. The generator runs standalone.
Verification uses the project reader and never mounts or extracts the image.
Exit 0 means all requested controls observed, 2 means byte-correct but partial
coverage, 1 means failure. No firmware or deployment compatibility conclusions.
"""
import argparse
from collections import Counter
from hashlib import sha256, shake_256
import json
import os
from pathlib import Path
import stat
import struct

BLOCK = 4096
MAX_IMAGE = 16 * 1024 * 1024
REQUIRED = frozenset(('flat', 'inline', 'compact', 'lz4', 'inline_tail',
                      'multiblock_directory', 'noise_tail', 'packed_plain',
                      'packed_head', 'packed_nonhead', 'packed_offset'))
LAYOUTS = {0: 'flat', 2: 'inline', 3: 'compact'}


def payloads():
    """Generate a fresh oracle from deterministic literals and high entropy bytes."""
    def noise(name, size):
        return shake_256(b'erofs-control-v1/' + name.encode('ascii')).digest(size)

    first = b''.join(f'row {i:06} item {i*i % 103:03}\n'.encode('ascii') for i in range(4096))
    files = {
        'long.bin': first + noise('center', 8 * BLOCK) + first[::-1],
        'empty': b'',
        'tiny': b'inline\x00tail\xff',
        'flat.bin': noise('flat', 4 * BLOCK),
        'tails/inline.bin': noise('head', BLOCK) + noise('inline', 83),
        'tails/mixed.bin': b'abcd' * (3 * BLOCK // 4 + 84) + b'x' + noise('mixed', 6000),
        'tails/plain.bin': noise('plain', 6 * BLOCK + 3901),
        'compressible.bin': b'0123456789abcdef' * (BLOCK * 2) + b'End',
    }
    # Even the directory entries and names alone require multiple 4 KiB blocks.
    for i in range(256):
        name = f'wide/entry-{i:04d}-fixture.bin'
        files[name] = noise(name, i % 61 + 1)
    return files


def create(directory):
    """Create only a new final directory. Refuse existing or symlink destinations."""
    directory = Path(directory)
    directory.mkdir(mode=0o700)
    files = payloads()
    for folder in ('wide', 'tails'):
        (directory / folder).mkdir(mode=0o700)
    for name, data in files.items():
        with (directory / name).open('xb') as f:
            f.write(data)
    return dict(files=len(files), directories=3, bytes=sum(map(len, files.values())))


def _coverage(size, base, advise, indexes, reads):
    """Intersect decoded compact indexes with reads after index decoding.

    Ignore EOF markers. A NONHEAD has a distance instead of a byte offset.
    The compact two-byte section occupies full 16-slot groups after alignment.
    """
    first = ((-base) % 32) // 4
    end = first + (len(indexes) - first) // 16 * 16 if advise & 1 else first
    starts = []
    observed = set()
    for i, (kind, offset, block) in enumerate(indexes):
        packed = first <= i < end
        if kind == 2:
            if packed:
                observed.add('packed_nonhead')
            continue
        start = i * BLOCK + offset
        if start < size:
            starts.append((start, kind, block, packed))
    for i, (start, kind, block, packed) in enumerate(starts):
        last = i == len(starts) - 1
        stop = size if last else starts[i+1][0]
        length = stop - start if kind == 0 else BLOCK
        if (block * BLOCK, length) not in reads:
            continue
        if last and kind == 0 and start % BLOCK and 0 < length <= BLOCK:
            observed.add('noise_tail')
        if packed:
            observed.add('packed_plain' if kind == 0 else 'packed_head')
            if start % BLOCK:
                observed.add('packed_offset')
    return observed


def verify_reader(fs):
    """Compare every decoded entry to independent names and bytes, then assess coverage."""
    files = payloads()
    dirs = {'wide', 'tails'}
    expected = set(files) | dirs
    seen, observed = set(), set()
    layouts = Counter()
    root = fs.inode(fs.root_nid)
    if not root.is_dir or fs.blksz != BLOCK:
        raise ValueError('expected a directory root and 4096-byte blocks')
    for path, nid, inode in fs.walk():
        if path in seen or path not in expected:
            raise ValueError('duplicate or unexpected path')
        seen.add(path)
        if inode is None or inode.nid != nid:
            raise ValueError(f'missing or mismatched inode for {path}')
        if path in dirs:
            if not inode.is_dir:
                raise ValueError(f'expected directory at {path}')
            if path == 'wide' and inode.size > BLOCK:
                observed.add('multiblock_directory')
            continue
        wanted = files[path]
        if not inode.is_reg or inode.size != len(wanted):
            raise ValueError(f'unexpected type or size at {path}')
        layout = LAYOUTS.get(inode.datalayout)
        if layout is None:
            raise ValueError(f'unsupported layout {inode.datalayout} at {path}')
        if inode.read_data() != wanted:
            raise ValueError(f'byte mismatch at {path}')
        layouts[layout] += 1
        if wanted:
            observed.add(layout)
            if layout == 'compact' and nid in fs.lz4:
                observed.add('lz4')
                facts = getattr(inode, 'coverage', set())
                if path == 'tails/mixed.bin' and 'noise_tail' in facts:
                    observed.add('noise_tail')
                if path == 'long.bin':
                    observed.update(key for key in facts if key.startswith('packed_'))
            if layout == 'inline' and len(wanted) > BLOCK and len(wanted) % BLOCK:
                observed.add('inline_tail')
    if expected != seen:
        raise ValueError(f'missing {len(expected - seen)} entries including {min(expected - seen)}')
    missing = sorted(REQUIRED - observed)
    return dict(files=len(files), directories=1+len(dirs), bytes=sum(map(len, files.values())),
                layouts=dict(layouts), observed=sorted(observed), unexercised=missing,
                status='partial' if missing else 'ok')


def verify_image(data):
    """Accept only bounded, in-memory synthetic images. No output files."""
    if not isinstance(data, bytes) or not BLOCK <= len(data) <= MAX_IMAGE:
        raise ValueError('expected synthetic image bytes between 4 KiB and 16 MiB')
    if not __package__:
        raise ValueError('verify with python3 -m tools.erofs_fixture verify IMAGE')
    from .erofs_control import _Image, _Observed
    from .erofs import EROFSError

    class TracedImage(_Image):
        def __init__(self, data):
            super().__init__(data)
            self.reads = set()

        def read(self, offset, length):
            result = super().read(offset, length)
            self.reads.add((offset, length))
            return result

    class BoundedReader(_Observed):
        def inode(self, nid):
            node = super().inode(nid)
            if node.datalayout not in LAYOUTS or node.size > 256 * 1024:
                raise ValueError('unsupported synthetic inode layout or size')
            if node.datalayout == 3 and node.is_reg:
                decode = node._decode_compact_indexes
                read = node.read_data
                trace = []

                def capture(ebase, totalidx, advise=0, lclusterbits=12):
                    rows = decode(ebase, totalidx, advise, lclusterbits)
                    self.image.reads.clear()
                    trace.append((ebase, advise, rows))
                    return rows

                def checked_read():
                    trace.clear()
                    result = read()
                    if trace:
                        node.coverage = _coverage(node.size, *trace[-1], self.image.reads)
                    return result

                node._decode_compact_indexes = capture
                node.read_data = checked_read
            return node

    try:
        report = verify_reader(BoundedReader(TracedImage(data)))
        report['image_sha256'] = sha256(data).hexdigest()
        return report
    except (EROFSError, struct.error, IndexError) as exc:
        raise ValueError(f'EROFS read failed: {exc}') from exc


def verify_file(path):
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise ValueError('expected a regular synthetic image, not a link or device')
    with open(path, 'rb', opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or not BLOCK <= info.st_size <= MAX_IMAGE:
            raise ValueError('expected a regular synthetic image between 4 KiB and 16 MiB')
        data = f.read(MAX_IMAGE + 1)
        if len(data) != info.st_size:
            raise ValueError('synthetic image size changed during read')
    return verify_image(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('create', help='write a new deterministic source tree').add_argument('directory')
    sub.add_parser('verify', help='check an independently built synthetic image').add_argument('image')
    args = parser.parse_args(argv)
    try:
        report = create(args.directory) if args.command == 'create' else verify_file(args.image)
    except (ValueError, OSError) as exc:
        print(json.dumps(dict(status='failed', error=str(exc))))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 2 if report.get('status') == 'partial' else 0


if __name__ == '__main__':
    raise SystemExit(main())
