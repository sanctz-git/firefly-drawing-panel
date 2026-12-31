"""Opt-in, one real local job on a procedural landscape. Never runs in discovery."""
import argparse
import http.client
import io
import json
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import panel
from test_editor import packet
from PIL import Image, ImageDraw


def sample():
    src = Image.new('RGB', (768, 640))
    draw = ImageDraw.Draw(src)
    for y in range(640):
        a, b, t = ((54,121,184), (253,213,161), y/390) if y < 390 else ((121,185,186),(19,74,103),(y-390)/250)
        draw.line((0,y,768,y),tuple(round(i+(j-i)*t) for i,j in zip(a,b)))
    draw.ellipse((532,80,649,197), '#ffe9af')
    for color, points in [
        ('#7489a3', [(0,264),(148,206),(285,311),(410,242),(640,324),(768,229)]),
        ('#476781', [(0,245),(240,359),(345,309),(640,371),(768,289)]),
        ('#214d5d', [(0,340),(130,370),(292,381),(547,367),(678,331),(768,318)])]:
        draw.polygon(points+[(768,390),(0,390)],color)
    for i in range(120):
        x = (i*151)%768
        y = 397+(i*67)%234
        draw.line((x,y,x+10+i%61,y), '#8bbfc0' if x < 490 else '#e5d8b0', 1)
    for x,h in [(12,165),(62,132),(117,79),(741,130),(698,92),(666,60)]:
        for off in range(4):
            y=390-h+off*h//6
            w=h*(off+2)//17
            draw.polygon([(x,y),(x-w,y+h//2),(x+w,y+h//2)],'#153c4b')
    mask = Image.new('L',src.size)
    ImageDraw.Draw(mask).ellipse((150,36,382,282),255)
    return src,mask


def run(mode):
    folder = ROOT / 'outputs'
    folder.mkdir(exist_ok=True)
    target = folder / (mode+'.png')
    if target.exists():
        raise RuntimeError('已有结果，跳过。')
    src, mask = sample()
    for name, im in [('source', src), ('mask', mask)]:
        path = folder / (name+'.png')
        if not path.exists():
            with path.open('xb') as f:
                im.save(f, 'PNG')
        elif Image.open(path).tobytes() != im.tobytes():
            raise RuntimeError('样图不一致。')
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.firefly-live-') as tmp:
        panel.store = panel.Store(Path(tmp))
        with panel.ThreadingHTTPServer((panel.HOST, 0), panel.Panel) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            def call(path, body=None):
                port = server.server_port
                conn = http.client.HTTPConnection('127.0.0.1',port,timeout=45)
                binary = isinstance(body, bytes)
                try:
                    conn.request('GET' if body is None else 'POST', '/'+path,
                                 body if body is None or binary else json.dumps(body),
                                 {'Origin':f'http://127.0.0.1:{port}', 'X-Firefly':'1',
                                  'Content-Type':'application/octet-stream' if binary else 'application/json'})
                    res = conn.getresponse()
                    raw = res.read()
                    if res.status != 200:
                        raise RuntimeError(raw[:400])
                    return raw if res.getheader('Content-Type') == 'image/png' else json.loads(raw)
                finally:
                    conn.close()
            try:
                models = call('edit/models',{})['models']
                print(models, flush=True)
                model = 'sd_xl_base_1.0.safetensors'
                assert dict(name=model,kind='base') in models
                src = Image.open(io.BytesIO(call('edit/source',panel.editor.png(src))))
                prompt = {'add':'a single red hot air balloon floating in the blue sky, striped balloon, small basket, flat vector illustration',
                          'expand':'panoramic illustration, alpine lake, pine trees, mountain silhouettes, clear blue sky, sunset, flat vector art',
                          'style':'watercolor painting of a peaceful alpine lake, pine trees, sunset, textured paper'}[mode]
                body = packet(src, mask if mode == 'add' else None, panel.store.revision, secrets.token_hex(16),
                              checkpoint=model, mode=mode, positive=prompt, negative='text, watermark, logo, blurry',
                              edges=[128,64,128,64] if mode == 'expand' else [0]*4,
                              cfg=6, seed=20261231, steps=22, feather=8, denoise={'add':.98,'expand':.84,'style':.55}[mode])
                row = call('edit/enqueue',body)['rows'][0]
                q = panel.api('/queue')
                if q['queue_pending'] or q['queue_running']:
                    raise RuntimeError('队列忙，未提交。')
                start = time.monotonic()
                panel.dispatch_once()
                for _ in range(240):
                    result = call('status',dict(ticket=row['ticket']))
                    if result['state'] in ('failed','uncertain'):
                        raise RuntimeError(result)
                    if result['state'] == 'done':
                        data = call('image/'+row['ticket'])
                        out = Image.open(io.BytesIO(data))
                        if mode == 'expand':
                            assert out.crop((128,64,896,704)).tobytes() == src.tobytes()
                        if mode == 'add':
                            alpha = panel.editor.feather(mask,8)
                            assert Image.composite(src, out, alpha.point(lambda v: 255 if v else 0)).tobytes() == src.tobytes()
                            assert out.tobytes() != src.tobytes()
                        with target.open('xb') as f:
                            f.write(data)
                        print(target, out.size, result['file'], round(time.monotonic()-start,2))
                        return
                    time.sleep(1)
                raise TimeoutError('等待超时，请先核对 ComfyUI。')
            finally:
                server.shutdown()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--submit-one', choices=('add','expand','style'), required=True)
    run(parser.parse_args().submit_one)
