"""Local ComfyUI model discovery, preset checks and fixed, single-image workflows."""
import re

CHECKPOINT = 'Illustrious-XL-v1.0.safetensors'
BIREF = 'birefnet.safetensors'
MIN_SIDE = 384
MAX_SIDE = 2048
SIDE_STEP = 64
HIGH_PIXELS = 1_572_864
MAX_PIXELS = 3_145_728
SIZE_LIMITS = dict(min=MIN_SIDE, max=MAX_SIDE, step=SIDE_STEP, warn=HIGH_PIXELS, pixels=MAX_PIXELS)

# Standard, low VRAM, high detail. Keep the original dimensions for saved jobs.
SIZES = {
    'portrait': [(1024, 1536), (768, 1152), (1280, 1920)],
    'wide': [(1536, 960), (1280, 800), (2048, 1280)],
    'square': [(1024, 1024), (768, 768), (1536, 1536)],
    'tall': [(960, 1536), (800, 1280), (1280, 2048)],
    'landscape': [(1536, 1024), (1152, 768), (1920, 1280)],
    'hd': [(1536, 864), (1280, 720), (1920, 1080)],
    'phone': [(864, 1536), (720, 1280), (1080, 1920)],
    'classic': [(1280, 960), (1024, 768), (1792, 1344)],
    'vertical': [(960, 1280), (768, 1024), (1344, 1792)],
}
_PRESET_SIZES = frozenset(size for choices in SIZES.values() for size in choices)
BASE = 'CheckpointLoaderSimple CLIPTextEncode EmptyLatentImage KSampler VAEDecode SaveImage'.split()
EXTRA = 'LoadBackgroundRemovalModel RemoveBackground InvertMask JoinImageWithAlpha'.split()
_REQUIRED = set('preset positive negative width height steps cfg seed'.split())
_SAMPLING = {'sampler_name': 'dpmpp_2m', 'scheduler': 'karras'}


class Problem(Exception):
    """A concise diagnostic suitable for display in the panel."""


def _safe_model(value):
    # Preserve the server's exact spelling, including Windows subdirectory separators.
    if not isinstance(value, str) or not 1 <= len(value) <= 1024:
        return False
    if re.search(r'[\x00-\x1f\x7f\ud800-\udfff:<>|"?*]', value):
        return False
    for part in re.split(r'[\\/]', value):
        if not part or part.endswith((' ', '.')):
            return False
        if re.match(r'(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)', part):
            return False
    return True


def validate(p, draft=False, custom=False):
    if not isinstance(p, dict) or not _REQUIRED <= set(p) <= _REQUIRED | {'checkpoint', 'background'}:
        raise Problem('绘图参数不完整或含有未知选项。')
    width, height = p['width'], p['height']
    if any(type(side) is not int or not MIN_SIDE <= side <= MAX_SIDE for side in (width, height)):
        raise Problem(f'宽度和高度都必须是 {MIN_SIDE}–{MAX_SIDE} 之间的整数。')
    # Only exact preset pairs (including legacy 1280 × 800) can skip the custom grid.
    if custom or (width, height) not in _PRESET_SIZES:
        if width % SIDE_STEP or height % SIDE_STEP:
            raise Problem(f'自定义尺寸的宽度和高度都必须是 {SIDE_STEP} 的倍数。')
    if width * height > MAX_PIXELS:
        raise Problem(f'总像素不能超过 {MAX_PIXELS:,}，请减小宽度或高度。')
    if p['preset'] not in ('portrait', 'wide', 'chibi'):
        raise Problem('请检查绘图预设。')
    validate_sampling(p, allow_empty=draft)


def validate_sampling(p, allow_empty=False):
    if (any(type(p[k]) is not int for k in ('steps', 'seed')) or
            not 1 <= p['steps'] <= 50 or not 0 <= p['seed'] <= 4294967295 or
            type(p['cfg']) not in (float, int) or not 1 <= p['cfg'] <= 12):
        raise Problem('请检查预设、步数（1–50）、CFG（1–12）及种子（0–4294967295）。')
    for key in ('positive', 'negative'):
        value = p[key]
        if not isinstance(value, str) or len(value) > 3000 or re.search(r'[\0\ud800-\udfff]', value):
            raise Problem('每栏提示词最多 3000 字符，请检查是否含有无效字符。')
    if not allow_empty and not p['positive'].strip():
        raise Problem('请填写画面描述。')
    for key in ('checkpoint', 'background'):
        value = p.get(key, '')
        if value != '' and not _safe_model(value):
            raise Problem('模型名称无效，请从本机模型列表重新选择。')


def _options(spec):
    """ComfyUI returns either [[...], ...] or ['COMBO', {'options': [...]}]."""
    if isinstance(spec[0], list):
        return spec[0]
    if spec[0] == 'COMBO' and len(spec) > 1 and isinstance(spec[1], dict):
        choices = spec[1].get('options')
        if isinstance(choices, list):
            return choices
    return None


def _signature(api, name):
    data = api('/object_info/' + name)
    node = data.get(name) if isinstance(data, dict) else None
    if not isinstance(node, dict):
        raise Problem('缺少节点 ' + name + '，请检查 ComfyUI 版本和启动日志。')
    inputs = node.get('input')
    required = inputs.get('required', {}) if isinstance(inputs, dict) else None
    optional = inputs.get('optional', {}) if isinstance(inputs, dict) else None
    outputs = node.get('output', [])
    if (not isinstance(required, dict) or not isinstance(optional, dict) or
            not isinstance(outputs, list) or not all(isinstance(t, str) for t in outputs)):
        raise Problem(name + ' 节点端口信息无效，请检查 ComfyUI 版本。')
    fields = {**required, **optional}
    if any(not isinstance(spec, list) or not spec for spec in fields.values()):
        raise Problem(name + ' 节点输入格式无效。')
    if node.get('api_node'):
        raise Problem(name + ' 声明为外部 API 节点，仅支持本机绘图节点。')
    if name == 'SaveImage' and node.get('output_node') is False:
        raise Problem('SaveImage 未声明为输出节点，请检查 ComfyUI 版本。')
    return fields, required, outputs


def _check(name, signature, expected, returns=(), values=None):
    fields, required, outputs = signature
    if outputs[:len(returns)] != list(returns):
        raise Problem(name + ' 的输出端口不兼容，需要 ' + '、'.join(returns) + '。')
    for key in required:
        if key not in expected:
            raise Problem(name + ' 还需要输入 ' + key + '，当前预设不支持。')
    for key, kind in expected.items():
        if key not in fields:
            raise Problem(name + ' 缺少输入 ' + key + '。')
        spec = fields[key]
        if kind == 'COMBO':
            choices = _options(spec)
            if choices is None:
                raise Problem(name + ' 未提供 ' + key + ' 可选项。')
            if key in _SAMPLING and _SAMPLING[key] not in choices:
                raise Problem(name + ' 不支持预设所需的 ' + _SAMPLING[key] + '。')
        elif spec[0] != kind:
            raise Problem(name + ' 的 ' + key + ' 输入应为 ' + kind + '。')
        elif values and key in values and len(spec) > 1 and isinstance(spec[1], dict):
            low, high = spec[1].get('min'), spec[1].get('max')
            if ((type(low) in (float, int) and values[key] < low) or
                    (type(high) in (float, int) and values[key] > high)):
                raise Problem(name + ' 的 ' + key + ' 超出当前节点支持的范围。')


def _loader(api, info, p, cut):
    name, field, key, label, preferred = (
        (EXTRA[0], 'bg_removal_name', 'background', '抠图模型（background_removal）', BIREF) if cut else
        (BASE[0], 'ckpt_name', 'checkpoint', '绘图模型（checkpoints）', CHECKPOINT))
    signature = _signature(api, name)
    fields = signature[0]
    if cut and field not in fields:
        candidates = [k for k, v in fields.items() if _options(v) is not None]
        if len(candidates) == 1:
            field = candidates[0]
    if field not in fields:
        raise Problem(name + ' 缺少模型输入 ' + field + '。')
    options = _options(fields[field])
    if options is None:
        raise Problem(name + ' 未提供可选模型列表。')
    models = list(dict.fromkeys(opt for opt in options if _safe_model(opt)))
    if not models:
        raise Problem('未找到可用的' + label + '，请在 ComfyUI 刷新模型后重新检查。')
    default = next((m for m in models if re.split(r'[\\/]', m)[-1].casefold() == preferred.casefold()), None)
    info[key + 's'] = models
    info[key] = default or next((m for m in models if m.lower().endswith('.safetensors')), models[0])
    selected = p.get(key) or info[key]
    if selected not in models:
        raise Problem('所选' + label + '不在本机列表中，请重新检查并选择。')
    _check(name, signature, {field: 'COMBO'}, ('BACKGROUND_REMOVAL',) if cut else ('MODEL', 'CLIP', 'VAE'))
    return {field: selected}


def _base(api, info, p):
    loader = _loader(api, info, p, False)
    _check(BASE[1], _signature(api, BASE[1]), {'clip': 'CLIP', 'text': 'STRING'}, ('CONDITIONING',))
    _check(BASE[2], _signature(api, BASE[2]), {'width': 'INT', 'height': 'INT', 'batch_size': 'INT'},
           ('LATENT',), dict(p, batch_size=1))
    _check(BASE[3], _signature(api, BASE[3]),
           {'model': 'MODEL', 'positive': 'CONDITIONING', 'negative': 'CONDITIONING', 'latent_image': 'LATENT',
            'seed': 'INT', 'steps': 'INT', 'cfg': 'FLOAT', 'sampler_name': 'COMBO', 'scheduler': 'COMBO',
            'denoise': 'FLOAT'}, ('LATENT',), dict(p, denoise=1))
    _check(BASE[4], _signature(api, BASE[4]), {'samples': 'LATENT', 'vae': 'VAE'}, ('IMAGE',))
    _check(BASE[5], _signature(api, BASE[5]), {'images': 'IMAGE', 'filename_prefix': 'STRING'})
    return loader


def _background(api, info, p):
    loader = _loader(api, info, p, True)
    signature = _signature(api, EXTRA[1])
    fields, _, outputs = signature
    args, expected = {}, {}
    for kind, source in [('BACKGROUND_REMOVAL', '8'), ('IMAGE', '6')]:
        keys = [key for key, spec in fields.items() if spec[0] == kind]
        if len(keys) != 1:
            raise Problem('RemoveBackground 需要一个 ' + kind + ' 输入。')
        args[keys[0]] = [source, 0]
        expected[keys[0]] = kind
    if 'resolution' in fields:
        args['resolution'] = 1024
        expected['resolution'] = 'INT'
    _check(EXTRA[1], signature, expected, values={'resolution': 1024})
    if 'MASK' not in outputs:
        raise Problem('RemoveBackground 未提供 MASK 输出。')
    _check(EXTRA[2], _signature(api, EXTRA[2]), {'mask': 'MASK'}, ('MASK',))
    _check(EXTRA[3], _signature(api, EXTRA[3]), {'image': 'IMAGE', 'alpha': 'MASK'}, ('IMAGE',))
    return loader, args, outputs.index('MASK')


def inspect_models(api):
    info = {'base': '', 'cut': '', 'checkpoints': [], 'backgrounds': [], 'checkpoint': '', 'background': ''}
    for key, probe in [('base', _base), ('cut', _background)]:
        try:
            probe(api, info, {})
        except Problem as exc:
            info[key] = str(exc)
    return info


def _node(name, /, **inputs):
    return {'class_type': name, 'inputs': inputs}


def graph(p, api):
    """Recheck live metadata at submission. Never accept an arbitrary node or file path."""
    validate(p)
    g = {
        '1': _node(BASE[0], **_base(api, {}, p)),
        '2': _node(BASE[1], clip=['1', 1], text=p['positive']),
        '3': _node(BASE[1], clip=['1', 1], text=p['negative']),
        '4': _node(BASE[2], width=p['width'], height=p['height'], batch_size=1),
        '5': _node(BASE[3], model=['1', 0], positive=['2', 0], negative=['3', 0], latent_image=['4', 0],
                   seed=p['seed'], steps=p['steps'], cfg=p['cfg'], denoise=1, **_SAMPLING),
        '6': _node(BASE[4], samples=['5', 0], vae=['1', 2]),
        '7': _node(BASE[5], images=['6', 0], filename_prefix='Firefly/' + p['preset']),
    }
    if p['preset'] == 'chibi':
        loader, args, index = _background(api, {}, p)
        g['8'] = _node(EXTRA[0], **loader)
        g['9'] = _node(EXTRA[1], **args)
        g['10'] = _node(EXTRA[2], mask=['9', index])
        g['11'] = _node(EXTRA[3], image=['6', 0], alpha=['10', 0])
        g['7']['inputs']['images'] = ['11', 0]
    return g
