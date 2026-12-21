"""Run on the router from /opt/musicbot-go. All writes use temporary storage."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import archive
import nas_index


class ArchiveTest(unittest.TestCase):
    def test_shared_library(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as src:
            src.write(b'fLaCexample')
            src.flush()
            meta = dict(mid='A123456789abcd', quality='lossless', format='flac',
                        artist='Artist', title='Test', album='Album', source='Telegram')
            base = Path(tmp)
            with patch.object(archive,'directory',lambda: os.open(tmp,os.O_DIRECTORY)):
                name = archive.archive(src,'Test.flac',meta)
                self.assertEqual(name,nas_index.save(base,src,dict(meta,source='PC'))['file'])
                self.assertIsNone(nas_index.lookup(base,meta['mid'],'high'))
                self.assertIsNone(nas_index.lookup(base,'B123456789abcd','lossless'))
                self.assertEqual(len(list(base.glob('*.flac'))),1)
                self.assertTrue((base/'音乐素材清单.csv').exists())
                report = nas_index.markdown(base,'artist')
                self.assertEqual(report['count'],1)
                self.assertIn(meta['mid'],report['items'][0])
                self.assertIn('FLAC 无损',report['items'][0])
                self.assertEqual(nas_index.markdown(base,'absent')['count'],0)
                (base/name).write_bytes(b'fLaCchanged')
                with self.assertRaises(ValueError):
                    nas_index.lookup(base,meta['mid'],'lossless')
                (base/name).unlink()
                self.assertEqual(nas_index.markdown(base)['count'],0)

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

    def test_list_special_chars(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            (base/'A_(Live) [demo] #1!.flac').write_bytes(b'example')
            item=nas_index.markdown(base)['items'][0]
            self.assertIn(r'A\_\(Live\) \[demo\] \#1\!',item)

    def test_wrong_share(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(archive, 'mount', tmp):
            with self.assertRaises(OSError):
                archive.directory()
            self.assertFalse(os.listdir(tmp))


if __name__ == '__main__':
    unittest.main()
