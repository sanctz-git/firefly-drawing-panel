"""Run with: python -B tests/test_workshop.py -v"""
import hashlib
import http.client
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import panel
import firefly_workshop as ws

if not ws.VERSION:
    raise unittest.SkipTest("Pillow 10+ not available")

from PIL import Image, ImageCms, ImageChops, ImageOps, PngImagePlugin

ICC = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def pattern(w, h):
    return Image.frombytes("RGBA", (w, h), bytes(
        v for y in range(h) for x in range(w)
        for v in (x % 256, y % 256, (x*17+y*23) % 256, (x*3+y*4) % 256)))


def blob(im, fmt="PNG", **opts):
    stream = io.BytesIO()
    im.save(stream, fmt, **opts)
    return stream.getvalue()


def open_blob(data):
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def assemble(parts):
    out = Image.new(parts[0].mode, (sum(p.width for p in parts[:3]), sum(p.height for p in parts[::3])))
    y = 0
    for row in range(3):
        x = 0
        for col in range(3):
            piece = parts[3*row+col]
            out.paste(piece, (x, y))
            x += piece.width
        y += piece.height
    return out


class TestWorkshop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(dir=ROOT, prefix=".firefly-images-")
        panel.store = panel.Store(cls.temp.name)
        cls.service = panel.ThreadingHTTPServer(("127.0.0.1", 0), panel.Panel)
        cls.service.origin = "http://127.0.0.1:" + str(cls.service.server_port)
        cls.thread = threading.Thread(target=cls.service.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.service.shutdown()
        cls.thread.join()
        cls.service.server_close()
        cls.service.server_close()
        cls.temp.cleanup()

    def call(self, path, payload=b"", cfg=None, changes=None, status=200, method="POST"):
        conn = http.client.HTTPConnection("127.0.0.1", self.service.server_port, timeout=180)
        headers = {"Origin": self.service.origin, "X-Firefly": "1", "X-Revision": str(panel.store.revision),
                   "Content-Type": "application/octet-stream", "X-Options": json.dumps(cfg or {})}
        for k,v in (changes or {}).items():
            if v is None:
                headers.pop(k)
            else:
                headers[k] = v
        conn.request(method, path if method=="GET" else "/workshop"+path, payload, headers)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        self.assertEqual(res.status, status, data[:300])
        return data if method == "GET" else json.loads(data)

    def download(self, meta):
        data = self.call(meta["url"], method="GET")
        self.assertEqual(len(data), meta["bytes"])
        return data

    def test_native_rejoin(self):
        for side in (3, 4, 5, 97, 1001, 1002, 1003):
            with self.subTest(side=side):
                im = pattern(side+9,side+11)
                data = blob(im, icc_profile=ICC)
                result = self.call("/grid",data,dict(rect=[3,5,side,side],target="native"))
                with zipfile.ZipFile(io.BytesIO(self.download(result))) as z:
                    self.assertEqual(z.namelist(),[f"{n:02d}.png" for n in range(1,10)])
                    parts=[open_blob(z.read(f)) for f in z.namelist()]
                    self.assertTrue(all(part.info["icc_profile"] == ICC for part in parts))
                    self.assertEqual(assemble(parts).tobytes(),im.crop((3,5,3+side,5+side)).tobytes())
                    for i,part in enumerate(parts):
                        self.assertEqual(part.width,(i%3+1)*side//3-(i%3)*side//3)
                        self.assertEqual(part.height,(i//3+1)*side//3-(i//3)*side//3)

    def test_lanczos_alignment(self):
        for side,n in ((110, 86), (555, 37), (189, 63), (68, 1), (1024, 388)):
            im=pattern(side+15,side+10).convert("RGB")
            tiles=[ws.tile(im,4,5,side,i//3,i%3,n) for i in range(9)]
            full=im.crop((4,5,side+4,side+5)).resize((3*n,3*n),Image.Resampling.LANCZOS)
            diff=ImageChops.difference(assemble(tiles),full)
            err=max(v for _,v in diff.getextrema())
            print("Lanczos",side,n,"max channel error",err)
            # Fractional Pillow boxes use float32, then each separable pass
            # rounds to 8 bits. Test both the full field and the joins.
            self.assertLessEqual(err,2)
            for channel in diff.split():
                self.assertLess(sum(i*c for i,c in enumerate(channel.histogram()))/(9*n*n),.01)
            for s in (n,2*n):
                for strip in ((s-1,0,s+1,3*n),(0,s-1,3*n,s+1)):
                    self.assertLessEqual(max(v for _,v in diff.crop(strip).getextrema()),1)

    def test_real_large_zip(self):
        data=blob(Image.new("RGBA",(203,180),(65,109,170,128)),icc_profile=ICC)
        for kind,n in (("10",3163),("12",3465),("custom",791)):
            req=dict(rect=[3,1,178,178],target=kind,side=n)
            result=self.call("/grid",data,req)
            with zipfile.ZipFile(io.BytesIO(self.download(result))) as z:
                self.assertEqual(len(z.namelist()),9)
                for name in z.namelist():
                    part=open_blob(z.read(name))
                    self.assertEqual(part.size,(n,n))
                    self.assertEqual(part.getchannel("A").getextrema(), (128,128))
                    self.assertEqual(part.info["icc_profile"], ICC)
                    self.assertTrue(all(abs(a-b)<=2 for a,b in zip(part.getpixel((n-1,n-1)),(65,109,170,128))))
                    part.close()
            print("Verified 9 ×",n,n,n*n)

    def test_orientation_and_private_metadata(self):
        for fmt in ("JPEG","PNG","WEBP"):
            for orientation in range(1,9):
                exif=Image.Exif()
                exif[274]=orientation
                exif[270]="Do not retain"
                img=pattern(95,53).convert("RGB")
                data=blob(img,fmt,exif=exif.tobytes(),icc_profile=ICC)
                src=Path(self.temp.name)/"source.img"
                src.write_bytes(data)
                expected=ImageOps.exif_transpose(open_blob(data))
                meta=self.call("/preview",src.read_bytes())
                self.assertEqual((meta["w"],meta["h"]),expected.size)
                r=self.call("/crop",src.read_bytes(),dict(rect=[1,2,50,42]))
                out=open_blob(self.download(r))
                self.assertEqual(out.tobytes(),expected.crop((1,2,51,44)).tobytes())
                self.assertFalse(out.getexif())
                self.assertEqual(out.info["icc_profile"],ICC)
                self.assertEqual(hashlib.sha256(src.read_bytes()).digest(),hashlib.sha256(data).digest())

    def test_batch(self):
        key=self.call("/begin")["id"]
        img=pattern(121,79)
        pnginfo=PngImagePlugin.PngInfo()
        pnginfo.add_text("private","hidden")
        rgba=blob(img,icc_profile=ICC,pnginfo=pnginfo)
        jpeg=blob(img.convert("RGB"),"JPEG",icc_profile=ICC)
        webp=blob(img,"WEBP",lossless=True,icc_profile=ICC,exact=True)
        opt=dict(id=key,quality=98,resize="keep",lossless=True)
        def add(i,data,fmt,status=200,**params):
            return self.call("/add",data,dict(opt,index=i,format=fmt,**params),status=status)
        add(1,rgba,"JPEG",400)
        add(1,rgba,"PNG")
        add(2,b"bad bytes","PNG",400)
        add(3,webp,"WEBP")
        opt.update(resize="long",size=61)
        add(4,jpeg,"PNG")
        add(5,blob(Image.new("RGBA",(100,90),(1,2,3,0)),icc_profile=ICC),"JPEG",bg="#22cccc")
        opt.update(resize="box",lock=True,size=50,height=20)
        add(6,rgba,"WEBP")
        opt.update(lock=False)
        add(7,rgba,"PNG")
        info=self.call("/finish",cfg={"id":key})
        with zipfile.ZipFile(io.BytesIO(self.download(info))) as z:
            self.assertEqual(z.namelist(), ["item-01.png","item-03.webp","item-04.png","item-05.jpg","item-06.webp","item-07.png"])
            out=[open_blob(z.read(name)) for name in z.namelist()]
            self.assertEqual([o.size for o in out],[(121,79),(121,79),(61,40),(61,55),(31,20),(50,20)])
            self.assertEqual(out[0].tobytes(),img.tobytes())
            self.assertNotIn("private",out[0].info)
            self.assertEqual(out[1].tobytes(),open_blob(webp).tobytes())
            self.assertTrue(all(o.info["icc_profile"]==ICC for o in out))
            self.assertTrue(all(abs(a-b)<=2 for a,b in zip(out[3].getpixel((1,1)),(34,204,204))))

    def test_revision_and_expiry(self):
        self.call('/begin', changes={'X-Revision':'-1'}, status=409)
        self.call('/begin', cfg={'path':'../private'}, status=400)
        self.call('/preview', blob(pattern(5, 5)), {'url':'file:///secret'}, status=400)
        cfg = dict(rect=[0, 0, 5, 5])
        result = self.call('/crop', blob(pattern(5, 5)), cfg)
        service = self.service.work
        service.jobs[result['url'].split('/')[-1]]['time'] -= 3601
        service.last_gc = 0
        service.collect()
        self.call(result['url'], method='GET', status=404)

    def test_rejected_small_uploads_return_http_errors(self):
        payload = b'x' * 32768
        for _ in range(12):
            self.call('/preview', payload, {'url': 'file:///secret'}, status=400)
            self.call('/preview', payload, changes={'X-Revision': '-1'}, status=409)

    def test_batch_rejects_replay_and_wrong_names(self):
        key = self.call('/begin')['id']
        cfg = dict(id=key, index=1, format='PNG', resize='keep')
        data = blob(pattern(13,12))
        self.call('/add', data, dict(cfg, index=31), status=400)
        self.call('/add', data, dict(cfg, format='../test'), status=400)
        self.call('/add', data, cfg)
        self.call('/add', data, cfg, status=400)
        self.call('/finish', cfg=dict(id=key))
        self.call('/finish', cfg=dict(id=key), status=400)

    def test_invalid(self):
        for header in ({"Origin":"http://localhost:8000"},{"Origin":None},{"Host":"untrusted"},{"X-Firefly":None},{"Sec-Fetch-Site":"cross-site"}):
            self.call("/begin",changes=header,status=403)
        for path in ("/workshop.py","/../Start.cmd","/download/abc","/fetch?url=ignore"):
            self.call(path,method="GET",status=404)
        self.call("/preview",changes={"Content-Length":str(81*1024**2)},status=400)
        self.call("/preview",blob(Image.new("I;16",(5,5))),status=400)
        self.call("/preview",blob(Image.new("CMYK",(5,5)),"JPEG"),status=400)
        for rect in ([-1,0,3,3],[0,0,4,3],[0,0,2,2],[1,1,5,5]):
            self.call("/grid",blob(pattern(5,5)),dict(rect=rect,target="native"),status=400)
        self.call("/grid",blob(pattern(5,5)),dict(rect=[0,0,5,5],target="custom",side=5001),status=400)
        self.assertEqual(ws.fitted(101,206,dict(resize="width",size=51)),(51,104))
        self.assertEqual(ws.fitted(101,206,dict(resize="height",size=103)),(51,103))


if __name__ == "__main__":
    unittest.main()
