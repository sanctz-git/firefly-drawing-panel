"""Path and launcher checks. No ComfyUI server or model files needed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
import firefly_paths as paths


class PathTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='.firefly-paths-', dir=PROJECT)
        self.addCleanup(temp.cleanup)
        self.here = Path(temp.name)
        self.config = self.here / paths.CONFIG
        self.portable = self.here / paths.PORTABLE
        self.root = self.portable / 'ComfyUI'
        self.python = self.portable / 'python_embeded/python.exe'
        for name in ('main.py', 'folder_paths.py'):
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / name).touch()
        self.python.parent.mkdir()
        self.python.touch()
        for mock in (patch.object(paths, 'HERE', self.here),
                     patch.object(paths, '_locations', return_value=[self.here])):
            mock.start()
            self.addCleanup(mock.stop)

    def configure(self, **settings):
        self.config.write_text(json.dumps(settings, ensure_ascii=False), encoding='utf-8-sig')

    def test_no_config(self):
        data = paths.diagnose()
        self.assertEqual(data['root'], str(self.root))
        self.assertEqual(data['output'], str(self.root / 'output/Firefly'))
        self.assertEqual(data['python'], str(self.python))
        self.assertEqual(data['port'], 8188)
        self.assertFalse((self.root / 'output').exists())

    def test_explicit_paths_and_port(self):
        output = self.here / '插画 发布'
        for root in (self.portable, self.root):
            with patch.object(paths, '_locations', return_value=[]):
                self.configure(root=root.as_posix(), output=str(output), port=8288)
                data = paths.diagnose({'argv': ['ComfyUI/main.py']})
                self.assertEqual(paths.port(), 8288)
                self.assertEqual(data['root'], str(self.root))
                self.assertEqual(data['output'], str(output / 'Firefly'))

    def test_server_argv_precedes_guess(self):
        self.configure(output=str(self.here / 'stale'))
        base, target = self.here / 'base', self.here / 'actual'
        argv = [str(self.root / 'main.py'), '--base-directory', str(base)]
        with patch.object(paths, '_locations', return_value=[]):
            data = paths.diagnose({'argv': argv})
            self.assertEqual(data['root'], str(self.root))
            self.assertEqual(data['output'], str(base / 'output/Firefly'))
        argv += ['--output-directory=old', '--output-directory=' + str(target)]
        data = paths.diagnose({'argv': argv})
        self.assertEqual(data['output'], str(target / 'Firefly'))
        self.assertTrue(any('不一致' in note for note in data['notes']))

    def test_relative_output_never_guesses_working_directory(self):
        system = {'argv': ['main.py', '--output-directory', './elsewhere']}
        self.assertFalse(paths.diagnose(system)['output'])
        self.configure(output=str(self.here))
        self.assertEqual(paths.diagnose(system)['output'], str(self.here / 'Firefly'))

    def test_output_keeps_original_components_for_link_validation(self):
        base = self.here / 'custom'
        with patch.object(Path, 'resolve', return_value=self.here / 'private'):
            self.assertEqual(paths._absolute(str(base), output=True), base)
        self.assertIsNone(paths._absolute(str(base / '..' / 'private'), output=True))

    def test_bad_json_and_ports(self):
        for raw in (b'null', b'[1]', b'{', b'\xff', b' ' * 8193):
            self.config.write_bytes(raw)
            self.assertEqual(paths.port(), 8188)
            self.assertIn('读取失败', paths.diagnose()['notes'][0])
            self.assertEqual(self.config.read_bytes(), raw)
        for bad in (None, True, -1, 0, 65536, '8188', [1234]):
            self.configure(port=bad)
            self.assertEqual(paths.port(), 8188)
            self.assertIn('port', paths.diagnose()['notes'][0])

    def test_unavailable_or_unsafe_paths(self):
        for unsafe in ('..', 'shell:desktop', '//server/share', r'\\server\share',
                       'file:///tmp', str(self.here) + '\x00', ['name']):
            self.configure(root=unsafe, output=unsafe)
            with patch.object(paths, '_locations', return_value=[]):
                data = paths.diagnose({'argv': ['main.py', '--output-directory', unsafe]})
            self.assertFalse(data['root'])
            self.assertFalse(data['output'])
            self.assertTrue(data['notes'])

    def test_non_portable_install(self):
        self.python.unlink()
        data = paths.diagnose({'argv': None})
        self.assertEqual(data['python'], sys.executable)
        self.assertTrue(any('未识别便携' in note for note in data['notes']))

    @unittest.skipUnless(os.name == 'nt', 'Windows 启动器')
    def test_cmd_with_override(self):
        # An embedded ._pth can override -S. Verify user site isolation and -B.
        directory = self.here / '中文 & spaces!'
        directory.mkdir()
        (directory / 'Start_Firefly.cmd').write_bytes((PROJECT / 'Start_Firefly.cmd').read_bytes())
        (directory / 'panel.py').write_text(
            'import sys\nassert sys.flags.isolated and sys.flags.no_user_site and sys.dont_write_bytecode\n'
            'print("stub OK")\n', encoding='utf-8')
        for executable, success in [(sys.executable, True), ('invalid', False)]:
            env = dict(os.environ, FIREFLY_NO_BROWSER='1', FIREFLY_PYTHON=executable)
            run = subprocess.run(['cmd.exe', '/d', '/c', 'Start_Firefly.cmd'], cwd=directory,
                                 env=env, capture_output=True, timeout=15)
            self.assertEqual(run.returncode == 0, success, run)
            self.assertEqual(b'stub OK' in run.stdout, success, run)


if __name__ == '__main__':
    unittest.main(verbosity=2)
