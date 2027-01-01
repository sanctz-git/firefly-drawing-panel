"""萤火工作台 · local-only ComfyUI client, Python 3.9+."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as HTTPServer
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
import webbrowser

# The Windows launcher intentionally runs Python in isolated mode.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import firefly_images
import firefly_editor as editor
import firefly_workshop as workshop
import firefly_paths
import firefly_translation
import firefly_startup as startup
from firefly_models import Problem, SIZES, SIZE_LIMITS, graph, inspect_models
from firefly_state import Conflict, Store, identifier, output_file, checked

VERSION = '1.3.1'
HOST = '127.0.0.1'
COMFY = firefly_paths.port()
REUSE_ROOT = None
WEB = HERE / 'web'
DATA = HERE / '.firefly-data'
STATIC = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
          '/style.css': ('style.css', 'text/css; charset=utf-8'), '/lake.svg': ('lake.svg', 'image/svg+xml'),
          '/logo.svg': ('logo.svg', 'image/svg+xml')}
STATIC['/workshop.html'] = ('workshop.html', 'text/html; charset=utf-8')
STATIC['/editor.html'] = ('editor.html', 'text/html; charset=utf-8')
STATIC['/canvas.js'] = ('canvas.js', 'text/javascript; charset=utf-8')
STATIC['/optimizer.js'] = ('optimizer.js', 'text/javascript; charset=utf-8')
for module in ('gallery', 'queue', 'workshop', 'assistant', 'editor'):
    for suffix, mime in (('js', 'text/javascript'), ('css', 'text/css')):
        filename = f'{module}.{suffix}'
        STATIC['/' + filename] = (filename, mime + '; charset=utf-8')
store = None  # Created after the per-installation lock is held.
poll_lock = threading.Lock()


class Offline(Problem):
    """Transport unavailable before any workflow was sent."""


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
    if REUSE_ROOT is not None and path != '/system_stats' and (payload is not None or png):
        system_info()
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
            raise Offline(f'无法连接本机 ComfyUI（{HOST}:{COMFY}）或请求超时，请检查启动窗口。') from exc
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
    if REUSE_ROOT is not None and firefly_paths._absolute(
            firefly_paths._arguments(system).get('main'), output=True) != REUSE_ROOT/'main.py':
        raise Problem('端口中的 ComfyUI 与所选安装目录不符，拒绝读取或提交。')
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


def submit(p, request_id, revision, quick=False):
    args = checked(p)
    if type(quick) is not bool or (quick and (p['width'] * p['height'] > 500_000 or p['steps'] > 16)):
        raise Problem('快速预览限单张、50 万像素和 16 步。')
    job, created = store.begin(p, request_id, revision, COMFY, keep_draft=quick)
    ticket = {'ticket': job['ticket']}
    if not created:
        return ticket
    try:
        routes = []
        workflow = graph(args, inspect_api(routes))
    except Exception as exc:
        store.finish(job, error='模型或节点检查未通过，未提交绘图任务。' + str(exc)[:300])
        raise
    send(job, workflow, routes)
    return ticket


def send(job, workflow, routes):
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


def result_from_history(job, record):
    if job.get('discard'):
        return store.finish(job, error='已取消编辑，已提交的采样结束后丢弃结果。')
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
        if job['p']['preset'] == 'edit':
            try:
                result = editor.render(store.path.parent, job, item, api)
                folder = output_directory()
                with store.lock:
                    if job.get('discard'):
                        return store.finish(job, error='已取消编辑。')
                    return store.finish(job, file=editor.publish(folder, job, result))
            except Offline:
                raise
            except (Problem, OSError) as exc:
                return store.finish(job, error='编辑合成失败，原图未改动。' + str(exc)[:280])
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
                editing = job['p']['preset'] == 'edit'
                if editing and not prompt:
                    return uncertain(job, '无法核实编辑任务来源。')
                if editing:
                    root = editor.installation(system_info())
                result = result_from_history(job, record)
                if editing:
                    editor.unstage(root, job)
                return result
            queue = api('/queue')
            for key in ('queue_running', 'queue_pending'):
                for pos, entry in enumerate(queue.get(key, []), 1):
                    if matches(job, entry):
                        if entry[1] != uid:
                            store.update(job, 'checking', uid=entry[1])
                        if age >= 3600:
                            return uncertain(job, '等待已超过一小时，任务仍在队列中。')
                        state = 'running' if key == 'queue_running' else 'waiting'
                        store.position = pos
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


def dispatch_once():
    """Only the panel process advances the queue, even with zero or many tabs."""
    with store.lock:
        active = store.active
        head = store.head()
    if active:
        if active['state'] != 'submitting':
            result = poll(active['ticket'])
            with store.lock:
                if store.active is active:
                    store.connection = result.get('error', '')
        return
    if head is None:
        return
    if head['port'] != COMFY:
        raise Offline('服务端口已变更，队列已等待。请恢复原端口或移除旧任务。')
    routes = []
    editing = head['p']['preset'] == 'edit'
    try:
        if editing:
            root = editor.installation(system_info())
            workflow = editor.graph(inspect_api(routes), root, head['p'], editor.input_name(head))
        else:
            workflow = graph(checked(head['p']), inspect_api(routes))
    except Offline:
        raise  # No POST. Keep the item editable and wait for the original service.
    except (Problem, OSError) as exc:
        job = store.claim(head)
        if job:
            store.finish(job, error='未提交，请检查模型或节点。' + str(exc))
        return
    job = store.claim(head)
    if job:
        if editing:
            try:
                editor.stage(root, store.path.parent, job)
            except (Problem, OSError, ValueError) as exc:
                store.finish(job, error='无法准备本机编辑输入，未提交。' + str(exc)[:280])
                return
            if job.get('discard'):
                editor.unstage(root, job)
                store.finish(job, error='已取消编辑。')
                return
        try:
            send(job, workflow, routes)
        except Rejected:
            if editing:
                editor.unstage(root, job)
        except Exception:
            # An unexpected local failure cannot prove that /prompt was rejected.
            store.update(job, 'uncertain')
            raise


def dispatch(stop):
    delay = 0.5
    while not stop.wait(delay):
        try:
            dispatch_once()
            delay = 1.6 if store.active else 0.7
        except Exception as exc:
            with store.lock:
                store.connection = (str(exc) if isinstance(exc, Problem) else '队列检查失败，请核对本机服务。')
            delay = 5


def output_directory():
    system = system_info()
    folder = locations(system)['output']
    if not folder and any(key in firefly_paths._arguments(system)
                          for key in ('--output-directory', '--base-directory')):
        raise Problem('无法核实服务输出目录，请检查 ComfyUI 的绝对输出路径。')
    return folder


class ThreadingHTTPServer(HTTPServer):
    def __init__(self, *args, **kwargs):
        self.work = workshop.Workspace()
        super().__init__(*args, **kwargs)

    def service_actions(self):
        super().service_actions()
        self.work.collect()

    def server_close(self):
        super().server_close()
        with self.work.busy:
            self.work.clear()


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

    def read_body(self, length):
        self.body_started = True
        return self.rfile.read(length)

    def reply(self, data, mime='application/json; charset=utf-8', code=200):
        # On Windows, closing with unread POST data can reset the connection
        # before the client receives a validation error. Only drain small,
        # unambiguous bodies that were rejected before reading began.
        if code >= 400 and self.command == 'POST' and not self.body_started:
            lengths = self.headers.get_all('Content-Length', [])
            if (len(lengths) == 1 and re.fullmatch('[0-9]{1,5}', lengths[0])
                    and 'Transfer-Encoding' not in self.headers):
                self.connection.settimeout(.25)
                try:
                    self.read_body(int(lengths[0]))
                except OSError:
                    pass
        if not isinstance(data,bytes):
            data = json.dumps(data, ensure_ascii=True).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Referrer-Policy','no-referrer')
        # Only the editor can be embedded, and only by this exact local origin.
        ancestors = "'self'" if self.path == '/editor.html' else "'none'"
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' blob: data:; "
                         f"object-src 'none'; base-uri 'none'; frame-ancestors {ancestors}; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self,post):
        host = HOST+':'+str(self.server.server_port)
        origin = 'http://'+host
        return (self.headers.get_all('Host')==[host] and
                self.headers.get_all('Origin', [] if post else [origin])==[origin] and
                self.headers.get('Sec-Fetch-Site','none') in ('same-origin','none') and
                (not post or self.headers.get_all('X-Firefly')==['1'] and
                 self.headers.get_content_type()==('application/octet-stream' if
                    self.path.startswith('/workshop/') or self.path in ('/edit/source','/edit/enqueue','/edit/draft')
                    else 'application/json')))

    def handle_edit(self, length):
        limit = editor.MAX_SOURCE if self.path == '/edit/source' else editor.MAX_BODY
        if not 1 <= length <= limit:
            raise Problem('图片或蒙版超出编辑限制。')
        if not editor.BUSY.acquire(False):
            raise Problem('正在读取另一张编辑图片，请稍后重试。')
        try:
            body = self.read_body(length)
            if len(body) != length:
                raise Problem('编辑图片接收不完整。')
            if self.path == '/edit/draft':
                n = int.from_bytes(body[:4], 'big')
                if not 0 < n <= editor.MAX_META or n+4 > len(body):
                    raise Problem('编辑草稿参数无效。')
                meta = json.loads(body[4:4+n])
                if not isinstance(meta, dict):
                    raise Problem('编辑草稿参数无效。')
                return self.reply(store.update_editor(meta.get('revision'), meta.get('version'), body))
            if self.path == '/edit/source':
                return self.reply(editor.png(editor.decode(body)), 'image/png')
            meta, p, src, mask = editor.unpack(body)
            result = store.enqueue(**meta, p=p, confirm=True, port=COMFY, edit_data=(src, mask))
            return self.reply(result)
        finally:
            editor.BUSY.release()

    @staticmethod
    def job_reply(result):
        if store.warning:
            return dict(result, warning=store.warning)
        return result

    def handle_api(self, post):
        if not self.allowed(post):
            return self.reply({'error': '仅允许本机面板访问。'}, code=403)
        if self.path.startswith('/workshop/'):
            if 'Transfer-Encoding' in self.headers:
                raise Problem('图像传输方式无效。')
            if post and self.path[10:] in ('preview', 'crop', 'grid', 'begin', 'add', 'finish'):
                return self.reply(self.server.work.process(self, store))
            match = re.fullmatch('/workshop/download/([a-f0-9]{48})', self.path)
            if not post and match:
                return self.server.work.download(self, match[1])
            return self.reply({'error': '未知的图像处理操作。'}, code=404)
        if not post:
            if self.path == '/instance' and hasattr(self.server, 'instance'):
                return self.reply(self.server.instance)
            if self.path in STATIC:
                filename, mime = STATIC[self.path]
                return self.reply((WEB / filename).read_bytes(), mime)
            match = re.fullmatch('/(image|thumb)/([a-f0-9]{32})', self.path)
            if match:
                revision = store.revision
                item = store.lookup(match[2])
                if 'file' not in item or item['port'] != COMFY:
                    raise Problem('原图尚未就绪或服务端口已更改。')
                try:
                    folder = output_directory()
                    fetch = api
                except Offline:
                    folder = locations()['output']
                    fetch = None
                data = firefly_images.image(item, fetch, folder, thumbnail=match[1] == 'thumb')
                store.current(revision)
                return self.reply(data, 'image/png')
        else:
            if 'Transfer-Encoding' in self.headers or len(self.headers.get_all('Content-Length', [])) != 1:
                raise Problem('请求长度无效。')
            n = int(self.headers['Content-Length'])
            if self.path in ('/edit/source', '/edit/enqueue', '/edit/draft'):
                return self.handle_edit(n)
            if not 2 <= n <= 131072:
                raise Problem('请求长度无效。')
            data = json.loads(self.read_body(n))
            if not isinstance(data, dict):
                raise ValueError
            if self.path == '/edit/discard' and set(data) == {'revision', 'version'}:
                return self.reply(store.update_editor(**data))
            if self.path == '/edit/restore' and set(data) == {'revision', 'version'}:
                draft = store.editor_snapshot(**data)
                if draft is None:
                    raise Problem('没有可恢复的编辑草稿。')
                packet = editor.draft_bytes(draft)
                store.editor_snapshot(**data)
                return self.reply(packet, 'application/octet-stream')
            if self.path == '/edit/models' and not data:
                root = editor.installation(system_info())
                return self.reply({'models': editor.models(inspect_api(), root)})
            if self.path == '/edit/cancel' and set(data) == {'revision', 'batch'}:
                return self.reply(store.cancel_edit(**data))
            if self.path == '/check' and not data:
                try:
                    return self.reply(health())
                except Problem as exc:
                    return self.reply(dict(locations(), error=str(exc)), code=400)
            if self.path == '/state' and not data:
                return self.reply(dict(store.snapshot(), pillow=workshop.VERSION, sizes=SIZES, sizeLimits=SIZE_LIMITS,
                                       translation=firefly_translation.status()))
            if self.path == '/translate' and set(data) == {'positive', 'negative'}:
                return self.reply(firefly_translation.translate(**data, cancelled=self.disconnected))
            if self.path == '/draft' and set(data) == {'p', 'revision'}:
                return self.reply(store.edit(**data))
            if self.path == '/privacy' and set(data) == {'enabled', 'clear', 'revision'}:
                work = self.server.work
                if not work.busy.acquire(False):
                    raise Problem('图像处理或下载尚未完成，请稍后再更改隐私设置。')
                try:
                    before = store.revision
                    result = store.privacy(**data)
                    if before != store.revision:
                        work.clear()
                finally:
                    work.busy.release()
                return self.reply(result)
            if self.path == '/tasks' and set(data) == {'revision'}:
                return self.reply(store.tasks(**data))
            if self.path == '/enqueue' and set(data) == {'revision', 'request_id', 'p', 'count', 'confirm'}:
                return self.reply(store.enqueue(**data, port=COMFY))
            if self.path == '/task' and set(data) == {'revision', 'action', 'ticket', 'confirm'}:
                return self.reply(store.task(**data))
            if self.path == '/gallery' and set(data) == {'revision', 'page', 'query', 'filter', 'preset'}:
                return self.reply(store.gallery(**data))
            if self.path == '/art' and set(data) == ({'revision', 'action', 'ticket'} if data.get('action') == 'detail'
                                                    else {'revision', 'action', 'ticket', 'value'}):
                return self.reply(store.art(**data))
            if self.path == '/generate':
                if set(data) not in ({'p', 'request_id', 'revision'}, {'p', 'request_id', 'revision', 'quick'}):
                    raise Problem('绘图请求不完整，请刷新面板。')
                return self.reply(self.job_reply(submit(**data)))
            if self.path == '/status' and set(data) == {'ticket'}:
                return self.reply(self.job_reply(poll(data['ticket'])))
            if self.path == '/forget' and set(data) == {'ticket'}:
                with poll_lock:
                    result = store.forget(data['ticket'])
                return self.reply(result)
            if self.path == '/folder' and not data:
                folder = firefly_images.check_folder(output_directory())
                if os.name != 'nt':
                    raise Problem('请在文件管理器中打开输出目录。')
                os.startfile(str(folder))
                return self.reply({'ok': True})
        self.reply({'error': '未知地址。'}, code=404)

    def route(self,post=False):
        self.body_started = False
        try:
            self.handle_api(post)
        except Conflict as err:
            self.reply({'error': str(err)}, code=409)
        except (Problem, workshop.Invalid) as err:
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
    url = f'http://{HOST}:{port}/' + ('#images' if '--images' in sys.argv else '')
    print(f'Firefly Workbench {VERSION}  |  {url}', flush=True)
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
                print('复用本目录已运行的工作台。', flush=True)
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
            stop = threading.Event()
            worker = threading.Thread(target=dispatch, args=(stop,), daemon=True)
            worker.start()
            open_panel(server.server_port)
            print('保留此窗口。Ctrl+C 退出工作台。' +
                  ('图像处理使用本机 CPU。' if '--images' in sys.argv else 'ComfyUI 独立运行。'), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                stop.set()
                worker.join()


if __name__ == '__main__':
    try:
        main('--start-comfy' in sys.argv and '--images' not in sys.argv)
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
