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
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import package_release
import panel
from test_panel import mock, serve, params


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
                     '.firefly-work-private/Firefly-Grid.zip', '.firefly-check/test.png', '.firefly-data/state.tmp', '.firefly-data/tasks.log',
                     '.git/config', 'output/Firefly/wide_00001_.png', 'web/debug.log'):
            path = self.folder / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b'private-local-test')
        destination = package_release.build(self.folder)
        self.assertEqual(destination.name, f'FireflyWorkbench-{panel.VERSION}.zip')
        with zipfile.ZipFile(destination) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), ['FireflyWorkbench/' + name for name in package_release.FILES])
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
        for name in ('README.md', 'CHANGELOG.md', '快速指南.txt', 'web/index.html', 'Start_Image.cmd', 'Start_Firefly.cmd', 'Install_Translation.cmd'):
            self.assertIn(version, (ROOT / name).read_text(encoding='utf-8'))
        elements = Elements()
        elements.feed((ROOT / 'web/index.html').read_text(encoding='utf-8'))
        self.assertEqual(len(set(elements.ids)), len(elements.ids))
        script = '\n'.join((ROOT / ('web/'+module+'.js')).read_text(encoding='utf-8') for module in ('app','queue','gallery','workshop','assistant','optimizer'))
        self.assertFalse(set(re.findall(r"\$\('([^']+)'\)", script)) - set(elements.ids))
        self.assertNotIn('localStorage', script)
        workshop = Elements()
        workshop.feed((ROOT / 'web/workshop.html').read_text(encoding='utf8'))
        self.assertEqual(len(set(workshop.ids)), len(workshop.ids))
        self.assertFalse(set(re.findall(r'\$\("#([A-Za-z]+)"\)', script)) - set(workshop.ids))
        for route in ('generate', 'status', 'state', 'privacy', 'draft', 'forget', 'translate', 'tasks', 'enqueue', 'task', 'gallery', 'art'):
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

    def test_restart_panel_process_after_lost_reply(self):
        # The service remains alive across two real panel processes. No test
        # wrapper replaces the dispatcher, the installation lock or the launcher.
        service = mock()
        service.mode = 'lost'
        serve(service)
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        config = dict(port=service.server_port, root=str(self.folder))
        (self.folder / 'main.py').touch()
        (self.folder / 'folder_paths.py').touch()
        (self.folder / '.firefly-local.json').write_text(json.dumps(config))
        data = self.folder / '.firefly-data'
        store = panel.Store(data)
        store.task(store.revision, 'pause', '', False)
        store.enqueue(store.revision, 'f'*32, params(), 2, False, service.server_port)

        def launch():
            lock = data / 'panel.lock'
            previous = json.loads(lock.read_bytes()[1:])['id'] if lock.exists() else None
            proc = subprocess.Popen([sys.executable, '-I', '-B', '-S', '-X', 'utf8', 'panel.py', '--start-comfy'],
                                    cwd=self.folder, env=dict(os.environ, FIREFLY_NO_BROWSER='1'),
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.addCleanup(stop, proc)
            for _ in range(200):
                if proc.poll() is not None:
                    self.fail(proc.stdout.read().decode('utf8', 'replace'))
                try:
                    with lock.open('rb') as stream:
                        stream.seek(1)  # Byte zero holds the Windows installation lock.
                        info = json.loads(stream.read(512))
                    if info['id'] != previous:
                        return proc, info['port']
                except (OSError, ValueError, KeyError):
                    pass
                time.sleep(.05)
            self.fail('No panel instance after 10 seconds')

        def stop(proc):
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)
            proc.stdout.close()

        def call(port, path, **body):
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
            try:
                conn.request('POST', '/'+path, json.dumps(body), {
                    'Origin': f'http://127.0.0.1:{port}', 'X-Firefly':'1', 'Content-Type':'application/json'})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                return json.loads(response.read())
            finally:
                conn.close()

        first, port = launch()
        result = self.start_once()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f'http://127.0.0.1:{port}/'.encode(), result.stdout)
        self.assertFalse(service.posts)
        call(port, 'task', revision=call(port, 'state')['revision'], action='resume', ticket='', confirm=False)
        for _ in range(120):
            if service.posts:
                break
            time.sleep(.05)
        self.assertEqual(len(service.posts), 1)
        stop(first)
        self.assertIsNotNone(panel.Store(data).active)
        service.mode = ''
        service.polls = 2
        second, port = launch()
        for _ in range(120):
            state = call(port, 'state')
            if state['history']:
                break
            time.sleep(.05)
        self.assertEqual(len(state['history']), 1)
        # An accepted job can be reconciled, but the next one needs a fresh opt-in.
        time.sleep(1)
        self.assertTrue(call(port, 'tasks', revision=state['revision'])['paused'])
        self.assertEqual(len(service.posts), 1)
        call(port, 'task', revision=state['revision'], action='resume', ticket='', confirm=False)
        for _ in range(180):
            state = call(port, 'state')
            if len(state['history']) == 2:
                break
            if len(service.posts) == 2 and state['active']:
                call(port, 'status', ticket=state['active']['ticket'])
            time.sleep(.05)
        self.assertEqual(len(state['history']), 2)
        self.assertEqual([job['prompt']['5']['inputs']['seed'] for job in service.posts], [4294967295, 0])
        stop(second)
        self.assertFalse(panel.Store(data).pending)

    def test_image_entry_never_launches_comfy(self):
        self.isolated_entry(True)

    def test_isolated_entry(self):
        self.isolated_entry(False)

    def isolated_entry(self, images):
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
            'def forbidden(*a): raise AssertionError("No GPU service for image processing")\n'
            'app.startup.ensure = forbidden\n'
            'assert not ("--images" in sys.argv and "--start-comfy" in sys.argv)\n'
            'app.main()\n', encoding='utf-8')
        launcher = 'Start_Image.cmd' if images else 'Start_Firefly.cmd'
        cmd = (['cmd.exe', '/d', '/c', launcher] if os.name == 'nt' else
               [sys.executable, '-I', '-B', '-S', 'panel.py'] + (['--images'] if images else []))
        env = dict(os.environ, FIREFLY_NO_BROWSER='1', FIREFLY_PYTHON=sys.executable)
        with subprocess.Popen(cmd, cwd=self.folder, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as process:
            banner = process.stdout.readline()
            match = re.search(rb'http://127\.0\.0\.1:(\d+)/', banner)
            self.assertIsNotNone(match, banner)
            self.assertEqual(b'#images' in banner, images)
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
