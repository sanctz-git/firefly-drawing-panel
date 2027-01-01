"""Second installation phase. Runs inside the hash-checked application ZIP using upstream Python."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import zipfile

from runtime_list import PY, SITE, runtime_file

RUNTIME_DIGEST = '8d0058f29d36efa74c029aff8d1796f5e8b62f5860bb858194ec6f80a7348221'
ARGOS = ('README.md', 'metadata.json', 'sentencepiece.model', 'model/config.json',
         'model/model.bin', 'model/shared_vocabulary.json')
PACKAGES = {'ct2': ('ctranslate2/', 'ctranslate2-4.9.5.dist-info/'),
            'sp': ('sentencepiece/', 'sentencepiece-0.2.2.dist-info/')}
RESERVED = re.compile(r'(?i)^(?:aux|con|prn|nul|com[1-9]|lpt[1-9])(?:\.|$)')


def safe_name(name):
    if any(c in name for c in '\\:<>|?*"') or not name.isprintable():
        raise ValueError(name)
    for part in name.split('/'):
        if not part or part.endswith(('.', ' ')) or RESERVED.match(part):
            raise ValueError(name)
    return name


def members(z):
    names = set()
    for entry in z.infolist():
        name = safe_name(entry.filename.removesuffix('/'))
        if (name.casefold() in names or entry.orig_filename != entry.filename
                or stat.S_ISLNK(entry.external_attr >> 16) or entry.flag_bits & 1):
            raise ValueError('链接、重名或加密条目 '+name)
        names.add(name.casefold())
        if not entry.is_dir():
            yield entry


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def check(path, pin):
    if path.is_symlink() or path.stat().st_size != pin['bytes'] or digest(path) != pin['sha256']:
        raise ValueError('校验失败 '+path.name)


def copy_stream(src, dst, expected_size):
    written = 0
    h = hashlib.sha256()
    with dst.open('xb') as output:
        while data := src.read(4 << 20):
            written += len(data)
            if written > expected_size:
                raise ValueError(dst.name)
            output.write(data)
            h.update(data)
    if written != expected_size:
        raise ValueError('文件不完整 '+dst.name)
    return [written, h.hexdigest()]


def unpack(z, entry, root, relative, files):
    path = root/safe_name(relative)
    path.parent.mkdir(exist_ok=True, parents=True)
    with z.open(entry) as src:
        files[relative] = copy_stream(src, path, entry.file_size)


def runtime(source, root):
    files = {}
    for parent, dirs, names in os.walk(source):
        for name in dirs + names:
            path = Path(parent)/name
            if getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError('禁止重解析点 '+name)
        for name in names:
            path = Path(parent)/name
            key = path.relative_to(source).as_posix()
            if not runtime_file(key):
                continue
            dst = root/safe_name(key)
            if key.startswith(SITE+'sentencepiece/') or key.startswith(SITE+'sentencepiece-0.2.2.dist-info/'):
                # Use the explicitly pinned PyPI wheel, and compare the original module below.
                files[key] = [path.stat().st_size, digest(path)]
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            with path.open('rb') as src:
                files[key] = copy_stream(src, dst, path.stat().st_size)
    serialized = json.dumps(files, sort_keys=True, separators=(',', ':')).encode()
    if hashlib.sha256(serialized).hexdigest() != RUNTIME_DIGEST:
        raise ValueError('官方运行时文件清单不符，停止安装。')
    return files


def translation(archives, root, files):
    previous = {k: files.pop(k) for k in list(files) if k.startswith(
        (SITE+'sentencepiece/', SITE+'sentencepiece-0.2.2.dist-info/'))}
    for key, prefixes in PACKAGES.items():
        with zipfile.ZipFile(archives[key]) as wheel:
            for entry in members(wheel):
                if not entry.filename.startswith(prefixes):
                    raise ValueError(entry.filename)
                unpack(wheel, entry, root, SITE+entry.filename, files)
    if any(files.get(k) != v for k, v in previous.items() if k.startswith(SITE+'sentencepiece/')):
        raise ValueError('SentencePiece 内容不一致')
    with zipfile.ZipFile(archives['argos']) as z:
        index = {entry.filename: entry for entry in members(z)}
        for name in ARGOS:
            unpack(z, index['translate-zh_en-1_9/'+name], root, 'zh_en/'+name, files)
    ready = b'translate-zh_en-1_9'
    (root/'ready').write_bytes(ready)
    files['ready'] = [len(ready), hashlib.sha256(ready).hexdigest()]


def local_file(path):
    for parent in (path, *path.parents):
        if getattr(parent.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('不允许链接或联接点 '+str(parent))
    if not path.is_file() or path.resolve() != path:
        raise ValueError('来源不是普通文件 '+str(path))
    return path


def models(folder, root, manifest, files):
    for target, expected in manifest['models'].items():
        path = root/safe_name(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        print('组装并核对', path.name, flush=True)
        with path.open('xb') as dst:
            for part in manifest['parts']:
                if part['target'] != target:
                    continue
                h = hashlib.sha256()
                key = safe_name(part['name'])
                file = Path(folder[key]) if isinstance(folder, dict) else folder/key
                if file.name != key or local_file(file).stat().st_size != part['bytes']:
                    raise ValueError('模型卷路径或长度不符 '+key)
                with file.open('rb') as src:
                    while chunk := src.read(4 << 20):
                        dst.write(chunk)
                        h.update(chunk)
                    if src.tell() != part['bytes'] or h.hexdigest() != part['sha256']:
                        raise ValueError(part['name'])
        actual = [path.stat().st_size, digest(path)]
        if actual != expected:
            raise ValueError('完整模型不匹配 '+target)
        files[target] = actual


def assemble(folder, work, manifest_hash, reuse=None, port=None):
    mp = folder/'Public-Portable.json'
    if digest(mp) != manifest_hash:
        raise ValueError('清单已变化')
    manifest = json.loads(mp.read_bytes())
    app = Path(sys.argv[0]).resolve()
    check(app, manifest['app'])
    root = work/'assembled'
    root.mkdir()
    source = Path(reuse) if reuse else work/'ComfyUI_windows_portable'
    if Path(sys.executable).resolve() != source/PY/'python.exe':
        raise ValueError('解释器路径不符')
    files = {}
    if reuse:
        local_file(source/'ComfyUI/main.py')
        if not 1 <= int(port) <= 65535:
            raise ValueError('端口无效')
        config = json.dumps(dict(root=str(source/'ComfyUI'), port=int(port))).encode()
        name = 'Workbench/.firefly-local.json'
        (root/'Workbench').mkdir()
        with (root/name).open('xb') as output:
            output.write(config)
        files[name] = [len(config), hashlib.sha256(config).hexdigest()]
    else:
        inputs = json.loads(local_file(work/'inputs.json').read_bytes().decode('utf-8-sig'))
        print('核对并安装官方运行组件，请保留窗口。', flush=True)
        files = runtime(source, root)
        print('运行时清单核验通过', len(files), flush=True)
        archives = {}
        for pin in manifest['upstream']:
            if pin['id'] != 'comfy':
                p = local_file(Path(inputs[pin['name']]))
                check(p, pin)
                archives[pin['id']] = p
        translation(archives, root, files)
    with zipfile.ZipFile(app) as z:
        entries = {item.filename: item for item in members(z)}
        if set(entries) != set(manifest['payload']):
            raise ValueError('应用文件白名单不符')
        for name, entry in entries.items():
            if name not in ('__main__.py', 'runtime_list.py'):
                unpack(z, entry, root, name, files)
                if files[name] != manifest['payload'][name]:
                    raise ValueError(name)
    if not reuse:
        models(inputs, root, manifest, files)
    actual = {str(p.relative_to(root).as_posix()) for p in root.rglob('*') if p.is_file()}
    if actual != set(files):
        raise ValueError('未登记文件或缺少组件')
    with (root/'FILES.json').open('x', encoding='utf-8') as f:
        json.dump(files, f, sort_keys=True, indent=1)
    print('安装文件数', len(files), '字节数（不含 FILES.json）', sum(i[0] for i in files.values()), flush=True)


if __name__ == '__main__':
    assemble(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3].lower(), *sys.argv[4:])
