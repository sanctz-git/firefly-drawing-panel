"""Finalize local-only delivery. Inputs come from pack.py and pinned archives."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tarfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import CACHE, EDIT, HERE, HF, INPUTS, MODELS, NOTICES, ROOT, SOURCES, checked, sha
from pack import LIGHT, LIGHT_HASH, PREFIX, SITE, dump, put, record, runtime_file

WEB = 'app.js assistant.css assistant.js canvas.js editor.css editor.html editor.js gallery.css gallery.js index.html lake.svg logo.svg optimizer.js queue.css queue.js style.css workshop.css workshop.html workshop.js'.split()
PANEL = 'panel.py firefly_editor.py firefly_images.py firefly_models.py firefly_paths.py firefly_startup.py firefly_state.py firefly_translation.py firefly_workshop.py VERSION LICENSE'.split()
TOOLS = ['launch.py', 'Start_Portable.cmd', 'verify.py', '第三方说明.md', '使用说明.txt']
ARGOS = ['README.md', 'metadata.json', 'sentencepiece.model', 'model/config.json',
         'model/model.bin', 'model/shared_vocabulary.json']
STAGE = {
    'runtime.json': '828ea3777d5344e33faeea72411355b408b57dc5f0009313b2ed2e1fda434b09',
    'models.json': 'df3978c528b792d8b8e70524fb379f8ccc27d08d67f29fb35107548ac796ff0d',
}


def local(path):
    if path.resolve() != path:
        raise ValueError(path)
    data = path.read_bytes().replace(b'\r\n', b'\n')
    return data.replace(b'\n', b'\r\n') if path.suffix in ('.cmd', '.txt') else data


def app_volume(path, inventory, deps, light):
    if sha(light) != LIGHT_HASH:
        raise ValueError('轻量包校验未通过')
    with zipfile.ZipFile(path, 'x') as z:
        def add(name, data):
            put(z, inventory, name, data)

        with zipfile.ZipFile(light) as archive:
            for name in PANEL + ['web/'+s for s in WEB]:
                add('Workbench/'+name, archive.read('FireflyWorkbench/'+name))
            add('LICENSE', archive.read('FireflyWorkbench/LICENSE'))
        add('Workbench/translation_worker.py', local(ROOT/'translation_worker.py'))
        for name in TOOLS:
            add(name, local(HERE/name))
        for name in list(NOTICES)+[s+'.md' for s in HF]:
            add('ThirdParty/'+name, checked(name).read_bytes())
        for name in SOURCES:
            add('ThirdParty/source/'+name, checked(name).read_bytes())
        with tarfile.open(CACHE/'PyOpenGL.tar.gz') as t:
            add('ThirdParty/PyOpenGL-license.txt', t.extractfile('pyopengl-3.1.10/license.txt').read())
        with zipfile.ZipFile(checked('new.whl')) as wheel:
            for name in wheel.namelist():
                if name.startswith(('ctranslate2/', 'ctranslate2-4.9.5.dist-info/')) and not name.endswith('/RECORD'):
                    add(SITE+name, wheel.read(name))
        with zipfile.ZipFile(checked('argos.model')) as model:
            for name in ARGOS:
                add('zh_en/'+name, model.read('translate-zh_en-1_9/'+name))
        add('ready', b'translate-zh_en-1_9')
        add('ComfyUI/models/checkpoints/'+EDIT+'.NOTICE.txt',
            b'Modified by Firefly: FP16 Diffusers SDXL Inpainting 0.1 UNet remapped to ComfyUI keys; '
            b'CLIP and VAE from SDXL Base 1.0. No tensor arithmetic. CreativeML Open RAIL++-M, '
            b'paragraph 5 and Attachment A apply. See ThirdParty/OpenRAIL.md and ThirdParty/inputs.json.')
        inputs = {k: dict(sha256=v[0], source=v[1]) for k, v in INPUTS.items()}
        inputs[LIGHT] = dict(sha256=LIGHT_HASH, source='Firefly Workbench 1.3.0 local release 5a01c22')
        add('ThirdParty/inputs.json', json.dumps(inputs, indent=2, sort_keys=True).encode())
        add('ThirdParty/packages.json', json.dumps(deps, indent=2).encode())
        put(z, {}, 'FILES.json', json.dumps(inventory, sort_keys=True, indent=1).encode())
        return sum(x[0] for x in inventory.values()) + z.getinfo('FILES.json').file_size


def tools(out, parts, size):
    index = out/'Portable.json'
    dump(index, dict(version='1.3.0', installed=size, parts=parts))
    template = (HERE/'install.ps1').read_text(encoding='utf-8')
    script = template.replace('@SIZE@', str(index.stat().st_size)).replace('@DIGEST@', sha(index))
    (out/'Install.ps1').write_text(script, encoding='utf-8-sig', newline='\r\n')
    for name, opt in [('Install', ''), ('Verify', ' -VerifyOnly'), ('Download', ' -Download')]:
        body = ('@echo off\nsetlocal DisableDelayedExpansion\npushd "%~dp0" || exit /b 1\n'
                '"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File ".\\Install.ps1"'
                +opt+'\nset "rc=%errorlevel%"\npopd\npause\nexit /b %rc%\n')
        (out/(name+'.cmd')).write_text(body, encoding='ascii', newline='\r\n')
    for name in ['使用说明.txt', '第三方说明.md']:
        (out/name).write_bytes(local(HERE/name))
    shutil.copyfile(checked('OpenRAIL.md'), out/'OpenRAIL.md')
    sums = {p['name']: p['sha256'] for p in parts}
    for f in out.iterdir():
        if f.name not in sums:
            sums[f.name] = sha(f)
    (out/'SHA256SUMS.txt').write_text(''.join(f'{v}  {k}\n' for k, v in sorted(sums.items())),
                                      encoding='utf-8', newline='\n')


def finish(volumes, out, light):
    if out.drive.upper() == 'C:' or shutil.disk_usage(out.parent).free < 26*1024**3:
        raise ValueError('请在非 C 盘为成品分卷预留 26 GiB')
    for name, digest in STAGE.items():
        if sha(volumes/name) != digest:
            raise ValueError('构建中间清单变化，请先核对官方包、构建工具版本和逐文件差异 '+name)
    meta = json.loads((volumes/'runtime.json').read_bytes())
    models = json.loads((volumes/'models.json').read_bytes())
    files = meta['files']
    if not all(runtime_file(k) for k in files):
        raise ValueError('运行环境白名单不匹配')
    expected = {'ComfyUI/models/'+folder+'/'+name: INPUTS[name][0] for name, folder in MODELS.items()}
    if {k: v[1] for k, v in models['files'].items()} != expected:
        raise ValueError('模型白名单不匹配')
    files.update(models['files'])
    out.mkdir()
    app = out/f'{PREFIX}-app.zip'
    size = app_volume(app, files, meta['packages'], light)
    parts = [record(app)]
    for p in meta['parts']+models['parts']:
        name = p['name']
        if Path(name).name != name or not name.startswith(PREFIX+'-') or (p['target'] and p['target'] not in expected):
            raise ValueError(name)
        src = volumes/name
        if src.resolve() != src or (out/name).exists():
            raise ValueError(name)
        shutil.copyfile(src, out/name)
        if record(out/name, p['target']) != p:
            raise ValueError('分卷异常 '+name)
        parts.append(p)
    tools(out, parts, size)
    print(len(files), size, 'bytes installed', len(parts), 'parts')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    for key in ('volumes', 'out', 'light'):
        p.add_argument(key, type=lambda s: Path(s).resolve())
    finish(**vars(p.parse_args()))
