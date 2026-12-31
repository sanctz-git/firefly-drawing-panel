"""Build and audit the Public Portable attachment set, never an installed directory."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import ARCHIVE, EDIT, HERE, HF, MODELS, ROOT, UNET, checked, sha
from finish import PANEL, WEB, local
from pack import LIGHT_HASH, LIMIT, dump, put
from public_models import PRIOR, SOURCES, model_files, pinned, volumes

APP = 'Firefly-Public-1.3.0-app.zip'
INDEX = 'Public-Portable.json'
SUMS = 'SHA256SUMS-public.txt'
PS = 'Public-Portable.ps1'
NOTICES = ('LICENSE', 'PUBLIC-NOTICE.md', 'PUBLIC-README.txt', 'OpenRAIL.md', 'BiRefNet-LICENSE')
CMDS = {'Install-Public.cmd': False, 'Verify-Public.cmd': True}
INPUTS = pinned(PRIOR/'inputs.json', SOURCES)
DOWNLOADS = (
    ('comfy', 'ComfyUI Windows NVIDIA v0.50.0', ARCHIVE, 1970315900),
    ('argos', 'Argos zh_en 1.9', 'argos.model', 74481402),
    ('ct2', 'CTranslate2 4.9.5', 'new.whl', 24416126),
    ('sp', 'SentencePiece 0.2.2', 'sp.whl', 1247987),
)
INIT = {'__main__.py': 'public_setup.py', 'runtime_list.py': 'runtime_list.py',
        'verify.py': 'verify.py', 'Start_Portable.cmd': 'Start_Portable.cmd', 'launch.py': 'launch.py'}
ATTRIBUTION = ('OpenRAIL.md', 'BiRefNet-LICENSE', 'CTranslate2-LICENSE', 'SentencePiece-LICENSE',
               'argos-license', 'CC-BY.txt', *(k+'.md' for k in HF))
MODIFIED = 'ComfyUI/models/checkpoints/'+EDIT+'.NOTICE.txt'
PANEL_FILES = PANEL + ['web/'+name for name in WEB]


def upstream():
    result = []
    for key, version, original, size in DOWNLOADS:
        source = INPUTS[original]
        url = source['source']
        result.append(dict(id=key, version=version, bytes=size, name=url.rsplit('/',1)[1],
                           url=url, sha256=source['sha256']))
    return result


def public_names():
    return {APP, INDEX, PS, SUMS, *CMDS, *NOTICES, *(p['name'] for p in volumes())}


def payload_names():
    return {*INIT, 'LICENSE', 'PUBLIC-NOTICE.md', 'PUBLIC-README.txt', MODIFIED,
            'Workbench/translation_worker.py', 'ThirdParty/model-sources.json',
            *('Workbench/'+f for f in PANEL_FILES), *('ThirdParty/'+f for f in ATTRIBUTION)}


def app_bytes(light):
    if light.resolve() != light or sha(light) != LIGHT_HASH:
        raise ValueError('轻量 ZIP 与锁定版本不匹配')
    with zipfile.ZipFile(light) as z:
        data = {'Workbench/'+name: z.read('FireflyWorkbench/'+name) for name in PANEL_FILES}
    data['LICENSE'] = data['Workbench/LICENSE']
    data['Workbench/translation_worker.py'] = local(ROOT/'translation_worker.py')
    for target, name in INIT.items():
        data[target] = local(HERE/name)
    for name in ('PUBLIC-NOTICE.md', 'PUBLIC-README.txt'):
        data[name] = local(HERE/name)
    for name in ATTRIBUTION:
        data['ThirdParty/'+name] = checked(name).read_bytes()
    data[MODIFIED] = (b'Modified by Firefly: Diffusers SDXL Inpainting 0.1 FP16 UNet tensors remapped '
                      b'to ComfyUI keys with SDXL Base 1.0 CLIP and VAE. No tensor arithmetic. '
                      b'CreativeML Open RAIL++-M paragraph 5 and Attachment A apply. '
                      b'See ThirdParty/OpenRAIL.md and ThirdParty/model-sources.json.')
    data['ThirdParty/model-sources.json'] = json.dumps(
        {k: INPUTS[k] for k in (*MODELS, UNET, *(n+'.md' for n in HF))}, indent=2, sort_keys=True).encode()
    if data.keys() != payload_names():
        raise ValueError('应用文件白名单变化')
    for name, content in data.items():
        if b'\x00' in content:
            raise ValueError(name)
        content.decode('utf-8')
    return data


def cmd(verify):
    flags = ' -VerifyOnly' if verify else ''
    start = 'pause\n' if verify else 'pushd "FireflyPublic" || exit /b 1\ncall Start_Portable.cmd\npopd\n'
    body = ('@echo off\nsetlocal DisableDelayedExpansion\npushd "%~dp0" || exit /b 1\n'
            '"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -NoProfile '
            '-ExecutionPolicy Bypass -File ".\\'+PS+'"'+flags+'\n'
            'if errorlevel 1 (\n  pause\n  exit /b 1\n)\n'+start+'popd\n')
    return body.replace('\n','\r\n').encode('ascii')


def installer(index):
    text = (HERE/'public_install.ps1').read_text(encoding='utf-8')
    text = text.replace('@SIZE@', str(index.stat().st_size)).replace('@DIGEST@', sha(index))
    return text.replace('\n','\r\n').encode('utf-8-sig')


def pin(path):
    return dict(name=path.name, bytes=path.stat().st_size, sha256=sha(path))


def manifest(out, payload):
    return dict(version='1.3.0', edition='Public Portable', firstRunOnline=True,
                upstream=upstream(), app=pin(out/APP), payload=payload,
                notices=[pin(out/n) for n in NOTICES], models=model_files(), parts=volumes(),
                python=dict(bytes=105696, sha256='ef8f51028ac5329641985112f8efb1c2d4c47c86b8011ddf7e6fae21e2b4e5a1'))


def build(out, model_parts, light):
    if out.drive.upper() == 'C:' or shutil.disk_usage(out.parent).free < 21*1024**3:
        raise ValueError('请在非 C 盘准备 21 GiB 空闲空间')
    data = app_bytes(light)
    out.mkdir()
    payload = {}
    with zipfile.ZipFile(out/APP, 'x') as z:
        for name, content in sorted(data.items()):
            put(z, payload, name, content)
    for name in NOTICES:
        (out/name).write_bytes(data[name] if name in data else data['ThirdParty/'+name])
    for name, verify in CMDS.items():
        (out/name).write_bytes(cmd(verify))
    for part in volumes():
        src = model_parts/part['name']
        if src.resolve() != src or src.stat().st_size != part['bytes']:
            raise ValueError(src)
        shutil.copyfile(src, out/src.name)
    dump(out/INDEX, manifest(out, payload))
    (out/PS).write_bytes(installer(out/INDEX))
    sums = {p['name']: p['sha256'] for p in volumes()}
    for name in public_names()-sums.keys()-{SUMS}:
        sums[name] = sha(out/name)
    (out/SUMS).write_bytes(''.join(f'{sums[n]}  {n}\n' for n in sorted(sums)).encode('ascii'))
    audit(out, light)


def audit(out, light):
    if ({p.name for p in out.iterdir()} != public_names()
            or any(not p.is_file() or p.resolve() != p or not 0 < p.stat().st_size < LIMIT for p in out.iterdir())):
        raise ValueError('附件存在链接、缺失、超限或混入缓存')
    index = json.loads((out/INDEX).read_bytes())
    data = app_bytes(light)
    if index != manifest(out, index['payload']) or (out/PS).read_bytes() != installer(out/INDEX):
        raise ValueError('发布清单或脚本异常')
    for name, verify in CMDS.items():
        if (out/name).read_bytes() != cmd(verify):
            raise ValueError(name)
    for name in NOTICES:
        if (out/name).read_bytes() != (data[name] if name in data else data['ThirdParty/'+name]):
            raise ValueError(name)
    with zipfile.ZipFile(out/APP) as z:
        if sorted(z.namelist()) != sorted(payload_names()) or index['payload'].keys() != data.keys():
            raise ValueError('应用 ZIP 白名单不匹配')
        for name, content in data.items():
            if z.read(name) != content or index['payload'][name] != [len(content), hashlib.sha256(content).hexdigest()]:
                raise ValueError(name)
    hashes = {f: sha(out/f) for f in public_names()-{SUMS}}
    if (out/SUMS).read_bytes() != ''.join(f'{hashes[n]}  {n}\n' for n in sorted(hashes)).encode('ascii'):
        raise ValueError('SHA256SUMS-public.txt 校验失败')
    for part in volumes():
        if hashes[part['name']] != part['sha256'] or (out/part['name']).stat().st_size != part['bytes']:
            raise ValueError(part['name'])
    print('Verified', len(hashes)+1, 'attachments,', len(data), 'text files, 13 model parts', sha(out/SUMS))


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('out', type=lambda x: Path(x).resolve())
    cli.add_argument('light', type=lambda x: Path(x).resolve())
    cli.add_argument('--parts', type=lambda x: Path(x).resolve())
    args = cli.parse_args()
    if args.parts:
        build(args.out, args.parts, args.light)
    else:
        audit(args.out, args.light)
