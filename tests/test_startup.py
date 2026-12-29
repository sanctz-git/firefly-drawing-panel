"""One-click regressions. All services are temporary loopback fixtures."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import panel
import firefly_paths as paths
import firefly_startup as start
import firefly_translation as translation
from test_panel import mock, serve


class StartupTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=ROOT, prefix='.firefly-startup-')
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.root = self.home / '中文 & test !' / 'ComfyUI'
        self.root.mkdir(parents=True)
        for name in ('main.py', 'folder_paths.py'):
            (self.root / name).touch()
        self.python = self.root.parent / 'python_embedded/python.exe'
        self.python.parent.mkdir()
        self.python.touch()
        for item in (patch.object(paths, 'HERE', self.home), patch.object(paths, '_locations', return_value=[]),
                     patch.dict(os.environ, FIREFLY_COMFY_PYTHON=''), redirect_stdout(io.StringIO())):
            item.__enter__()
            self.addCleanup(item.__exit__, None, None, None)

    def test_configured_path_with_spaces_and_nondefault_port(self):
        for root in (self.root, self.root.parent):
            (self.home / paths.CONFIG).write_text(json.dumps(dict(root=str(root), port=8899)), encoding='utf-8-sig')
            self.assertEqual(start.settings(), (self.root, 8899))
        args, cwd = start.command(*start.settings())
        self.assertEqual(cwd, self.root.parent)
        self.assertEqual(args[0], str(self.python))
        self.assertIn(str(self.root / 'main.py'), args)
        self.assertIn('--windows-standalone-build', args)
        self.assertEqual(args[args.index('--listen') + 1], '127.0.0.1')
        self.assertEqual(args[args.index('--port') + 1], '8899')
        self.assertIn('--disable-auto-launch', args)
        self.assertIn('-B', args)

    def test_bad_config_never_launches_default(self):
        for raw in ('{', '[]', '{"port":0}', '{"port":true}', '{"port":65536}', '{"root":"../ComfyUI"}'):
            (self.home / paths.CONFIG).write_text(raw, encoding='utf-8')
            with self.assertRaises((ValueError, start.StartupError)):
                start.settings()
        with self.assertRaisesRegex(start.StartupError, '未发现'):
            start.command(None, 8188)

    def test_venv_and_missing_python(self):
        self.python.unlink()
        with self.assertRaisesRegex(start.StartupError, 'Python'):
            start.command(self.root, 8188)
        venv = self.root / '.venv/Scripts/python.exe'
        venv.parent.mkdir(parents=True)
        venv.touch()
        args, cwd = start.command(self.root, 8188)
        self.assertEqual(args[0], str(venv))
        self.assertEqual(cwd, self.root)
        self.assertNotIn('--windows-standalone-build', args)
        with patch.dict(os.environ, FIREFLY_COMFY_PYTHON='python.exe'):
            with self.assertRaisesRegex(start.StartupError, 'FIREFLY_COMFY_PYTHON'):
                start.command(self.root, 8188)

    def backend(self):
        server = mock()
        serve(server)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_warm_or_legacy_never_spawns(self):
        server = self.backend()
        with patch.object(start.subprocess, 'Popen') as launch:
            for server.legacy in (False, True):
                start.ensure(None, server.server_port, self.home)
            launch.assert_not_called()
        self.assertFalse(server.posts)
        self.assertTrue(all(method == 'GET' for method, _ in server.calls))

    def test_conflicting_port_rejects_redirect_and_preserves_service(self):
        server = self.backend()
        server.mode = 'redirect'
        with patch.object(start.subprocess, 'Popen') as launch:
            with self.assertRaisesRegex(start.StartupError, '占用'):
                start.ensure(self.root, server.server_port, self.home)
            launch.assert_not_called()
        self.assertEqual(server.calls, [('GET', '/api/system_stats')])
        server.mode = ''
        self.assertTrue(start.ready(server.server_port, None, time.monotonic()+3))

    def test_wrong_install_or_partial_service(self):
        stats = dict(system=dict(comfyui_version='0.50', argv=[str(self.home / 'other/main.py')]))
        for second, error in [({}, '占用'), (dict(CLIPTextEncode=dict(output=['CONDITIONING'])), '不符')]:
            with patch.object(start, 'available', return_value=False), patch.object(
                    start, 'read_json', side_effect=[stats, second]), self.assertRaisesRegex(start.StartupError, error):
                start.ready(8000, self.root, time.monotonic()+2)

    def test_cold_spawn_wait_and_log(self):
        with patch.object(start, 'ready', side_effect=[False, False, True]), patch.object(
                start.subprocess, 'Popen') as launch, patch.object(start.time, 'sleep') as sleep:
            launch.return_value.pid = 99
            launch.return_value.poll.return_value = None
            start.ensure(self.root, 8042, self.home)
            launch.assert_called_once()
            sleep.assert_called_once()
            self.assertEqual(launch.call_args.kwargs['cwd'], self.root.parent)
            self.assertFalse(launch.call_args.kwargs.get('shell'))
            self.assertFalse((self.home / 'comfy-8042.pid').exists())
            self.assertTrue((self.home / 'comfy-8042.log').is_file())

    def test_failure_or_timeout_never_kills_or_restarts_loading_child(self):
        with patch.object(start, 'ready', return_value=False), patch.object(start.subprocess, 'Popen') as launch:
            launch.return_value.pid = 99
            launch.return_value.poll.return_value = 7
            with self.assertRaisesRegex(start.StartupError, '退出码 7'):
                start.ensure(self.root, 8100, self.home)
            launch.return_value.poll.return_value = None
            with self.assertRaisesRegex(start.StartupError, '超时'):
                start.ensure(self.root, 8200, self.home, timeout=0.01)
            with patch.object(start, 'alive', return_value=True), self.assertRaisesRegex(start.StartupError, '超时'):
                start.ensure(self.root, 8200, self.home, timeout=0.01)
            self.assertEqual(launch.call_count, 2)
            launch.return_value.kill.assert_not_called()
            launch.return_value.terminate.assert_not_called()

    def test_repeated_panel_launch_checks_identity_and_version(self):
        server = panel.ThreadingHTTPServer((start.HOST, 0), panel.Panel)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.instance = dict(id='abc', port=server.server_port, version=panel.VERSION, comfy=panel.COMFY)
        serve(server)
        def lock(**changes):
            return io.BytesIO(b' ' + json.dumps(dict(server.instance, **changes)).encode())
        self.assertEqual(panel.running_panel(lock()), server.server_port)
        for f in (lock(version='1.1.1'), lock(id='other'), lock(comfy=0), io.BytesIO(b' 8080')):
            with self.assertRaises(start.StartupError):
                panel.running_panel(f)

    def test_concurrent_start_returns_without_second_launch(self):
        with patch.object(panel, 'DATA', self.home), patch.object(panel, 'acquire', return_value=False), \
                patch.object(start, 'ensure') as ensure, patch.object(panel, 'open_panel') as op:
            panel.main(True)
            ensure.assert_not_called()
            op.assert_not_called()

    def test_open_only_local_panel(self):
        with patch.dict(os.environ, FIREFLY_NO_BROWSER='0'), patch.object(
                panel.os, 'startfile', create=True) as windows, patch.object(panel.webbrowser, 'open') as other:
            panel.open_panel(51234)
            opener = windows if os.name == 'nt' else other
            opener.assert_called_once_with('http://127.0.0.1:51234/')

    def test_previous_translation_requires_explicit_local_choice(self):
        flag = self.home / 'reuse'
        with patch.object(translation, 'REUSE', flag), patch.object(translation, 'complete', return_value=False), \
                patch.object(translation, 'previous_available', return_value=True):
            self.assertIsNone(translation.environment())
            flag.write_text('any other folder', encoding='utf-8')
            self.assertIsNone(translation.environment())
            flag.write_text(str(translation.PREVIOUS), encoding='utf-8')
            self.assertEqual(translation.environment(), translation.PREVIOUS / translation.EXECUTABLE)
            with patch.object(translation, 'complete', return_value=True):
                self.assertEqual(translation.environment(), translation.PYTHON)


if __name__ == '__main__':
    unittest.main()
