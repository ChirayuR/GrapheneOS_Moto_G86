"""Tests for compact (datalayout 3) EROFS reads in tools/erofs.py.

Run: python3 -m unittest tests.test_erofs_compact -v
Synthetic 4096-byte blocks; iloc=24 -> hdr_off=56, ebase=64 (initial=0),
so small cases use 4-byte packs and the 20-entry case uses a 2-byte pack.
"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.erofs import EROFSError, Inode

BLKSZ = 4096
ILOC, ISIZE = 24, 32


def lz4_encode(data):
    """LZ4 block of single-byte runs: 1 literal + offset-1 match per run."""
    data, last = data[:-5], data[-5:]
    out = bytearray()
    i = 0
    while i < len(data):
        j = i
        while j < len(data) and data[j] == data[i]:
            j += 1
        run = j - i
        if run < 5:  # literal-only token (only safe as last token)
            out.append(run << 4)
            out += data[i:j]
        elif run < 20:  # match length = run-1 = tok_ml + 4
            out.append((1 << 4) | (run - 1 - 4))
            out.append(data[i])
            out += struct.pack('<H', 1)
        else:  # match length = 15 + ext + 4
            out.append((1 << 4) | 15)
            out.append(data[i])
            out += struct.pack('<H', 1)
            rem = run - 1 - 19
            while rem >= 255:
                out.append(255)
                rem -= 255
            out.append(rem)
        i = j
    out += bytes([len(last) << 4]) + last
    assert len(out) <= BLKSZ
    return bytes(out).rjust(BLKSZ, bytes(1))


class FakeImage:
    def __init__(self, data):
        self.data = bytearray(data)

    def read(self, offset, length):
        return bytes(self.data[offset:offset + length])  # short past end


class FakeFS:
    def __init__(self, image):
        self.blksz = BLKSZ
        self.blkszbits = 12
        self.image = image


def _nblk(pack_entries, j):
    """Kernel backward scan: nblk for entry j within its pack."""
    nblk, i = 1, j
    while i > 0:
        i -= 1
        if pack_entries[i][0] == 2:  # NONHEAD
            i -= pack_entries[i][1]
        if i >= 0:
            nblk += 1
    return nblk


def encode_indexes(entries, advise):
    """entries: [(typ, lo, pblk)]. Return index bytes for ebase=64."""
    totalidx = len(entries)
    compacted_2b = (totalidx // 16) * 16 if advise & 1 else 0
    rest = totalidx - compacted_2b
    out = bytearray()
    offset = 0
    for count, encodebits, packsize in ((compacted_2b, 14, 32), (rest, 16, 8)):
        per_pack = (packsize - 4) * 8 // encodebits
        for pk in range((count + per_pack - 1) // per_pack):
            pack = entries[offset + pk * per_pack:offset + (pk + 1) * per_pack]
            whole = 0
            for j, (typ, lo, _pblk) in enumerate(pack):
                whole |= (lo | (typ << 12)) << (encodebits * j)
            blkaddr = pack[0][2] - _nblk(pack, 0) if pack else 0
            # every non-NONHEAD in the pack shares one blkaddr; use the
            # first such entry's derived base, which all others must agree on
            for j, (typ, lo, pblk) in enumerate(pack):
                if typ != 2:
                    blkaddr = pblk - _nblk(pack, j)
                    break
            out += whole.to_bytes(packsize - 4, 'little') + struct.pack('<I', blkaddr)
        offset += count
    return bytes(out)


def make_inode(size, entries, blocks, advise=1, algbyte=0, clusterbits_byte=0):
    """blocks: {pblk: bytes} stored at pblk*BLKSZ (zero-padded to BLKSZ)."""
    image = bytearray(max(blocks) * BLKSZ + BLKSZ) if blocks else bytearray(4096)
    for pblk, data in blocks.items():
        image[pblk * BLKSZ:pblk * BLKSZ + len(data)] = data
    hdr = bytearray(8)
    hdr[4:6] = struct.pack('<H', advise)
    hdr[6] = algbyte
    hdr[7] = clusterbits_byte
    image[ILOC + ISIZE:ILOC + ISIZE + 8] = hdr  # hdr_off = 56
    image[ILOC + ISIZE + 8:ILOC + ISIZE + 8 + len(encode_indexes(entries, advise))] = \
        encode_indexes(entries, advise)
    ino = Inode.__new__(Inode)
    ino.fs = FakeFS(FakeImage(image))
    ino.nid, ino.iloc, ino.isize, ino.xattr_isize = 1, ILOC, ISIZE, 0
    ino.size, ino.datalayout, ino.startblk = size, 3, 0
    return ino


class TestCompact(unittest.TestCase):
    def test_head_then_plain_at_clusterofs_337(self):
        # PLAIN lcn 2, lo=337: HEAD decompresses to 8192+337 bytes, PLAIN
        # supplies the rest from its physical block start.
        head, tail = b'X' * (2 * BLKSZ + 337), b'P' * 567
        ino = make_inode(len(head) + len(tail),
                         [(1, 0, 10), (2, 1, 10), (0, 337, 20)],
                         {10: lz4_encode(head), 20: tail})
        self.assertEqual(ino.read_data(), head + tail)

    def test_mixed_heads_equal_length(self):
        # Two HEADs decompressing to the same length but different bytes:
        # catches reading both from the first physical block.
        a, b = b'A' * BLKSZ, b'B' * BLKSZ
        ino = make_inode(2 * BLKSZ, [(1, 0, 10), (3, 0, 11)],
                         {10: lz4_encode(a), 11: lz4_encode(b)})
        self.assertEqual(ino.read_data(), a + b)

    def test_head_spanning_nonhead_then_second_head(self):
        a, b = b'A' * (2 * BLKSZ), b'B' * BLKSZ
        ino = make_inode(3 * BLKSZ, [(1, 0, 10), (2, 1, 10), (1, 0, 11)],
                         {10: lz4_encode(a), 11: lz4_encode(b)})
        self.assertEqual(ino.read_data(), a + b)

    def test_zero_plain_tail(self):
        head = b'A' * BLKSZ
        ino = make_inode(BLKSZ + 100, [(1, 0, 10), (0, 0, 20)],
                         {10: lz4_encode(head), 20: b'\x00' * 100})
        self.assertEqual(ino.read_data(), head + b'\x00' * 100)

    def test_zero_length_tail_marker(self):
        # Last entry starts exactly at EOF: zero bytes, pblk unused.
        data = b'A' * BLKSZ + b'\x00' * 100
        ino = make_inode(len(data), [(1, 0, 10), (0, 100, 99)],
                         {10: lz4_encode(data)})
        self.assertEqual(ino.read_data(), data)

    def test_truncated_plain_block(self):
        ino = make_inode(BLKSZ + 100, [(1, 0, 10), (0, 0, 20)],
                         {10: lz4_encode(b'A' * BLKSZ), 20: b'\x00' * 100})
        ino.fs.image.data = ino.fs.image.data[:11 * BLKSZ]  # drop PLAIN block
        with self.assertRaises(EROFSError):
            ino.read_data()

    def test_truncated_compressed_block(self):
        ino = make_inode(BLKSZ, [(1, 0, 10)], {10: lz4_encode(b'A' * BLKSZ)})
        ino.fs.image.data = ino.fs.image.data[:10 * BLKSZ + 100]
        with self.assertRaises(EROFSError):
            ino.read_data()

    def test_truncated_index_area(self):
        ino = make_inode(BLKSZ, [(1, 0, 10)], {10: lz4_encode(b'A' * BLKSZ)})
        ino.fs.image.data = ino.fs.image.data[:ILOC + ISIZE + 10]  # < 8 index bytes
        with self.assertRaises(EROFSError):
            ino.read_data()

    def test_malformed_mappings(self):
        cases = [
            ([(2, 1, 10), (1, 0, 11)], 2 * BLKSZ, {}),          # first NONHEAD
            ([(1, 0, 10), (2, 0x800, 10)], 2 * BLKSZ, {}),      # CBLKCNT, non-big
            ([(0, 10, 20)], 100, {20: b'z' * 100}),             # first start != 0
            ([(1, 0, 10), (0, 100, 20)], 4100,                  # start > size
             {10: lz4_encode(b'A' * 4100), 20: b'P'}),
            ([(1, 0, 10), (0, 0, 20)], BLKSZ + 1,               # HEAD short
             {10: lz4_encode(b'A' * 100), 20: b'P'}),
        ]
        for entries, size, blocks in cases:
            with self.subTest(entries=entries), self.assertRaises(EROFSError):
                make_inode(size, entries, blocks).read_data()

    def test_unsupported_advise_and_clusterbits(self):
        for kw in ({'advise': 0x2}, {'advise': 0x10}, {'clusterbits_byte': 0x80}):
            with self.subTest(kw=kw), self.assertRaises(EROFSError):
                make_inode(BLKSZ, [(1, 0, 10)], {10: lz4_encode(b'A' * BLKSZ)}, **kw).read_data()

    def test_2b_section_plain_only(self):
        blocks = {20 + i: bytes([i]) * BLKSZ for i in range(20)}
        entries = [(0, 0, 20 + i) for i in range(20)]
        ino = make_inode(20 * BLKSZ, entries, blocks)
        self.assertEqual(ino.read_data(), b''.join(blocks.values()))

    def test_empty(self):
        self.assertEqual(make_inode(0, [], {}).read_data(), b'')


if __name__ == '__main__':
    unittest.main()
