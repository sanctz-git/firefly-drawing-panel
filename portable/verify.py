"""Check installed payload against file hashes embedded in the verified application volume."""
import hashlib
import json
from pathlib import Path
import sys


def check(root, fresh):
    index = 'FILES.json'
    files = json.loads((root/index).read_bytes())
    if fresh:
        extra = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()} - files.keys() - {index}
        if extra:
            raise ValueError('清单外文件 '+str(sorted(extra)[:5]))
    for name, (size, digest) in files.items():
        p = root/name
        if p.resolve() != p or not p.is_file() or p.stat().st_size != size:
            raise ValueError('路径或文件大小有误 '+name)
        with p.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
                raise ValueError('文件校验失败 '+name)
    print('SHA-256 OK', len(files))


if __name__ == '__main__':
    check(Path(__file__).resolve().parent, '--fresh' in sys.argv)
