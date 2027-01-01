"""Portable-only entry. Only reuse a service when explicitly configured."""
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import time

HOME = Path(__file__).resolve().parent
APP = HOME/'Workbench'
COMFY = HOME/'ComfyUI'
PORT = 18188
GIB = 1024**3


def local_only(event, args):
    if event == 'socket.connect':
        sock, address = args
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ('127.0.0.1', '::1'):
            raise PermissionError('Portable 只允许本机连接')


def isolate(reuse=False):
    if HOME.drive.upper() == 'C:' or (not reuse and Path(sys.executable).resolve() != HOME/'python_embeded/python.exe'):
        raise ValueError('请从数据盘使用随包启动器。')
    for name in ('FIREFLY_PYTHON', 'FIREFLY_COMFY_PYTHON', 'PYTHONPATH', 'PYTHONHOME',
                 'HF_TOKEN', 'HUGGING_FACE_HUB_TOKEN', 'CUDA_VISIBLE_DEVICES'):
        os.environ.pop(name, None)
    for key, folder in {
        'TEMP': 'tmp', 'TMP': 'tmp', 'TMPDIR': 'tmp', 'HOME': 'home', 'USERPROFILE': 'home',
        'LOCALAPPDATA': 'home/local', 'APPDATA': 'home/roaming', 'XDG_CACHE_HOME': 'cache',
        'HF_HOME': 'cache/hf', 'HF_HUB_CACHE': 'cache/hf/hub', 'TORCH_HOME': 'cache/torch',
        'CUDA_CACHE_PATH': 'cache/cuda', 'TRITON_CACHE_DIR': 'cache/triton',
        'TORCHINDUCTOR_CACHE_DIR': 'cache/inductor', 'MPLCONFIGDIR': 'cache/mpl',
        'NUMBA_CACHE_DIR': 'cache/numba', 'PIP_CACHE_DIR': 'cache/pip'
    }.items():
        path = HOME/folder
        path.mkdir(parents=True, exist_ok=True)
        os.environ[key] = str(path)
    os.environ.update(HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', TRANSFORMERS_OFFLINE='1',
                      DO_NOT_TRACK='1', NO_PROXY='127.0.0.1,localhost,::1', PIP_NO_INDEX='1')
    sys.addaudithook(local_only)


def preflight():
    free = shutil.disk_usage(HOME).free / GIB
    print(f'数据盘可用 {free:.1f} GiB，启动要求至少 4 GiB。', flush=True)
    if free < 4:
        raise ValueError('磁盘空间不足。')
    if any(p.exists() for p in (APP/'.firefly-local.json', COMFY/'extra_model_paths.yaml')):
        raise ValueError('Portable 不读取外部路径配置，请移走自定义路径设置。')
    try:
        smi = Path(os.environ['SystemRoot'])/'System32/nvidia-smi.exe'
        line = subprocess.check_output([str(smi), '--query-gpu=name,driver_version,memory.total,memory.free',
                                        '--format=csv,noheader,nounits', '-i', '0'], timeout=15, text=True)
        gpu, driver, total, avail = line.strip().split(', ')
        print(f'{gpu}，驱动 {driver}，显存共 {total} MiB，当前可用 {avail} MiB。', flush=True)
        if int(total) < 8192 or int(avail) < 6144:
            print('显存偏紧，建议关闭其他 GPU 应用、单张生成并降低尺寸。', flush=True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError('无法读取 NVIDIA 显存，请检查驱动和 nvidia-smi。') from exc


def serve():
    preflight()
    sys.path.insert(0, str(APP))
    import firefly_paths
    firefly_paths.DEFAULT_PORT = PORT
    import panel
    import firefly_translation as tr
    tr.BASE, tr.PYTHON = HOME, Path(sys.executable)
    if not tr.complete(tr.BASE, tr.PYTHON):
        raise ValueError('翻译包缺失，请重新验卷。')
    if not panel.startup.available(PORT):
        raise ValueError(f'端口 {PORT} 已占用，请检查是否已打开本便携版。不会接入其他服务。')
    args = [sys.executable, '-I', '-B', '-u', '-X', 'utf8', str(HOME/'launch.py'), '--backend']
    print('启动独立离线 ComfyUI，首次加载请稍候。日志保存在 comfy.log。', flush=True)
    with (HOME/'comfy.log').open('wb') as log:
        proc = subprocess.Popen(args, cwd=HOME, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic()+240
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise ValueError('ComfyUI 退出，请查看 comfy.log。')
                try:
                    if panel.startup.ready(PORT, COMFY, deadline):
                        system = panel.system_info()
                        if Path(system['argv'][0]) != COMFY/'main.py' or proc.poll() is not None:
                            raise ValueError('服务目录不符。')
                        panel.main()
                        return
                except panel.startup.NotResponding:
                    pass
                time.sleep(.5)
            raise TimeoutError('启动超时，请查看 comfy.log。')
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=20)


def reuse_panel():
    # A side-by-side update only talks to the explicitly selected, running service.
    config = json.loads((APP/'.firefly-local.json').read_bytes())
    root = Path(config['root'])
    if root.parent/'python_embeded/python.exe' != Path(sys.executable).resolve():
        raise ValueError('工作台与指定的解释器目录不符。')
    sys.path.insert(0, str(APP))
    import panel
    import firefly_translation as tr
    if panel.COMFY != config['port']:
        raise ValueError('复用端口配置不符。')
    panel.REUSE_ROOT = root
    try:
        panel.system_info()
    except panel.Problem as exc:
        raise ValueError(f'请先启动 {root} 的原服务（端口 {panel.COMFY}），再启动新版工作台。{exc}') from exc
    if tr.complete(root.parent, Path(sys.executable)):
        tr.BASE, tr.PYTHON = root.parent, Path(sys.executable)
    panel.main()


def backend():
    script = str(COMFY/'main.py')
    sys.argv = [script, '--listen', '127.0.0.1', '--port', str(PORT), '--offline', '--disable-auto-launch',
                '--disable-all-custom-nodes', '--disable-assets', '--disable-product-tips']
    sys.path.insert(0, str(COMFY))
    runpy.run_path(script, run_name='__main__')


if __name__ == '__main__':
    reuse = sys.argv[1:] == ['--reuse']
    isolate(reuse)
    if sys.argv[1:] == ['--backend']:
        backend()
    else:
        try:
            reuse_panel() if reuse else serve()
        except KeyboardInterrupt:
            pass
        except Exception as exc:
            print('启动失败', exc)
            sys.exit(1)
