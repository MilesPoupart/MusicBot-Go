"""Run on the router from /opt/musicbot-go. All writes use temporary storage."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import archive


class ArchiveTest(unittest.TestCase):
    def test_verified_name_and_conflict(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as src:
            src.write(b'example')
            src.flush()
            with patch.object(archive, 'directory', lambda: os.open(tmp, os.O_DIRECTORY)):
                name = archive.archive(src, '演出:Live.flac')
                self.assertEqual(name, '演出_Live [50d858e0985ecc7f].flac')
                self.assertEqual(archive.archive(src, '演出:Live.flac'), name)
                target = Path(tmp, name)
                self.assertEqual(target.read_bytes(), b'example')
                target.write_bytes(b'other')
                with self.assertRaises(OSError):
                    archive.archive(src, '演出:Live.flac')
                self.assertEqual(target.read_bytes(), b'other')
                self.assertEqual(os.listdir(tmp), [name])

    def test_wrong_share(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(archive, 'mount', tmp):
            with self.assertRaises(OSError):
                archive.directory()
            self.assertFalse(os.listdir(tmp))


if __name__ == '__main__':
    unittest.main()
