"""No external tools. Only synthetic data and temporary directories."""
from hashlib import sha256
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import erofs_fixture as ef
from tools.erofs_control import synthetic_image, payloads as control_payloads


class SyntheticReader:
    root_nid = 0
    blksz = 4096

    def __init__(self):
        self.lz4 = set()
        self.files = ef.payloads()
        self.dirs = ['wide', 'tails']
        self.layouts = {'tails/inline.bin': 2, 'compressible.bin': 3, 'tails/mixed.bin': 3, 'long.bin': 3}
        self.facts = {'tails/mixed.bin': {'noise_tail'},
                      'long.bin': {'packed_plain', 'packed_head', 'packed_nonhead', 'packed_offset'}}

    def inode(self, nid):
        return SimpleNamespace(is_dir=True, nid=nid, size=8192 if nid == 1 else 128)

    def walk(self):
        for nid, name in enumerate(self.dirs, 1):
            yield name, nid, self.inode(nid)
        for nid, (name, value) in enumerate(self.files.items(), 10):
            if self.layouts.get(name) == 3:
                self.lz4.add(nid)
            yield name, nid, SimpleNamespace(nid=nid, size=len(value), is_reg=True,
                                            datalayout=self.layouts.get(name, 0), coverage=self.facts.get(name, set()),
                                            read_data=lambda data=value: data)


class FixtureTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = ef.main(list(map(str, args)))
        return code, json.loads(output.getvalue())

    def test_tree_and_repeated_create(self):
        folder = self.root / 'new'
        code, report = self.cli('create', folder)
        self.assertEqual(code, 0)
        self.assertEqual(report['files'], 264)
        files = {p.relative_to(folder).as_posix(): p.read_bytes()
                 for p in folder.rglob('*') if p.is_file()}
        self.assertEqual(files, ef.payloads())
        self.assertGreater(sum(len(p.name) + 12 for p in (folder/'wide').iterdir()), 8192)
        self.assertEqual(len(files['tails/mixed.bin']), 18625)
        self.assertEqual(len(set(files['tails/mixed.bin'][-6000:])), 256)
        (folder/'tiny').write_bytes(b'preserve')
        self.assertEqual(self.cli('create', folder)[0], 1)
        self.assertEqual((folder/'tiny').read_bytes(), b'preserve')

    def test_regular_file_and_size_checks(self):
        target = self.root / 'fixture.img'
        target.write_bytes(b'X')
        self.assertEqual(self.cli('verify', target)[0], 1)
        with target.open('wb') as f:
            f.truncate(ef.MAX_IMAGE + 1)
        with patch.object(ef, 'verify_image') as decode:
            self.assertEqual(self.cli('verify', target)[0], 1)
            decode.assert_not_called()
        target.write_bytes(synthetic_image())
        alias = self.root / 'link'
        alias.symlink_to(target)
        self.assertEqual(self.cli('verify', alias)[0], 1)
        self.assertEqual(self.cli('create', alias)[0], 1)
        self.assertEqual(self.cli('verify', self.root)[0], 1)
        # Structurally decodable but from another synthetic tree.
        code, result = self.cli('verify', target)
        self.assertEqual(code, 1)
        self.assertIn('unexpected path', result['error'])

    def test_missing_layouts_and_exit_status(self):
        reader = SyntheticReader()
        self.assertEqual(ef.verify_reader(reader)['status'], 'ok')
        reader.layouts.clear()
        result = ef.verify_reader(reader)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(set(result['unexercised']), ef.REQUIRED - {'flat', 'multiblock_directory'})
        with patch.object(ef, 'verify_file', return_value=result):
            self.assertEqual(self.cli('verify', 'placeholder')[0], 2)

    def test_wrong_tail_missing_last_name_duplicate_directory(self):
        reader = SyntheticReader()
        data = reader.files['tails/mixed.bin']
        reader.files['tails/mixed.bin'] = data[:-1] + bytes([data[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, 'byte mismatch'):
            ef.verify_reader(reader)
        reader = SyntheticReader()
        del reader.files['wide/entry-0255-fixture.bin']
        with self.assertRaisesRegex(ValueError, 'missing'):
            ef.verify_reader(reader)
        reader = SyntheticReader()
        reader.dirs.append('wide')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            ef.verify_reader(reader)

    def test_byte_correct_without_actual_coverage_is_partial(self):
        for fact in ('noise_tail', 'packed_plain', 'packed_head', 'packed_nonhead', 'packed_offset'):
            with self.subTest(fact=fact):
                reader = SyntheticReader()
                for facts in reader.facts.values():
                    facts.discard(fact)
                report = ef.verify_reader(reader)
                self.assertEqual(report['status'], 'partial')
                self.assertEqual(report['unexercised'], [fact])
        reader = SyntheticReader()
        reader.layouts['tails/mixed.bin'] = 0
        self.assertEqual(ef.verify_reader(reader)['unexercised'], ['noise_tail'])

    def test_ignore_eof_marker_and_unread_or_aligned_tail(self):
        rows = [(1, 0, 2), (0, 100, 3)]
        reads = {(8192, 4096), (12288, 42)}
        self.assertEqual(ef._coverage(4196, 4136, 1, rows, reads), set())
        self.assertEqual(ef._coverage(4238, 4136, 1, rows, set()), set())
        self.assertEqual(ef._coverage(4238, 4136, 1, rows, reads), {'noise_tail'})
        rows[-1] = (0, 0, 3)
        self.assertEqual(ef._coverage(4138, 4136, 1, rows, reads), set())

    def test_packed_range_requires_actual_addresses(self):
        # Base at offset 8 mod 32 gives six initial slots, then slots 6..21.
        rows = [(1, 0, n+2) for n in range(23)]
        rows[7] = (2, 1, 0)
        rows[8] = (0, 123, 10)
        reads = {(8*4096, 4096), (10*4096, 4096-123)}
        expected = {'packed_plain', 'packed_head', 'packed_offset', 'packed_nonhead'}
        self.assertEqual(ef._coverage(23*4096, 4136, 1, rows, reads), expected)
        self.assertEqual(ef._coverage(23*4096, 4136, 0, rows, reads), set())
        rows[8] = (0, 123, 11)
        self.assertEqual(ef._coverage(23*4096, 4136, 1, rows, reads),
                         {'packed_head', 'packed_nonhead'})

    def test_real_reader_trace_on_independent_small_fixture(self):
        image = synthetic_image()
        def check(fs):
            for path, nid, inode in fs.walk():
                if path == 'nested/mixed':
                    self.assertEqual(inode.read_data(), control_payloads()[path])
                    self.assertIn(nid, fs.lz4)
                    self.assertEqual(inode.coverage, {'noise_tail'})
                    return {}
            self.fail('small synthetic mixed file absent')
        with patch.object(ef, 'verify_reader', side_effect=check):
            self.assertEqual(ef.verify_image(image)['image_sha256'], sha256(image).hexdigest())
