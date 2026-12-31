"""Portable-only checks, separate from the light release's regression suite."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import components
import finish
import pack
import verify


class Portable(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=components.CACHE, prefix='验证 ')
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def test_pins(self):
        for digest, url in components.INPUTS.values():
            self.assertRegex(digest, r'^[a-f0-9]{64}$')
            self.assertTrue(url.startswith(('https://', 'Local conversion')))
        for name in components.MODELS:
            self.assertIn(name, components.INPUTS)

    def test_sources_exclude_user_files(self):
        for p in ['ComfyUI/user/default/settings.json', 'ComfyUI/input/photo.png', 'ComfyUI/output/test.png',
                  'ComfyUI/.git/config', 'ComfyUI/extra_model_paths.yaml', 'ComfyUI/custom_nodes/x/a.py',
                  'ComfyUI/models/checkpoints/private.safetensors', 'ComfyUI/comfy/__pycache__/x.pyc',
                  'python_embeded/Lib/site-packages/x.dist-info/direct_url.json', 'python_embeded/Scripts/tool.exe']:
            self.assertFalse(pack.runtime_file(p), p)
        self.assertTrue(pack.runtime_file('python_embeded/python.exe'))
        self.assertTrue(pack.runtime_file('ComfyUI/LICENSE'))

    def test_parts(self):
        self.assertLess(pack.CAP, 2**31)
        p = self.root/'x.safetensors'
        p.write_bytes(bytes(range(255)))
        parts = pack.split_model(self.root, p, 'model', 64)
        self.assertEqual([i['bytes'] for i in parts], [64,64,64,63])
        self.assertEqual(b''.join((self.root/i['name']).read_bytes() for i in parts), p.read_bytes())
        for i in parts:
            self.assertEqual(i['sha256'], components.sha(self.root/i['name']))

    def test_two_gib_rejected(self):
        from unittest.mock import Mock
        path = Mock()
        path.stat.return_value.st_size = 2**31
        with self.assertRaises(ValueError):
            pack.record(path)

    def test_bad_archive_path(self):
        with zipfile.ZipFile(io.BytesIO(),'w') as z:
            for k in ('../image', '/absolute', 'G:/other', 'foo\\bar', 'a/../other'):
                with self.assertRaises(ValueError):
                    pack.put(z, {}, k, b'data')

    def test_installed_file_manifest(self):
        p = self.root/'中文'
        p.write_bytes(b'1234')
        pack.dump(self.root/'FILES.json', {p.name: [4, components.sha(p)]})
        verify.check(self.root, True)
        (self.root/'history').touch()
        with self.assertRaises(ValueError):
            verify.check(self.root, True)
        verify.check(self.root, False)
        p.write_bytes(b'1235')
        with self.assertRaises(ValueError):
            verify.check(self.root, False)

    def fixture(self):
        f = self.root/'example.part01'
        f.write_bytes(bytes(range(128)))
        # Test the 128-byte installer fixture without a private build cache.
        # No production input checks are changed or license files distributed.
        from unittest.mock import patch
        with patch.object(finish, 'checked', return_value=components.HERE/'第三方说明.md') as notice:
            finish.tools(self.root, [pack.record(f)], 128)
            notice.assert_called_once_with('OpenRAIL.md')
        self.assertNotIn(b'\r', (self.root/'SHA256SUMS.txt').read_bytes())
        return f

    def run_ps(self, *flags):
        return subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                               'Install.ps1', *flags], cwd=self.root, capture_output=True, timeout=25)

    def test_verify_and_corruption(self):
        f = self.fixture()
        r = self.run_ps('-VerifyOnly')
        self.assertEqual(r.returncode, 0, r.stderr)
        f.write_bytes(b'0'*128)
        self.assertNotEqual(self.run_ps('-VerifyOnly').returncode, 0)
        f.unlink()
        self.assertNotEqual(self.run_ps('-VerifyOnly').returncode, 0)
        self.assertFalse((self.root/'FireflyPortable').exists())

    def test_manifest_pinning(self):
        self.fixture()
        with (self.root/'Portable.json').open('ab') as f:
            f.write(b' ')
        self.assertNotEqual(self.run_ps('-VerifyOnly').returncode, 0)

    def test_existing_installation(self):
        self.fixture()
        folder = self.root/'FireflyPortable'
        folder.mkdir()
        (folder/'keep').write_bytes(b'original')
        self.assertNotEqual(self.run_ps().returncode, 0)
        self.assertEqual((folder/'keep').read_bytes(), b'original')
        self.assertFalse(list(self.root.glob('tmp-*')))

    def test_resume_on_loopback(self):
        f = self.fixture()
        data = f.read_bytes()
        f.unlink()
        partial = f.with_name(f.name+'.download')
        partial.write_bytes(data[:73])
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get('Range'))
                self.send_response(206)
                self.send_header('Content-Range', 'bytes 73-127/128')
                self.send_header('Content-Length', '55')
                self.end_headers()
                self.wfile.write(data[73:])

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            # The disposable fixture alone uses plain loopback. Shipping scripts require HTTPS.
            script = self.root/'Install.ps1'
            text = script.read_text(encoding='utf-8-sig')
            import re
            text = re.sub(r"(?m)^\$base = .*", f"$base = 'http://127.0.0.1:{server.server_port}'", text)
            script.write_text(text.replace("'=https'", "'=http'"), encoding='utf-8-sig')
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                r = self.run_ps('-VerifyOnly', '-Download')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(seen, ['bytes=73-'])
                self.assertEqual(f.read_bytes(), data)
                self.assertFalse(partial.exists())
            finally:
                server.shutdown()


if __name__ == '__main__':
    components.CACHE.mkdir(exist_ok=True)
    unittest.main(verbosity=2)
