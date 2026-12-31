"""Re-split only the four approved checkpoint files, never a prior release directory."""
import argparse
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import INPUTS, MODELS, ROOT, checked, sha
from pack import split_model

PRIOR = ROOT/'docs/Portable-1.3.0'
INDEX = '850e81810bb4a6b9130eb812687c587cf11a3e9cf108e06083b97cb4391cf46b'
SOURCES = '7ab0fe1e0448d5cba8dc92b08e2a80d31d7f6f208d2b7b30bad50630bfc18b7d'


def pinned(path, expected):
    if sha(path) != expected:
        raise ValueError('原始清单变动 '+path.name)
    return json.loads(path.read_bytes())


def volumes():
    rows = pinned(PRIOR/'Portable.json', INDEX)['parts']
    models = {'ComfyUI/models/'+sub+'/'+name for name, sub in MODELS.items()}
    parts = [p for p in rows if p['target'] in models]
    if len(parts) != 13 or {p['target'] for p in parts} != models:
        raise ValueError('模型分卷数量或目录不符')
    return parts


def model_files():
    parts = volumes()
    return {p['target']: [sum(i['bytes'] for i in parts if i['target'] == p['target']),
                          INPUTS[Path(p['target']).name][0]] for p in parts}


def build(out, models):
    if out.drive.upper() == 'C:' or shutil.disk_usage(out.parent).free < 22*1024**3:
        raise ValueError('生成模型卷需要非 C 盘 22 GiB 空间')
    out.mkdir()
    for name, sub in MODELS.items():
        path = checked(name, models/sub/name)
        dest = 'ComfyUI/models/'+sub+'/'+name
        if split_model(out, path, dest) != [p for p in volumes() if p['target'] == dest]:
            raise ValueError('分卷与已核验版本不符 '+name)
        print(name, 'OK', flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('out', type=lambda p: Path(p).resolve())
    cli.add_argument('models', type=lambda p: Path(p).resolve())
    build(**vars(cli.parse_args()))
