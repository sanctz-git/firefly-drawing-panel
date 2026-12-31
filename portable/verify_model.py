"""Validate every tensor of the local conversion against two pinned parents."""
from pathlib import Path
import json
import struct
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import BASE, EDIT, UNET, checked


def header(stream):
    size, = struct.unpack('<Q', stream.read(8))
    if not 0 < size < 16_000_000:
        raise ValueError('invalid header')
    data = json.loads(stream.read(size))
    data.pop('__metadata__', None)
    return data, size + 8


def verify(base, unet, converted):
    from comfy.utils import unet_to_diffusers
    mapping = unet_to_diffusers(dict(num_res_blocks=[2, 2, 2], channel_mult=[1, 2, 4],
                                     transformer_depth=[0, 0, 2, 2, 10, 10],
                                     transformer_depth_output=[0]*3+[2]*3+[10]*3,
                                     transformer_depth_middle=10))
    with base.open('rb') as b, unet.open('rb') as u, converted.open('rb') as c:
        base_keys, bo = header(b)
        keys, uo = header(u)
        actual, co = header(c)
        sources = {'model.diffusion_model.'+mapping[k]: (u, uo, v) for k, v in keys.items()}
        sources.update({k: (b, bo, v) for k, v in base_keys.items() if not k.startswith('model.')})
        if (len(keys) != 1680 or len(actual) != 2515 or sources.keys() != actual.keys()
                or actual['model.diffusion_model.input_blocks.0.0.weight']['shape'] != [320, 9, 3, 3]):
            raise ValueError('unexpected SDXL structure')
        for k, (stream, offset, v) in sources.items():
            a = actual[k]
            i, j = v['data_offsets']
            x, y = a['data_offsets']
            if (j-i, v['shape'], v['dtype']) != (y-x, a['shape'], a['dtype']):
                raise ValueError(k)
            stream.seek(offset+i)
            c.seek(co+x)
            for pos in range(i, j, 4 << 20):
                n = min(4 << 20, j-pos)
                data = stream.read(n)
                if len(data) != n or data != c.read(n):
                    raise ValueError('tensor mismatch '+k)
    print('9 channels, 1680 UNet + 835 CLIP/VAE tensors identical', flush=True)


if __name__ == '__main__':
    verify(*(checked(name, Path(path).absolute()) for name, path in zip((BASE, UNET, EDIT), sys.argv[1:], strict=True)))
