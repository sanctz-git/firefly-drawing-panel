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
import secrets
import tempfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import panel
from firefly_models import CHECKPOINT, BIREF, SIZES as CANVAS

HOST='127.0.0.1'
SIZES={'portrait':(1024,1536),'wide':(1536,960),'chibi':(1024,1024)}
def params(p='portrait'):
    w,h=SIZES[p]
    return dict(checkpoint=CHECKPOINT,background=BIREF,auto=False,preset=p,width=w,height=h,steps=28,cfg=5.5,positive='test',negative='blur',seed=4294967295)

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
            specs={
                'CLIPTextEncode': ('CONDITIONING',dict(clip='CLIP',text='STRING')),
                'EmptyLatentImage': ('LATENT',dict(width='INT',height='INT',batch_size='INT')),
                'KSampler': ('LATENT',dict(seed='INT',cfg='FLOAT',steps='INT',model='MODEL',
                    positive='CONDITIONING',negative='CONDITIONING',latent_image='LATENT',denoise='FLOAT',
                    sampler_name=['dpmpp_2m'],scheduler=['karras'])),
                'VAEDecode': ('IMAGE',dict(samples='LATENT',vae='VAE')),
                'SaveImage': ('',dict(images='IMAGE',filename_prefix='STRING')),
                'InvertMask': ('MASK',dict(mask='MASK')),
                'JoinImageWithAlpha': ('IMAGE',dict(image='IMAGE',alpha='MASK')),
            }
            outputs,fields=specs.get(name,('',{}))
            req={k:[v] for k,v in fields.items()}
            opt={};output=outputs.split()
            if name=='CheckpointLoaderSimple':
                output=['MODEL','CLIP','VAE']
                req['ckpt_name']=[['Illustrious-XL-v1.0.safetensors']]
            if name=='LoadBackgroundRemovalModel':
                output=['BACKGROUND_REMOVAL']
                req['bg_removal_name']=['COMBO',{'options':[] if s.mode=='no_cut' else ['birefnet.safetensors']}]
            if name=='RemoveBackground':
                req={'bg_removal_model':['BACKGROUND_REMOVAL',{}],'image':['IMAGE',{}]}
                opt={'resolution':['INT',{'default':1024}]}
                output=['MASK']
            return self.answer({name:{'input':{'required':req,'optional':opt},'output':output}})
        if path=='/prompt' and self.command=='POST':
            data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            s.posts.append(data)
            if s.mode=='missing_prompt':return self.answer({},404)
            if s.mode in ('reject','reject_once'):
                if s.mode=='reject_once':s.mode=''
                return self.answer({'error':{'message':'invalid graph'}},400)
            s.uid='mock-'+str(len(s.posts));s.polls=0
            if s.mode in ('lost','malformed','server_error','untracked'):
                s.uid=data['prompt_id']
                if s.mode=='lost':
                    self.close_connection=True
                    return
                if s.mode=='malformed':return self.answer(b'invalid')
                if s.mode=='untracked':
                    s.uid='unrelated'
                    return self.answer({})
                return self.answer({},500)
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
        cls.front=panel.ThreadingHTTPServer((HOST,0),panel.Panel)
        for s in [cls.backend,cls.front]: serve(s)
    @classmethod
    def tearDownClass(cls):
        for s in [cls.backend,cls.front]: s.shutdown();s.server_close()
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='.firefly-test-',dir=panel.HERE)
        self.addCleanup(tmp.cleanup)
        self.directory=Path(tmp.name)
        panel.store=panel.Store(self.directory)
        self.backend.legacy=False;self.backend.mode=''
        self.backend.posts.clear();self.backend.calls.clear()
    def call(self,path,body=None,**headers):
        if path=='/generate' and isinstance(body,dict) and 'preset' in body:
            body=self.request(body)
        port=self.front.server_port
        c=http.client.HTTPConnection(HOST,port,timeout=5)
        h={'Origin':'http://127.0.0.1:'+str(port),'X-Firefly':'1','Content-Type':'application/json'}
        h.update(headers)
        c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body),h)
        res=c.getresponse()
        raw=res.read()
        c.close()
        return res.status,json.loads(raw) if res.headers.get_content_type()=='application/json' else raw
    def request(self,p):
        return {'p':p,'request_id':secrets.token_hex(16),'revision':panel.store.revision}
    def complete(self,ticket):
        for _ in range(3):result=self.call('/status',ticket)[1]
        self.assertEqual(result['state'],'done',result)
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
                self.assertEqual(set(body),{'prompt','client_id','prompt_id'})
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
    def test_only_editor_admits_exact_same_origin_frames(self):
        for route in ('/', '/editor.html', '/workshop.html', '/app.js'):
            with self.subTest(route=route):
                conn = http.client.HTTPConnection(HOST, self.front.server_port, timeout=5)
                try:
                    conn.request('GET', route)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    ancestors = "'self'" if route == '/editor.html' else "'none'"
                    self.assertIn('frame-ancestors '+ancestors+';', response.getheader('Content-Security-Policy'))
                    response.read()
                finally:
                    conn.close()
        self.assertEqual(self.call('/editor.html', **{'Sec-Fetch-Site': 'cross-site'})[0], 403)
        self.assertEqual(self.call('/editor.html', Origin='http://127.0.0.1:1')[0], 403)

    def test_legacy(self):
        self.backend.legacy=True
        self.submit()
        self.assertEqual(len(self.backend.posts),1)
        self.assertEqual([c for c in self.backend.calls if c[0]=='POST'],[('POST','/prompt')])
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
            self.complete(self.submit('wide'))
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
        for w,h in sum(CANVAS.values(),[]):
            code,ticket=self.call('/generate',dict(params(),width=w,height=h,cfg=1,steps=1,seed=0))
            self.assertEqual(code,200)
            self.complete(ticket)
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

    def test_idempotent_concurrent_submit(self):
        body=self.request(params())
        with ThreadPoolExecutor(max_workers=4) as workers:
            replies=list(workers.map(lambda _: self.call('/generate',body),range(4)))
        code,ticket=replies[0]
        self.assertEqual(code,200)
        self.assertTrue(all(item==replies[0] for item in replies))
        self.assertEqual(self.call('/generate',params())[0],409)
        self.assertEqual(self.call('/generate',dict(body,p=params('wide')))[0],409)
        self.assertEqual(self.call('/forget',ticket)[0],409)
        self.complete(ticket)
        self.assertEqual(self.call('/generate',body),(200,ticket))
        self.assertEqual(len(self.backend.posts),1)

    def test_reload_and_restart(self):
        ticket=self.submit()
        for expected in ['waiting','running','done']:
            panel.store=panel.Store(self.directory)
            state=self.call('/state',{})[1]
            self.assertEqual(state['active']['ticket'],ticket['ticket'])
            self.assertNotIn('uid',state['active'])
            self.assertEqual(self.call('/status',ticket)[1]['state'],expected)
        panel.store=panel.Store(self.directory)
        state=self.call('/state',{})[1]
        self.assertIsNone(state['active'])
        self.assertEqual(state['history'][0]['p'],params())
        self.assertEqual(self.call('/image/'+ticket['ticket'])[0],200)
        self.assertEqual(self.call('/status',ticket)[1]['state'],'done')
        self.assertEqual(len(self.backend.posts),1)

    def test_unacknowledged_request_never_replayed(self):
        for i,mode in enumerate(('lost','server_error','malformed'),1):
            self.backend.mode=mode
            body=self.request(params())
            code,ticket=self.call('/generate',body)
            self.assertEqual(code,200)
            self.assertEqual(self.call('/state',{})[1]['active']['state'],'uncertain')
            self.assertEqual(self.call('/generate',body),(code,ticket))
            self.assertEqual(self.call('/generate',params())[0],409)
            self.complete(ticket)
            self.assertEqual(len(self.backend.posts),i)

    def test_unknown_job_only_forget_locally(self):
        self.backend.mode='untracked'
        body=self.request(params())
        ticket=self.call('/generate',body)[1]
        self.assertEqual(self.call('/status',ticket)[1]['state'],'uncertain')
        self.assertEqual(self.call('/forget',dict(ticket='0'*32))[0],400)
        self.assertIsNone(self.call('/forget',ticket)[1]['active'])
        self.assertEqual(self.call('/generate',body)[0],409)
        self.assertEqual([p for m,p in self.backend.calls if m=='POST'],['/api/prompt'])

    def test_service_change_and_task_timeout(self):
        ticket=self.submit()
        panel.store.active['port']=1
        self.backend.calls.clear()
        self.assertEqual(self.call('/status',ticket)[1]['state'],'uncertain')
        self.assertFalse(self.backend.calls)
        panel.store.active['port']=panel.COMFY
        panel.store.active['start']-=3601
        self.assertEqual(self.call('/status',ticket)[1]['state'],'uncertain')
        self.assertEqual(self.call('/forget',ticket)[0],200)

    def test_translation_route_and_edited_workflow(self):
        info=self.call('/state',{})[1]
        self.assertEqual(info['sizes'],json.loads(json.dumps(CANVAS)))
        self.assertEqual(info['sizeLimits'],dict(min=384,max=2048,step=64,warn=1572864,pixels=3145728))
        self.assertIn('ready',info['translation'])
        raw=dict(positive='a cat, 晴天',negative='模糊')
        self.assertEqual(self.call('/translate',raw,Origin='null')[0],403)
        self.assertEqual(self.call('/translate',dict(raw,url='other'))[0],404)
        with patch('firefly_translation.infer',return_value=['fine weather','blur']):
            code,english=self.call('/translate',raw)
        self.assertEqual((code,english['positive']),(200,'a cat, fine weather'))
        self.assertFalse(self.backend.calls)
        english['positive']='a cat, (bright sunny sky:1.15), <lora:test:0.7>'
        english['negative']='  low quality, (motion blur:0.8)  '
        data=dict(params(),**raw,translate=True,translated=english,custom=True,width=832,height=1216)
        self.assertEqual(self.call('/draft',dict(p=data,revision=panel.store.revision))[0],200)
        panel.store=panel.Store(self.directory)
        self.assertEqual(panel.store.draft,data)
        with patch('firefly_translation.infer',side_effect=AssertionError):
            code,ticket=self.call('/generate',panel.store.draft)
        self.assertEqual(code,200,ticket)
        workflow=self.backend.posts[-1]['prompt']
        self.assertEqual(workflow['2']['inputs']['text'],english['positive'])
        self.assertEqual(workflow['3']['inputs']['text'],english['negative'])
        self.assertNotIn('晴天',str(workflow))
        self.assertNotIn('模糊',str(workflow))
        self.assertEqual(workflow['4']['inputs']['width'],832)
        panel.store=panel.Store(self.directory)
        self.assertEqual(panel.store.active['p'],data)
        self.complete(ticket)
        panel.store=panel.Store(self.directory)
        self.assertEqual(panel.store.history[0]['p'],data)
        self.complete(self.call('/generate',panel.store.history[0]['p'])[1])
        self.assertEqual(self.backend.posts[-1]['prompt'],workflow)
        panel.store.privacy(False,True,panel.store.revision)
        self.assertNotIn('sunny',panel.store.path.read_text())
        self.assertNotIn('晴天',panel.store.path.read_text())

    def test_old_history_and_new_limits(self):
        old=dict(params('wide'),width=1280,height=800,positive='旧提示词')
        # Hand-written v1.1.0 disk format, independent of the new writer.
        record=dict(p=old,ticket='a'*32,request_id='b'*32,file='wide_00001_.png',
                    port=panel.COMFY,time=1700000000)
        panel.store.path.write_text(json.dumps(dict(schema=1,enabled=True,draft=old,active=None,
                                                    history=[record],used=['b'*32])),encoding='utf-8')
        panel.store=panel.Store(self.directory)
        self.assertEqual(panel.store.history[0]['p'],old)
        self.assertEqual(panel.store.draft,old)
        self.complete(self.call('/generate',panel.store.history[0]['p'])[1])
        self.assertEqual(self.backend.posts[0]['prompt']['2']['inputs']['text'],'旧提示词')
        for p in [dict(old,custom=True),dict(old,translate=True),dict(old,width=2048,height=2048)]:
            self.assertEqual(self.call('/generate',p)[0],400)
        self.assertEqual(len(self.backend.posts),1)

    def test_failed_translation_no_fallback_or_submission(self):
        src=dict(positive='watercolor',negative='模糊')
        with patch('firefly_translation.infer',side_effect=panel.Problem('离线翻译超时')):
            self.assertEqual(self.call('/translate',src),(400,{'error':'离线翻译超时'}))
        p=dict(params(),**src,translate=True,translated=None)
        self.assertEqual(self.call('/draft',dict(p=p,revision=panel.store.revision))[0],200)
        self.assertEqual(self.call('/generate',p)[0],400)
        self.assertFalse(self.backend.calls)
        self.complete(self.call('/generate',dict(p,translate=False))[1])
        self.assertEqual(self.backend.posts[-1]['prompt']['3']['inputs']['text'],'模糊')

    def test_private_mode_and_stale_tabs(self):
        rev=panel.store.revision
        draft={'p':dict(params(),positive='我的草稿',negative='隐私'), 'revision':rev}
        self.assertEqual(self.call('/draft',draft)[1]['draft'],draft['p'])
        self.assertEqual(panel.Store(self.directory).draft,draft['p'])
        ticket=self.submit()
        change=dict(enabled=False,clear=True,revision=rev)
        self.assertEqual(self.call('/privacy',change)[0],409)
        self.complete(ticket)
        state=self.call('/privacy',change)[1]
        self.assertFalse(state['enabled'])
        self.assertEqual(state['history'],[])
        self.assertEqual(self.call('/draft',draft)[0],409)
        self.assertEqual(self.call('/image/'+ticket['ticket'])[0],400)
        ticket=self.submit('chibi')
        self.assertIsNotNone(self.call('/state',{})[1]['active'])
        self.complete(ticket)
        self.assertEqual(len(self.call('/state',{})[1]['history']),1)
        self.assertEqual(json.loads(panel.store.path.read_bytes()),{'enabled':False,'schema':1})
        panel.store=panel.Store(self.directory)
        self.assertFalse(panel.store.enabled)
        self.assertFalse(panel.store.history)
        self.assertIsNone(panel.store.draft)

    def test_corrupt_or_unknown_state_never_overwritten(self):
        self.assertIsNone(panel.store.draft)
        self.assertFalse(panel.store.path.exists())
        ticket=self.submit()
        self.complete(ticket)
        good=json.loads(panel.store.path.read_bytes())
        good['history'][0]['file']='../outside.png'
        for raw in (b'{', b'{"schema":99}', json.dumps(good).encode(), b'\0'*2000001):
            panel.store.path.write_bytes(raw)
            panel.store=panel.Store(self.directory)
            self.assertTrue(panel.store.warning)
            self.assertFalse(panel.store.enabled)
            self.assertFalse(panel.store.history)
            panel.store.edit(params(),panel.store.revision)
            self.assertEqual(panel.store.path.read_bytes(),raw)
        state=panel.store.privacy(True,True,panel.store.revision)
        self.assertFalse(state['warning'])
        self.assertTrue(panel.Store(self.directory).enabled)

    def test_history_limit_and_clear(self):
        for i in range(13):
            item,_=panel.store.begin(dict(params(),seed=i),secrets.token_hex(16),
                                     panel.store.revision,panel.COMFY)
            panel.store.finish(item,file='portrait_%05d_.png'%i)
        panel.store=panel.Store(self.directory)
        self.assertEqual([h['p']['seed'] for h in panel.store.history],list(range(12,0,-1)))
        state=panel.store.privacy(True,True,panel.store.revision)
        self.assertFalse(state['history'])
        self.assertIsNone(state['draft'])
        self.assertNotIn('positive',panel.store.path.read_text())

    def test_interrupted_save_and_inflight_restart(self):
        with patch('firefly_state.os.replace',side_effect=OSError):
            self.assertEqual(self.call('/generate',params())[0],400)
        self.assertFalse(self.backend.calls)
        self.assertIsNone(panel.store.active)
        item,_=panel.store.begin(params(),secrets.token_hex(16),panel.store.revision,panel.COMFY)
        panel.store=panel.Store(self.directory)
        self.assertEqual(panel.store.active['state'],'uncertain')
        self.assertEqual(panel.store.active['ticket'],item['ticket'])
        self.assertEqual(self.call('/generate',params())[0],409)
        self.assertFalse(self.backend.calls)

    def test_malformed_history_can_be_checked_again(self):
        ticket=self.submit()
        uid=panel.store.active['uid']
        with patch.object(panel,'api',return_value={uid:{'status':{'messages':[None]}}}):
            self.assertEqual(self.call('/status',ticket)[1]['state'],'uncertain')
        self.complete(ticket)
        self.assertEqual(len(self.backend.posts),1)

    def test_wrong_client_id_not_adopted(self):
        ticket=self.submit()
        job=panel.store.active
        with patch.object(panel,'api',return_value={job['uid']:{'prompt':[0,job['uid'],{}, {'client_id':'other'}]}}):
            self.assertEqual(self.call('/status',ticket)[1]['state'],'uncertain')
        self.assertEqual(self.call('/image/'+ticket['ticket'])[0],400)

    def test_draft_and_generation_boundaries(self):
        draft=dict(params(),positive='',checkpoint='',background='')
        self.assertEqual(self.call('/draft',dict(p=draft,revision=panel.store.revision))[0],200)
        for change in [dict(checkpoint=''),dict(auto='false'),dict(preset='chibi',background='')]:
            self.assertEqual(self.call('/generate',dict(params(),**change))[0],400)
        for change in [dict(request_id='bad'),dict(revision=True)]:
            self.assertGreaterEqual(self.call('/generate',dict(self.request(params()),**change))[0],400)
        self.assertFalse(self.backend.calls)

    def test_no_post_fallback_after_404(self):
        self.backend.mode='missing_prompt'
        self.submit()
        self.assertEqual([c for c in self.backend.calls if c[0]=='POST'],[('POST','/api/prompt')])
        self.assertEqual(panel.store.active['state'],'uncertain')

    def test_inspection_deadline_and_reconnect(self):
        with self.assertRaisesRegex(panel.Problem,'超时'):
            panel.api('/system_stats',deadline=-1)
        self.assertFalse(self.backend.calls)
        ticket=self.submit()
        with patch.object(panel,'api',side_effect=panel.Problem('暂时离线')):
            self.assertEqual(self.call('/status',ticket)[0],400)
        self.assertEqual(self.call('/state',{})[1]['active']['ticket'],ticket['ticket'])
        self.complete(ticket)
        self.assertEqual(len(self.backend.posts),1)

    def test_disk_failure_after_ack_preserves_job(self):
        import os
        replace=os.replace
        writes=[]
        def save(src,dst):
            writes.append(src)
            if len(writes)>1:
                raise OSError
            replace(src,dst)
        with patch('firefly_state.os.replace',side_effect=save):
            result=self.submit()
        self.assertIn('失败',result['warning'])
        self.complete({'ticket':result['ticket']})
        self.assertEqual(len(self.backend.posts),1)
        self.assertEqual(len(panel.Store(self.directory).history),1)

    def test_only_own_queue_entry_recovers_legacy_id(self):
        self.backend.mode='untracked'
        ticket=self.submit()
        client=panel.store.active['client']
        queue={'queue_running':[[0,'foreign',{}, {'client_id':'different'}]],
               'queue_pending':[[1,'server-assigned',{}, {'client_id':client}]]}
        with patch.object(panel,'api',side_effect=[{},queue]):
            self.assertEqual(self.call('/status',ticket)[1],{'state':'waiting','position':1})
        self.assertEqual(panel.Store(self.directory).active['uid'],'server-assigned')
        self.assertEqual(len(self.backend.posts),1)

if __name__=='__main__':unittest.main(verbosity=2)
