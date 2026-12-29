"""Isolated loopback integration tests. Never contacts a running ComfyUI."""
import json
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import sys
import struct
import threading
import unittest
import zlib
import socket
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import panel

HOST='127.0.0.1'
SIZES={'portrait':(1024,1536),'wide':(1536,960),'chibi':(1024,1024)}
def params(p='portrait'):
    w,h=SIZES[p]
    return dict(preset=p,width=w,height=h,steps=28,cfg=5.5,positive='test',negative='blur',seed=4294967295)

def chunk(tag, data):
    return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
def png(w,h,alpha):
    # Synthetic color swatch, only to test image transport and transparency.
    clear=b'\0\0\0\0' if alpha else b'\x18\x38\x52\xff'
    row=b'\0'+clear*w
    center=b'\0'+clear*(w//4)+b'\x58\xdd\xb2\xff'*(w//2)+clear*(w//4)
    raw=row*(h//4)+center*(h//2)+row*(h//4)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))
            +chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b''))
class Mock(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def answer(self,d,code=200):
        raw=d if isinstance(d,bytes) else json.dumps(d).encode()
        self.send_response(code)
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        s=self.server
        path=urlsplit(self.path).path
        s.calls.append((self.command,self.path))
        if path.startswith('/api/'):
            if s.legacy:return self.answer({},404)
            path=path[4:]
        if s.mode=='redirect':
            self.send_response(302)
            self.send_header('Location','/redirected')
            self.end_headers()
            return
        if path=='/system_stats':return self.answer({'system':{'comfyui_version':'0.50.0 (mock)'}})
        if path.startswith('/object_info/'):
            name=path.split('/')[-1]
            if s.mode=='no_node' and name=='InvertMask':return self.answer({})
            req={};opt={};output=[]
            if name=='CheckpointLoaderSimple':
                req['ckpt_name']=[['Illustrious-XL-v1.0.safetensors']]
            if name=='LoadBackgroundRemovalModel':
                req['bg_removal_name']=['COMBO',{'options':[] if s.mode=='no_cut' else ['birefnet.safetensors']}]
            if name=='RemoveBackground':
                req={'bg_removal_model':['BACKGROUND_REMOVAL',{}],'image':['IMAGE',{}]}
                opt={'resolution':['INT',{'default':1024}]}
                output=['MASK']
            return self.answer({name:{'input':{'required':req,'optional':opt},'output':output}})
        if path=='/prompt' and self.command=='POST':
            data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            s.posts.append(data)
            if s.mode=='reject':return self.answer({'error':{'message':'invalid graph'}},400)
            s.uid='mock-'+str(len(s.posts));s.polls=0
            return self.answer({'prompt_id':s.uid})
        if path=='/history/'+s.uid:
            s.polls+=1
            if s.mode=='error':return self.answer({s.uid:{'status':{'status_str':'error','messages':[
                ['execution_error',{'exception_message':'CUDA out of memory'}]]}}})
            if s.polls<3:return self.answer({})
            graph=s.posts[-1]['prompt']
            prefix=graph['7']['inputs']['filename_prefix'].split('/')[-1]
            name=prefix+'_00001_.png'
            s.name=name
            image={'type':'output','subfolder':'..' if s.mode=='unsafe' else 'Firefly','filename':name}
            return self.answer({s.uid:{'status':{'completed':True},'outputs':{'7':{'images':[image]}}}})
        if path=='/queue':
            key='queue_pending' if s.polls==1 else 'queue_running'
            return self.answer({key:[[0,'other-job'],[1,s.uid]]})
        if path=='/view':
            if parse_qs(urlsplit(self.path).query)!={'type':['output'],'filename':[s.name],'subfolder':['Firefly']}:
                return self.answer({},400)
            fields=s.posts[-1]['prompt']['4']['inputs']
            return self.answer(png(fields['width'],fields['height'],s.name.startswith('chibi')))
        return self.answer({},404)
    do_POST=do_GET

def mock(port=0):
    s=ThreadingHTTPServer((HOST,port),Mock)
    s.legacy=False;s.mode='';s.calls=[];s.posts=[];s.uid=''
    return s

def serve(server):
    threading.Thread(target=server.serve_forever,daemon=True).start()

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend=mock()
        panel.COMFY=cls.backend.server_port
        cls.front=ThreadingHTTPServer((HOST,0),panel.Panel)
        for s in [cls.backend,cls.front]: serve(s)
    @classmethod
    def tearDownClass(cls):
        for s in [cls.backend,cls.front]: s.shutdown();s.server_close()
    def setUp(self):
        self.backend.legacy=False;self.backend.mode=''
        self.backend.posts.clear();self.backend.calls.clear()
    def call(self,path,body=None,**headers):
        port=self.front.server_port
        c=http.client.HTTPConnection(HOST,port,timeout=5)
        h={'Origin':'http://127.0.0.1:'+str(port),'X-Firefly':'1','Content-Type':'application/json'}
        h.update(headers)
        c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),h)
        res=c.getresponse()
        raw=res.read()
        c.close()
        return res.status,json.loads(raw) if res.headers.get_content_type()=='application/json' else raw
    def submit(self,p='portrait'):
        code,res=self.call('/generate',params(p))
        self.assertEqual(code,200,res)
        return res
    def test_entry_and_check(self):
        for path in panel.STATIC:self.assertEqual(self.call(path)[0],200)
        self.assertEqual(self.call('/check',{})[1]['cut'],'')
        self.assertFalse(self.backend.posts)
        self.assertTrue(all(path.startswith('/api/') for method,path in self.backend.calls))
    def test_three_complete_graphs(self):
        for i,(p,(w,h)) in enumerate(SIZES.items()):
            with self.subTest(preset=p):
                ticket=self.submit(p)
                body=self.backend.posts[i]
                self.assertEqual(set(body),{'prompt','client_id'})
                g=body['prompt']
                classes='CheckpointLoaderSimple CLIPTextEncode CLIPTextEncode EmptyLatentImage KSampler VAEDecode SaveImage'
                if p=='chibi':classes+=' LoadBackgroundRemovalModel RemoveBackground InvertMask JoinImageWithAlpha'
                self.assertEqual([g[str(j+1)]['class_type'] for j in range(len(g))],classes.split())
                def inputs(k):return g[str(k)]['inputs']
                self.assertEqual(inputs(1),dict(ckpt_name='Illustrious-XL-v1.0.safetensors'))
                self.assertEqual(inputs(2),dict(clip=['1',1],text='test'))
                self.assertEqual(inputs(3),dict(clip=['1',1],text='blur'))
                self.assertEqual(inputs(4),dict(width=w,height=h,batch_size=1))
                self.assertEqual(inputs(5),dict(seed=4294967295,sampler_name='dpmpp_2m',scheduler='karras',
                    model=['1',0],positive=['2',0],negative=['3',0],latent_image=['4',0],denoise=1,steps=28,cfg=5.5))
                self.assertEqual(inputs(6),dict(samples=['5',0],vae=['1',2]))
                self.assertEqual(inputs(7),dict(images=['11' if p=='chibi' else '6',0],filename_prefix='Firefly/'+p))
                if p=='chibi':
                    self.assertEqual(inputs(8),dict(bg_removal_name='birefnet.safetensors'))
                    self.assertEqual(inputs(9),dict(bg_removal_model=['8',0],image=['6',0],resolution=1024))
                    self.assertEqual(inputs(10),dict(mask=['9',0]))
                    self.assertEqual(inputs(11),dict(image=['6',0],alpha=['10',0]))
                for expected in ['waiting','running','done']:
                    status=self.call('/status',ticket)[1]
                    self.assertEqual(status['state'],expected)
                    if expected=='waiting':self.assertEqual(status['position'],2)
                self.assertEqual(self.call('/image/'+ticket['ticket']),(200,png(w,h,p=='chibi')))
    def test_legacy(self):
        self.backend.legacy=True
        self.submit()
        self.assertEqual(len(self.backend.posts),1)
        self.assertEqual(self.backend.calls[-2:],[('POST','/api/prompt'),('POST','/prompt')])
    def test_offline(self):
        with socket.socket() as sock:
            sock.bind((HOST,0))
            panel.COMFY=sock.getsockname()[1]
            try:self.assertIn('无法连接',self.call('/check',{})[1]['error'])
            finally:panel.COMFY=self.backend.server_port
    def test_missing_model_node(self):
        for mode in ['no_cut','no_node']:
            self.backend.mode=mode
            self.assertTrue(self.call('/check',{})[1]['cut'])
            self.assertEqual(self.call('/generate',params('chibi'))[0],400)
            self.submit('wide')
    def test_errors(self):
        self.backend.mode='reject'
        self.assertIn('invalid graph',self.call('/generate',params())[1]['error'])
        self.assertEqual(len(self.backend.posts),1)
        self.backend.mode='error'
        task=self.submit()
        self.assertIn('显存不足',self.call('/status',task)[1]['error'])
    def test_validation(self):
        for bad in [dict(width=1025),dict(seed=-1),dict(seed=2**32),dict(seed=True),dict(steps=0),dict(steps=51),
                    dict(cfg=0.9),dict(cfg=13),dict(cfg=float('nan')),dict(positive=' '),dict(negative='x'*3001),
                    dict(preset='../'),dict(url='elsewhere'),dict(graph={})]:
            self.assertEqual(self.call('/generate',{**params(),**bad})[0],400,bad)
        self.assertFalse(self.backend.calls)
        for w,h in sum(panel.SIZES.values(),[]):
            self.assertEqual(self.call('/generate',dict(params(),width=w,height=h,cfg=1,steps=1,seed=0))[0],200)
    def test_security(self):
        for extra in [{'Host':'bad.test'},{'Origin':'null'},{'X-Firefly':''},{'Content-Type':'text/plain'},{'Sec-Fetch-Site':'cross-site'}]:
            self.assertEqual(self.call('/generate',params(),**extra)[0],403)
        for path in ['/../panel.py','/api/view','/image/../','/interrupt','/queue','/prompt']:
            self.assertEqual(self.call(path)[0],404)
        self.assertEqual(self.call('/folder',{'path':'bad'})[0],404)
        self.assertEqual(self.call('/status',dict(ticket='other-job'))[0],400)
        self.assertFalse(self.backend.calls)
        self.backend.mode='redirect'
        self.assertEqual(self.call('/check',{})[0],400)
        self.assertEqual(len(self.backend.calls),1)
    def test_wrong_output(self):
        self.backend.mode='unsafe'
        ticket=self.submit()
        for i in range(3):result=self.call('/status',ticket)[1]
        self.assertEqual(result['state'],'failed')
        self.assertEqual(self.call('/image/'+ticket['ticket'])[0],400)

if __name__=='__main__':unittest.main(verbosity=2)
