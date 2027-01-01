"""Create a self-contained source ZIP without collecting user files or Git metadata."""
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent
FILES = (
    'docs/editor.png', 'docs/edit-comparison.png',
    'tests/editor_browser.cjs', 'tests/draft_browser.cjs', 'tests/canvas.cjs',
    'firefly_editor.py', 'tests/test_editor.py', 'tests/live_edit.py',
    'web/editor.html', 'web/editor.css', 'web/editor.js', 'web/canvas.js',
    'docs/Public-Portable-1.3.1.md', 'docs/optimizer.png', 'docs/测试报告.md',
    'VERSION', 'LICENSE', 'README.md', 'CHANGELOG.md', '快速指南.txt', 'docs/preview.png', 'docs/快进发布清单.md',
    'Start_Firefly.cmd', 'Start_Image.cmd', 'firefly_workshop.py', 'tests/test_workshop.py',
    'web/workshop.html', 'web/workshop.js', 'web/workshop.css', 'panel.py', 'firefly_models.py', 'firefly_paths.py', 'firefly_startup.py', 'firefly_state.py',
    'Install_Translation.cmd', 'install_translation.py', 'translation_worker.py',
    'firefly_translation.py', 'tests/test_translation.py', 'tests/test_startup.py',
    'firefly_images.py', 'tests/test_images.py', 'tests/test_queue.py',
    'web/gallery.js', 'web/gallery.css', 'web/queue.js', 'web/queue.css',
    'web/optimizer.js', 'web/assistant.js', 'web/assistant.css',
    'tests/test_age.py', 'tests/test_preview.py', 'tests/optimizer.cjs',
    'tests/browser_check.py', 'tests/browser.cjs', 'tests/queue_browser.cjs', 'tests/live_compare.py', 'tests/live_batch.cjs',
    'web/app.js', 'web/index.html', 'web/style.css', 'web/lake.svg', 'web/logo.svg',
    'tests/test_models.py', 'tests/test_panel.py', 'tests/test_paths.py', 'tests/test_release.py',
    'package_release.py', '.github/workflows/test.yml', '.gitignore', '.gitattributes',
)


def build(root=ROOT, destination_dir=None):
    version = (root / 'VERSION').read_text(encoding='ascii').strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('版本号无效')
    files = {}
    for name in FILES:
        path = root / name
        if path.resolve() != path or not path.is_file():
            raise ValueError('请检查公开文件 ' + name)
        data = path.read_bytes()
        if not name.endswith('.png'):
            data = data.replace(b'\r\n', b'\n')
            if name.endswith(('.cmd', '.txt')):
                data = data.replace(b'\n', b'\r\n')
        files[name] = data
    destination = (destination_dir or root) / f'FireflyWorkbench-{version}.zip'
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            entry = zipfile.ZipInfo('FireflyWorkbench/' + name)
            entry.create_system = 0
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    return destination


if __name__ == '__main__':
    print(build())
