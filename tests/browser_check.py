"""Optional headless Chrome test with Playwright and the isolated mock backend."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import zipfile
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tests')]
import panel
import test_panel


def main():
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.firefly-browser-') as temp:
        mock = test_panel.mock()
        panel.COMFY = mock.server_port
        panel.store = panel.Store(Path(temp))
        server = panel.ThreadingHTTPServer((panel.HOST, 0), panel.Panel)
        for service in (server, mock):
            test_panel.serve(service)
        try:
            with patch.object(panel.firefly_translation, 'environment', return_value=None):
                subprocess.run(['node', str(ROOT/'tests/browser.cjs'), str(server.server_port)],
                               env=dict(os.environ, TMP=temp, TEMP=temp), timeout=100, check=True)
            with Image.open(Path(temp)/'crop.png') as image:
                assert image.size == (576, 832)
            for name, count, size, fmt in [('grid', 9, (192, 192), 'PNG'), ('small', 1, (144, 208), 'PNG'),
                                           ('batch', 2, (576, 832), 'WEBP')]:
                with zipfile.ZipFile(Path(temp)/(name+'.zip')) as z:
                    assert len(z.namelist()) == count
                    for file in z.namelist():
                        with Image.open(io.BytesIO(z.read(file))) as image:
                            assert image.size == size and image.format == fmt
                            image.load()
            print('Gallery exports verified: grid, crop, resize, batch', flush=True)
            assert len(mock.posts) == 2
            a, b = [entry['prompt'] for entry in mock.posts]
            assert a['4'] == b['4'] and a['4']['inputs'] == dict(width=576, height=832, batch_size=1)
            assert a['5'] == b['5'] and a['5']['inputs']['steps'] == 16
            assert a['5']['inputs']['seed'] == 20261231
            assert a['2']['inputs']['text'] == 'solo, 18 Girls of age'
            assert b['2']['inputs']['text'].startswith('1girl, solo, adult woman aged 18')
            assert 'extra limbs' in b['3']['inputs']['text']
            assert not panel.store.pending
            # Give the selector two real gallery pages backed by the same mock PNG.
            store = panel.store
            latest = store.library[0]
            for i in range(11):
                job, _ = store.begin(dict(latest['p'], seed=i), f'{i+1:032x}', store.revision, panel.COMFY,
                                     keep_draft=True)
                store.finish(job, file=latest['file'])
            from live_edit import sample
            png = Path(temp)/'landscape.png'
            sample()[0].save(png)
            subprocess.run(['node', str(ROOT/'tests/editor_browser.cjs'), str(server.server_port), str(png)],
                           env=dict(os.environ, TMP=temp, TEMP=temp), timeout=90, check=True)
            assert not panel.store.pending and len(mock.posts) == 2
            subprocess.run(['node', str(ROOT/'tests/draft_browser.cjs'), str(server.server_port), str(png)],
                           env=dict(os.environ, TMP=temp, TEMP=temp), timeout=100, check=True)
            assert not store.enabled and store.editor_draft is None and not store.pending
            assert b'private draft' not in store.path.read_bytes() and len(mock.posts) == 2
            store.privacy(True, True, store.revision)
            mock.mode = 'reject_once'
            stop = threading.Event()
            worker = threading.Thread(target=panel.dispatch, args=(stop,), daemon=True)
            worker.start()
            try:
                subprocess.run(['node', str(ROOT/'tests/queue_browser.cjs'), str(server.server_port)],
                               env=dict(os.environ, TMP=temp, TEMP=temp), timeout=90, check=True)
                assert len(mock.posts) == 5
                assert mock.posts[2]['prompt'] == mock.posts[3]['prompt']
                assert not panel.store.pending and not panel.store.active
            finally:
                stop.set()
                worker.join(timeout=10)
        finally:
            for service in (server, mock):
                service.shutdown()
                service.server_close()


if __name__ == '__main__':
    main()
