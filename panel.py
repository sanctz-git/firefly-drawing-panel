"""萤火绘图台 · local-only ComfyUI client, Python 3.9+."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import sys
import threading
import time
from urllib.parse import urlencode
import webbrowser

# The Windows launcher intentionally runs Python in isolated mode.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import firefly_paths
import firefly_translation
import firefly_startup as startup
from firefly_models import Problem, SIZES, SIZE_LIMITS, graph, inspect_models
from firefly_state import Conflict, Store, identifier, output_file, parameters

VERSION = '1.1.2'
HOST = '127.0.0.1'
COMFY = firefly_paths.port()
WEB = HERE / 'web'
DATA = HERE / '.firefly-data'
STATIC = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
          '/style.css': ('style.css', 'text/css; charset=utf-8'), '/lake.svg': ('lake.svg', 'image/svg+xml'),
          '/logo.svg': ('logo.svg', 'image/svg+xml')}
store = None  # Created after the per-installation lock is held.
poll_lock = threading.Lock()


class Rejected(Problem):
    """ComfyUI explicitly rejected this graph before it was enqueued."""


def short_error(data):
    if not isinstance(data, dict):
        return ''
    for node in (data.get('node_errors') or {}).values():
        for err in node.get('errors', []):
            return (str(err.get('message', '')) + ' ' + str(err.get('details', '')))[:300]
    err = data.get('error', '')
    return str(err.get('message', '') if isinstance(err, dict) else err)[:300]


def api(path, payload=None, png=False, deadline=None, routes=None):
    """No external addresses, environment proxies, redirects or blind POST retries."""
    budget = 25 if png else 12 if payload else 5
    deadline = deadline or time.monotonic() + budget
    # Resolve the legacy prefix on a read-only call before sending /prompt.
    # Even a 404 from POST must not result in a second POST.
    prefixes = routes or (('/api',) if payload is not None else ('/api', ''))
    for prefix in prefixes:
        remaining = min(deadline - time.monotonic(), budget)
        if remaining <= 0:
            raise Problem('检查 ComfyUI 超时，请等待服务就绪后重新检查。')
        conn = http.client.HTTPConnection(HOST, COMFY, timeout=remaining)
        try:
            body = json.dumps(payload).encode() if payload is not None else None
            conn.request('POST' if body else 'GET', prefix + path, body,
                         {'Content-Type': 'application/json'} if body else {})
            res = conn.getresponse()
            if res.status == 404 and prefix and payload is None and not routes:
                continue  # A missing API route on older releases.
            limit = (32 if png else 12) * 1024 * 1024
            raw = bytearray()
            while len(raw) <= limit:
                block = res.read1(min(131072, limit + 1 - len(raw)))
                if not block:
                    if res.length:
                        raise http.client.IncompleteRead(bytes(raw), res.length)
                    break
                raw.extend(block)
                if time.monotonic() > deadline:
                    raise TimeoutError
            if len(raw) > limit:
                raise Problem('ComfyUI 响应过大，请检查本机队列或在输出目录查看原图。')
            if not 200 <= res.status < 300:
                try:
                    message = short_error(json.loads(raw))
                except (ValueError, AttributeError, TypeError, RecursionError):
                    message = ''
                error = Rejected if payload and res.status in (400, 422) else Problem
                raise error('ComfyUI 返回 HTTP %d，请检查服务和所选模型。%s' % (res.status, message))
            if png:
                if not raw.startswith(b'\x89PNG\r\n\x1a\n') or not raw.endswith(b'IEND\xaeB\x60\x82'):
                    raise Problem('没有收到完整的 PNG 原图。')
                return bytes(raw)
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            if routes is not None and not routes:
                routes.append(prefix)
            return data
        except (OSError, http.client.HTTPException) as exc:
            raise Problem(f'无法连接本机 ComfyUI（{HOST}:{COMFY}）或请求超时，请检查启动窗口。') from exc
        except (ValueError, RecursionError) as exc:
            raise Problem(f'{COMFY} 端口未返回有效的 ComfyUI 数据。') from exc
        finally:
            conn.close()


def inspect_api(routes=None):
    end = time.monotonic() + 10
    return lambda path: api(path, deadline=end, routes=routes)


def system_info():
    system = api('/system_stats').get('system')
    if not isinstance(system, dict):
        raise Problem('未收到有效的 ComfyUI 系统信息，请检查端口。')
    return system


def locations(system=None):
    info = firefly_paths.diagnose(system)
    if info['port'] != COMFY:
        info['notes'].append('端口设置已变更，请重启面板使新端口生效。')
        info['port'] = COMFY
    return info


def health():
    system = system_info()
    info = locations(system)
    info.update(version=str(system.get('comfyui_version', '本地版'))[:32],
                **inspect_models(inspect_api()))
    return info


def submit(p, request_id, revision):
    args = parameters(p)
    if not args.get('checkpoint') or (args['preset'] == 'chibi' and not args.get('background')):
        raise Problem('请从本机模型列表选择预设需要的模型。')
    job, created = store.begin(p, request_id, revision, COMFY)
    ticket = {'ticket': job['ticket']}
    if not created:
        return ticket
    try:
        routes = []
        workflow = graph(args, inspect_api(routes))
    except Exception as exc:
        store.finish(job, error='模型或节点检查未通过，未提交绘图任务。' + str(exc)[:300])
        raise
    try:
        # Recent ComfyUI releases accept a client-provided UUID. Older ones
        # return their own ID. A per-job client ID also identifies a lost reply.
        result = api('/prompt', {'prompt': workflow, 'client_id': job['client'], 'prompt_id': job['uid']},
                     routes=routes)
        uid = result.get('prompt_id')
        if not identifier(uid):
            raise Problem('未收到有效任务编号。')
    except Rejected as exc:
        store.finish(job, error=str(exc))
        raise
    except Problem:
        store.update(job, 'uncertain')
    else:
        store.update(job, 'checking', uid=uid)
    return ticket


def result_from_history(job, record):
    status = record.get('status', {})
    for event, meta in status.get('messages', []):
        if event in ('execution_error', 'execution_interrupted'):
            msg = str(meta.get('exception_message', ''))[:320]
            if 'memory' in msg.lower() or 'allocat' in msg.lower():
                msg = '显存不足，请切换到省显存尺寸。' + msg
            return store.finish(job, error='任务出错或已中断，请查看 ComfyUI 控制台。' + msg)
    if status.get('status_str') == 'error':
        return store.finish(job, error='生成失败，请检查模型兼容性和 ComfyUI 控制台。')
    for item in record.get('outputs', {}).get('7', {}).get('images', []):
        name = item.get('filename')
        if (item.get('type') == 'output' and item.get('subfolder') == 'Firefly'
                and output_file(job['p'], name)):
            return store.finish(job, file=name)
    return store.finish(job, error='任务结束但没有预期的 PNG，请检查输出目录。')


def uncertain(job, reason):
    store.update(job, 'uncertain')
    return {'state': 'uncertain', 'error': reason + ' 请先检查 ComfyUI 队列、历史和输出目录，面板不会自动重发。'}


def poll(ticket):
    with poll_lock:
        job = store.lookup(ticket)
        if 'file' in job:
            return {'state': 'done', 'file': job['file']}
        if job.get('state') == 'failed':
            return job
        if job['state'] == 'submitting':
            return {'state': 'submitting'}
        if COMFY != job['port']:
            return uncertain(job, '本机端口已更改，恢复原端口后可继续查询。')
        age = time.time() - job['start']
        try:
            uid = job['uid']
            record = api('/history/' + uid).get(uid)
            if record:
                prompt = record.get('prompt')
                if prompt and not matches(job, prompt):
                    return uncertain(job, '任务标识不一致，无法确认来源。')
                return result_from_history(job, record)
            queue = api('/queue')
            for key in ('queue_running', 'queue_pending'):
                for pos, entry in enumerate(queue.get(key, []), 1):
                    if matches(job, entry):
                        if entry[1] != uid:
                            store.update(job, 'checking', uid=entry[1])
                        if age >= 3600:
                            return uncertain(job, '等待已超过一小时，任务仍在队列中。')
                        state = 'running' if key == 'queue_running' else 'waiting'
                        store.update(job, state)
                        return {'state': state, 'position': pos}
        except (ValueError, TypeError, AttributeError, IndexError, KeyError):
            return uncertain(job, 'ComfyUI 返回的任务记录格式不完整。')
        except Problem as exc:
            if job['state'] == 'uncertain' or age >= 3600:
                return uncertain(job, str(exc))
            raise
        if job['state'] == 'uncertain' or age > 60 or age < -60:
            return uncertain(job, '未能在本机队列或历史中确认任务。')
        return {'state': 'checking'}


def matches(job, entry):
    if not isinstance(entry, list) or len(entry) < 2 or not identifier(entry[1]):
        return False
    meta = entry[3] if len(entry) > 3 else None
    if isinstance(meta, dict) and 'client_id' in meta:
        return meta['client_id'] == job['client']
    return entry[1] == job['uid']


class Panel(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def disconnected(self):
        # A superseded preview aborts fetch. Stop its worker and free the CPU slot.
        try:
            readable = select.select([self.connection], [], [], 0)[0]
            return bool(readable) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def reply(self, data, mime='application/json; charset=utf-8', code=200):
        if not isinstance(data,bytes):
            data = json.dumps(data, ensure_ascii=True).encode()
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

    @staticmethod
    def job_reply(result):
        if store.warning:
            return dict(result, warning=store.warning)
        return result

    def handle_api(self, post):
        if not self.allowed(post):
            return self.reply({'error': '仅允许本机面板访问。'}, code=403)
        if not post:
            if self.path == '/instance' and hasattr(self.server, 'instance'):
                return self.reply(self.server.instance)
            if self.path in STATIC:
                filename, mime = STATIC[self.path]
                return self.reply((WEB / filename).read_bytes(), mime)
            match = re.fullmatch('/image/([a-f0-9]{32})', self.path)
            if match:
                item = store.lookup(match[1])
                if 'file' not in item or item['port'] != COMFY:
                    raise Problem('原图尚未就绪或服务端口已更改。')
                query = urlencode({'filename': item['file'], 'subfolder': 'Firefly', 'type': 'output'})
                return self.reply(api('/view?' + query, png=True), 'image/png')
        else:
            if 'Transfer-Encoding' in self.headers or len(self.headers.get_all('Content-Length', [])) != 1:
                raise Problem('请求长度无效。')
            n = int(self.headers['Content-Length'])
            if not 2 <= n <= 131072:
                raise Problem('请求长度无效。')
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError
            if self.path == '/check' and not data:
                try:
                    return self.reply(health())
                except Problem as exc:
                    return self.reply(dict(locations(), error=str(exc)), code=400)
            if self.path == '/state' and not data:
                return self.reply(dict(store.snapshot(), sizes=SIZES, sizeLimits=SIZE_LIMITS,
                                       translation=firefly_translation.status()))
            if self.path == '/translate' and set(data) == {'positive', 'negative'}:
                return self.reply(firefly_translation.translate(**data, cancelled=self.disconnected))
            if self.path == '/draft' and set(data) == {'p', 'revision'}:
                return self.reply(store.edit(**data))
            if self.path == '/privacy' and set(data) == {'enabled', 'clear', 'revision'}:
                return self.reply(store.privacy(**data))
            if self.path == '/generate':
                if set(data) != {'p', 'request_id', 'revision'}:
                    raise Problem('绘图请求不完整，请刷新面板。')
                return self.reply(self.job_reply(submit(**data)))
            if self.path == '/status' and set(data) == {'ticket'}:
                return self.reply(self.job_reply(poll(data['ticket'])))
            if self.path == '/forget' and set(data) == {'ticket'}:
                with poll_lock:
                    result = store.forget(data['ticket'])
                return self.reply(result)
            if self.path == '/folder' and not data:
                try:
                    system = system_info()
                except Problem:
                    system = None
                folder = locations(system)['output']
                if os.name != 'nt' or not folder or not Path(folder).is_dir():
                    raise Problem('未找到输出目录，请检查连接诊断。首次绘图后会创建 Firefly 文件夹。')
                os.startfile(folder)
                return self.reply({'ok': True})
        self.reply({'error': '未知地址。'}, code=404)

    def route(self,post=False):
        try:
            self.handle_api(post)
        except Conflict as err:
            self.reply({'error': str(err)}, code=409)
        except Problem as err:
            self.reply({'error':str(err)},code=400)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError, OverflowError):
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


def acquire(handle):
    """Prevent independent servers from overwriting the same state or submitting twice."""
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def open_panel(port):
    url = f'http://{HOST}:{port}/'
    print(f'Firefly Drawing Panel {VERSION}  |  {url}', flush=True)
    if os.environ.get('FIREFLY_NO_BROWSER') == '1':
        return
    try:
        if os.name == 'nt':
            os.startfile(url)
        else:
            webbrowser.open(url)
    except OSError:
        pass


def running_panel(handle):
    handle.seek(1)
    try:
        info = json.loads(handle.read(512))
        if not isinstance(info, dict):
            raise ValueError
        port = info['port']
        if type(port) is not int or not 1 <= port <= 65535 or info['version'] != VERSION:
            raise ValueError
        if info['comfy'] != COMFY:
            raise startup.StartupError('已运行面板使用不同的 ComfyUI 端口，请先退出旧面板。')
        if not info['id'] or startup.read_json(port, '/instance', time.monotonic()+3) != info:
            raise ValueError
        return port
    except (KeyError, ValueError, TypeError, OSError, http.client.HTTPException) as exc:
        raise startup.StartupError('面板实例或版本无法确认，请检查已打开的窗口，未打开未知地址。') from exc


def main(one_click=False):
    global store, COMFY
    DATA.mkdir(exist_ok=True)
    with (DATA / 'panel.lock').open('a+b') as handle:
        with (DATA / 'launch.lock').open('a+b') as gate:
            gate.seek(0)
            if not acquire(gate):
                print('此目录已有启动任务，请等待原窗口完成。', flush=True)
                return
            if one_click:
                root, COMFY = startup.settings()
            handle.seek(0)
            existing = None if acquire(handle) else running_panel(handle)
            if one_click:
                startup.ensure(root, COMFY, DATA)
            if existing:
                print('复用本目录已运行的绘图台。', flush=True)
                open_panel(existing)
                return
            server = ThreadingHTTPServer((HOST, 0), Panel)
            try:
                store = Store(DATA)
                server.instance = dict(port=server.server_port, version=VERSION, comfy=COMFY,
                                       id=secrets.token_hex(16))
                handle.seek(0)
                handle.truncate()
                handle.write(b' ' + json.dumps(server.instance).encode())
                handle.flush()
            except BaseException:
                server.server_close()
                raise
        with server:
            open_panel(server.server_port)
            print('保留此窗口。Ctrl+C 退出面板，ComfyUI 独立运行。', flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == '__main__':
    try:
        main('--start-comfy' in sys.argv)
    except (OSError, ValueError, startup.StartupError) as exc:
        message = f'启动失败，请检查本机配置及目录权限。{exc}'
        print(message, flush=True)
        log = DATA / 'launcher.log'
        try:
            with log.open('a', encoding='utf-8') as stream:
                print(time.strftime('%Y-%m-%d %H:%M:%S'), message, file=stream)
            print('错误日志', log)
        except OSError:
            pass
        sys.exit(1)
