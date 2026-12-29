"""萤火绘图台 · local-only ComfyUI client, Python 3.9+."""
import http.client
import json
import math
import os
from pathlib import Path
import re
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode

HOST = '127.0.0.1'
COMFY = 8188
WEB = Path(__file__).resolve().parent / 'web'
OUTPUT = Path(r'G:\ComfyUI\ComfyUI_windows_portable\ComfyUI\output\Firefly')
CHECKPOINT = 'Illustrious-XL-v1.0.safetensors'
BIREF = 'birefnet.safetensors'
SIZES = {'portrait': [(1024,1536),(768,1152)], 'wide': [(1536,960),(1280,800)],
         'square': [(1024,1024),(768,768)], 'tall': [(960,1536),(800,1280)],
         'landscape': [(1536,1024),(1152,768)]}
BASE = 'CheckpointLoaderSimple CLIPTextEncode EmptyLatentImage KSampler VAEDecode SaveImage'.split()
EXTRA = 'LoadBackgroundRemovalModel RemoveBackground InvertMask JoinImageWithAlpha'.split()
STATIC = {'/': ('index.html','text/html; charset=utf-8'), '/app.js': ('app.js','text/javascript; charset=utf-8'),
          '/style.css': ('style.css','text/css; charset=utf-8'), '/lake.svg': ('lake.svg','image/svg+xml'),
          '/logo.svg': ('logo.svg','image/svg+xml')}
jobs = {}
lock = threading.Lock()
session = secrets.token_hex(16)


class Problem(Exception):
    pass


def short_error(data):
    if not isinstance(data, dict):
        return ''
    for node in (data.get('node_errors') or {}).values():
        for err in node.get('errors', []):
            return (str(err.get('message',''))+' '+str(err.get('details','')))[:300]
    err = data.get('error','')
    return str(err.get('message', '') if isinstance(err, dict) else err)[:300]


def api(path, payload=None, png=False):
    # A direct socket ignores environment proxies and never follows redirects.
    for prefix in ('/api',''):
        conn = http.client.HTTPConnection(HOST, COMFY, timeout=25 if png else 12)
        try:
            body = json.dumps(payload).encode() if payload is not None else None
            conn.request('POST' if body else 'GET', prefix + path, body,
                         {'Content-Type':'application/json'} if body else {})
            res = conn.getresponse()
            if res.status == 404 and prefix:
                continue
            limit = (32 if png else 12)*1024*1024
            raw = res.read(limit+1)
            if len(raw)>limit:
                raise Problem('ComfyUI 响应过大。请在输出目录查看原图。')
            if not 200 <= res.status < 300:
                try:
                    message = short_error(json.loads(raw))
                except (ValueError, AttributeError, TypeError):
                    message = ''
                raise Problem('ComfyUI 返回 HTTP %d。%s' % (res.status, message))
            if png:
                if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
                    raise Problem('没有收到 PNG 原图。')
                return raw
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (OSError,http.client.HTTPException) as exc:
            raise Problem('无法连接本机 ComfyUI（127.0.0.1:8188）或请求超时，请检查启动窗口。') from exc
        except ValueError as exc:
            raise Problem('8188 端口未返回有效的 ComfyUI 数据。') from exc
        finally:
            conn.close()


def fields(node):
    spec = node['input']
    return {**spec.get('required',{}), **spec.get('optional',{})}


def model(node, name):
    for field, spec in fields(node).items():
        options = spec[0] if isinstance(spec[0], list) else (
            spec[1].get('options',[]) if len(spec)>1 and isinstance(spec[1],dict) else [])
        for opt in options:
            if isinstance(opt,str) and opt.replace('\\','/').split('/')[-1].lower()==name.lower():
                if not re.search(r'(^|[\\/])\.\.([\\/]|$)|:|^[\\/]',opt):
                    return {field:opt}
    raise Problem('未找到模型 '+name+'。请在 ComfyUI 中刷新模型列表。')


def inspect_nodes(names):
    result = {}
    for name in names:
        result.update(api('/object_info/'+name))
        if name not in result:
            raise Problem('缺少节点 '+name+'，请检查 ComfyUI 版本。')
    return result


def base_model():
    return model(inspect_nodes(BASE)[BASE[0]],CHECKPOINT)


def background():
    nodes = inspect_nodes(EXTRA)
    loader = model(nodes[EXTRA[0]],BIREF)
    remove = nodes[EXTRA[1]]
    inputs = fields(remove)
    def port(kind):
        for k,v in inputs.items():
            if str(v[0]).startswith(kind):
                return k
        raise Problem('RemoveBackground 缺少 '+kind+' 输入。')
    args = {port('BACKGROUND_REMOVAL'):['8',0],port('IMAGE'):['6',0]}
    if 'resolution' in inputs:
        args['resolution'] = 1024
    if 'MASK' not in remove.get('output',[]):
        raise Problem('RemoveBackground 未提供 MASK 输出。')
    return loader,args,remove['output'].index('MASK')


def health():
    status = api('/system_stats')
    info = {'version': str(status.get('system',{}).get('comfyui_version','本地版'))[:32],
            'output':str(OUTPUT)}
    for key, check in [('base',base_model),('cut',background)]:
        try:
            check()
            info[key] = ''
        except Problem as err:
            info[key] = str(err)
    return info


def validate(p):
    if set(p)!=set('preset positive negative width height steps cfg seed'.split()):
        raise Problem('绘图参数不完整。')
    if (p['preset'] not in ('portrait','wide','chibi') or
        any(type(p[k]) is not int for k in ('width','height','steps','seed')) or
        (p['width'],p['height']) not in sum(SIZES.values(),[]) or
        not 1<=p['steps']<=50 or not 0<=p['seed']<=4294967295 or
        type(p['cfg']) not in (float,int) or not math.isfinite(p['cfg']) or not 1<=p['cfg']<=12):
        raise Problem('请检查尺寸、步数（1–50）、CFG（1–12）及种子（0–4294967295）。')
    for k in ('positive','negative'):
        if type(p[k]) is not str or len(p[k])>3000 or '\x00' in p[k]:
            raise Problem('每栏提示词最多 3000 字符。')
        p[k].encode('utf-8')
    if not p['positive'].strip():
        raise Problem('请填写画面描述。')


def node(name, **inputs):
    return {'class_type':name,'inputs':inputs}


def graph(p):
    validate(p)
    g = {
        '1': node(BASE[0],**base_model()),
        '2': node(BASE[1],clip=['1',1],text=p['positive']),
        '3': node(BASE[1],clip=['1',1],text=p['negative']),
        '4': node(BASE[2],width=p['width'],height=p['height'],batch_size=1),
        '5': node(BASE[3],model=['1',0],positive=['2',0],negative=['3',0],latent_image=['4',0],
                  seed=p['seed'],steps=p['steps'],cfg=p['cfg'],sampler_name='dpmpp_2m',scheduler='karras',denoise=1),
        '6': node(BASE[4],samples=['5',0],vae=['1',2]),
        '7': node(BASE[5],images=['6',0],filename_prefix='Firefly/'+p['preset'])
    }
    if p['preset']=='chibi':
        loader, args, index = background()
        g['8'] = node(EXTRA[0],**loader)
        g['9'] = node(EXTRA[1],**args)
        g['10'] = node(EXTRA[2],mask=['9',index])
        g['11'] = node(EXTRA[3],image=['6',0],alpha=['10',0])
        g['7']['inputs']['images'] = ['11',0]
    return g


def submit(p):
    workflow = graph(p)
    try:
        result = api('/prompt',{'prompt':workflow,'client_id':session})
    except Problem as e:
        raise Problem(str(e)+' 提交未确认，请先查看 ComfyUI 队列再决定是否重试。') from e
    uid = result.get('prompt_id')
    if not isinstance(uid,str) or not re.fullmatch('[A-Za-z0-9_-]{1,128}',uid):
        raise Problem('没有有效的任务编号，请先检查 ComfyUI 队列。'+short_error(result))
    ticket = secrets.token_hex(16)
    with lock:
        if len(jobs)>=128:
            jobs.pop(next(iter(jobs)))
        jobs[ticket] = {'uid':uid,'preset':p['preset'],'start':time.monotonic()}
    return {'ticket':ticket}


def lookup(ticket):
    if not isinstance(ticket,str) or ticket not in jobs:
        raise Problem('任务已过期，请到输出目录查看。')
    return jobs[ticket]


def poll(ticket):
    job = lookup(ticket)
    uid = job['uid']
    record = api('/history/'+uid).get(uid)
    if record:
        status = record.get('status',{})
        for event, meta in status.get('messages',[]):
            if event in ('execution_error','execution_interrupted'):
                msg = str(meta.get('exception_message',''))[:320]
                if 'memory' in msg.lower() or 'allocat' in msg.lower():
                    msg = '显存不足，请切换到省显存尺寸，再试一次。 '+msg
                return {'state':'failed','error':msg or '任务出错或已中断，请查看 ComfyUI 控制台。'}
        if status.get('status_str')=='error':
            return {'state':'failed','error':'生成失败，请查看 ComfyUI 控制台。'}
        for item in record.get('outputs',{}).get('7',{}).get('images',[]):
            name = item.get('filename','')
            if (item.get('type')=='output' and item.get('subfolder')=='Firefly' and
                    re.fullmatch(job['preset']+r'_[0-9]+_?\.png',name)):
                job['file'] = name
                return {'state':'done','file':name}
        return {'state':'failed','error':'任务结束但没有预期的 PNG，请检查输出目录。'}
    queue = api('/queue')
    for key in ('queue_running','queue_pending'):
        for pos,entry in enumerate(queue.get(key,[])):
            if entry[1]==uid:
                return {'state':'running' if key=='queue_running' else 'waiting','position':pos+1}
    if time.monotonic()-job['start']>60:
        return {'state':'failed','error':'未在队列或历史中找到任务，请查看 ComfyUI 与输出目录。'}
    return {'state':'checking'}


class Panel(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self, data, mime='application/json; charset=utf-8', code=200):
        if not isinstance(data,bytes):
            data = json.dumps(data,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self,post):
        host = HOST+':'+str(self.server.server_port)
        origin = 'http://'+host
        return (self.headers.get_all('Host')==[host] and
                self.headers.get_all('Origin', [] if post else [origin])==[origin] and
                self.headers.get('Sec-Fetch-Site','none') in ('same-origin','none') and
                (not post or self.headers.get('X-Firefly')=='1' and
                 self.headers.get_content_type()=='application/json'))

    def handle_api(self,post):
        if not self.allowed(post):
            return self.reply({'error':'仅允许本机面板访问。'},code=403)
        if not post:
            if self.path in STATIC:
                filename, mime = STATIC[self.path]
                return self.reply((WEB/filename).read_bytes(),mime)
            match = re.fullmatch('/image/([a-f0-9]{32})',self.path)
            if match:
                name = lookup(match[1]).get('file')
                if not name:
                    raise Problem('原图尚未就绪。')
                query = urlencode({'filename':name,'subfolder':'Firefly','type':'output'})
                return self.reply(api('/view?'+query,png=True),'image/png')
        else:
            n = int(self.headers.get('Content-Length',0))
            if not 2<=n<=40000 or 'Transfer-Encoding' in self.headers:
                raise Problem('请求长度无效。')
            data = json.loads(self.rfile.read(n))
            if not isinstance(data,dict):
                raise ValueError
            if self.path=='/check' and not data:
                return self.reply(health())
            if self.path=='/generate':
                return self.reply(submit(data))
            if self.path=='/status' and set(data)=={'ticket'}:
                return self.reply(poll(data['ticket']))
            if self.path=='/folder' and not data:
                if os.name!='nt' or not OUTPUT.is_dir():
                    raise Problem('未找到默认目录，请在 ComfyUI 的输出目录中查找 Firefly 文件夹。')
                os.startfile(str(OUTPUT))
                return self.reply({'ok':True})
        self.reply({'error':'未知地址。'},code=404)

    def route(self,post=False):
        try:
            self.handle_api(post)
        except Problem as err:
            self.reply({'error':str(err)},code=400)
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,RecursionError,OverflowError):
            self.reply({'error':'参数或 ComfyUI 返回格式不正确，请检查设置与版本。'},code=400)
        except (ConnectionError,TimeoutError):
            pass
        except OSError:
            self.reply({'error':'本机文件或目录无法打开。'},code=500)

    def do_GET(self):
        self.route()

    def do_POST(self):
        self.route(True)

    def setup(self):
        super().setup()
        self.connection.settimeout(35)


def main():
    with ThreadingHTTPServer((HOST,0),Panel) as server:
        url = 'http://%s:%d/' % server.server_address
        print('Firefly Drawing Panel  |  '+url+'\nKeep this window open. Ctrl+C to exit.',flush=True)
        if os.name=='nt':
            try:
                os.startfile(url)
            except OSError:
                pass
        else:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__=='__main__':
    main()
