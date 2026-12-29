"""Model and preset tests using only in-memory node descriptions."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import firefly_models as models


def params(**changes):
    return dict({'preset': 'portrait', 'positive': 'test', 'negative': '', 'width': 768, 'height': 1152,
                 'steps': 1, 'cfg': 5.5, 'seed': 0}, **changes)


def node(outputs, **required):
    return {'input': {'required': {k: [v] if isinstance(v, str) else v for k, v in required.items()}},
            'output': outputs.split()}


class Resolutions(unittest.TestCase):
    def test_ratios_and_quality_levels(self):
        ratios = {'portrait': (2, 3), 'wide': (16, 10), 'square': (1, 1), 'tall': (10, 16),
                  'landscape': (3, 2), 'hd': (16, 9), 'phone': (9, 16),
                  'classic': (4, 3), 'vertical': (3, 4)}
        self.assertEqual(list(models.SIZES), list(ratios))
        self.assertEqual(models.HIGH_PIXELS, 1_572_864)
        for key, (x, y) in ratios.items():
            with self.subTest(ratio=key):
                sizes = models.SIZES[key]
                normal, small, large = [w * h for w, h in sizes]
                self.assertLess(small, normal)
                self.assertLessEqual(normal, models.HIGH_PIXELS)
                self.assertGreater(large, models.HIGH_PIXELS)
                for width, height in sizes:
                    self.assertEqual(width * y, height * x)
                    self.assertEqual((width % 8, height % 8), (0, 0))
                    models.validate(params(width=width, height=height))

    def test_legacy_sizes_and_drafts(self):
        legacy = {'portrait': [(1024, 1536), (768, 1152)], 'wide': [(1536, 960), (1280, 800)],
                  'square': [(1024, 1024), (768, 768)], 'tall': [(960, 1536), (800, 1280)],
                  'landscape': [(1536, 1024), (1152, 768)]}
        for key, choices in legacy.items():
            self.assertEqual(models.SIZES[key][:2], choices)
            for width, height in choices:
                old = params(width=width, height=height, seed=4294967295)
                models.validate(old)
                models.validate(dict(old, positive=''), draft=True)
                if width % 64 or height % 64:
                    with self.assertRaisesRegex(models.Problem, '64'):
                        models.validate(old, custom=True)

    def test_custom_grid_and_pixel_limit(self):
        self.assertEqual((models.MIN_SIDE, models.MAX_SIDE, models.MAX_PIXELS), (384, 2048, 3_145_728))
        for width in range(384, 2049, 64):
            for height in range(384, 2049, 64):
                with self.subTest(width=width, height=height):
                    p = params(width=width, height=height)
                    if width * height <= 3_145_728:
                        models.validate(p, custom=True)
                    else:
                        with self.assertRaisesRegex(models.Problem, '总像素'):
                            models.validate(p, custom=True)

    def test_bad_dimensions_fail_before_node_queries(self):
        for field in ('width', 'height'):
            for bad in (True, False, None, '768', 768.0, float('nan'), [], {}, -64, 0, 320, 383,
                        385, 392, 2049, 2112, 10**400):
                with self.subTest(field=field, value=bad), self.assertRaises(models.Problem):
                    models.graph(params(**{field: bad}), self.fail)
        # A side from a non-grid preset does not authorize arbitrary pairs.
        for width, height in [(1280, 808), (800, 1024), (1024, 1080), (720, 1536)]:
            with self.subTest(width=width, height=height), self.assertRaisesRegex(models.Problem, '64'):
                models.validate(params(width=width, height=height), draft=True)


class Models(unittest.TestCase):
    def setUp(self):
        self.visited = []
        self.ckpts = ['a.ckpt', r'插画\Illustrious-XL-v1.0.safetensors', 'other/a.ckpt']
        self.cut = [r'alpha\other.safetensors', 'birefnet.safetensors']
        self.nodes = {
            'CheckpointLoaderSimple': node('MODEL CLIP VAE', ckpt_name=[self.ckpts]),
            'CLIPTextEncode': node('CONDITIONING', text='STRING', clip='CLIP'),
            'EmptyLatentImage': node('LATENT', width='INT', height='INT', batch_size='INT'),
            'KSampler': node('LATENT', model='MODEL', positive='CONDITIONING', negative='CONDITIONING',
                             seed='INT', steps=['INT', {'min': 1, 'max': 40}], cfg='FLOAT', latent_image='LATENT',
                             denoise='FLOAT', sampler_name=[['euler', 'dpmpp_2m']],
                             scheduler=['COMBO', {'options': ['karras']}]),
            'VAEDecode': node('IMAGE', samples='LATENT', vae='VAE'),
            'SaveImage': node('', images='IMAGE', filename_prefix='STRING'),
            'LoadBackgroundRemovalModel': node('BACKGROUND_REMOVAL',
                                               bg_removal_name=['COMBO', {'options': self.cut}]),
            'RemoveBackground': node('IMAGE MASK', model='BACKGROUND_REMOVAL', pic='IMAGE'),
            'InvertMask': node('MASK', mask='MASK'),
            'JoinImageWithAlpha': node('IMAGE', image='IMAGE', alpha='MASK'),
        }

    def api(self, path):
        name = path.split('/')[-1]
        self.assertIn(name, models.BASE + models.EXTRA)
        self.assertEqual(path, '/object_info/' + name)
        self.visited.append(name)
        return {name: self.nodes[name]} if name in self.nodes else {}

    def test_custom_canvas_preserves_prompts_and_batch(self):
        p = params(preset='chibi', width=448, height=1216, positive='  蓝色, cat  ', negative='模糊, text')
        g = models.graph(p, self.api)
        self.assertEqual(g['4']['inputs'], {'width': 448, 'height': 1216, 'batch_size': 1})
        self.assertEqual(g['2']['inputs']['text'], '  蓝色, cat  ')
        self.assertEqual(g['3']['inputs']['text'], '模糊, text')
        self.nodes['EmptyLatentImage']['input']['required']['height'] = ['INT', {'max': 1024}]
        with self.assertRaisesRegex(models.Problem, 'height'):
            models.graph(p, self.api)

    def test_discovery_and_defaults(self):
        info = models.inspect_models(self.api)
        self.assertEqual(self.visited, models.BASE + models.EXTRA)
        self.assertEqual(info, {'base': '', 'cut': '', 'checkpoints': self.ckpts, 'backgrounds': self.cut,
                                'checkpoint': self.ckpts[1], 'background': self.cut[1]})
        self.ckpts[1] = 'alternative.safetensors'
        self.cut.pop()
        g = models.graph(params(preset='chibi', checkpoint='', background=''), self.api)
        self.assertEqual(g['1']['inputs'], {'ckpt_name': self.ckpts[1]})
        self.assertEqual(g['8']['inputs'], {'bg_removal_name': self.cut[0]})
        self.assertEqual(g['9']['inputs'], {'model': ['8', 0], 'pic': ['6', 0]})
        self.assertEqual(g['10']['inputs']['mask'], ['9', 1])

    def test_exact_model_names_and_recheck(self):
        p = params(preset='chibi', checkpoint='other/a.ckpt', background=self.cut[0])
        g = models.graph(p, self.api)
        self.assertEqual(g['1']['inputs']['ckpt_name'], 'other/a.ckpt')
        self.assertEqual(g['8']['inputs']['bg_removal_name'], self.cut[0])
        for invalid in [dict(checkpoint='other/A.ckpt'), dict(checkpoint=r'other\a.ckpt'),
                        dict(background='other.safetensors')]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(models.Problem, '列表'):
                models.graph(dict(p, **invalid), self.api)
        self.ckpts.pop()
        with self.assertRaisesRegex(models.Problem, '绘图模型'):
            models.graph(p, self.api)

    def test_filter_names_and_strict_validation(self):
        unsafe = [r'..\a.ckpt', '/a.ckpt', r'\\share\a.ckpt', 'G:/x.ckpt', 'a/./b.ckpt', './x', 'a//b',
                  'x:y', 'bad\0name', '\ud800', 'NUL.txt', 'xyz ', 'x' * 1025, 1, None, ['bad']]
        clean = self.ckpts[:]
        self.ckpts.extend(unsafe + clean + [''])
        self.assertEqual(models.inspect_models(self.api)['checkpoints'], clean)
        for bad in unsafe:
            with self.subTest(bad=bad), self.assertRaises(models.Problem):
                models.graph(params(checkpoint=bad), self.fail)

    def test_draft_validation(self):
        models.validate(params(positive=''), draft=True)
        with self.assertRaisesRegex(models.Problem, '描述'):
            models.validate(params(positive=' '))
        for change in [dict(seed=True), dict(cfg=float('nan')), dict(cfg=float('inf')), dict(cfg=10**400),
                       dict(width=513), dict(negative='\ud800'), dict(positive='a' * 3001), dict(graph={})]:
            with self.subTest(change=change), self.assertRaises(models.Problem):
                models.validate(params(**change), draft=True)

    def test_incompatible_or_missing_transparency_is_isolated(self):
        del self.nodes['InvertMask']
        self.assertIn('InvertMask', models.inspect_models(self.api)['cut'])
        self.visited.clear()
        g = models.graph(params(preset='wide', background='removed.safetensors'), self.api)
        self.assertEqual(self.visited, models.BASE)
        self.assertEqual(g['7']['inputs']['images'], ['6', 0])
        self.nodes['RemoveBackground']['output'] = ['IMAGE']
        with self.assertRaisesRegex(models.Problem, 'MASK'):
            models.graph(params(preset='chibi'), self.api)
        self.cut.clear()
        info = models.inspect_models(self.api)
        self.assertFalse(info['base'])
        self.assertIn('background_removal', info['cut'])

    def test_incompatible_sampler_and_range(self):
        with self.assertRaisesRegex(models.Problem, 'steps'):
            models.graph(params(steps=45), self.api)
        sampler = self.nodes['KSampler']['input']['required']
        sampler['scheduler'] = ['COMBO', {'options': ['normal']}]
        self.assertIn('karras', models.inspect_models(self.api)['base'])
        sampler['sampler_name'] = [['euler']]
        with self.assertRaisesRegex(models.Problem, 'dpmpp_2m'):
            models.graph(params(), self.api)

    def test_empty_descriptors_are_not_ready(self):
        self.nodes['KSampler'] = node('')
        self.nodes['InvertMask']['output'] = []
        info = models.inspect_models(self.api)
        self.assertIn('KSampler', info['base'])
        self.assertIn('InvertMask', info['cut'])

    def test_wrong_ports_and_required_fields(self):
        self.nodes['CheckpointLoaderSimple']['output'] = ['MODEL', 'CLIP']
        self.assertIn('VAE', models.inspect_models(self.api)['base'])
        alpha = self.nodes['JoinImageWithAlpha']['input']['required']
        alpha['alpha'] = ['IMAGE']
        self.assertIn('MASK', models.inspect_models(self.api)['cut'])
        del alpha['alpha']
        self.assertIn('alpha', models.inspect_models(self.api)['cut'])
        alpha['required_extra'] = ['STRING']
        self.assertIn('required_extra', models.inspect_models(self.api)['cut'])

    def test_loader_alias_and_optional_resolution(self):
        fields = self.nodes['LoadBackgroundRemovalModel']['input']['required']
        fields['name'] = fields.pop('bg_removal_name')
        self.nodes['RemoveBackground']['input']['optional'] = {'resolution': ['INT', {'max': 1024}]}
        g = models.graph(params(preset='chibi'), self.api)
        self.assertEqual(g['8']['inputs'], {'name': self.cut[1]})
        self.assertEqual(g['9']['inputs']['resolution'], 1024)

    def test_unsupported_api_and_missing_output_node(self):
        self.nodes['SaveImage']['output_node'] = False
        self.nodes['RemoveBackground']['api_node'] = True
        info = models.inspect_models(self.api)
        self.assertIn('SaveImage', info['base'])
        self.assertIn('外部 API', info['cut'])

    def test_malformed_or_empty_lists(self):
        for spec in [None, [], ['COMBO'], ['COMBO', {'options': 'invalid'}], [[]]]:
            self.nodes['CheckpointLoaderSimple']['input']['required']['ckpt_name'] = spec
            with self.subTest(spec=spec):
                info = models.inspect_models(self.api)
                self.assertTrue(info['base'])
                self.assertEqual(info['checkpoints'], [])
                self.assertEqual(info['cut'], '')
                with self.assertRaises(models.Problem):
                    models.graph(params(), self.api)


if __name__ == '__main__':
    unittest.main(verbosity=2)
