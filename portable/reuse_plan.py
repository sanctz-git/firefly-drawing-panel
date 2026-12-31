"""Offline metadata check for v1.3.1. Never open, fetch, or copy a model volume."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from public_models import ROOT, model_files, pinned, volumes

BASE = ROOT/'docs/Public-Portable-1.3.0'
INDEX_SHA = '09d06e44717d5e6a00e528f1867eb450ea3b9688b4a12a83e271486527c09fb6'
FILES_SHA = 'befc076bf6d0f2a028ddc52e23a4e8c75b10da042d40d7ce07dbae6d5fc09902'
SOURCE = 'https://github.com/sanctz-git/firefly-drawing-panel/releases/download/v1.3.0/'


def plan():
    index = pinned(BASE/'Public-Portable.json', INDEX_SHA)
    assets = pinned(BASE/'attachments.json', FILES_SHA)
    by_name = {asset['name']: asset for asset in assets}
    if len(by_name) != len(assets) or by_name['Public-Portable.json']['sha256'] != INDEX_SHA:
        raise ValueError('旧版公开附件清单冲突')
    if index['version'] != '1.3.0' or index['parts'] != volumes() or index['models'] != model_files():
        raise ValueError('模型、顺序或分卷与原始锁定值不符，停止复用')
    parts = []
    for part in index['parts']:
        name = part['name']
        if by_name.get(name) != {key: part[key] for key in ('name', 'bytes', 'sha256')}:
            raise ValueError('公开附件与分卷不符 '+name)
        parts.append(dict(part, url=SOURCE+name))
    return dict(version='1.3.1', status='offline-design-only', release='v1.3.0',
                sourceManifestSHA256=INDEX_SHA, models=index['models'], parts=parts,
                modelBytes=sum(p['bytes'] for p in parts), newModelAttachments=[])


if __name__ == '__main__':
    print(json.dumps(plan(), ensure_ascii=False, indent=2))
