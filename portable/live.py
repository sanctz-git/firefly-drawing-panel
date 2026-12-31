"""Opt-in Windows smoke test. Starts only the launcher in a fresh extracted directory."""
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import BASE, BI, EDIT, ILL, ROOT
sys.path.insert(0, str(ROOT/'tests'))
from live_edit import sample, packet, panel
from PIL import Image


def request(port, route, body=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=90)
    binary = isinstance(body, bytes)
    try:
        conn.request('GET' if body is None else 'POST', '/'+route,
                     body if body is None or binary else json.dumps(body),
                     {'Origin': f'http://127.0.0.1:{port}', 'X-Firefly': '1',
                      'Content-Type': 'application/octet-stream' if binary else 'application/json'})
        response = conn.getresponse()
        raw = response.read()
        if response.status != 200:
            raise RuntimeError(raw[:500].decode('utf-8', 'replace'))
        return raw if response.getheader('Content-Type') == 'image/png' else json.loads(raw)
    finally:
        conn.close()


def exercise(home, port):
    def call(route, body=None):
        return request(port, route, body)

    info = call('check', {})
    print('backend', info, flush=True)
    assert Path(info['root']) == home/'ComfyUI'
    assert Path(info['python']) == home/'python_embeded/python.exe'
    assert Path(info['output']) == home/'ComfyUI/output/Firefly'
    assert info['port'] == 18188 and not info['base'] and not info['cut']
    system = request(18188, 'system_stats')
    assert '--offline' in system['system']['argv']
    assert system['devices'][0]['type'] == 'cuda'
    assert set(info['checkpoints']) == {BASE, ILL, EDIT} and info['backgrounds'] == [BI]
    state = call('state', {})
    assert not state['history'] and state['translation']['ready']
    words = call('translate', dict(positive='一只白猫坐在窗边', negative='模糊'))
    assert 'cat' in words['positive'].lower() and 'window' in words['positive'].lower()
    print('translation', words, flush=True)
    assert dict(name=EDIT, kind='inpaint') in call('edit/models', {})['models']
    src, mask = sample()
    src = Image.open(io.BytesIO(call('edit/source', panel.editor.png(src))))
    for mode in ['base', 'chibi', 'add', 'expand']:
        start = time.monotonic()
        meta = (call('state', {})['revision'], secrets.token_hex(16))
        if mode in ('base', 'chibi'):
            cut = mode == 'chibi'
            p = dict(positive='solo, cute little orange fox, sitting, fluffy tail, full body, centered, simple white background, sticker, illustration'
                     if cut else 'a cozy wooden cabin, mountain lake, morning light, landscape photograph',
                     negative='text, watermark, blurry', auto=False, custom=True, width=640, height=640,
                     seed=20261231, cfg=5.5, steps=14, checkpoint=ILL if cut else BASE, background=BI,
                     preset='chibi' if cut else 'wide')
            ticket = call('generate', dict(p=p, revision=meta[0], request_id=meta[1]))['ticket']
        else:
            add = mode == 'add'
            body = packet(src, mask if add else None, *meta, checkpoint=EDIT, mode=mode,
                          positive='red hot air balloon in the sky, flat vector illustration' if add else
                          'panoramic mountain lake, sun, clear sky, trees, flat vector art',
                          negative='text, watermark', edges=[0]*4 if add else [128,64,128,64],
                          cfg=6, seed=20261231, steps=16, feather=8, denoise=.98 if add else .84)
            ticket = call('edit/enqueue', body)['rows'][0]['ticket']
        while time.monotonic()-start < 600:
            row = next(r for r in call('tasks', dict(revision=meta[0]))['rows'] if r['ticket'] == ticket)
            if row['state'] in ('uncertain', 'failed'):
                raise RuntimeError(row)
            if row['state'] == 'done':
                break
            time.sleep(1)
        else:
            raise TimeoutError(mode)
        data = call('image/'+ticket)
        out = Image.open(io.BytesIO(data))
        out.load()
        assert (Path(info['output'])/row['file']).read_bytes() == data
        if mode in ('base', 'chibi'):
            assert out.size == (640,640) and len(set(out.convert('RGB').getdata())) > 256
        if mode == 'chibi':
            assert out.mode == 'RGBA'
            lo, hi = out.getchannel('A').getextrema()
            assert lo < 20 and hi > 230
        if mode == 'add':
            alpha = panel.editor.feather(mask, 8)
            assert Image.composite(src, out, alpha.point(lambda v: 255 if v else 0)).tobytes() == src.tobytes()
            assert out.tobytes() != src.tobytes()
        if mode == 'expand':
            assert out.size == (1024,768)
            assert out.crop((128,64,896,704)).tobytes() == src.tobytes()
            assert out.tobytes() != panel.editor.extend(src, [128,64,128,64]).tobytes()
        print(mode, row['file'], out.size, out.mode, out.getchannel('A').getextrema() if 'A' in out.mode else '',
              round(time.monotonic()-start, 2), hashlib.sha256(data).hexdigest(), flush=True)


def run(home):
    if not __debug__ or (home/'Workbench/.firefly-data').exists() or not (home/'Start_Portable.cmd').is_file():
        raise ValueError('需要全新解包目录和启用断言的 Python。')
    proc = subprocess.Popen(['cmd.exe', '/d', '/c', 'Start_Portable.cmd'], cwd=home, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, FIREFLY_NO_BROWSER='1',
                            HTTP_PROXY='http://127.0.0.1:1', HTTPS_PROXY='http://127.0.0.1:1'))
    try:
        for raw in proc.stdout:
            print(raw.decode('utf-8', 'replace').rstrip(), flush=True)
            match = re.search(rb'http://127\.0\.0\.1:(\d+)/', raw)
            if match:
                exercise(home, int(match[1]))
                print('PASS', flush=True)
                return
        raise RuntimeError('launch failed')
    finally:
        if proc.poll() is None:
            # Only the new cmd.exe tree launched by this test; browser disabled.
            subprocess.run(['taskkill.exe', '/PID', str(proc.pid), '/T', '/F'], check=True, capture_output=True)
        proc.wait(timeout=20)


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve())
