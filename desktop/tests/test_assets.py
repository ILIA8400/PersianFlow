import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import assets


class DownloadTests(unittest.TestCase):
    def test_resume_and_server_ignoring_range(self):
        for code, chunk in [(206, b'b'), (200, b'ab')]:
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / 'test'
                (Path(tmp) / 'test.part').write_bytes(b'a')
                response = MagicMock(status_code=code, headers={'Content-Length':str(len(chunk))})
                response.iter_content.return_value = [chunk]
                with patch.object(assets.requests, 'get') as get:
                    get.return_value.__enter__.return_value = response
                    assets.download('https://example.invalid', dest, hashlib.sha256(b'ab').hexdigest(),
                                    lambda x: None, lambda: False)
                    self.assertEqual(get.call_args.kwargs['headers']['Range'], 'bytes=1-')
                    self.assertEqual(dest.read_bytes(), b'ab')

    def test_corrupt_download_keeps_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(assets.requests, 'get') as get:
            dest = Path(tmp) / 'existing'
            dest.write_bytes(b'previous')
            response = MagicMock(status_code=200, headers={})
            response.iter_content.return_value = [b'corrupt']
            get.return_value.__enter__.return_value = response
            with self.assertRaises(ValueError):
                assets.download('https://example.invalid', dest, 'invalid', lambda x: None, lambda:False)
            self.assertEqual(dest.read_bytes(), b'previous')
