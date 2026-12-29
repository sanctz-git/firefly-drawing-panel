"""Local paths and read-only configuration for Firefly Drawing Panel."""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
CONFIG = '.firefly-local.json'
DEFAULT_PORT = 8188
PORTABLE = 'ComfyUI_windows_portable'


def _settings(notes, strict=False):
    try:
        with (HERE / CONFIG).open('rb') as stream:
            data = stream.read(8193)
        if len(data) > 8192:
            raise ValueError
        data = json.loads(data.decode('utf-8-sig'))
        if not isinstance(data, dict):
            raise ValueError
    except FileNotFoundError:
        data = {}
    except (ValueError, OSError, RecursionError):
        if strict:
            raise ValueError(f'{CONFIG} 读取失败，请检查 UTF-8 JSON 格式及文件大小。')
        notes.append(f'{CONFIG} 读取失败，已使用自动检测。请检查 UTF-8 JSON 格式及文件大小（最多 8 KB）。')
        data = {}
    if data.keys() - {'root', 'output', 'port'}:
        notes.append(f'{CONFIG} 中仅支持 root、output 和 port，其余设置已忽略。')
    value = data.get('port', DEFAULT_PORT)
    if type(value) is not int or not 1 <= value <= 65535:
        if strict:
            raise ValueError(f'{CONFIG} 的 port 必须是 1–65535 的整数。')
        notes.append(f'port 需为 1–65535 的整数，已使用 {DEFAULT_PORT}。')
        value = DEFAULT_PORT
    data['port'] = value
    return data


def port():
    return _settings([])['port']


def _local_drive(drive):
    if os.name != 'nt':
        return True
    from ctypes import windll
    # DRIVE_REMOVABLE or DRIVE_FIXED. Never scan mapped network drives.
    return (len(drive) == 2 and drive[1] == ':' and
            windll.kernel32.GetDriveTypeW(drive + '\\') in (2, 3))


def _absolute(value, *, output=False):
    """Reject relative paths and shell/UNC names before any filesystem probes."""
    if not isinstance(value, str) or not value or len(value) > 4096:
        return None
    if any(not c.isprintable() or c in '<>"|?*' for c in value):
        return None
    if value.startswith(('\\', '//')) or ':' in value[2:]:
        return None
    path = Path(value)
    if path.is_absolute() and _local_drive(path.drive):
        if output:
            # Never canonicalize away an output link before the image handler can reject it.
            return path if '..' not in path.parts else None
        try:
            resolved = path.resolve()
            if _local_drive(resolved.drive):
                return resolved
        except (OSError, RuntimeError, ValueError):
            pass
    return None


def _locations():
    # A short list of conventional names, never a recursive disk search.
    yield HERE.parent
    yield HERE.parent.parent
    yield Path(sys.executable).parent.parent
    if os.name != 'nt':
        return
    from ctypes import windll
    drives = windll.kernel32.GetLogicalDrives()
    for drive in dict.fromkeys([HERE.drive, 'G:'] + [
            chr(65 + i) + ':' for i in range(26) if drives & (1 << i)]):
        if _local_drive(drive):
            yield Path(drive + '\\') / 'ComfyUI'
            yield Path(drive + '\\')
    home = Path.home()
    if _local_drive(home.drive):
        yield home
        yield home / 'Documents'
        yield home / 'AppData/Local/Programs/ComfyUI/resources'


def _exists(path, folder=False):
    try:
        return path.is_dir() if folder else path.is_file()
    except (OSError, ValueError):
        return False


def _find_root(locations):
    seen = set()
    for location in locations:
        for candidate in (location, location / 'ComfyUI', location / PORTABLE / 'ComfyUI'):
            if candidate not in seen:
                seen.add(candidate)
                if _exists(candidate / 'main.py') and _exists(candidate / 'folder_paths.py'):
                    return candidate
    return None


def interpreter(root):
    for candidate in (root.parent / 'python_embeded/python.exe', root.parent / 'python_embedded/python.exe',
                      root / '.venv/Scripts/python.exe', root / 'venv/Scripts/python.exe'):
        if _exists(candidate):
            return candidate
    return None


def _python(root, notes):
    actual = Path(sys.executable)
    if root:
        candidate = _absolute(os.environ.get('FIREFLY_COMFY_PYTHON')) or interpreter(root)
        if candidate:
            if candidate != actual:
                notes.append(f'面板当前使用 {actual}，可通过 FIREFLY_PYTHON 指定解释器。')
            return candidate
    notes.append('未识别便携 Python，显示面板当前解释器。')
    return actual


def _arguments(system):
    argv = system.get('argv') if isinstance(system, dict) else None
    if not isinstance(argv, list) or not argv or not all(isinstance(s, str) for s in argv):
        return {}
    args = {'main': argv[0]}
    for i, token in enumerate(argv[1:], 1):
        if token == '--':
            break
        flag, eq, value = token.partition('=')
        if flag in ('--output-directory', '--base-directory'):
            args[flag] = value if eq else (argv[i+1] if i+1 < len(argv) else '')
    return args


def diagnose(system=None):
    notes = []
    config = _settings(notes)
    args = _arguments(system)
    script = _absolute(args.get('main'))
    root = _find_root([script.parent]) if script and script.name.lower() == 'main.py' else None
    configured = _absolute(config.get('root'))
    if not root and configured:
        root = _find_root([configured])
    if not root:
        if config.get('root'):
            notes.append('root 未指向有效的本机 ComfyUI 安装，已尝试自动检测。')
        root = _find_root(_locations())
    if not root:
        notes.append(f'未找到 ComfyUI 安装。可在 {CONFIG} 的 root 填写便携根目录或含 main.py 的目录。')

    output = _absolute(config.get('output'), output=True)
    if config.get('output') and not output:
        notes.append('output 需填写本机输出根目录的绝对路径，无需附加 Firefly。')
    for flag in ('--output-directory', '--base-directory'):
        if flag not in args:
            continue
        directory = _absolute(args[flag], output=True)
        if directory:
            actual = directory if flag == '--output-directory' else directory / 'output'
            if output and output != actual:
                notes.append(f'output 与服务启动参数不一致，已采用 {flag} 指定的位置。')
            output = actual
        else:
            notes.append(f'{flag} 无法确定为本机绝对路径，请在 {CONFIG} 中填写实际输出根目录 output。')
        break
    else:
        if not output and root:
            output = root / 'output'
            notes.append('根据安装位置推测输出目录。如使用自定义目录，请核对实际路径。')

    # Keep the leaf unresolved so the image handler can reject links and junctions.
    folder = output / 'Firefly' if output else None
    if not folder:
        notes.append('未能确认本机 Firefly 输出目录，请检查路径配置。')
    elif not _exists(folder, folder=True):
        notes.append('首次绘图成功后，ComfyUI 会在输出目录中创建 Firefly 文件夹。')
    return {'root': str(root or ''), 'python': str(_python(root, notes)),
            'output': str(folder or ''), 'notes': notes, 'port': config['port']}
