"""Synthetic reader coverage and deliberately broken readers. No host files."""
from types import SimpleNamespace
import unittest

from tools.erofs_control import BLOCK, REQUIRED, payloads, synthetic_image, verify_image, verify_reader


class FlatFake:
    """Correct oracle bytes, but no compression or inline storage exercised."""
    root_nid = 0
    blksz = BLOCK

    def __init__(self):
        self.files = payloads()
        self.dirs = ['nested']

    def inode(self, nid):
        return SimpleNamespace(nid=nid, is_dir=True, is_reg=False, size=128)

    def walk(self):
        for nid, path in enumerate(self.dirs, 1):
            yield path, nid, self.inode(nid)
        for nid, (path, data) in enumerate(self.files.items(), 10):
            node = SimpleNamespace(nid=nid, is_dir=False, is_reg=True, size=len(data),
                                   datalayout=0, read_data=lambda data=data: data)
            yield path, nid, node


class ReaderControl(unittest.TestCase):
    def test_hand_packed_control(self):
        image = synthetic_image()
        self.assertEqual(image, synthetic_image())
        result = verify_image(image)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['layouts'], {'flat': 2, 'inline': 2, 'compact': 1})
        self.assertEqual((result['files'], result['directories'], result['bytes']), (5, 2, 24114))
        self.assertEqual(set(result['observed']), REQUIRED)
        self.assertEqual(result['unexercised'], [])

    def test_real_reader_detects_same_length_corruption_in_head_and_tails(self):
        for pos in (4*BLOCK, 4*BLOCK + len(payloads()["flat"]) - 1, BLOCK+16*32+32, 8*BLOCK+3014):
            with self.subTest(pos=pos):
                image = bytearray(synthetic_image())
                image[pos] ^= 1
                with self.assertRaisesRegex(ValueError, 'byte mismatch'):
                    verify_image(bytes(image))

    def test_omissions_and_duplicates(self):
        for path in ('nested', 'nested/tiny', 'empty'):
            fs = FlatFake()
            if path == 'nested':
                fs.dirs.clear()
            else:
                del fs.files[path]
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'missing paths'):
                verify_reader(fs)
        fs = FlatFake()
        fs.dirs *= 2
        with self.assertRaisesRegex(ValueError, 'duplicate path'):
            verify_reader(fs)

    def test_extra_file(self):
        fs = FlatFake()
        fs.files['other'] = b''
        with self.assertRaisesRegex(ValueError, 'unexpected entry'):
            verify_reader(fs)

    def test_wrong_final_byte_of_equal_length_file(self):
        fs = FlatFake()
        fs.files['nested/mixed'] = fs.files['nested/mixed'][:-1] + b'?'
        with self.assertRaisesRegex(ValueError, 'byte mismatch'):
            verify_reader(fs)

    def test_missing_coverage_is_partial_even_if_every_read_matches(self):
        result = verify_reader(FlatFake())
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['observed'], ['flat', 'partial_tail'])
        self.assertEqual(set(result['unexercised']), REQUIRED - {'flat', 'partial_tail'})

    def test_compact_metadata_alone_does_not_prove_lz4(self):
        class CompactFake(FlatFake):
            def walk(self):
                for path, nid, node in super().walk():
                    if path == 'nested/mixed':
                        node.datalayout = 3
                    yield path, nid, node
        result = verify_reader(CompactFake(), required={'compact', 'lz4'})
        self.assertIn('compact', result['observed'])
        self.assertEqual(result['unexercised'], ['lz4'])
        self.assertEqual(result['status'], 'partial')

    def test_input_must_be_bytes(self):
        with self.assertRaises(TypeError):
            verify_image('file.img')
