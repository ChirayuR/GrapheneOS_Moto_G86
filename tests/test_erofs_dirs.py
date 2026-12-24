"""Tests for tools/erofs.py EROFS.listdir per-block tables.

Run: python3 -m unittest tests.test_erofs_dirs -v
Uses a 32-byte block size and a stubbed inode() so no image is needed.
"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.erofs import EROFS, EROFSError

BLKSZ = 64


def make_block(entries, pad=True):
    """entries: [(nid, name_bytes, ftype)] -> one block, nameoffs block-relative."""
    table_size = 12 * len(entries)
    blob = b''
    records = []
    for nid, name, ftype in entries:
        records.append(struct.pack('<QHBB', nid, table_size + len(blob), ftype, 0))
        blob += name
    block = b''.join(records) + blob
    return block.ljust(BLKSZ, b'\0') if pad else block


class FakeInode:
    def __init__(self, data, is_dir=True):
        self._data = data
        self.is_dir = is_dir

    def read_data(self):
        return self._data


def make_fs(data, is_dir=True):
    fs = EROFS.__new__(EROFS)
    fs.blksz = BLKSZ
    fs.inode = lambda nid: FakeInode(data, is_dir)
    return fs


class TestListdir(unittest.TestCase):
    def test_independent_per_block_tables(self):
        # Block 1: 1 entry (table 12). Block 2: 2 entries (table 24),
        # nameoffs restarting at 24, not continuing from block 1.
        data = make_block([(2, b'first', 1)]) + make_block(
            [(3, b'second', 1), (4, b'third', 2)])
        self.assertEqual(make_fs(data).listdir(1),
                         [(2, 'first', 1), (3, 'second', 1), (4, 'third', 2)])

    def test_partial_final_block(self):
        # Final block is 19 bytes (< BLKSZ), table 12 + 7 name bytes.
        data = make_block([(2, b'first', 1)]) + make_block([(3, b'lastone', 1)], pad=False)
        self.assertEqual(len(data) % BLKSZ, 19)
        self.assertEqual(make_fs(data).listdir(1), [(2, 'first', 1), (3, 'lastone', 1)])

    def test_malformed_table_size(self):
        for table in (0, 13, BLKSZ):
            block = bytearray(make_block([(2, b'x', 1)]))
            struct.pack_into('<H', block, 8, table)
            with self.subTest(table=table), self.assertRaises(EROFSError):
                make_fs(bytes(block)).listdir(1)

    def test_malformed_nameoff(self):
        # nameoff inside the table, non-monotonic, and past block end.
        for records in ([(2, 0), (3, 12)], [(2, 24), (3, 12)], [(2, BLKSZ), (3, BLKSZ + 1)]):
            block = b''.join(struct.pack('<QHBB', nid, off, 1, 0) for nid, off in records) + b'abcd'
            block = block.ljust(BLKSZ, b'\0')
            with self.subTest(records=records), self.assertRaises(EROFSError):
                make_fs(block).listdir(1)

    def test_malformed_name(self):
        # Empty name (start == next start) and a name containing '/'.
        block = struct.pack('<QHBB', 2, 24, 1, 0) + struct.pack('<QHBB', 3, 24, 1, 0) + b'ab'
        with self.assertRaises(EROFSError):
            make_fs(block.ljust(BLKSZ, b'\0')).listdir(1)
        block = struct.pack('<QHBB', 2, 12, 1, 0) + b'a/b'
        with self.assertRaises(EROFSError):
            make_fs(block.ljust(BLKSZ, b'\0')).listdir(1)

    def test_short_trailing_block(self):
        data = make_block([(2, b'first', 1)]) + b'\0' * 5
        with self.assertRaises(EROFSError):
            make_fs(data).listdir(1)

    def test_duplicate_names_preserved(self):
        data = make_block([(2, b'dup', 1), (3, b'dup', 1)]) + make_block([(4, b'dup', 2)])
        self.assertEqual(make_fs(data).listdir(1),
                         [(2, 'dup', 1), (3, 'dup', 1), (4, 'dup', 2)])

    def test_empty_and_non_dir(self):
        self.assertEqual(make_fs(b'').listdir(1), [])
        with self.assertRaises(EROFSError):
            make_fs(b'', is_dir=False).listdir(1)


if __name__ == '__main__':
    unittest.main()
