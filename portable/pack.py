"""Build fresh runtime volumes and raw model slices. Only pinned upstream inputs."""
import argparse
import email.parser
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import ARCHIVE, BASE, CACHE, EDIT, HERE, INPUTS, MODELS, checked, sha

CAP = 1800 * 1024**2
LIMIT = 2**31
PREFIX = 'Firefly-1.3.0'
LIGHT = 'FireflyWorkbench-1.3.0.zip'
LIGHT_HASH = '726d3e54bca87e78f359f32a4734dcbbdcc839892d53f3e5d40b1375cb907961'
PY = 'python_embeded'
SITE = PY+'/Lib/site-packages/'
COMFY = ('alembic_db api_server app blueprints comfy comfy_api comfy_api_nodes comfy_config '
         'comfy_execution comfy_extras middleware utils alembic.ini comfyui_version.py cuda_malloc.py '
         'default_workflow.json execution.py folder_paths.py hook_breaker_ac10a0.py latent_preview.py '
         'LICENSE main.py node_helpers.py nodes.py protocol.py pyproject.toml README.md requirements.txt server.py').split()


def runtime_file(path):
    parts = path.split('/')
    if any(x.lower().startswith('.git') or x == '__pycache__' for x in parts):
        return False
    if parts[-1] in ('direct_url.json', 'RECORD') or path.endswith(('.pyc', '.pyo')):
        return False
    if parts[0] == 'ComfyUI':
        return parts[1] in COMFY or path.startswith('ComfyUI/models/configs/')
    if parts[0] != PY:
        return False
    if len(parts) == 2:
        return path.endswith(('.pyd', '.exe', '.dll', '.zip', '._pth', '.cat', 'LICENSE.txt'))
    return path.startswith(SITE) and not parts[3].startswith(('pygit2', 'comfyui_embedded_docs'))


def record(path, target=''):
    n = path.stat().st_size
    if not 0 < n < LIMIT:
        raise ValueError(path)
    print(path.name, n, flush=True)
    return dict(name=path.name, bytes=n, sha256=sha(path), target=target)


def dump(path, value):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write('\n')


def put(z, inventory, name, data):
    if name in inventory or '\\' in name or ':' in name or any(p in ('', '..', '.') for p in name.split('/')):
        raise ValueError(name)
    info = zipfile.ZipInfo(name, (2026, 12, 31, 0, 0, 0))
    z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=1)
    inventory[name] = [len(data), hashlib.sha256(data).hexdigest()]


def pack_runtime(out, clean):
    items, parts, deps = {}, [], []
    z = None
    size = 0
    # clean is created by this build from the pinned archive, never from a live installation.
    with zipfile.ZipFile(checked('sp.whl')) as sp:
        for name in sp.namelist():
            if name.startswith('sentencepiece/') and sp.read(name) != (clean/SITE/name).read_bytes():
                raise ValueError('SentencePiece mismatch '+name)
    for f in sorted(clean.rglob('*')):
        name = f.relative_to(clean).as_posix()
        if not f.is_file() or not runtime_file(name):
            continue
        if f.is_symlink() or f.resolve() != f:
            raise ValueError(name)
        if z is None or size + f.stat().st_size > CAP:
            if z:
                z.close()
                parts.append(record(path))
            path = out/f'{PREFIX}-runtime-{len(parts)+1:02}.zip'
            z = zipfile.ZipFile(path, 'x')
            size = 0
        data = f.read_bytes()
        if name.endswith('.dist-info/METADATA'):
            meta = email.parser.BytesHeaderParser().parsebytes(data)
            url = f.with_name('direct_url.json')
            wheel = json.loads(url.read_bytes())['archive_info']['hashes']['sha256'] if url.exists() else None
            deps.append(dict(name=meta['Name'], version=meta['Version'], upstream_wheel_sha256=wheel,
                             license=(meta['License-Expression'] or meta['License'] or 'see notices').splitlines()[0],
                             metadata=name))
        put(z, items, name, data)
        size += len(data)
    z.close()
    parts.append(record(path))
    dump(out/'runtime.json', dict(parts=parts, files=items, packages=deps))


def split_model(out, path, target, cap=CAP):
    result = []
    with path.open('rb') as src:
        left = path.stat().st_size
        while left:
            part = out/f'{PREFIX}-{path.stem}.part{len(result)+1:02}'
            n = min(cap, left)
            digest = hashlib.sha256()
            with part.open('xb') as dst:
                while n:
                    buf = src.read(min(n, 4 << 20))
                    if not buf:
                        raise ValueError('truncated input')
                    dst.write(buf)
                    digest.update(buf)
                    n -= len(buf)
                    left -= len(buf)
            result.append(dict(name=part.name, bytes=part.stat().st_size, sha256=digest.hexdigest(), target=target))
    return result


def build(out, archive, models, unet):
    if out.resolve().drive.upper() == 'C:' or shutil.disk_usage(out.parent).free < 40*1024**3:
        raise ValueError('请在非 C 盘准备 40 GiB 以上空闲空间用于构建')
    out.mkdir()
    checked(ARCHIVE, archive)
    with tempfile.TemporaryDirectory(dir=CACHE, prefix='clean-') as tmp:
        root = Path(tmp)/'ComfyUI_windows_portable'
        subprocess.run(['tar.exe', '-xf', str(archive), '-C', tmp, '--exclude', '*/.git', '--exclude', '*/.git/*',
                        'ComfyUI_windows_portable/'+PY, 'ComfyUI_windows_portable/ComfyUI'], check=True)
        paths = {name: models/sub/name for name, sub in MODELS.items()}
        subprocess.run([str(root/PY/'python.exe'), '-I', '-B', '-X', 'utf8', str(HERE/'verify_model.py'),
                        str(paths[BASE]), str(unet), str(paths[EDIT])], check=True,
                       env=dict(os.environ, TEMP=tmp, TMP=tmp, TORCH_HOME=tmp, HF_HOME=tmp))
        for name in paths.keys()-{BASE, EDIT}:
            checked(name, paths[name])
        parts, files = [], {}
        for name, path in paths.items():
            target = 'ComfyUI/models/'+MODELS[name]+'/'+name
            parts.extend(split_model(out, path, target))
            files[target] = (path.stat().st_size, INPUTS[name][0])
            print(name, 'split', flush=True)
        dump(out/'models.json', dict(parts=parts, files=files))
        pack_runtime(out, root)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for key in ['out', 'archive', 'models', 'unet']:
        p.add_argument(key, type=lambda x: Path(x).resolve())
    build(**vars(p.parse_args()))
