"""Offline boundaries. The always-on suite never needs a model or an internet connection."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import firefly_translation as tr
import firefly_state as state
from firefly_models import Problem


def params(**kwargs):
    return dict({'preset': 'wide', 'positive': '白猫', 'negative': '模糊', 'steps': 10, 'width': 1280,
                 'height': 800, 'cfg': 5.5, 'seed': 0, 'checkpoint': 'model.safetensors'}, **kwargs)


class Translation(unittest.TestCase):
    def test_english_needs_no_environment(self):
        with patch.object(tr, 'infer', side_effect=AssertionError):
            values = dict(positive='masterpiece, <lora:猫:0.5>, soft light', negative='__模糊__ embedding:多手.pt')
            self.assertEqual(tr.translate(**values), values)
            self.assertEqual(state.parameters(params(**values, translate=True))['positive'], values['positive'])

    def test_mixed_prompts_and_protected_directives(self):
        form = 'masterpiece, (白猫:1.25)，<lora:测试:0.8> [草地] __彩色_猫__ embedding:猫.pt'
        with patch.object(tr, 'infer', return_value=['white cat.', 'grass', 'blur']) as engine:
            result = tr.translate(form, '模糊、白猫, watermark')
        engine.assert_called_once_with(['白猫', '草地', '模糊'], None)
        self.assertEqual(result['positive'],
                         'masterpiece, (white cat:1.25), <lora:测试:0.8> [grass] __彩色_猫__ embedding:猫.pt')
        self.assertEqual(result['negative'], 'blur, white cat, watermark')

    def test_only_negative_needs_work(self):
        original = 'Best quality，<lora:测试:0.8>, (blue eyes:1.25)'
        with patch.object(tr, 'infer', return_value=['blur.', 'extra fingers']) as engine:
            result = tr.translate(original, 'Embedding:猫.pt，(模糊:0.9) BREAK [多余手指] __手_部__')
        self.assertEqual(engine.call_args.args[0], ['模糊', '多余手指'])
        self.assertEqual(result, dict(positive=original,
                                      negative='Embedding:猫.pt, (blur:0.9) BREAK [extra fingers] __手_部__'))

    def test_reject_partial_or_wrong_output(self):
        for invalid in ([None], [''], [], ['.'], ['<unk>'], ['依然是中文'], ['▁bad'], ['x' * 3001], {}):
            with self.subTest(invalid=type(invalid)), patch.object(tr, 'infer', return_value=invalid):
                with self.assertRaises(Problem):
                    tr.translate('白猫', '')

    def test_bound_input_before_launch(self):
        with patch.object(tr, 'infer', side_effect=AssertionError):
            for bad in [None, 7, 'x' * 3001, '一' * 193, 'a\x00', '\ud800', ','.join(chr(0x4e00+i) for i in range(129))]:
                with self.assertRaises(Problem):
                    tr.translate(bad, '')

    def test_missing_and_timeout(self):
        with patch.object(tr, 'PYTHON', ROOT / 'missing-translation-test.exe'):
            with self.assertRaisesRegex(Problem, 'Install_Translation.cmd'):
                tr.translate('白猫', '')
        with patch.object(tr, 'status', return_value={'ready': True}):
            with patch.object(subprocess, 'Popen') as launch, patch.object(tr.time, 'monotonic', side_effect=[0, 0, 51]):
                proc = launch.return_value.__enter__.return_value
                proc.poll.return_value = None
                proc.communicate.side_effect = [subprocess.TimeoutExpired('worker', 0.25), (b'', None)]
                with self.assertRaisesRegex(Problem, '超时'):
                    tr.translate('白猫', '')
                proc.kill.assert_called_once()
            with patch.object(subprocess, 'Popen', side_effect=OSError):
                with self.assertRaisesRegex(Problem, '翻译失败'):
                    tr.translate('白猫', '')

    def test_disconnect_releases_worker_and_lock(self):
        with patch.object(tr, 'status', return_value={'ready': True}), patch.object(subprocess, 'Popen') as launch:
            with self.assertRaises(ConnectionAbortedError):
                tr.translate('白猫', '', cancelled=lambda: True)
            launch.assert_not_called()
            proc = launch.return_value.__enter__.return_value
            proc.poll.return_value = None
            proc.communicate.side_effect = [subprocess.TimeoutExpired('worker', 0.25), (b'', None)]
            with self.assertRaises(ConnectionAbortedError):
                tr.translate('白猫', '', cancelled=Mock(side_effect=[False, True]))
            proc.kill.assert_called_once()
            self.assertFalse(tr.LOCK.locked())

    def test_worker_uses_stdin_and_no_shell(self):
        with patch.object(tr, 'status', return_value={'ready': True}):
            with patch.object(subprocess, 'Popen') as run:
                proc = run.return_value.__enter__.return_value
                proc.returncode = 0
                proc.communicate.return_value = (b'["cat"]', None)
                self.assertEqual(tr.translate('白猫', '')['positive'], 'cat')
                self.assertNotIn('白猫', str(run.call_args.args[0]))
                self.assertEqual(json.loads(proc.communicate.call_args.args[0]), ['白猫'])
                self.assertEqual(run.call_args.kwargs['env']['CUDA_VISIBLE_DEVICES'], '')
                self.assertFalse(run.call_args.kwargs.get('shell', False))

    def test_preview_validation_and_legacy(self):
        self.assertEqual(state.parameters(params()), params())
        self.assertEqual(state.parameters(params(translate=False))['positive'], '白猫')
        self.assertEqual(state.parameters(params(translate=True), draft=True)['positive'], '白猫')
        valid = dict(positive='adjusted cat', negative='fuzzy')
        self.assertEqual(state.parameters(params(translate=True, translated=valid))['negative'], 'fuzzy')
        for change in (dict(translate=True), dict(translate=1), dict(custom=True), dict(custom='false'),
                       dict(translate=True, translated={}), dict(translate=False, translated=valid),
                       dict(translate=True, translated=dict(valid, positive='')),
                       dict(translate=True, translated=dict(valid, negative='x'*3001)),
                       dict(translate=True, translated=dict(valid, url='other'))):
            with self.subTest(keys=change.keys()), self.assertRaises(Problem):
                state.parameters(params(**change))


if __name__ == '__main__':
    unittest.main(verbosity=2)
