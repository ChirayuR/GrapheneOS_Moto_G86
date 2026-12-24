"""Compact and extended inode identity fields have different owner widths."""
import struct
import unittest

from tools.erofs import Inode


class InodeOwnership(unittest.TestCase):
    def test_compact(self):
        raw = struct.pack('<6HI4I', 0, 0, 0o100644, 1, 73, 0, 0, 9,
                          0xf2345678, 0xabcd1234, 0xdeadbeef)
        inode = Inode(None, 42, raw, 0)
        self.assertEqual((inode.i_ino, inode.uid, inode.gid), (0xf2345678, 0x1234, 0xabcd))

    def test_extended(self):
        raw = struct.pack('<4HQ4IQ24x', 1, 0, 0o100600, 0, 2**33, 9,
                          0xf2345678, 70001, 80002, 0xdeadbeef)
        inode = Inode(None, 42, raw, 0)
        self.assertEqual((inode.i_ino, inode.uid, inode.gid), (0xf2345678, 70001, 80002))
