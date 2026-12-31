"""Verify the actual HTTP boundary and saved workflow, without a GPU."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import panel
import test_panel as fixture


class Preview(unittest.TestCase):
    setUpClass = classmethod(fixture.Tests.setUpClass.__func__)
    tearDownClass = classmethod(fixture.Tests.tearDownClass.__func__)
    setUp = fixture.Tests.setUp
    call = fixture.Tests.call
    request = fixture.Tests.request
    complete = fixture.Tests.complete

    def test_reject_expensive_or_nonboolean_before_contact(self):
        for args in [dict(quick=1), dict(quick=True), dict(quick='true')]:
            self.assertEqual(self.call('/generate', dict(self.request(fixture.params()), **args))[0], 400)
        for w, h, steps in [(768, 768, 10), (576, 832, 17)]:
            p = dict(fixture.params(), width=w, height=h, steps=steps)
            self.assertEqual(self.call('/generate', dict(self.request(p), quick=True))[0], 400)
        self.assertFalse(self.backend.calls)

    def test_one_edited_preview_preserves_draft_and_seed(self):
        final = dict(fixture.params(), positive='只有一个人，18岁少女', seed=0, translate=True,
                     translated=dict(positive='solo, adult woman aged 18', negative='duplicate person'))
        self.assertEqual(self.call('/draft', dict(p=final, revision=panel.store.revision))[0], 200)
        p = dict(final, custom=True, width=576, height=832, steps=16)
        request = dict(self.request(p), quick=True)
        code, ticket = self.call('/generate', request)
        self.assertEqual(code, 200)
        self.assertEqual(self.call('/generate', request), (code, ticket))
        self.complete(ticket)
        self.assertEqual(len(self.backend.posts), 1)
        graph = self.backend.posts[0]['prompt']
        self.assertEqual(graph['2']['inputs']['text'], p['translated']['positive'])
        self.assertEqual(graph['3']['inputs']['text'], p['translated']['negative'])
        self.assertEqual(graph['4']['inputs'], dict(width=576, height=832, batch_size=1))
        self.assertEqual(graph['5']['inputs']['seed'], 0)
        restored = panel.Store(self.directory)
        self.assertEqual(restored.draft, final)
        self.assertEqual(restored.history[0]['p'], p)

    def test_preview_cannot_jump_queue_or_be_batched(self):
        p = dict(fixture.params(), width=576, height=832, steps=16)
        batch = dict(self.request(p), count=2, confirm=True)
        self.assertEqual(self.call('/enqueue', dict(batch, quick=True))[0], 404)
        self.assertEqual(self.call('/enqueue', batch)[0], 200)
        before = list(panel.store.pending)
        self.assertEqual(self.call('/generate', dict(self.request(p), quick=True))[0], 409)
        self.assertEqual(panel.store.pending, before)
        self.assertFalse(self.backend.calls)

    def test_high_step_batch_requires_confirmation(self):
        batch = dict(self.request(dict(fixture.params(), steps=50)), count=8, confirm=False)
        self.assertEqual(self.call('/enqueue', batch)[0], 400)
        self.assertFalse(panel.store.pending)
        self.assertFalse(self.backend.calls)
