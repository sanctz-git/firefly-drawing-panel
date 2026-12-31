"""Preserve prompt syntax locally. Translation itself runs in an optional CPU-only environment."""
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time

from firefly_models import Problem

HERE = Path(__file__).resolve().parent
BASE = HERE / '.firefly-translation'
PREVIOUS = HERE.parent / 'FireflyDrawingPanel-1.1.1' / '.firefly-translation'
EXECUTABLE = 'venv/Scripts/python.exe' if os.name == 'nt' else 'venv/bin/python'
PYTHON = BASE / EXECUTABLE
REUSE = BASE / 'reuse-1.1.1'
LOCK = threading.Lock()
HAN = r'[\u3400-\u9fff\uf900-\ufaff]'
CHINESE = re.compile(HAN)
# Keep filenames, wildcards and angle-bracket directives opaque. Translate the
# contents of weighted groups, leaving punctuation and numeric weights in place.
PROTECTED = (r'<[^<>\r\n]+>|__[^_\r\n]+(?:_[^_\r\n]+)*__|'
             r'embedding:[^\s,，、。！？；:()\[\]{}<>]+')
PARTS = re.compile(
    PROTECTED + r'|'
    r'(?<![\d.])(?P<age>\d{1,3})[ \t]*周?[岁歲][ \t]*(?:的)?'
    r'(?P<person>成年女性|成年男性|少女|女孩|女生|女性|女人|女子|女士|少年|男孩|男生|男性|男人|男子|男士)?|'
    r'(?P<text>' + HAN + r'+(?:[ \t]+' + HAN + r'+)*)|(?P<comma>[，、])|(?P<end>[。！？；])',
    re.IGNORECASE)


def needs_translation(text):
    return any(m['text'] or m['age'] for m in PARTS.finditer(text))


def age_phrase(match):
    age = int(match['age'])
    person = match['person']
    if not person:
        return f'aged {age}'
    female = '女' in person
    if age >= 18:
        subject = 'adult woman' if female else 'adult man'
    else:
        subject = 'girl' if female else 'boy'
    return f'{subject} aged {age}'


def complete(base, python):
    try:
        return (python.is_file() and (base / 'ready').read_bytes() == b'translate-zh_en-1_9'
                and all((base / 'zh_en' / name).is_file() for name in
                        ('model/model.bin', 'model/config.json', 'model/shared_vocabulary.json', 'sentencepiece.model')))
    except OSError:
        return False


def previous_available():
    # Never run a sibling executable just because a directory happens to exist.
    try:
        py = PREVIOUS / EXECUTABLE
        return (os.name == 'nt' and py.resolve() == py and PREVIOUS.parent.resolve() == PREVIOUS.parent
                and (PREVIOUS.parent / 'VERSION').read_text(encoding='ascii').strip() == '1.1.1'
                and (PREVIOUS / 'venv/pyvenv.cfg').is_file() and complete(PREVIOUS, py))
    except (OSError, ValueError, RuntimeError):
        return False


def environment():
    if complete(BASE, PYTHON):
        return PYTHON
    try:
        if REUSE.read_text(encoding='utf-8') == str(PREVIOUS) and previous_available():
            return PREVIOUS / EXECUTABLE
    except (OSError, ValueError):
        pass
    return None


def status():
    python = environment()
    if python:
        return {'ready': True, 'message': '正在复用 1.1.1 的离线翻译环境。' if python != PYTHON else '本机离线翻译已安装。'}
    return {'ready': False, 'message': '未安装离线翻译。请运行 Install_Translation.cmd 后刷新，或关闭翻译使用原文。'}


def _communicate(proc, payload, cancelled):
    deadline = time.monotonic() + 50
    try:
        while True:
            try:
                output, _ = proc.communicate(payload, timeout=0.25)
                if proc.returncode:
                    raise ValueError
                return json.loads(output)
            except subprocess.TimeoutExpired:
                payload = None  # communicate resumes the original write and read.
                if cancelled and cancelled():
                    raise ConnectionAbortedError
                if time.monotonic() >= deadline:
                    raise
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()


def infer(segments, cancelled=None):
    python = environment()
    if not python:
        raise Problem(status()['message'])
    deadline = time.monotonic() + 6
    while not LOCK.acquire(timeout=0.2):
        if cancelled and cancelled():
            raise ConnectionAbortedError
        if time.monotonic() >= deadline:
            raise Problem('本机翻译繁忙，请稍后重新翻译。')
    try:
        if cancelled and cancelled():
            raise ConnectionAbortedError
        # Never put prompts in command lines, temporary files or error logs.
        tmp = str(BASE / 'tmp')
        env = dict(os.environ, TMP=tmp, TEMP=tmp, TMPDIR=tmp, OMP_NUM_THREADS='2', CUDA_VISIBLE_DEVICES='')
        args = [str(python), '-I', '-B', '-X', 'utf8', str(HERE / 'translation_worker.py')]
        payload = json.dumps(segments, ensure_ascii=False).encode()
        with subprocess.Popen(args, cwd=HERE, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
            return _communicate(proc, payload, cancelled)
    except ConnectionAbortedError:
        raise
    except subprocess.TimeoutExpired as exc:
        raise Problem('离线翻译超时，请减少中文片段或分段翻译。') from exc
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Problem('本机翻译失败，请检查独立翻译环境，或关闭翻译并手动输入英文。') from exc
    finally:
        LOCK.release()


def translate(positive, negative, cancelled=None):
    inputs = {'positive': positive, 'negative': negative}
    for field in inputs.values():
        if not isinstance(field, str) or len(field) > 3000 or re.search(r'[\x00\ud800-\udfff]', field):
            raise Problem('每栏待翻译提示词最多 3000 字符，请检查输入。')
    segments = list(dict.fromkeys(m['text'] for field in inputs.values()
                                 for m in PARTS.finditer(field) if m['text']))
    if len(segments) > 128 or any(len(s) > 192 for s in segments):
        raise Problem('每次最多翻译 128 个不同片段，每段最多 192 字符。请用逗号分段或精简提示词。')
    words = infer(segments, cancelled) if segments else []
    if (not isinstance(words, list) or len(words) != len(segments) or
            any(not isinstance(w, str) or not re.search('[a-zA-Z0-9]', w) or CHINESE.search(w) or
                '<unk>' in w or
                re.search(r'[\x00-\x1f\ud800-\udfff▁]', w) for w in words)):
        raise Problem('本机未返回完整英文译文，请换个说法，或关闭翻译后手动输入英文。')
    translations = dict(zip(segments, words))

    def replace(match):
        before = match.string[match.start()-1:match.start()] if match.start() else ''
        after = match.string[match.end():match.end()+1]
        if match['comma'] or match['end']:
            mark = ',' if match['comma'] else {'。': '.', '！': '!', '？': '?', '；': ';'}[match[0]]
            return mark + (' ' if after and not after.isspace() else '')
        if not match['text'] and not match['age']:
            return match[0]
        result = age_phrase(match) if match['age'] else translations[match[0]].strip()
        # Do not insert machine-generated sentence stops before weights or commas.
        if result.endswith('.') and len(result) > 1:
            result = result[:-1]
        if before.isalnum() and (before.isascii() or match['age']):
            result = ' ' + result
        next_part = PARTS.match(match.string, match.end()) if after.isdigit() else None
        if after.isalnum() and (match['age'] or after.isascii()) and not (next_part and next_part['age']):
            result += ' '
        return result

    output = {key: PARTS.sub(replace, value) if needs_translation(value) else value
              for key, value in inputs.items()}
    if any(len(s) > 3000 for s in output.values()):
        raise Problem('译文超过 3000 字符，请缩短原文。')
    return output
