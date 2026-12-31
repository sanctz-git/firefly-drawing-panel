"""Bounded PNG transport tests. No real files from the user's output directory."""
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import firefly_images as images
from firefly_models import Problem


def chunk(tag, data):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))


def sample(alpha=False):
    pixel = b'\x21\x33\x55' + (b'\x80' if alpha else b'')
    header = struct.pack('>IIBBBBB', 768, 384, 8, 6 if alpha else 2, 0, 0, 0)
    stream = zlib.compress((b'\0' + pixel * 768) * 384)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'tEXt', b'prompt\0private-text')
            + chunk(b'IDAT', stream[:10]) + chunk(b'IDAT', stream[10:]) + chunk(b'IEND', b''))


class Images(unittest.TestCase):
    def setUp(self):
        self.item = dict(p=dict(width=768, height=384, preset='wide'), file='wide_00042_.png')
        self.fetch = Mock(return_value=sample())
        tmp = tempfile.TemporaryDirectory(prefix='.firefly-images-', dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / 'Firefly'
        self.folder.mkdir()
        self.path = self.folder / self.item['file']

    def test_original_is_exact_and_only_fetches_output(self):
        self.assertEqual(images.check_folder(str(self.folder)), self.folder)
        self.assertEqual(images.image(self.item, self.fetch, self.folder), sample())
        self.fetch.assert_called_once_with('/view?filename=wide_00042_.png&subfolder=Firefly&type=output', png=True)
        self.assertFalse(list(self.folder.iterdir()))

    def test_rgb_rgba_thumbnails_without_metadata_or_files(self):
        for alpha in (False, True):
            self.fetch.return_value = sample(alpha)
            for provider in (None, images.Image):
                with patch.object(images, 'Image', provider):
                    thumb = images.image(self.item, self.fetch, self.folder, True)
                self.assertEqual(struct.unpack_from('>IIBB', thumb, 16), (240, 120, 8, 6 if alpha else 2))
                self.assertNotIn(b'private-text', thumb)
                if provider is None:
                    length = struct.unpack_from('>I', thumb, 33)[0]
                    raw = zlib.decompress(thumb[41:41+length])
                    pixel = b'\x21\x33\x55' + (b'\x80' if alpha else b'')
                    self.assertEqual(raw, (b'\x00' + pixel * 240) * 120)
        self.assertFalse(list(self.folder.iterdir()))

    def test_unfilter_reference_rows(self):
        row = [210, 65, 39, 80, 128, 48, 17, 91, 254]
        prev = [12, 110, 41, 155, 83, 67, 94, 102, 148]
        for method in range(5):
            encoded = bytearray()
            for i, value in enumerate(row):
                up = prev[i]
                left = row[i-3] if i >= 3 else 0
                corner = prev[i-3] if i >= 3 else 0
                paeth = min((left, up, corner), key=lambda v: abs(v - (up + left - corner)))
                predictor = [0, left, up, (left + up) // 2, paeth][method]
                encoded.append((value - predictor) % 256)
            images._restore(encoded, prev, 3, method)
            self.assertEqual(list(encoded), row)

    def test_offline_gallery_requires_registered_png_and_local_root(self):
        with self.assertRaises(Problem):
            images.image(self.item, None, self.folder)
        self.path.write_bytes(sample(True))
        self.assertEqual(images.image(self.item, None, self.folder), sample(True))
        self.assertNotIn(b'private-text', images.image(self.item, None, self.folder, True))
        for bad in ('../other.png', 'wide_00042_.png:other', 'portrait_00042_.png'):
            with self.assertRaises(Problem):
                images.image(dict(self.item, file=bad), None, self.folder)
        self.path.write_bytes(b'not png')
        with self.assertRaises(Problem):
            images.image(self.item, None, self.folder)

    def test_bad_paths_are_never_requested(self):
        for name in ('../wide_1.png', 'wide_1.png.exe', 'portrait_1.png', 'wide_1.png:stream',
                     'wide_1.png?type=input', 'wide_1.png\n', 'wide_1.PNG', 'wide_1.png/..', 1):
            with self.assertRaises(Problem):
                images.image(dict(self.item, file=name), self.fetch, self.folder)
        for folder in ('./Firefly', self.folder.parent / 'private', self.folder / '..' / 'Firefly'):
            with self.assertRaises(Problem):
                images.image(self.item, self.fetch, folder)
        self.path.mkdir()
        with self.assertRaises(Problem):
            images.image(self.item, self.fetch, self.folder)
        self.fetch.assert_not_called()

    def test_reparse_and_hard_links(self):
        private = self.folder.parent / 'unrelated.png'
        private.write_bytes(sample())
        with patch.object(Path, 'lstat', return_value=Mock(st_mode=stat.S_IFDIR,
                                                         st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            with self.assertRaises(Problem):
                images.check_folder(self.folder)
        try:
            os.link(private, self.path)
        except OSError:
            self.skipTest('Filesystem does not support hard links')
        with self.assertRaises(Problem):
            images.image(self.item, self.fetch, self.folder)
        self.fetch.assert_not_called()

    def test_replaced_file_and_invalid_png(self):
        def replaced(*args, **kwargs):
            self.path.write_bytes(sample())
            return sample()
        with self.assertRaises(Problem):
            images.image(self.item, replaced, self.folder)
        png = sample()
        wrong_size = dict(self.item, p=dict(self.item['p'], width=1024))
        with self.assertRaises(Problem):
            images.image(wrong_size, self.fetch, self.folder)
        for invalid in (b'', b'<html>', png[:-1], png + b'payload', png[:32] + b'X' + png[33:],
                        png[:33] + chunk(b'IDAT', zlib.compress(b'x' * 1_000_000)) + png[-12:],
                        png[:33] + chunk(b'IDAT', zlib.compress(b'\x05' * (384 * (768 * 3 + 1)))) + png[-12:],
                        png[:33] + chunk(b'acTL', b'animation') + png[33:]):
            self.fetch.return_value = invalid
            with self.assertRaises(Problem):
                images.image(self.item, self.fetch, self.folder, True)


if __name__ == '__main__':
    unittest.main()
