"""Local, bounded image editing. Source pixels never make a round trip through a canvas or VAE."""
import hashlib
import io
import json
import math
from pathlib import Path
import re
import stat
import struct
import threading

import firefly_workshop as workshop
from firefly_models import Problem, validate_sampling, MAX_PIXELS, MAX_SIDE

if workshop.VERSION:
    from PIL import Image, ImageFilter, ImageOps

MAX_SOURCE = 16 * 1024**2
MAX_MASK = 8 * 1024**2
MAX_META = 65536
MAX_BODY = 4 + MAX_META + MAX_SOURCE + MAX_MASK
BUSY = threading.Lock()
MODES = ('style', 'paint', 'add', 'replace', 'remove', 'expand')


def require(ok, message='编辑参数无效，请重新选择。'):
    if not ok:
        raise Problem(message)


def dimensions(size):
    require(all(type(n) is int and 64 <= n <= MAX_SIDE for n in size)
            and math.prod(size) <= MAX_PIXELS, '画布单边限 64–2048 px，总像素不超过 3,145,728。')


def png(image):
    out = io.BytesIO()
    image.save(out, 'PNG', compress_level=3)
    return out.getvalue()


def decode(data, mask_size=None):
    require(workshop.VERSION, 'AI 编辑需要本机 Pillow 10 或更新版本。')
    require(0 < len(data) <= (MAX_MASK if mask_size else MAX_SOURCE), '图片限 16 MiB，蒙版限 8 MiB。')
    try:
        with Image.open(io.BytesIO(data), formats=['PNG'] if mask_size else list(workshop.FORMATS)) as raw:
            dimensions(raw.size)
            require(not getattr(raw, 'is_animated', False) and raw.mode in ('RGB', 'RGBA', 'P', 'L', 'LA', '1')
                    and (raw.format != 'PNG' or data[24] <= 8), '请使用静态 8 位 PNG、JPEG 或 WebP。')
            if mask_size:
                require(raw.size == mask_size and raw.getexif().get(274, 1) == 1, '蒙版尺寸或方向与图片不一致。')
                rgba = raw.convert('RGBA')
                r, g, b, a = rgba.split()
                require(a.getextrema() == (255, 255) and r == g == b, '蒙版应为不透明灰度 PNG。')
                im = r
            else:
                im = ImageOps.exif_transpose(raw).convert('RGBA')
            im.info.clear()
            return im
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, struct.error, IndexError) as exc:
        raise Problem('图片损坏或超出编辑限制。') from exc


def read_draft(body, previous):
    """A bounded, in-memory draft. Never accept paths, workflow graphs or browser HTML."""
    require(4 < len(body) <= MAX_BODY)
    length, = struct.unpack_from('>I', body)
    require(0 < length <= MAX_META and 4+length <= len(body))
    meta = json.loads(body[4:4+length])
    require(isinstance(meta, dict) and set(meta) == {'revision', 'version', 'size', 'settings', 'batch'})
    size, settings = meta['size'], meta['settings']
    require(type(size) is int and 0 <= size <= MAX_SOURCE)
    require(meta['batch'] is None or isinstance(meta['batch'], str) and re.fullmatch('[a-f0-9]{32}', meta['batch']))
    keys = 'mode intent model style positive negative seed steps cfg count denoise feather left top right bottom brush tool'
    require(isinstance(settings, dict) and set(settings) == set(keys.split()))
    require(all(isinstance(v, str) and len(v) <= 2400 for v in settings.values()))
    require(settings['mode'] in ('style', 'paint', 'fill', 'expand') and
            settings['intent'] in ('add', 'replace', 'remove') and
            settings['tool'] in ('brush', 'erase', 'rect', 'lasso', 'pan'))
    start = 4+length
    require(start+size <= len(body))
    if size:
        src = decode(body[start:start+size])
        original, dims = png(src), src.size
    else:
        require(previous is not None, '草稿已清除，请刷新编辑器。')
        original, dims = previous[0:2]
    mask = body[start+size:]
    if mask:
        mask = png(decode(mask, dims))
    else:
        require(not size and previous is not None)
        mask = previous[2]
    return original, dims, mask, settings, meta['batch']


def draft_bytes(draft):
    src, _, mask, settings, batch = draft
    header = json.dumps(dict(size=len(src), settings=settings, batch=batch)).encode()
    return struct.pack('>I', len(header)) + header + src + mask


def validate_edit(p):
    require(isinstance(p, dict) and set(p) == set(
        'preset width height checkpoint steps cfg seed positive negative mode denoise feather edges digest'.split()))
    require(p['preset'] == 'edit' and p['mode'] in MODES and p['checkpoint'])
    dimensions((p['width'], p['height']))
    require(isinstance(p['edges'], list) and len(p['edges']) == 4
            and all(type(n) is int and 0 <= n <= 1024 for n in p['edges'])
            and (any(p['edges']) == (p['mode'] == 'expand')), '扩图请至少设置一边，每边最多 1024 px。')
    l, t, r, b = p['edges']
    dimensions((p['width']-l-r, p['height']-t-b))
    require(type(p['feather']) is int and 0 <= p['feather'] <= 64
            and type(p['denoise']) in (float, int) and 0.05 <= p['denoise'] <= 1
            and isinstance(p['digest'], str) and re.fullmatch('[a-f0-9]{64}', p['digest']))
    validate_sampling(p, allow_empty=True)
    require(p['steps'] <= 36 and max(len(p[k]) for k in ('positive', 'negative')) <= 1200,
            '编辑最多 36 步，每栏提示词最多 1200 字符。')


def pixel_digest(src, mask):
    digest = hashlib.sha256(src.tobytes())
    digest.update(mask.tobytes())
    return digest.hexdigest()


def unpack(body):
    require(4 < len(body) <= MAX_BODY)
    n, = struct.unpack_from('>I', body)
    require(0 < n <= MAX_META and 4+n < len(body))
    meta = json.loads(body[4:4+n])
    require(isinstance(meta, dict) and set(meta) == {'revision', 'request_id', 'count', 'size', 'p'})
    p = meta.pop('p')
    size = meta.pop('size')
    require(type(size) is int and 0 < size <= MAX_SOURCE and type(meta['count']) is int and 1 <= meta['count'] <= 3)
    require(isinstance(p, dict) and set(p) == set('checkpoint steps cfg seed positive negative mode denoise feather edges'.split()))
    src = decode(body[4+n:4+n+size])
    raw_mask = body[4+n+size:]
    require(isinstance(p['edges'], list) and len(p['edges']) == 4
            and all(type(k) is int and 0 <= k <= 1024 for k in p['edges']))
    l, t, r, b = p['edges']
    p.update(preset='edit', width=src.width+l+r, height=src.height+t+b)
    dimensions((p['width'], p['height']))
    if p['mode'] in ('style', 'expand'):
        require(not raw_mask)
        mask = Image.new('L', (p['width'], p['height']), 255)
        if p['mode'] == 'expand':
            mask.paste(0, (l, t, l+src.width, t+src.height))
    else:
        mask = decode(raw_mask, src.size)
        require(mask.getbbox(), '请先画出需要重绘的区域。')
    p['digest'] = pixel_digest(src, mask)
    validate_edit(p)
    return meta, p, src, mask


def feather(mask, radius):
    # Finite support. Three box kernels approximate a Gaussian, never leaking past radius.
    for r in (radius // 3, (radius+1) // 3, (radius+2) // 3):
        if r:
            mask = mask.filter(ImageFilter.BoxBlur(r))
    return mask


def extend(src, edges):
    """Replicate boundary colours as a starting point for the new bands."""
    l, t, r, b = edges
    w, h = src.size
    out = Image.new(src.mode, (l+w+r, t+h+b))
    out.paste(src, (l, t))
    if l:
        out.paste(src.crop((0, 0, 1, h)).resize((l, h)), (0, t))
    if r:
        out.paste(src.crop((w-1, 0, w, h)).resize((r, h)), (l+w, t))
    if t:
        out.paste(out.crop((0, t, out.width, t+1)).resize((out.width, t)), (0, 0))
    if b:
        out.paste(out.crop((0, t+h-1, out.width, t+h)).resize((out.width, b)), (0, t+h))
    return out


def work_size(size):
    scale = min(1, 1536/max(size), math.sqrt(1048576/math.prod(size)))
    return tuple(max(64, int(n * scale / 8) * 8) for n in size)


def background_seed(pixels, selection):
    """Pull known colours up an alpha-weighted pyramid, then fill holes from coarse to fine."""
    known = pixels.copy()
    known.putalpha(ImageOps.invert(selection))
    levels = [known]
    while max(known.size) > 1:
        size = tuple(max(1, n//2) for n in known.size)
        known = known.resize(size, Image.Resampling.BILINEAR)
        levels.append(known)
    filled = known.convert('RGB') if known.getpixel((0, 0))[3] else Image.new('RGB', (1, 1), '#808080')
    for level in reversed(levels):
        filled = filled.resize(level.size, Image.Resampling.BILINEAR)
        filled.paste(level, mask=level.getchannel('A'))
    return filled


def prepare(src, mask, p):
    # Keep output alpha independent from the inverted alpha mask consumed by LoadImage.
    rgb = Image.new('RGB', src.size, '#808080')
    rgb.paste(src, mask=src.getchannel('A'))
    rgb = extend(rgb, p['edges'])
    size = work_size(rgb.size)
    pixels = rgb.resize(size, Image.Resampling.LANCZOS)
    if p['mode'] != 'style':
        region = mask.point(lambda v: 255 if v else 0)
        # Give the sampler context beyond the feather transition. Never use this for final blending.
        region = region.resize(size, Image.Resampling.BOX).point(lambda v: 255 if v else 0)
        if p['mode'] in ('remove', 'replace') or (not p['positive'].strip() and p['mode'] != 'expand'):
            pixels = background_seed(pixels, region)
        radius = max(4, math.ceil(p['feather'] * size[0] / rgb.width))
        for r in range(0, radius, 7):
            region = region.filter(ImageFilter.BoxBlur(min(7, radius-r))).point(lambda v: 255 if v else 0)
        pixels.putalpha(ImageOps.invert(region))
    return pixels


def composite(src, mask, generated, p):
    require(generated.size == work_size(mask.size), '采样结果尺寸异常，未合成。')
    layer = generated.convert('RGB').resize(mask.size, Image.Resampling.LANCZOS).convert('RGBA')
    if p['mode'] == 'expand':
        # Never feather across the original. Blend into the replicated edge on the new side only.
        base = extend(src, p['edges'])
        blend = mask.copy()
        l, t, r, b = p['edges']
        # Scale the ramp to each band, even for a one-pixel extension.
        for i in range(1, p['feather']+1):
            for side, width in enumerate((l, t, r, b)):
                if i >= min(width, p['feather']):
                    continue
                x, y = l+src.width, t+src.height
                rect = [(l-i,t,l-i+1,y), (l,t-i,x,t-i+1), (x+i-1,t,x+i,y), (l,y+i-1,x,y+i)][side]
                blend.paste(round(255*i/min(width, p['feather'])), rect)
        return Image.composite(layer, base, blend)
    layer.putalpha(src.getchannel('A'))
    return Image.composite(layer, src, feather(mask, p['feather']))


def safe(path, file=False, create=False):
    """Reject reparse points at every existing component, including the leaf."""
    from firefly_paths import _local_drive
    require(path.is_absolute() and _local_drive(path.drive) and '..' not in path.parts
            and ':' not in str(path)[len(path.drive):], '仅支持本机绝对路径。')
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            if not create or file:
                raise
            current.mkdir(exist_ok=True)
            info = current.lstat()
        require(not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 if current == path and file
                     else stat.S_ISDIR(info.st_mode)), '编辑路径包含链接或不是普通目录。')
    return path


def architecture(header):
    def shape(key):
        row = header.get(key)
        return row.get('shape') if isinstance(row, dict) else None
    prefix = 'model.diffusion_model.'
    conv = shape(prefix+'input_blocks.0.0.weight')
    require(conv in ([320, 4, 3, 3], [320, 9, 3, 3])
            and shape(prefix+'input_blocks.4.1.transformer_blocks.0.attn2.to_k.weight') == [640, 2048]
            and shape('conditioner.embedders.0.transformer.text_model.embeddings.token_embedding.weight') == [49408, 768]
            and shape('conditioner.embedders.1.model.token_embedding.weight') == [49408, 1280]
            and shape('first_stage_model.decoder.conv_in.weight') == [512, 4, 3, 3],
            '未确认完整 SDXL 权重、双文本编码器和 VAE。')
    return 'inpaint' if conv[1] == 9 else 'base'


def model_type(root, name):
    from firefly_models import _safe_model
    require(_safe_model(name) and name.lower().endswith('.safetensors'), '编辑只支持可核实的 safetensors 模型。')
    path = root / 'models' / 'checkpoints' / name.replace('\\', '/')
    try:
        with safe(path, file=True).open('rb') as stream:
            n = int.from_bytes(stream.read(8), 'little')
            require(2 <= n <= 8*1024**2, '模型头大小异常。')
            raw = stream.read(n)
            header = json.loads(raw)
            require(isinstance(header, dict) and len(raw) == n, '模型头不完整。')
            return architecture(header)
    except (OSError, ValueError, RecursionError) as exc:
        raise Problem('无法核实本机 checkpoints 中的模型头。') from exc


def installation(system):
    from firefly_paths import _absolute
    argv = system.get('argv')
    require(isinstance(argv, list) and argv and all(isinstance(x, str) for x in argv)
            and not any(x.split('=')[0] in ('--base-directory', '--input-directory', '--extra-model-paths-config')
                        for x in argv), '编辑需要可核实的标准 ComfyUI 输入和模型路径。')
    main = _absolute(argv[0], output=True)
    require(main and main.name.lower() == 'main.py', '请使用一键启动或以 main.py 绝对路径启动本机 ComfyUI。')
    return safe(main, file=True).parent


def builtin(api):
    def read(path):
        name = path.split('/')[-1]
        data = api(path)
        node = data.get(name)
        require(isinstance(node, dict) and node.get('python_module') == 'nodes'
                and (name != 'PreviewImage' or node.get('output_node') is True),
                '缺少或无法核实 ComfyUI 内置节点 ' + name)
        return data
    return read


def models(api, root):
    from firefly_models import _loader
    info = {}
    _loader(builtin(api), info, {}, False)
    choices = []
    for name in info['checkpoints'][:64]:
        try:
            choices.append(dict(name=name, kind=model_type(root, name)))
        except Problem as exc:
            choices.append(dict(name=name, error=str(exc)))
    return choices


def graph(api, root, p, filename):
    from firefly_models import _check, _loader, _node, _signature, _SAMPLING
    validate_edit(p)
    require(re.fullmatch(r'FireflyEdit_[a-f0-9]{32}/input\.png', filename))
    api = builtin(api)
    loader = _loader(api, {}, p, False)
    kind = model_type(root, loader['ckpt_name'])
    local = p['mode'] != 'style'
    require(local or kind == 'base', '图生图请选择 4 通道普通底模。')
    def check(name, fields, outputs=()):
        _check(name, _signature(api, name), fields, outputs, p)
    check('LoadImage', dict(image='COMBO'), ('IMAGE', 'MASK'))
    check('CLIPTextEncode', dict(text='STRING', clip='CLIP'), ('CONDITIONING',))
    check('KSampler', dict(model='MODEL', seed='INT', steps='INT', cfg='FLOAT', sampler_name='COMBO',
                           scheduler='COMBO', positive='CONDITIONING', negative='CONDITIONING',
                           latent_image='LATENT', denoise='FLOAT'), ('LATENT',))
    check('VAEDecode', dict(samples='LATENT', vae='VAE'), ('IMAGE',))
    check('PreviewImage', dict(images='IMAGE'))
    positive = p['positive'].strip()
    negative = p['negative'].strip()
    if p['mode'] == 'remove':
        negative = ', '.join(filter(None, [negative, positive, 'object, foreground subject, text']))
        positive = ''
    if not positive:
        positive = 'continuous background, matching surroundings, natural texture, consistent lighting'
    inputs = dict(pixels=['8', 0], vae=['1', 2])
    g = {
        '1': _node('CheckpointLoaderSimple', **loader),
        '2': _node('CLIPTextEncode', clip=['1', 1], text=positive),
        '3': _node('CLIPTextEncode', clip=['1', 1], text=negative),
        '5': _node('KSampler', model=['1', 0], seed=p['seed'], steps=p['steps'], cfg=p['cfg'],
                   positive=['2', 0], negative=['3', 0], latent_image=['4', 0], denoise=p['denoise'], **_SAMPLING),
        '6': _node('VAEDecode', samples=['5', 0], vae=['1', 2]),
        '7': _node('PreviewImage', images=['6', 0]),
        '8': _node('LoadImage', image=filename),
    }
    sampler = g['5']['inputs']
    if kind == 'inpaint':
        check('InpaintModelConditioning', dict(positive='CONDITIONING', negative='CONDITIONING', vae='VAE',
                                               pixels='IMAGE', mask='MASK', noise_mask='BOOLEAN'),
              ('CONDITIONING', 'CONDITIONING', 'LATENT'))
        g['4'] = _node('InpaintModelConditioning', positive=['2', 0], negative=['3', 0],
                       mask=['8', 1], noise_mask=True, **inputs)
        sampler.update(positive=['4', 0], negative=['4', 1], latent_image=['4', 2])
    else:
        check('VAEEncode', dict(pixels='IMAGE', vae='VAE'), ('LATENT',))
        g['4'] = _node('VAEEncode', **inputs)
        if local:
            check('SetLatentNoiseMask', dict(samples='LATENT', mask='MASK'), ('LATENT',))
            g['9'] = _node('SetLatentNoiseMask', samples=['4', 0], mask=['8', 1])
            sampler.update(latent_image=['9', 0])
    return g



def source_dir(data, batch):
    require(isinstance(batch, str) and re.fullmatch('[a-f0-9]{32}', batch))
    return data / 'edits' / batch


def remove_files(folder, names):
    # Only regular files with exact internal names. Never follow links or recursively delete.
    try:
        safe(folder)
        for name in names:
            try:
                safe(folder / name, file=True).unlink()
            except FileNotFoundError:
                pass
        folder.rmdir()
    except (Problem, OSError):
        pass


def remove_source(data, batch):
    remove_files(source_dir(data, batch), ('source.png', 'mask.png'))


def save_source(data, batch, src, mask):
    folder = source_dir(data, batch)
    safe(folder.parent, create=True)
    folder.mkdir()
    try:
        for name, im in [('source.png', src), ('mask.png', mask)]:
            with (safe(folder) / name).open('xb') as f:
                im.save(f, 'PNG', compress_level=2)
    except Exception:
        remove_source(data, batch)
        raise


def read_source(data, job):
    folder = source_dir(data, job['batch'])
    p = job['p']
    size = (p['width'], p['height'])
    def read(name, limit):
        with safe(folder / name, file=True).open('rb') as f:
            return f.read(limit+1)
    src = decode(read('source.png', MAX_SOURCE))
    mask = decode(read('mask.png', MAX_MASK), size)
    l, t, r, b = p['edges']
    require((src.width+l+r, src.height+t+b) == size, '原图与提交尺寸不一致。')
    require(pixel_digest(src, mask) == p['digest'], '编辑底图或蒙版已更改，已停止处理。')
    return src, mask


def input_name(job):
    require(re.fullmatch('[a-f0-9]{32}', job['ticket']))
    return 'FireflyEdit_' + job['ticket'] + '/input.png'


def stage(root, data, job):
    pixels = prepare(*read_source(data, job), job['p'])
    path = safe(root / 'input') / input_name(job)
    path.parent.mkdir()
    try:
        with (safe(path.parent) / path.name).open('xb') as stream:
            pixels.save(stream, 'PNG')
    except Exception:
        unstage(root, job)
        raise


def unstage(root, job):
    remove_files((root / 'input' / input_name(job)).parent, ('input.png',))


def render(data, job, item, api):
    name = item.get('filename')
    require(item.get('type') == 'temp' and item.get('subfolder') == '' and isinstance(name, str)
            and re.fullmatch(r'ComfyUI_temp_[a-z]{5}_[0-9]{1,20}_?\.png', name),
            '无法确认编辑预览文件。')
    raw = api('/view?type=temp&filename='+name, png=True)
    src, mask = read_source(data, job)
    return png(composite(src, mask, decode(raw), job['p']))


def publish(folder, job, result):
    require(folder and Path(folder).name == 'Firefly' and re.fullmatch('[a-f0-9]{32}', job['ticket']))
    name = 'edit_' + job['ticket'] + '.png'
    path = safe(Path(folder), create=True) / name
    try:
        with path.open('xb') as f:
            f.write(result)
    except FileExistsError:
        # A previous run may have finished the exclusive write just before a crash.
        with safe(path, file=True).open('rb') as f:
            require(f.read(len(result)+1) == result, '同名文件已存在，未覆盖。')
    return name
