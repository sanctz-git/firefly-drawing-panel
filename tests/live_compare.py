"""Opt-in. One bounded, real GPU submission per explicit invocation. Never run by discovery."""
import argparse
import http.client
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import panel

MODELS = {'ill': 'Illustrious-XL-v1.0.safetensors', 'xl': 'sd_xl_base_1.0.safetensors'}
OLD = "There's only one person, 18 Girls of age, Black short hair, Blue jacket, By the lake, Half body, Soft Light, The truth"


def run(key, variant):
    model = MODELS[key]
    output = ROOT / 'outputs' / f'{key}-{variant}.png'
    output.parent.mkdir(exist_ok=True)
    if output.exists():
        raise RuntimeError('已有同名对照，跳过。')
    source = subprocess.check_output(['node', '-e', """
        const o=require('./web/optimizer.js');
        const p={positive:o.examples[0],negative:'Animation style'};
        console.log(JSON.stringify({...p,translated:o.render(o.parse(p,process.argv[1]).fields)}));
    """, model], cwd=ROOT)
    p = json.loads(source)
    if variant == 'original':
        p['translated']['positive'] = OLD
    p.update(preset='portrait', checkpoint=model, width=704, height=960, custom=True,
             seed=20261231, auto=False, cfg=5.5, steps=24, translate=True)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.firefly-live-') as tmp:
        panel.store = panel.Store(Path(tmp))
        server = panel.ThreadingHTTPServer(('127.0.0.1', 0), panel.Panel)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def call(path, body=None):
            port = server.server_port
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=45)
            try:
                conn.request('GET' if body is None else 'POST', '/'+path,
                             None if body is None else json.dumps(body),
                             {'Origin': f'http://127.0.0.1:{port}', 'X-Firefly':'1', 'Content-Type':'application/json'})
                response = conn.getresponse()
                raw = response.read()
                if response.status != 200:
                    raise RuntimeError(raw[:400])
                return raw if body is None else json.loads(raw)
            finally:
                conn.close()

        try:
            health = call('check', {})
            if health['base'] or model not in health['checkpoints']:
                raise RuntimeError('模型不可用')
            queue = panel.api('/queue')
            if queue['queue_pending'] or queue['queue_running']:
                raise RuntimeError('队列忙，本次不提交')
            start = time.monotonic()
            job = call('generate', dict(revision=panel.store.revision, request_id=secrets.token_hex(16), p=p))
            for _ in range(180):
                result = call('status', job)
                if result['state'] in ('failed', 'uncertain'):
                    raise RuntimeError(result)
                if result['state'] == 'done':
                    raw = call('image/'+job['ticket'])
                    if raw[:8] != b'\x89PNG\r\n\x1a\n' or len(panel.store.library) != 1:
                        raise RuntimeError('未收到单张 PNG')
                    with output.open('xb') as stream:
                        stream.write(raw)
                    print(output, result['file'], p['translated'], round(time.monotonic()-start, 2))
                    return
                time.sleep(1)
            raise TimeoutError('请核对本机任务，不要自动重试')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('model', choices=MODELS)
    parser.add_argument('variant', choices=('original', 'optimized'))
    parser.add_argument('--submit-one', required=True, action='store_true')
    options = parser.parse_args()
    run(options.model, options.variant)
