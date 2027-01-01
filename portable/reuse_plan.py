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
    return dict(version='1.3.1', status='pinned-release', release='v1.3.0',
                sourceManifestSHA256=INDEX_SHA, models=index['models'], parts=parts,
                modelBytes=sum(p['bytes'] for p in parts), newModelAttachments=[])


def check_release(data):
    from pack import LIGHT, LIGHT_HASH
    plan()
    expected = pinned(BASE/'attachments.json', FILES_SHA)
    expected.append(dict(name=LIGHT, bytes=1306610, sha256=LIGHT_HASH))
    assets = data['assets']
    by_name = {a['name']: a for a in assets}
    if (data['tag_name'] != 'v1.3.0' or data['draft'] or data['prerelease'] or not data['published_at']
            or len(by_name) != len(assets) or len(assets) != len(expected)):
        raise ValueError('正式发布状态或附件数量不符')
    for pin in expected:
        name = pin['name']
        item = by_name.get(name)
        if (not item or item['state'] != 'uploaded' or item['size'] != pin['bytes']
                or item['digest'] != 'sha256:'+pin['sha256'] or item['browser_download_url'] != SOURCE+name):
            raise ValueError('GitHub 附件不符 '+name)
    return dict(tag=data['tag_name'], published=data['published_at'], assets=len(assets))


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser()
    cli.add_argument('--release-json', type=Path)
    release = cli.parse_args().release_json
    result = check_release(json.loads(release.read_bytes())) if release else plan()
    print(json.dumps(result, ensure_ascii=False, indent=2))
