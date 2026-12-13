"""All tests operate on isolated files, without importing the application database."""

import hashlib
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from open_webui.storage.local import FileTooLarge, LocalStorage, display_name


class UploadTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'uploads'
        self.root.mkdir()
        self.store = LocalStorage(self.root)

    def test_only_id_and_extension_on_disk(self):
        content = b'pump 402' * 30000
        key, size, digest = self.store.upload_file(io.BytesIO(content), 'file-1', 'Private Report.XLSX')
        self.assertEqual(key, 'file-1.xlsx')
        self.assertEqual(size, len(content))
        self.assertEqual(digest, hashlib.sha256(content).hexdigest())
        path = Path(self.store.get_file(key, 'file-1'))
        self.assertEqual(path.read_bytes(), content)
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        with self.assertRaises(FileExistsError):
            self.store.upload_file(io.BytesIO(b'new'), 'file-1', 'Name.xlsx')
        self.assertEqual(path.read_bytes(), content)
        self.store.delete_file(key, 'file-1')
        self.store.delete_file(key, 'file-1')
        self.assertFalse(path.exists())

    def test_legacy_and_wrong_record(self):
        original = self.root / '1234_original name.pdf'
        original.write_bytes(b'old')
        self.assertEqual(self.store.get_file(str(original), '1234'), str(original))
        for key in (
            '../1234.txt',
            str(self.root.parent / '1234.txt'),
            'other.txt',
            str(original),
            r'\\host\remote.txt',
            's3://host/file',
            '12:stream',
            '12.txt:stream',
        ):
            for func in (self.store.get_file, self.store.delete_file):
                with self.assertRaises(ValueError, msg=key):
                    func(key, '12')
        self.assertTrue(original.exists())

    def test_failure_cleans_partial_file(self):
        with self.assertRaises(FileTooLarge):
            self.store.upload_file(io.BytesIO(b'x' * 80000), 'a', 'a.txt', 70000)
        with self.assertRaises(ValueError):
            self.store.upload_file(io.BytesIO(), 'b', 'b.txt')
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == 'posix', 'POSIX file links')
    def test_links_are_never_read(self):
        outside = self.root.parent / 'private'
        outside.write_bytes(b'example')
        (self.root / 'example.txt').symlink_to(outside)
        with self.assertRaises(ValueError):
            self.store.get_file('example.txt', 'example')
        with self.assertRaises(FileExistsError):
            self.store.upload_file(io.BytesIO(b'new'), 'example', 'input.txt')
        self.store.delete_file('example.txt', 'example')
        self.assertEqual(outside.read_bytes(), b'example')
        os.link(outside, self.root / 'second.txt')
        with self.assertRaises(ValueError):
            self.store.get_file('second.txt', 'second')
        shortcut = self.root.parent / 'alias'
        shortcut.symlink_to(self.root)
        with self.assertRaises(ValueError):
            LocalStorage(shortcut)

    def test_display_name(self):
        self.assertEqual(display_name(r'C:\fakepath\café.csv'), 'café.csv')
        self.assertEqual(display_name('folder/report.xls'), 'report.xls')
        for invalid in ('..', '/folder/', 'line\nbreak', '\x00', 'x' * 513, 'hidden\u202eexe'):
            with self.assertRaises(ValueError):
                display_name(invalid)
