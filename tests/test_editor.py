"""Pixel, resource and workflow invariants, without a GPU."""
import io
import json
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import firefly_editor as ed
from firefly_models import Problem
import test_models
from test_models import node


def packet(src, mask=None, revision=1, request_id='a'*32, count=1, **changes):
    raw = ed.png(src)
    p = dict(mode='paint', edges=[0]*4, feather=0, denoise=.8, positive='', negative='',
             checkpoint='model.safetensors', seed=123, steps=12, cfg=5)
    p.update(changes)
    meta = json.dumps(dict(revision=revision, request_id=request_id, count=count, p=p, size=len(raw))).encode()
    return struct.pack('>I', len(meta)) + meta + raw + (ed.png(mask) if mask else b'')


@unittest.skipUnless(ed.workshop.VERSION, 'Pillow')
class Pixels(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.src = Image.new('RGBA', (101, 119), (21, 9, 55, 127))
        self.src.putpixel((1, 2), (255, 71, 89, 0))
        self.mask = Image.new('L', self.src.size)
        self.mask.paste(255, (20, 20, 80, 80))

    def result(self, body):
        _, p, src, mask = ed.unpack(body)
        sample = ed.Image.new('RGB', ed.work_size(mask.size), 'red')
        return ed.composite(src, mask, sample, p)

    def test_exact_rgba_outside(self):
        out = self.result(packet(self.src, self.mask))
        self.assertEqual(out.getpixel((20, 20)), (255, 0, 0, 127))
        out.paste(self.src.crop((20, 20, 80, 80)), (20, 20))
        self.assertEqual(out.tobytes(), self.src.tobytes())

    def test_feather_support(self):
        out = self.result(packet(self.src, self.mask, feather=6))
        self.assertEqual(out.crop((0, 0, 14, 119)).tobytes(), self.src.crop((0, 0, 14, 119)).tobytes())
        self.assertTrue(21 < out.getpixel((19, 40))[0] < out.getpixel((21, 40))[0] < 255)
        self.assertEqual(out.getchannel('A'), self.src.getchannel('A'))

    def test_expand_all_edges(self):
        for edges in ([1,0,0,0], [0,8,0,0], [0,0,21,0], [0,0,0,9], [11,23,54,70]):
            l,t,r,b = edges
            out = self.result(packet(self.src, mode='expand', edges=edges, feather=3))
            self.assertEqual(out.size, (l+101+r, t+119+b))
            self.assertEqual(out.crop((l,t,l+101,t+119)).tobytes(), self.src.tobytes())
            self.assertGreater(out.getpixel((0 if l else out.width-1, 0 if t else out.height-1))[0], 21)

    def test_reject_bad_mask_and_limits(self):
        for body in (packet(self.src, self.mask.crop((0,0,90,90))), packet(self.src, ed.Image.new('L', self.src.size)),
                     packet(self.src, mode='expand', edges=[1025,0,0,0]), packet(self.src, self.mask, count=4),
                     packet(self.src, self.mask, denoise=0), packet(self.src, self.mask, checkpoint='../x')):
            with self.assertRaises(Problem):
                ed.unpack(body)
        for size in [(2048,1536), (2048,64), (1024,1024)]:
            w,h = ed.work_size(size)
            self.assertLessEqual(w*h, 1048576)
            self.assertEqual((w%8,h%8), (0,0))

    def test_exif(self):
        raw = io.BytesIO()
        exif = self.src.getexif()
        exif[274] = 6
        self.src.convert('RGB').save(raw, 'JPEG', exif=exif)
        fixed = ed.decode(raw.getvalue())
        self.assertEqual(fixed.size, (119,101))
        self.assertFalse(fixed.getexif())

    def test_channel_detection(self):
        for c in (4, 9, 5):
            header = {k: {'shape': s} for k,s in [
                ('model.diffusion_model.input_blocks.0.0.weight', [320,c,3,3]),
                ('model.diffusion_model.input_blocks.4.1.transformer_blocks.0.attn2.to_k.weight', [640,2048]),
                ('conditioner.embedders.0.transformer.text_model.embeddings.token_embedding.weight',[49408,768]),
                ('conditioner.embedders.1.model.token_embedding.weight',[49408,1280]),
                ('first_stage_model.decoder.conv_in.weight',[512,4,3,3])]}
            if c == 5:
                self.assertRaises(Problem, ed.architecture, header)
            else:
                self.assertEqual(ed.architecture(header), 'base' if c == 4 else 'inpaint')

    def test_builtin_workflows(self):
        f = test_models.Models()
        f.setUp()
        f.ckpts.append('model.safetensors')
        f.nodes.update(LoadImage=node('IMAGE MASK', image=[[]]), VAEEncode=node('LATENT', pixels='IMAGE',vae='VAE'),
                       PreviewImage=node('IMAGE', images='IMAGE'), SetLatentNoiseMask=node('LATENT', samples='LATENT',mask='MASK'),
                       InpaintModelConditioning=node('CONDITIONING CONDITIONING LATENT', positive='CONDITIONING',
                           negative='CONDITIONING',vae='VAE',pixels='IMAGE',mask='MASK',noise_mask='BOOLEAN'))
        def api(path):
            key = path.split('/')[-1]
            return {key:dict(f.nodes[key], python_module='nodes', output_node=True)}
        _, p, _, _ = ed.unpack(packet(self.src, self.mask))
        def build():
            return ed.graph(api, None, p, 'FireflyEdit_'+'1'*32+'/input.png')
        with patch.object(ed, 'model_type', return_value='inpaint'):
            self.assertEqual(build()['5']['inputs']['latent_image'], ['4',2])
            p.update(mode='style')
            self.assertRaises(Problem, build)
        with patch.object(ed, 'model_type', return_value='base'):
            self.assertNotIn('9', build())
            p.update(mode='remove', positive='car')
            self.assertIn('car', build()['3']['inputs']['text'])
            self.assertEqual(build()['9']['class_type'], 'SetLatentNoiseMask')
            f.nodes['SetLatentNoiseMask']['api_node'] = True
            self.assertRaises(Problem, build)
