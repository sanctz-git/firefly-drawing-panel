"""Firefly Workbench image tools, adapted from Firefly Image Workshop 1.0 (MIT)."""
import base64
import io
import json
import math
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import zipfile
import stat
import struct
import sysconfig
from pathlib import Path

# The launcher runs with -I -S. Only inspect the selected interpreter's
# standard package directory. Never execute site hooks or add a user site.
def pillow():
    try:
        import PIL
    except ImportError:
        from importlib.machinery import PathFinder
        from importlib.util import module_from_spec
        spec = PathFinder.find_spec('PIL', [sysconfig.get_path('platlib')])
        if not spec:
            raise ImportError
        PIL = module_from_spec(spec)
        sys.modules['PIL'] = PIL
        spec.loader.exec_module(PIL)
    from PIL import Image, ImageOps, UnidentifiedImageError, features
    if int(PIL.__version__.split('.')[0]) < 10 or not all(features.check(k) for k in ('jpg', 'zlib', 'webp')):
        raise ImportError
    return Image, ImageOps, UnidentifiedImageError, features, PIL.__version__


try:
    Image, ImageOps, UnidentifiedImageError, features, VERSION = pillow()
except (ImportError, OSError, ValueError, AttributeError):
    VERSION = None

ROOT = Path(__file__).resolve().parent
MIB = 1024 * 1024
MAX_PIXELS = 120_000_000
MAX_UPLOAD = 80 * MIB
MAX_JOB = 1800 * MIB
MAX_FILES = 30
MAX_SIDE = 24000
if VERSION:
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
TARGETS = {"10": 3163, "12": 3465}
FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}


class Invalid(Exception):
    pass


def require(ok, message="参数无效，请重新选择。"):
    if not ok:
        raise Invalid(message)


def integer(n, low, high):
    require(type(n) is int and low <= n <= high, f"请输入 {low} 到 {high} 之间的整数。")
    return n


def decode(path):
    with Image.open(path, formats=list(FORMATS)) as raw:
        require(raw.width * raw.height <= MAX_PIXELS and max(raw.size) <= MAX_SIDE,
                "原图超出 1.2 亿像素或单边 24000 px。")
        require(not getattr(raw, "is_animated", False), "请使用静态图片，不支持动画。")
        if raw.format == "PNG":
            with open(path, "rb") as f:
                require(f.read(25)[24] <= 8, "暂不支持 16 位 PNG，请先另存为 8 位。")
        require(raw.mode in ("RGB", "RGBA", "1", "L", "LA", "P"),
                "不支持该色彩模式，请使用 8 位 RGB 图片。")
        raw.load()
        icc = raw.info.get("icc_profile", b"") or b""
        require(len(icc) <= 2 * MIB, "ICC 配置超出 2 MiB。")
        if icc:
            require(icc[16:20] == b"RGB ", "只支持 RGB 类型的 ICC 配置。")
        fmt = raw.format
        alpha = "A" in raw.mode or "transparency" in raw.info
        orient = raw.getexif().get(274, 1)
        if orient in range(2, 9):
            im = ImageOps.exif_transpose(raw)
        else:
            im = raw.copy()
        mode = "RGBA" if alpha else "RGB"
        if im.mode != mode:
            im = im.convert(mode)
    im.info.clear()
    return im, icc, fmt, orient


def preview(im, icc, fmt, orient):
    data = dict(w=im.width, h=im.height, fmt=fmt, alpha=im.mode == "RGBA",
                icc=bool(icc), rotated=orient in range(2, 9))
    im.thumbnail((1440, 1440), Image.Resampling.LANCZOS)
    stream = io.BytesIO()
    im.save(stream, "PNG", icc_profile=icc or None, compress_level=2)
    data["url"] = "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
    return data


def region(im, cfg, square=False):
    a = cfg.get("rect")
    require(type(a) is list and len(a) == 4)
    x, y, w, h = (integer(v, 0, MAX_SIDE) for v in a)
    require(w and h and x+w <= im.width and y+h <= im.height, "选区超出图片范围。")
    if square:
        require(w == h and w >= 3, "九宫格需要至少 3 × 3 的正方形。")
    return x, y, w, h


def tile(im, x, y, side, row, col, target=0):
    # Exact integer partition for native output. The last interval gets the tail.
    if not target or target * 3 == side:
        edges = [i * side // 3 for i in range(4)]
        return im.crop((x+edges[col], y+edges[row], x+edges[col+1], y+edges[row+1]))
    # Same sampling positions as one large resize. Read a Lanczos halo inside
    # the selected square to avoid clamping the kernel at internal borders.
    halo = math.ceil(3 * max(1, side / (3 * target))) + 2
    l, t, r, b = [side * k / 3 for k in (col, row, col+1, row+1)]
    a, c = max(0, int(l)-halo), max(0, int(t)-halo)
    d, e = min(side, math.ceil(r)+halo), min(side, math.ceil(b)+halo)
    with im.crop((x+a, y+c, x+d, y+e)) as piece:
        return piece.resize((target, target), Image.Resampling.LANCZOS,
                            box=(l-a, t-c, r-a, b-c))


def grid(im, icc, cfg, dest):
    x, y, side, _ = region(im, cfg, True)
    kind = cfg.get("target")
    if kind == "custom":
        n = integer(cfg.get("side"), 1, 5000)
    else:
        require(kind in ("native", "10", "12"))
        n = TARGETS.get(kind, 0)
    sizes = []
    with zipfile.ZipFile(dest, "w") as z:
        for i in range(9):
            with tile(im, x, y, side, i//3, i%3, n) as part:
                sizes.append(part.size)
                with z.open(f"{i+1:02d}.png", "w") as out:
                    part.save(out, "PNG", icc_profile=icc or None, compress_level=4)
    return sizes


def fitted(w, h, cfg):
    mode = cfg.get("resize")
    require(mode in ("keep", "long", "width", "height", "box"))
    if mode == "keep":
        return w, h
    size = integer(cfg.get("size"), 1, MAX_SIDE)
    if mode == "box":
        h2 = integer(cfg.get("height"), 1, MAX_SIDE)
        if cfg.get("lock") is False:
            dims = size, h2
        else:
            require(cfg.get("lock") is True)
            scale = min(size / w, h2 / h)
            dims = (max(1, math.floor(w*scale+.5)), max(1, math.floor(h*scale+.5)))
    else:
        div = {"width": w, "height": h, "long": max(w, h)}[mode]
        dims = tuple(max(1, (v*size + div//2)//div) for v in (w, h))
    require(max(dims) <= MAX_SIDE and dims[0]*dims[1] <= MAX_PIXELS,
            "输出超过 1.2 亿像素或单边 24000 px。")
    return dims


def convert(im, icc, cfg, dest):
    fmt = cfg.get("format")
    require(fmt in FORMATS)
    dims = fitted(*im.size, cfg)
    if fmt == "WEBP":
        require(features.check("webp") and max(dims) <= 16383, "WebP 单边最多 16383 px，且 Pillow 须支持 WebP。")
    if im.size != dims:
        im = im.resize(dims, Image.Resampling.LANCZOS)
    options = {"icc_profile": icc or None}
    if fmt == "JPEG":
        if im.mode == "RGBA":
            bg = cfg.get("bg")
            require(isinstance(bg, str) and re.fullmatch("#[0-9a-fA-F]{6}", bg), "透明图片转 JPEG 请先指定背景色。")
            flat = Image.new("RGB", dims, bg)
            flat.paste(im, mask=im.getchannel("A"))
            im = flat
        options.update(quality=integer(cfg.get("quality"), 1, 100), subsampling=0)
    elif fmt == "WEBP":
        require(type(cfg.get("lossless")) is bool)
        options.update(lossless=cfg["lossless"], quality=integer(cfg.get("quality"), 1, 100), exact=True)
    im.save(dest, fmt, **options)
    return dims


def regular(path, directory=False):
    info = path.lstat()
    require((stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
            and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            '临时文件路径无效。')
    return info.st_size


class Workspace:
    """Per panel process. Jobs never contain a client-supplied filesystem path."""

    def __init__(self):
        self.busy = threading.Lock()
        self.jobs = {}
        self.directory = None
        self.last_gc = 0

    def clear(self):
        self.jobs.clear()
        if self.directory:
            self.directory.cleanup()
            self.directory = None

    def collect(self):
        now = time.monotonic()
        if now - self.last_gc < 30 or not self.busy.acquire(False):
            return
        try:
            self.last_gc = now
            for key, job in list(self.jobs.items()):
                if now - job['time'] > 3600:
                    try:
                        regular(self.folder, True)
                        regular(job['folder'], True)
                        shutil.rmtree(job['folder'])
                        del self.jobs[key]
                    except (Invalid, OSError):
                        pass
        finally:
            self.busy.release()

    def create(self, kind):
        require(len(self.jobs) < 80, '临时任务较多，请先保存结果并重启工作台。')
        key = secrets.token_hex(24)
        folder = self.folder / key
        folder.mkdir()
        self.jobs[key] = dict(folder=folder, kind=kind, time=time.monotonic(),
                              done=False, count=0, total=0, items=[])
        return key, self.jobs[key]

    def download(self, handler, key):
        with self.busy:
            job = self.jobs.get(key)
            if not job or not job['done']:
                return handler.reply({'error': '结果已过期，请重新生成。'}, code=404)
            regular(self.folder, True)
            regular(job['folder'], True)
            f = job['result']
            size = regular(f)
            require(size == job['total'], '临时结果发生变化，请重新生成。')
            with f.open('rb') as src:
                handler.send_response(200)
                handler.send_header('Content-Type', 'application/zip' if f.suffix == '.zip' else 'image/png')
                handler.send_header('Content-Length', str(size))
                handler.send_header('Cache-Control', 'no-store')
                handler.send_header('X-Content-Type-Options', 'nosniff')
                handler.send_header('Cross-Origin-Resource-Policy', 'same-origin')
                handler.send_header('Content-Disposition', f'attachment; filename="{job["name"]}"')
                handler.end_headers()
                shutil.copyfileobj(src, handler.wfile, 256 * 1024)

    def process(self, handler, store):
        require(VERSION, '图像处理需要带 JPEG、PNG、WebP 的 Pillow 10+，请检查 FIREFLY_PYTHON。')
        require(self.busy.acquire(False), '图像处理正在运行，请稍后重试。')
        try:
            store.current(int(handler.headers.get('X-Revision', '-1')))
            if not self.directory:
                self.directory = tempfile.TemporaryDirectory(dir=ROOT, prefix='.firefly-work-')
                self.folder = Path(self.directory.name)
            regular(self.folder, True)
            return self.execute(handler)
        except (Image.DecompressionBombError, Image.DecompressionBombWarning, MemoryError):
            raise Invalid('图片过大或内存不足，请减小尺寸。')
        except UnidentifiedImageError:
            raise Invalid('文件损坏或不是受支持的 PNG、JPEG、WebP。')
        except (OSError, SyntaxError, EOFError, struct.error, OverflowError, ValueError, TypeError):
            raise Invalid('无法处理此图片，请检查文件、尺寸、格式和可用磁盘空间。')
        finally:
            self.busy.release()

    def execute(self, handler):
        h = handler.headers
        route = handler.path[len('/workshop'):]
        require(h.get_all("Content-Type") == ["application/octet-stream"])
        require(len(h.get_all("Content-Length", [])) == 1 and re.fullmatch(r"\d{1,9}", h["Content-Length"]))
        length = int(h["Content-Length"])
        require(length <= MAX_UPLOAD, "单张文件不能超过 80 MiB。")
        require(len(h.get_all("X-Options", [])) == 1 and len(h["X-Options"]) <= 2048)
        cfg = json.loads(h["X-Options"])
        allowed = {'/preview': set(), '/begin': set(), '/finish': {'id'}, '/crop': {'rect'},
                   '/grid': {'rect', 'target', 'side'},
                   '/add': {'id', 'index', 'format', 'quality', 'lossless', 'resize', 'size', 'height', 'lock', 'bg'}}
        require(type(cfg) is dict and route in allowed and set(cfg) <= allowed[route])
        used = sum(j["total"] for j in self.jobs.values())
        require(used < 6*1024*MIB and shutil.disk_usage(self.folder).free > 1600*MIB,
                "临时空间不足，请保存结果后重启或释放磁盘空间。")
        if route == "/begin":
            require(length == 0)
            return {"id": self.create("batch")[0]}
        if route in ("/add", "/finish"):
            key = cfg.get("id")
            j = self.jobs.get(key)
            require(j and j["kind"] == "batch" and not j["done"], "批次已过期，请重新开始。")
            regular(j["folder"], True)
            j["time"] = time.monotonic()
            if route == "/finish":
                require(length == 0 and j["count"])
                result = j["folder"] / "Firefly-Batch.zip"
                with zipfile.ZipFile(result, "x") as z:
                    for src in j["items"]:
                        regular(src)
                        z.write(src, src.name)
                for src in j["items"]:
                    src.unlink()
                return self.complete(key, j, result, {})
            require(j["count"] < MAX_FILES and cfg.get("format") in FORMATS)
            idx = integer(cfg.get("index"), 1, MAX_FILES)
            require(idx > j.get("last", 0))
        require(length > 0, "图片文件为空。")
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            path = Path(tmp) / "upload"
            with path.open("wb") as out:
                while length:
                    data = handler.rfile.read(min(length, 256*1024))
                    require(data, "文件传输中断。")
                    out.write(data)
                    length -= len(data)
            im, icc, fmt, orient = decode(path)
            with im:
                if route == "/preview":
                    return preview(im, icc, fmt, orient)
                if route == "/add":
                    dest = Path(tmp) / "converted"
                    dims = convert(im, icc, cfg, dest)
                    size = dest.stat().st_size
                    require(j["total"]+size <= MAX_JOB, "批次输出超过 1800 MiB，请分批处理。")
                    item = j["folder"] / f"item-{idx:02d}.{FORMATS[cfg['format']]}"
                    require(not item.exists() and not item.is_symlink())
                    j["items"].append(dest.rename(item))
                    j.update(last=idx, count=j["count"]+1, total=j["total"]+size)
                    return {"dims": dims}
                if route == "/grid":
                    dest = Path(tmp) / "Firefly-Grid.zip"
                    meta = {"sizes": grid(im, icc, cfg, dest)}
                else:
                    x, y, w, h2 = region(im, cfg)
                    dest = Path(tmp) / "Firefly-Crop.png"
                    with im.crop((x, y, x+w, y+h2)) as part:
                        part.save(dest, "PNG", icc_profile=icc or None)
                    meta = {"dims": [w, h2]}
                key, j = self.create("single")
                result = dest.rename(j["folder"] / dest.name)
                return self.complete(key, j, result, meta)

    def complete(self, key, j, result, meta):
        size = result.stat().st_size
        name = f"{result.stem}-{key[:10]}{result.suffix}"
        j.update(result=result, name=name, done=True, total=size, time=time.monotonic())
        return dict(meta, url="/workshop/download/"+key, bytes=size, name=name)
