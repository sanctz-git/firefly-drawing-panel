"""Read only ticketed Firefly PNGs via ComfyUI. Thumbnails never go to disk."""
import io
from pathlib import Path
import re
import stat
import struct
import threading
from urllib.parse import urlencode
import zlib

from firefly_models import MAX_PIXELS, MAX_SIDE, MIN_SIDE, Problem
from firefly_paths import _local_drive

try:
    from PIL import Image  # Optional native resize if already provided by the interpreter.
except (ImportError, OSError):
    Image = None


_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_LIMIT = 32 * 1024 * 1024
_EDGE = 240
_SLOTS = threading.BoundedSemaphore(2)
_BAD_PATH = '作品路径无效或包含链接，请核对本机输出目录。'
_BAD_PNG = '图片损坏、格式不支持或尺寸与记录不符，请在输出目录中核对原图。'


def _inspect(folder, name=None):
    """Check each local component without following symlinks or Windows junctions."""
    if not isinstance(folder, (str, Path)):
        raise Problem(_BAD_PATH)
    base = Path(folder)
    if (not base.is_absolute() or base.name != 'Firefly' or '..' in base.parts
            or not _local_drive(base.drive) or ':' in str(base)[len(base.drive):]):
        raise Problem(_BAD_PATH)
    path = Path(base.anchor)
    try:
        for part in base.parts[1:] + ((name,) if name else ()):
            path /= part
            info = path.lstat()
            if (stat.S_ISLNK(info.st_mode) or
                    getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise Problem(_BAD_PATH)
            if name and path.parent == base:
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise Problem(_BAD_PATH)
                return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
            if not stat.S_ISDIR(info.st_mode):
                raise Problem(_BAD_PATH)
    except FileNotFoundError:
        return None  # Only the server may know its output location.
    except (ValueError, OSError) as exc:
        raise Problem(_BAD_PATH) from exc
    return base


def check_folder(folder):
    base = _inspect(folder)
    if not base:
        raise Problem('未找到输出目录，首次生成作品后再试。')
    return base


def _unpack(data, width, height, minimum=MIN_SIDE):
    """Validate the non-interlaced 8-bit RGB/RGBA format emitted by SaveImage."""
    if (not isinstance(data, bytes) or len(data) > _LIMIT or not data.startswith(_SIGNATURE)
            or any(type(n) is not int or not minimum <= n <= MAX_SIDE for n in (width, height))
            or width * height > MAX_PIXELS):
        raise ValueError
    buf = memoryview(data)
    pos = len(_SIGNATURE)
    chunks = []
    ended = False
    for index in range(4096):
        size, kind = struct.unpack_from('>I4s', data, pos)
        end = pos + 8 + size
        if (end + 4 > len(data) or not re.fullmatch(b'[A-Za-z]{4}', kind)
                or zlib.crc32(buf[pos+4:end]) != struct.unpack_from('>I', data, end)[0]):
            raise ValueError
        part = buf[pos+8:end]
        pos = end + 4
        if index == 0:
            if kind != b'IHDR':
                raise ValueError
            w, h, bits, mode, compression, method, interlace = struct.unpack('>IIBBBBB', part)
            if ((w, h, bits) != (width, height, 8) or mode not in (2, 6)
                    or compression or method or interlace):
                raise ValueError
        elif kind == b'IDAT':
            if ended:
                raise ValueError
            chunks.append(part)
        elif kind == b'IEND':
            if not chunks or size or pos != len(data):
                raise ValueError
            break
        else:
            # Preserve ancillary metadata only in the original. No APNG or unknown critical chunks.
            if kind[0] < 97 or kind in (b'acTL', b'fcTL', b'fdAT', b'tRNS'):
                raise ValueError
            ended = bool(chunks)
    else:
        raise ValueError
    channels = 3 if mode == 2 else 4
    stride = width * channels + 1
    expected = height * stride
    stream = zlib.decompressobj()
    pixels = stream.decompress(b''.join(chunks), expected + 1)
    if (not stream.eof or stream.unused_data or len(pixels) != expected or max(pixels[::stride]) > 4):
        raise ValueError
    return pixels, channels, chunks


def _chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def _png(width, height, channels, compressed):
    header = struct.pack('>IIBBBBB', width, height, 8, 2 if channels == 3 else 6, 0, 0, 0)
    return _SIGNATURE + _chunk(b'IHDR', header) + _chunk(b'IDAT', compressed) + _chunk(b'IEND', b'')


def _restore(row, prev, step, method):
    """Reverse the PNG row filters in place. Paeth ties prefer left, then up."""
    if method == 1:
        for i in range(step, len(row)):
            row[i] = (row[i] + row[i-step]) & 255
    elif method == 2:
        for i, up in enumerate(prev):
            row[i] = (row[i] + up) & 255
    elif method == 3:
        for i, up in enumerate(prev):
            left = row[i-step] if i >= step else 0
            row[i] = (row[i] + ((left + up) >> 1)) & 255
    elif method == 4:
        for i, up in enumerate(prev):
            left = row[i-step] if i >= step else 0
            corner = prev[i-step] if i >= step else 0
            a, b = abs(up - corner), abs(left - corner)
            c = abs(left + up - 2 * corner)
            predictor = left if a <= b and a <= c else up if b <= c else corner
            row[i] = (row[i] + predictor) & 255


def _thumbnail(width, height, pixels, channels, chunks):
    scale = min(1, _EDGE / max(width, height))
    w, h = round(width * scale), round(height * scale)
    if Image is not None:
        # Do not pass arbitrary textual metadata or color profiles to an external decoder.
        clean = _png(width, height, channels, b''.join(chunks))
        with Image.open(io.BytesIO(clean), formats=['PNG']) as source:
            out = io.BytesIO()
            source.resize((w, h), resample=getattr(Image, 'Resampling', Image).BILINEAR).save(out, format='PNG', compress_level=3)
            return out.getvalue()
    # Standard-library fallback. Only keep the previous row and the chosen samples.
    stride = width * channels + 1
    columns = [int((x + .5) * width / w) * channels for x in range(w)]
    rows = {int((y + .5) * height / h) for y in range(h)}
    result = bytearray()
    prev = bytearray(stride - 1)
    for y in range(height):
        pos = y * stride
        row = bytearray(pixels[pos+1:pos+stride])
        _restore(row, prev, channels, pixels[pos])
        if y in rows:
            result.append(0)
            for col in columns:
                result.extend(row[col:col+channels])
        prev = row
    return _png(w, h, channels, zlib.compress(result, 3))


def image(item, fetch, folder, thumbnail=False):
    """The caller has already checked the ticket and service port. Never accept a browser path."""
    p, name = item.get('p'), item.get('file')
    from firefly_state import output_file
    if (not isinstance(p, dict) or p.get('preset') not in ('portrait', 'wide', 'chibi', 'edit')
            or not output_file(p, name) or (p['preset'] == 'edit' and name != 'edit_'+item['ticket']+'.png')):
        raise Problem('作品文件名与任务不符。')
    width, height = p.get('width'), p.get('height')
    query = urlencode({'filename': name, 'subfolder': 'Firefly', 'type': 'output'})
    with _SLOTS:
        before = _inspect(folder, name) if folder else None
        if fetch is None:
            # Offline access uses the same ticket, filename and directory checks.
            # No path or output root comes from the browser.
            if not before or before[2] > _LIMIT:
                raise Problem('无法定位本地作品，请确认输出目录或启动 ComfyUI。')
            with (Path(folder) / name).open('rb') as stream:
                data = stream.read(_LIMIT + 1)
        else:
            data = fetch('/view?' + query, png=True)
        if folder and _inspect(folder, name) != before:
            raise Problem('文件正在更改，请稍后重新打开。')
        try:
            decoded = _unpack(data, width, height, 64 if p['preset'] == 'edit' else MIN_SIDE)
            return _thumbnail(width, height, *decoded) if thumbnail else data
        except (ValueError, struct.error, zlib.error, OSError) as exc:
            raise Problem(_BAD_PNG) from exc
