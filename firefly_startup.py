"""Loopback-only readiness and cold start for Start_Firefly.cmd."""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import time

import firefly_paths as paths

HOST = '127.0.0.1'


class StartupError(Exception):
    pass


class NotResponding(StartupError):
    """A listener exists but has not answered yet."""


def settings():
    cfg = paths._settings([], strict=True)
    if 'root' in cfg:
        location = paths._absolute(cfg['root'])
        root = paths._find_root([location]) if location else None
        if not root:
            raise StartupError('配置的 root 无效，请在 .firefly-local.json 指向本机 ComfyUI 目录。')
    else:
        root = paths._find_root(paths._locations())
    return root, cfg['port']


def command(root, port):
    if root is None:
        raise StartupError('未发现 ComfyUI，请在 .firefly-local.json 设置 root 或手动启动服务。')
    override = os.environ.get('FIREFLY_COMFY_PYTHON')
    if override:
        python = paths._absolute(override)
        if not python or python.name.lower() != 'python.exe' or not python.is_file():
            raise StartupError('FIREFLY_COMFY_PYTHON 必须是本机 python.exe 的完整路径。')
    else:
        python = paths.interpreter(root)
    if not python:
        raise StartupError('未找到 ComfyUI 专用 Python，请设置 FIREFLY_COMFY_PYTHON 或手动启动服务。')
    portable = python.parent in (root.parent / 'python_embeded', root.parent / 'python_embedded')
    cwd = root.parent if portable else root
    args = [str(python), '-s', '-B', str(root / 'main.py')]
    if portable:
        args.append('--windows-standalone-build')
    args += ['--listen', HOST, '--port', str(port), '--disable-auto-launch']
    flags = root / 'comfy/cli_args.py'
    if flags.is_file():
        options = flags.read_text(encoding='utf-8', errors='ignore')
        for flag in ('--disable-partner-nodes', '--disable-assets'):
            if flag in options:
                args.append(flag)
    return args, cwd


def read_json(port, path, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    conn = http.client.HTTPConnection(HOST, port, timeout=min(remaining, 2))
    try:
        conn.request('GET', path)
        response = conn.getresponse()
        if response.status == 404:
            return None
        if response.status != 200:
            raise ValueError
        body = bytearray()
        while True:
            chunk = response.read1(65536)
            if time.monotonic() >= deadline:
                raise TimeoutError
            if not chunk:
                break
            body.extend(chunk)
            if len(body) > 512 * 1024:
                raise ValueError
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError
        return data
    finally:
        conn.close()


def available(port):
    # Only a successful exclusive bind authorizes starting a new process.
    with socket.socket() as sock:
        if os.name == 'nt':
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind((HOST, port))
            return True
        except OSError:
            return False


def ready(port, root, deadline):
    if available(port):
        return False
    try:
        for prefix in ('/api', ''):
            stats = read_json(port, prefix + '/system_stats', deadline)
            if stats is not None:
                break
        system = (stats or {}).get('system')
        if not isinstance(system, dict) or not isinstance(system.get('comfyui_version'), str):
            raise ValueError
        node = read_json(port, prefix + '/object_info/CLIPTextEncode', deadline)
        clip = (node or {}).get('CLIPTextEncode')
        if not isinstance(clip, dict) or clip.get('output', [])[:1] != ['CONDITIONING']:
            raise ValueError
        main = paths._arguments(system).get('main')
        if root and main and Path(main).is_absolute() and paths._absolute(main) != (root / 'main.py').resolve():
            raise StartupError(f'端口 {port} 上的 ComfyUI 与所选安装目录不符，请核对 root 和 port。')
        return True
    except (OSError, http.client.RemoteDisconnected) as exc:
        raise NotResponding(f'端口 {HOST}:{port} 已被占用但服务无响应，请检查占用程序。') from exc
    except (ValueError, TypeError, RecursionError, http.client.HTTPException) as exc:
        raise StartupError(f'端口 {HOST}:{port} 已被占用或无响应，无法确认 ComfyUI。请检查占用程序及端口配置。') from exc


def alive(pid):
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE only
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 258
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)  # existence check only
        return True
    except ProcessLookupError:
        return False


def ensure(root, port, data, timeout=120):
    address = f'{HOST}:{port}'
    print(f'正在检查本机 ComfyUI {address}…', flush=True)
    marker = data / f'comfy-{port}.pid'
    log = data / f'comfy-{port}.log'
    if ready(port, root, time.monotonic() + 5):
        print(f'复用已就绪的 ComfyUI {address}', flush=True)
        return
    proc = None
    pid = int(marker.read_text(encoding='ascii')) if marker.is_file() else 0
    if not (0 < pid < 2**32 and alive(pid)):
        args, cwd = command(root, port)
        print(f'启动 ComfyUI，工作目录 {cwd}\nPython {args[0]}\n运行日志 {log}', flush=True)
        with log.open('wb') as output:
            proc = subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=output,
                                    stderr=subprocess.STDOUT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                    env=dict(os.environ, PYTHONUNBUFFERED='1', PYTHONIOENCODING='utf-8'))
        pid = proc.pid
        marker.write_text(str(pid), encoding='ascii')
    start = next_notice = time.monotonic()
    deadline = start + timeout
    while time.monotonic() < deadline:
        code = proc.poll() if proc is not None else None
        if code is not None:
            marker.unlink(missing_ok=True)
            raise StartupError(f'ComfyUI 提前退出，退出码 {code}。请查看 {log}')
        if proc is None and not alive(pid):
            raise StartupError(f'先前启动的进程 {pid} 已退出，请检查日志后重试。')
        now = time.monotonic()
        if now >= next_notice:
            print(f'等待 ComfyUI 就绪，PID {pid}，已等待 {int(now-start)} / {timeout} 秒…', flush=True)
            next_notice = now + 5
        try:
            started = ready(port, root, deadline)
        except NotResponding:
            started = False  # the child may have bound its port before serving requests
        if started:
            marker.unlink(missing_ok=True)
            print(f'ComfyUI 已就绪 {address}，PID {pid}', flush=True)
            return
        time.sleep(min(0.5, max(0, deadline-time.monotonic())))
    raise StartupError(f'等待 ComfyUI 超时（{timeout} 秒）。PID {pid} 可能仍在加载，未强制终止。请查看 {log}')
