"""Tests of the files users actually launch, without starting ComfyUI."""
import http.client
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import package_release
import panel
from test_panel import mock, serve


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        for k, value in attrs:
            if k == 'id':
                self.ids.append(value)


class Release(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=ROOT, prefix='.firefly-release-')
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name).resolve()
        for name in package_release.FILES:
            (self.folder / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / name, self.folder / name)

    def test_manifest_and_exclusions(self):
        for name in ('.firefly-data/state.json', '.firefly-local.json', '.env',
                     '.firefly-data/launcher.log', '.firefly-data/comfy-8188.pid', '.firefly-data/panel.lock',
                     '.firefly-translation/reuse-1.1.1', '.firefly-translation/zh_en/model/model.bin', '.firefly-translation/venv/python.exe',
                     '.git/config', 'output/Firefly/wide_00001_.png', 'web/debug.log'):
            path = self.folder / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b'private-local-test')
        destination = package_release.build(self.folder)
        self.assertEqual(destination.name, f'FireflyDrawingPanel-{panel.VERSION}.zip')
        with zipfile.ZipFile(destination) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), ['FireflyDrawingPanel/' + name for name in package_release.FILES])
            for name in archive.namelist():
                data = archive.read(name)
                if not name.endswith('test_release.py'):
                    self.assertNotIn(b'private-local-test', data)
                if name.endswith('.cmd'):
                    self.assertIn(b'\r\n', data)
                    self.assertNotIn(b'\r\r', data)
        with self.assertRaises(FileExistsError):
            package_release.build(self.folder)

    def test_version_and_ui_wiring(self):
        version = (ROOT / 'VERSION').read_text().strip()
        self.assertEqual(version, panel.VERSION)
        for name in ('README.md', 'CHANGELOG.md', '快速指南.txt', 'web/index.html', 'Start_Firefly.cmd', 'Install_Translation.cmd'):
            self.assertIn(version, (ROOT / name).read_text(encoding='utf-8'))
        elements = Elements()
        elements.feed((ROOT / 'web/index.html').read_text(encoding='utf-8'))
        self.assertEqual(len(set(elements.ids)), len(elements.ids))
        script = (ROOT / 'web/app.js').read_text(encoding='utf-8')
        self.assertFalse(set(re.findall(r"\$\('([^']+)'\)", script)) - set(elements.ids))
        self.assertNotIn('localStorage', script)
        for route in ('generate', 'status', 'state', 'privacy', 'draft', 'forget', 'translate'):
            self.assertIn("'" + route + "'", script)

    def start_once(self):
        cmd = (['cmd.exe', '/d', '/c', 'Start_Firefly.cmd'] if os.name == 'nt' else
               [sys.executable, '-I', '-B', '-S', '-X', 'utf8', 'panel.py', '--start-comfy'])
        env = dict(os.environ, FIREFLY_NO_BROWSER='1', FIREFLY_PYTHON=sys.executable,
                   FIREFLY_COMFY_PYTHON=sys.executable)
        return subprocess.run(cmd, cwd=self.folder, env=env, capture_output=True, timeout=20)

    def test_launcher_port_conflict_logs_and_leaves_listener_alone(self):
        service = mock()
        service.mode = 'redirect'
        serve(service)
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        (self.folder / '.firefly-local.json').write_text(json.dumps(dict(port=service.server_port)))
        result = self.start_once()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('占用', result.stdout.decode('utf-8'))
        log = (self.folder / '.firefly-data/launcher.log').read_text(encoding='utf-8')
        self.assertIn(str(service.server_port), log)
        self.assertFalse(service.posts)
        self.assertEqual(service.calls, [('GET', '/api/system_stats')])
        self.assertFalse((self.folder / '.firefly-data/state.json').exists())

    @unittest.skipUnless(os.name == 'nt', 'Windows CMD')
    def test_windows_cold_child_failure_in_custom_directory(self):
        import socket
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        root = self.folder / '我的 Comfy & Test!'
        root.mkdir()
        (root / 'folder_paths.py').touch()
        (root / 'main.py').write_text(
            'import sys, pathlib\nassert pathlib.Path.cwd() == pathlib.Path(__file__).parent\n'
            'assert sys.argv[sys.argv.index("--listen")+1] == "127.0.0.1"\n'
            f'assert sys.argv[sys.argv.index("--port")+1] == "{port}"\n'
            'print("test load failure",file=sys.stderr)\nsys.exit(17)\n', encoding='utf-8')
        (self.folder / '.firefly-local.json').write_text(json.dumps(dict(port=port, root=str(root))))
        result = self.start_once()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('退出码 17', result.stdout.decode('utf-8'))
        log = self.folder / '.firefly-data' / f'comfy-{port}.log'
        self.assertIn('test load failure', log.read_text(encoding='utf-8'))

    def test_isolated_entry(self):
        # Run the real startup code with a one-request server and a watchdog.
        # The ZIP stays unchanged. Only this temporary test copy gets a wrapper.
        entry = self.folder / 'panel.py'
        entry.rename(self.folder / 'app_entry.py')
        entry.write_text(
            'import sys, pathlib, threading, os\n'
            'sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))\n'
            'import app_entry as app\n'
            'assert sys.flags.isolated and sys.dont_write_bytecode\n'
            'app.ThreadingHTTPServer.daemon_threads = False\n'
            'app.ThreadingHTTPServer.serve_forever = app.ThreadingHTTPServer.handle_request\n'
            'guard = threading.Timer(20, os._exit, [2])\n'
            'guard.daemon = True\n'
            'guard.start()\n'
            'app.main()\n', encoding='utf-8')
        cmd = (['cmd.exe', '/d', '/c', 'Start_Firefly.cmd'] if os.name == 'nt' else
               [sys.executable, '-I', '-B', '-S', 'panel.py'])
        env = dict(os.environ, FIREFLY_NO_BROWSER='1', FIREFLY_PYTHON=sys.executable)
        with subprocess.Popen(cmd, cwd=self.folder, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as process:
            banner = process.stdout.readline()
            match = re.search(rb'http://127\.0\.0\.1:(\d+)/', banner)
            self.assertIsNotNone(match, banner)
            port = int(match[1])
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            try:
                conn.request('POST', '/state', '{}', {
                    'Origin': f'http://127.0.0.1:{port}', 'X-Firefly': '1', 'Content-Type': 'application/json'})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                data = json.loads(response.read())
                self.assertIsNone(data['active'])
                self.assertEqual(data['history'], [])
            finally:
                conn.close()
            self.assertEqual(process.wait(timeout=10), 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
