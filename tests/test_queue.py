"""Batch lifecycle, concurrency and gallery integration. Synthetic loopback only."""
import json
import secrets
import struct
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import panel
import test_panel as fixture


class Queue(unittest.TestCase):
    setUpClass = classmethod(fixture.Tests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.Tests.tearDownClass.__func__)
    setUp = fixture.Tests.setUp
    call = fixture.Tests.call
    request = fixture.Tests.request

    def batch(self, **changes):
        p = dict(fixture.params(), width=384, height=384, custom=True, seed=4294967295, positive='白猫',
                 negative='模糊', translate=True, translated={'positive':'edited kitten','negative':'blur'})
        return dict(dict(p=p, revision=panel.store.revision, count=2, confirm=False,
                         request_id=secrets.token_hex(16)), **changes)

    def api(self, path, **data):
        code, result = self.call('/'+path, dict(data, revision=panel.store.revision))
        self.assertEqual(code, 200, result)
        return result

    def control(self, action, ticket='', confirm=False):
        return self.api('task', action=action, ticket=ticket, confirm=confirm)

    def reload(self):
        panel.store = panel.Store(self.directory)
        self.assertFalse(panel.store.warning)

    def finish(self):
        for _ in range(3):
            panel.dispatch_once()
        self.assertIsNone(panel.store.active)

    def test_counts_pressure_capacity_and_invalid_fields(self):
        body = self.batch()
        for changes in (dict(count=True), dict(count=0), dict(count=9), dict(count=1.0), dict(confirm=1),
                        dict(p=dict(body['p'],width=2048,height=1536)), dict(p=dict(body['p'],translated=None)),
                        dict(request_id='bad'), dict(p=dict(body['p'],checkpoint='')),dict(port=8188)):
            self.assertGreaterEqual(self.call('/enqueue',dict(body,**changes))[0],400)
        self.assertFalse(panel.store.pending)
        self.assertFalse(self.backend.calls)
        self.api('enqueue',**self.batch(count=8,confirm=True,p=dict(body['p'],width=2048,height=1536)))
        for _ in range(3):
            self.api('enqueue',**self.batch(count=8))
        self.assertEqual(self.call('/enqueue',self.batch(count=1))[0],400)
        self.assertEqual(len(panel.store.pending),32)
        self.reload()
        self.assertEqual(len(panel.store.pending),32)

    def test_concurrent_enqueue_and_replay_after_completion_or_removal(self):
        body = self.batch()
        with ThreadPoolExecutor(max_workers=5) as pool:
            responses=list(pool.map(lambda _:self.call('/enqueue',body),range(5)))
        self.assertTrue(all(reply==responses[0] for reply in responses))
        self.assertEqual(len(panel.store.pending),2)
        self.control('remove',panel.store.pending[-1]['ticket'])
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _:panel.dispatch_once(),range(3)))
        self.assertEqual(len(self.backend.posts),1)
        for _ in range(3):
            if panel.store.active:
                panel.dispatch_once()
        self.reload()
        self.api('enqueue',**body)
        self.assertEqual(self.call('/enqueue',dict(body,count=1,revision=panel.store.revision))[0],400)
        self.assertFalse(panel.store.pending)
        self.assertEqual(len(self.backend.posts),1)

    def test_batch_pause_reorder_and_independent_clips(self):
        self.control('pause')
        first = self.api('enqueue',**self.batch())['rows']
        self.assertEqual([r['p']['seed'] for r in first],[4294967295,0])
        other = self.api('enqueue',**self.batch(p=dict(fixture.params(),positive='second',seed=11),count=1))['rows'][-1]
        self.control('up',other['ticket'])
        self.control('down',other['ticket'])
        self.control('remove',first[-1]['ticket'])
        self.reload()
        panel.dispatch_once()
        self.assertFalse(self.backend.posts)
        self.control('resume')
        panel.dispatch_once()
        self.control('pause')
        self.assertEqual(self.backend.posts[0]['prompt']['2']['inputs']['text'],'edited kitten')
        self.assertEqual(self.backend.posts[0]['prompt']['3']['inputs']['text'],'blur')
        self.assertEqual(self.backend.posts[0]['prompt']['4']['inputs']['batch_size'],1)
        self.assertEqual(self.call('/task',dict(revision=panel.store.revision,action='remove',
                                               ticket=first[0]['ticket'],confirm=True))[0],400)
        self.finish()
        self.reload()
        panel.dispatch_once()
        self.assertEqual(len(self.backend.posts),1)
        self.control('resume')
        panel.dispatch_once()
        self.assertEqual(self.backend.posts[1]['prompt']['2']['inputs']['text'],'second')
        self.finish()
        self.assertEqual(panel.store.history[0]['ticket'],other['ticket'])

    def test_offline_before_post_and_pause_during_preflight(self):
        self.api('enqueue',**self.batch())
        with patch.object(panel,'graph',side_effect=panel.Offline('offline')), self.assertRaises(panel.Offline):
            panel.dispatch_once()
        self.assertEqual(len(panel.store.pending),2)
        with patch.object(panel,'graph',side_effect=lambda *a:self.control('pause')):
            panel.dispatch_once()
        self.assertFalse(self.backend.posts)
        self.assertIsNone(panel.store.active)

    def test_lost_ack_and_recovery_do_not_post_again(self):
        self.backend.mode='lost'
        self.api('enqueue',**self.batch())
        panel.dispatch_once()
        self.assertEqual(panel.store.active['state'],'uncertain')
        self.reload()
        self.finish()
        self.assertEqual(len(self.backend.posts),1)
        self.assertEqual(len(panel.store.history),1)
        self.assertEqual(len(panel.store.pending),1)

    def test_crash_during_post_and_forget_never_retries(self):
        self.api('enqueue',**self.batch())
        job=panel.store.claim(panel.store.head())
        self.reload()
        panel.dispatch_once()
        self.assertEqual(panel.store.active['state'],'uncertain')
        self.assertEqual(self.call('/forget',dict(ticket=job['ticket']))[0],200)
        self.assertTrue(panel.store.paused)
        self.assertFalse(panel.store.failed)
        self.assertFalse(self.backend.posts)

    def test_failure_retry_requires_confirmation_and_new_ticket(self):
        body=self.batch(count=1)
        old=self.api('enqueue',**body)['rows'][0]
        self.backend.mode='error'
        panel.dispatch_once()
        panel.dispatch_once()
        self.reload()
        self.assertEqual(self.api('tasks')['rows'][0]['state'],'failed')
        action=dict(ticket=old['ticket'],action='retry',revision=panel.store.revision,confirm=False)
        self.assertEqual(self.call('/task',action)[0],400)
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes=list(pool.map(lambda _:self.call('/task',dict(action,confirm=True))[0],range(2)))
        self.assertEqual(sorted(codes),[200,400])
        row=panel.store.head()
        self.assertNotEqual(old['ticket'],row['ticket'])
        self.assertEqual(row['p'],old['p'])
        self.backend.mode=''
        panel.dispatch_once()
        self.finish()
        self.assertEqual(self.backend.posts[0]['prompt'],self.backend.posts[1]['prompt'])

    def test_disk_failure_prevents_dispatch(self):
        body=self.batch()
        with patch('firefly_state.os.replace',side_effect=OSError):
            self.assertEqual(self.call('/enqueue',body)[0],400)
        self.assertFalse(panel.store.batches)
        self.api('enqueue',**body)
        with patch('firefly_state.os.replace',side_effect=OSError), self.assertRaises(panel.Problem):
            panel.dispatch_once()
        self.assertFalse(self.backend.posts)
        self.assertEqual(len(panel.store.pending),2)
        self.assertIsNone(panel.store.active)

    def test_private_mode_clear_and_stale_tab(self):
        old=panel.store.revision
        self.api('privacy',enabled=False,clear=True)
        self.api('enqueue',**self.batch())
        self.assertEqual(self.call('/tasks',dict(revision=old))[0],409)
        self.assertEqual(self.call('/privacy',dict(revision=panel.store.revision,enabled=True,clear=False))[0],409)
        panel.dispatch_once()
        self.finish()
        ticket=panel.store.history[0]['ticket']
        self.api('art',action='favorite',value=True,ticket=ticket)
        self.assertEqual(json.loads(panel.store.path.read_text()),{'schema':1,'enabled':False})
        self.reload()
        self.assertFalse(panel.store.library or panel.store.pending or panel.store.enabled)
        self.assertEqual(self.call('/thumb/'+ticket)[0],400)

    def test_gallery_paging_search_favorite_hide_restore(self):
        for _ in range(2):
            self.api('enqueue',**self.batch(count=8))
        while panel.store.head():
            job=panel.store.claim(panel.store.head())
            panel.store.finish(job,file='portrait_00001_.png')
        query=dict(page=1,filter='all',preset='',query='')
        page=self.api('gallery',**query)
        self.assertEqual((len(page['items']),page['pages'],page['total']),(12,2,16))
        self.assertEqual(len(self.api('gallery',**dict(query,page=2))['items']),4)
        ticket=page['items'][0]['ticket']
        self.api('art',action='favorite',ticket=ticket,value=True)
        self.reload()
        for q in ('KITTEN','白猫',ticket[:8],'Illustrious'):
            self.assertEqual(self.api('gallery',**dict(query,filter='favorite',query=q))['total'],1)
        self.api('art',action='hide',ticket=ticket,value=True)
        self.assertEqual(self.api('gallery',**query)['total'],15)
        self.assertEqual(self.api('gallery',**dict(query,filter='hidden'))['total'],1)
        self.assertTrue(self.api('art',action='detail',ticket=ticket)['favorite'])
        self.api('art',action='hide',ticket=ticket,value=False)
        self.assertEqual(self.api('gallery',**query)['total'],16)
        self.assertFalse(self.backend.calls)

    def test_image_routes_and_no_external_control(self):
        body=self.batch(count=1)
        self.assertEqual(self.call('/enqueue',body,Origin='null')[0],403)
        self.api('enqueue',**body)
        panel.dispatch_once()
        self.finish()
        ticket=panel.store.history[0]['ticket']
        code,data=self.call('/thumb/'+ticket)
        self.assertEqual((code,struct.unpack('>II',data[16:24])),(200,(240,240)))
        self.assertEqual(self.call('/image/'+ticket)[0],200)
        previous=len(self.backend.calls)
        for path in ('/thumb/../other.png','/image/'+ticket+'?file=test','/view','/queue','/interrupt'):
            self.assertEqual(self.call(path)[0],404)
        for path in ('/art','/task','/folder','/gallery'):
            self.assertEqual(self.call(path,dict(path='../private.png'))[0],404)
        self.assertEqual(len(self.backend.calls),previous)

    def test_failed_is_retryable_after_32_other_results(self):
        first = self.api('enqueue', **self.batch(count=1))['rows'][0]
        panel.store.finish(panel.store.claim(panel.store.head()), error='test failure')
        for _ in range(4):
            self.api('enqueue', **self.batch(count=8))
        while panel.store.head():
            panel.store.finish(panel.store.claim(panel.store.head()), file='portrait_00001_.png')
        self.reload()
        rows = self.api('tasks')['rows']
        self.assertEqual([r['ticket'] for r in rows if r['state']=='failed'], [first['ticket']])
        self.control('retry', first['ticket'], True)
        self.reload()
        self.assertTrue(panel.store.paused)
        panel.dispatch_once()
        self.assertFalse(self.backend.posts)
        self.control('resume')
        self.assertEqual(panel.store.head()['p'], first['p'])

    def test_random_seeds_distinct_even_on_collision_and_restored(self):
        p = dict(fixture.params(), auto=True)
        with patch('firefly_state.secrets.randbits', return_value=0):
            rows = self.api('enqueue', **self.batch(count=8, p=p))['rows']
        self.reload()
        self.assertEqual([row['p']['seed'] for row in rows], list(range(8)))
        self.assertEqual([row['p']['seed'] for row in panel.store.pending], list(range(8)))

    def test_only_current_service_can_send_and_receive(self):
        self.api('enqueue', **self.batch(count=1))
        with patch.object(panel, 'COMFY', 0), self.assertRaises(panel.Offline):
            panel.dispatch_once()
        self.assertFalse(self.backend.calls)
        panel.dispatch_once()
        self.finish()
        ticket = panel.store.history[0]['ticket']
        with patch.object(panel, 'COMFY', 0):
            self.assertEqual(self.call('/image/'+ticket)[0], 400)
        self.assertFalse(any('/view?' in path for _, path in self.backend.calls))

    def test_privacy_change_during_thumbnail_rejects_late_response(self):
        self.api('enqueue', **self.batch(count=1))
        panel.dispatch_once()
        self.finish()
        ticket = panel.store.history[0]['ticket']
        def clear(*args, **kwargs):
            panel.store.privacy(False, True, panel.store.revision)
            return b'late image'
        with patch.object(panel.firefly_images, 'image', side_effect=clear):
            self.assertEqual(self.call('/thumb/'+ticket)[0], 409)
        self.assertFalse(panel.store.library)

    def test_missing_batch_never_dispatched(self):
        self.api('enqueue', **self.batch())
        data = json.loads(panel.store.path.read_text(encoding='utf-8'))
        data['batches'] = {}
        panel.store.path.write_text(json.dumps(data))
        panel.store = panel.Store(self.directory)
        self.assertTrue(panel.store.warning)
        panel.dispatch_once()
        self.assertFalse(self.backend.calls)

    def test_malformed_pending_never_replayed(self):
        self.api('enqueue',**self.batch())
        data=json.loads(panel.store.path.read_text(encoding='utf-8'))
        data['pending'][1]['ticket']=data['pending'][0]['ticket']
        panel.store.path.write_text(json.dumps(data))
        panel.store=panel.Store(self.directory)
        self.assertTrue(panel.store.warning)
        self.assertFalse(panel.store.enabled)
        panel.dispatch_once()
        self.assertFalse(self.backend.calls)


if __name__=='__main__':
    unittest.main()
