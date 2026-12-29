"""Optional installer. This file is never imported by the panel or the inference worker."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
BASE = HERE / '.firefly-translation'
NAME = 'translate-zh_en-1_9'
URL = 'https://argos-net.com/v1/' + NAME + '.argosmodel'
SHA256 = '62e7af5a3a48b530e47b7b3e5c78c2de79073ecd815750d2bf3ab35b4a67da2d'
FILES = ('README.md', 'metadata.json', 'sentencepiece.model', 'model/config.json',
         'model/model.bin', 'model/shared_vocabulary.json')


def unpack(archive, target):
    if archive.stat().st_size != 74481402:
        raise ValueError('模型大小不符，请检查下载。')
    checksum = hashlib.sha256()
    with archive.open('rb') as src:
        for block in iter(lambda: src.read(1024 * 1024), b''):
            checksum.update(block)
    if checksum.hexdigest() != SHA256:
        raise ValueError('官方模型的 SHA-256 校验失败，已停止安装。')
    # Only the tokenizer, data files for CTranslate2 and attribution are needed.
    with zipfile.ZipFile(archive) as bundle:
        for name in FILES:
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(NAME + '/' + name) as src, dest.open('wb') as out:
                shutil.copyfileobj(src, out)


def reuse():
    sys.path.insert(0, str(HERE))
    import firefly_translation as tr
    if not tr.previous_available():
        raise ValueError('找不到完整、可直接访问的同级 1.1.1 翻译环境。')
    if tr.complete(BASE, tr.PYTHON):
        print('当前版本已安装独立翻译环境。')
        return
    tmp = BASE / 'tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    sample = subprocess.run([str(tr.PREVIOUS / tr.EXECUTABLE), '-I', '-B', '-X', 'utf8',
                             str(HERE / 'translation_worker.py')], env=dict(os.environ, TMP=str(tmp), TEMP=str(tmp)),
                            input=json.dumps(['一只白猫']).encode(), capture_output=True, timeout=55, check=True)
    if 'cat' not in json.loads(sample.stdout)[0].lower():
        raise ValueError('旧环境翻译自检未通过。')
    tr.REUSE.write_text(str(tr.PREVIOUS), encoding='utf-8')
    print('已验证并复用 1.1.1 的翻译环境，无需下载。请刷新面板。')


def main():
    if not (3, 10) <= sys.version_info[:2] <= (3, 13) or sys.maxsize < 2**32:
        raise ValueError('请用 64 位标准 Python 3.10–3.13，建议 3.12。')
    if BASE.is_symlink() or any(path.resolve() != path for path in (BASE, BASE / 'venv', BASE / 'tmp', BASE / 'zh_en')):
        raise ValueError('请使用真实的本地安装目录。')
    tmp = BASE / 'tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp), PIP_CACHE_DIR=str(tmp))
    py = BASE / ('venv/Scripts/python.exe' if os.name == 'nt' else 'venv/bin/python')
    marker = BASE / 'ready'
    if not py.is_file():
        print('正在面板目录创建独立 Python 环境…', flush=True)
        subprocess.run([sys.executable, '-I', '-B', '-m', 'venv', str(BASE / 'venv')], check=True)
    # Never install into the base interpreter, even if the environment is incomplete.
    subprocess.run([str(py), '-I', '-B', '-c',
                    'import sys, pathlib; sys.exit(sys.prefix == sys.base_prefix or '
                    'pathlib.Path(sys.prefix).resolve() != pathlib.Path(sys.argv[1]))',
                    str(BASE / 'venv')], check=True)
    marker.unlink(missing_ok=True)
    print('正在安装 CPU 翻译组件…', flush=True)
    subprocess.run([str(py), '-I', '-B', '-m', 'pip', '--isolated', '--disable-pip-version-check',
                    'install', '--require-virtualenv', '--timeout', '60', '--no-cache-dir', '--no-compile',
                    '--only-binary=:all:',
                    '--index-url', 'https://pypi.org/simple', 'ctranslate2==4.6.0',
                    'sentencepiece==0.2.1', 'setuptools==80.9.0'], check=True)
    archive = BASE / (NAME + '.argosmodel')
    cached = HERE.parent / 'FireflyDrawingPanel-1.1.1' / BASE.name / archive.name
    if not archive.is_file() and cached.is_file() and cached.resolve() == cached:
        archive = cached  # unpack() verifies size and SHA-256 before extracting.
    if not archive.is_file():
        print('正在从 Argos 下载中英模型（约 75 MB）…', flush=True)
        part = tmp / 'model.part'
        with urllib.request.urlopen(URL, timeout=60) as src, part.open('wb') as out:
            total = 0
            while True:
                chunk = src.read(256 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > 74481402:
                    raise ValueError('下载内容超出模型大小。')
                out.write(chunk)
        unpack(part, BASE / 'zh_en')
        part.unlink()
    else:
        unpack(archive, BASE / 'zh_en')
    sample = json.dumps(['一只白猫坐在窗边。']).encode()
    check = subprocess.run([str(py), '-I', '-B', '-X', 'utf8', str(HERE / 'translation_worker.py')],
                           input=sample, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=55, check=True)
    answer = json.loads(check.stdout)[0]
    if not answer or not answer.isascii() or 'cat' not in answer.lower():
        raise ValueError('离线翻译自检未通过，请检查模型。')
    marker.write_text(NAME, encoding='ascii')
    print('离线翻译可用。自检结果', answer, '请刷新面板。')


if __name__ == '__main__':
    try:
        reuse() if sys.argv[1:] == ['--reuse'] else main()
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        print('安装未完成，请检查网络、标准 Python 和目录权限。英文绘图仍可使用。', exc)
        sys.exit(1)
