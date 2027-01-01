"""Public installer regressions. Only synthetic downloads on localhost, never accept licenses."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import io
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import public_build as build
import public_setup as setup
import reuse_plan
from components import CACHE, HERE
from public_models import model_files, volumes


def powershell(root, name, *args, stdin=b''):
    return subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', name, *args],
                          input=stdin, cwd=root, capture_output=True, timeout=45)


class PublicTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=CACHE, prefix='公测 ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_fixed_sources(self):
        pins = build.upstream()
        self.assertEqual([p['bytes'] for p in pins], [1970315900, 74481402, 24416126, 1247987])
        self.assertEqual([p['url'].split('/')[2] for p in pins],
                         ['github.com','argos-net.com','files.pythonhosted.org','files.pythonhosted.org'])
        self.assertTrue(all(p['url'].startswith('https://') for p in pins))
        self.assertEqual(len(model_files()), 4)
        self.assertEqual(len(volumes()), 13)
        self.assertTrue(all(0 < p['bytes'] < 2**31 for p in volumes()))

    def test_reuse_plan_has_only_locked_old_volumes(self):
        plan = reuse_plan.plan()
        self.assertEqual(plan['newModelAttachments'], [])
        self.assertEqual(plan['modelBytes'], 21_258_662_380)
        self.assertEqual(plan['models'], model_files())
        self.assertEqual([dict(p, url=reuse_plan.SOURCE+p['name']) for p in volumes()], plan['parts'])

    def test_changed_volume_blocks_reuse(self):
        from unittest.mock import patch
        changed = volumes()
        changed[0]['sha256'] = '0'*64
        with patch.object(reuse_plan, 'volumes', return_value=changed):
            self.assertRaises(ValueError, reuse_plan.plan)

    def test_no_cached_payload(self):
        for name in build.payload_names() | build.public_names():
            self.assertFalse(name.endswith(('.whl', '.7z', '.argosmodel', '.dll', '.exe', '.pyd', '.bin', '.pt')))
            self.assertNotIn('zh_en/', name)
            self.assertNotIn('runtime-', name)
        self.assertEqual(len(build.payload_names()), 52)

    def test_extra_cache_blocks_release(self):
        (self.root/'leak.whl').touch()
        with self.assertRaisesRegex(ValueError, '混入缓存'):
            build.audit(self.root, self.root/'unused')

    def test_zip_escape_and_ads(self):
        for path in ['../hidden', '/absolute', 'a/./b', 'dir//test', 'G:/out', 'a\\b', 'file:stream',
                     'foo./bar', 'con.txt', 'lpt3', 'x/.. /wrong']:
            with self.assertRaises(ValueError, msg=path):
                setup.safe_name(path)

    def test_symlink_and_windows_collision(self):
        for symlink in (True, False):
            with zipfile.ZipFile(io.BytesIO(), 'w') as z:
                z.writestr('first', b'1')
                q = zipfile.ZipInfo('second' if symlink else 'FIRST')
                if symlink:
                    q.create_system = 3
                    q.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(q, b'2')
                with self.assertRaises(ValueError):
                    list(setup.members(z))

    def test_size_and_no_overwrite(self):
        dst = self.root/'example'
        with self.assertRaises(ValueError):
            setup.copy_stream(io.BytesIO(b'1234'), dst, 3)
        with self.assertRaises(FileExistsError):
            setup.copy_stream(io.BytesIO(b'1234'), dst, 4)

    def test_join_rejects_different_digest(self):
        f = self.root/'source'
        f.write_bytes(b'1234')
        part = dict(build.pin(f), target='model')
        manifest = dict(models={'model': [4,'0'*64]}, parts=[part])
        with self.assertRaisesRegex(ValueError, '完整模型'):
            setup.models(self.root, self.root/'out', manifest, {})
        f.write_bytes(b'1235')
        with self.assertRaises(ValueError):
            setup.models(self.root, self.root/'out2', manifest, {})

    def test_runtime_digest_fails_closed(self):
        with self.assertRaisesRegex(ValueError, '运行时'):
            setup.runtime(self.root, self.root/'out')

    def prep(self):
        f = self.root/'fixture.part01'
        f.write_bytes(b'testing')
        app = self.root/build.APP
        app.write_bytes(b'dummy')
        index = self.root/build.INDEX
        build.dump(index, dict(parts=[dict(build.pin(f), url=reuse_plan.SOURCE+f.name)],
                               app=build.pin(app), notices=[], upstream=[]))
        (self.root/build.PS).write_bytes(build.installer(index))
        return f

    def test_corrupt_part_and_missing_part(self):
        f = self.prep()
        r = powershell(self.root, build.PS, '-VerifyOnly')
        self.assertEqual(r.returncode, 0, r.stderr)
        f.write_bytes(b'testinx')
        self.assertNotEqual(powershell(self.root, build.PS, '-VerifyOnly').returncode, 0)
        f.unlink()
        self.assertNotEqual(powershell(self.root, build.PS, '-VerifyOnly').returncode, 0)

    def test_read_only_old_volume_and_offline_validation(self):
        f = self.prep()
        folder = self.root/'旧版'
        folder.mkdir()
        old = f.rename(folder/f.name)
        args = (self.root, build.PS, '-VerifyOnly', '-PartsDir', str(folder))
        self.assertEqual(powershell(*args).returncode, 0)
        self.assertFalse(f.exists())
        old.write_bytes(b'corrupt')
        self.assertNotEqual(powershell(*args).returncode, 0)
        self.assertEqual(old.read_bytes(), b'corrupt')
        self.assertFalse((self.root/'.public-cache-1.3.1').exists())

    def test_reject_non_local_paths_and_unlisted_fetch(self):
        self.prep()
        for path in ('../private', r'\\server\share', str(self.root/'x'/ '..'), str(self.root)+':stream'):
            self.assertNotEqual(powershell(self.root, build.PS, '-VerifyOnly', '-PartsDir', path).returncode, 0)
        self.assertNotEqual(powershell(self.root, build.PS, '-FetchPart', 'other.part01').returncode, 0)

    def test_refused_terms_never_create_cache(self):
        self.prep()
        (self.root/'PUBLIC-NOTICE.md').write_bytes((HERE/'PUBLIC-NOTICE.md').read_bytes())
        result = powershell(self.root, build.PS, '-FetchPart', 'fixture.part01', stdin=b'NO\n')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse((self.root/'.public-cache-1.3.1').exists())

    def test_manifest_substitution(self):
        self.prep()
        p = self.root/build.INDEX
        p.write_bytes(p.read_bytes().replace(b'fixture', b'malware'))
        self.assertNotEqual(powershell(self.root, build.PS, '-VerifyOnly').returncode, 0)

    def test_app_tamper(self):
        self.prep()
        (self.root/build.APP).write_bytes(b'dummY')
        self.assertNotEqual(powershell(self.root, build.PS, '-VerifyOnly').returncode, 0)

    def test_existing_install_untouched(self):
        self.prep()
        dest = self.root/'FireflyPublic'
        dest.mkdir()
        (dest/'keep').write_bytes(b'original')
        self.assertNotEqual(powershell(self.root, build.PS).returncode, 0)
        self.assertEqual((dest/'keep').read_bytes(), b'original')
        self.assertFalse(list(self.root.glob('.public-cache*')))

    def transfer(self, scenario):
        # Exercise just the production transfer function on a disposable data fixture.
        payload = bytes(range(256))*1024
        target = self.root/'test.bin'
        partial = self.root/'test.bin.download'
        seen = []
        if scenario == 'bad-final':
            target.write_bytes(b'!'*len(payload))
        elif scenario == 'bad-prefix':
            partial.write_bytes(b'!'*713)
        elif scenario == 'complete':
            partial.write_bytes(payload)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                start = self.headers.get('Range')
                seen.append(start)
                offset = int(start[6:-1]) if start else 0
                self.send_response(206 if start else 200)
                if start:
                    self.send_header('Content-Range', f'bytes {offset}-{len(payload)-1}/{len(payload)}')
                self.send_header('Content-Length', str(len(payload)-offset))
                self.end_headers()
                if scenario == 'interrupt' and len(seen) == 1:
                    self.wfile.write(payload[:713])
                    self.close_connection = True
                else:
                    self.wfile.write(payload[offset:])

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            ps = (HERE/'public_install.ps1').read_text(encoding='utf-8')
            funcs = ps[ps.index('function Assert-LocalEntry'):ps.index('if ($root -notmatch')]
            code = ("$ErrorActionPreference='Stop'\n$Offline=$false\n$system=Join-Path $env:SystemRoot 'System32'\n"
                    +funcs.replace("'=https'", "'=http'")+
                    "Receive-PinnedFile @{name='test.bin';bytes="+str(len(payload))+";sha256='"
                    +hashlib.sha256(payload).hexdigest()+"'} $PSScriptRoot 'http://127.0.0.1:"
                    +str(server.server_port)+"/file'")
            (self.root/'fixture.ps1').write_text(code, encoding='utf-8-sig')
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                if scenario == 'interrupt':
                    r = powershell(self.root, 'fixture.ps1')
                    self.assertNotEqual(r.returncode, 0, r.stdout)
                    self.assertEqual(partial.read_bytes(), payload[:713])
                r = powershell(self.root, 'fixture.ps1')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(target.read_bytes(), payload)
                self.assertFalse(partial.exists())
                if scenario.startswith('bad'):
                    self.assertEqual(len(list(self.root.glob('*.bad-*'))), 1)
                return seen
            finally:
                server.shutdown()

    def test_connection_loss_and_resume(self):
        self.assertEqual(self.transfer('interrupt'), [None, 'bytes=713-'])

    def test_corrupt_cache_recovery(self):
        self.assertEqual(self.transfer('bad-final'), [None])

    def test_corrupt_partial_recovery(self):
        self.assertEqual(self.transfer('bad-prefix'), ['bytes=713-', None])

    def test_finished_partial_no_network(self):
        self.assertEqual(self.transfer('complete'), [])


if __name__ == '__main__':
    CACHE.mkdir(exist_ok=True)
    unittest.main(verbosity=2)
