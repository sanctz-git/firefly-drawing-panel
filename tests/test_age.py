"""Keep age and person together before sending fragments to the CPU worker."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import firefly_translation as tr


class AgeTests(unittest.TestCase):
    def test_worker_never_sees_orphan_suffix(self):
        with patch.object(tr, 'infer', return_value=['only one person.', 'short hair']) as worker:
            result = tr.translate('只有一个人，18岁少女短发', '')
        worker.assert_called_once_with(['只有一个人', '短发'], None)
        self.assertEqual(result['positive'], 'only one person, adult woman aged 18 short hair')

    def test_weighted_age_and_protected_names(self):
        text = '<lora:18岁少女:0.8> __18岁女孩__ embedding:18岁少女.pt (２４ 岁的男性:1.2)'
        self.assertEqual(tr.translate(text, '')['positive'], text.replace('２４ 岁的男性', 'adult man aged 24'))

    def test_age_does_not_invent_gender_or_adulthood(self):
        self.assertEqual(tr.translate('18岁，17岁女孩', '')['positive'], 'aged 18, girl aged 17')
        self.assertTrue(tr.needs_translation('18岁'))
        self.assertFalse(tr.needs_translation('__18岁__'))

    def test_adjacent_and_unrelated_numbers(self):
        with patch.object(tr, 'infer', return_value=['portrait']):
            self.assertEqual(tr.translate('肖像18岁女性', '肖像35mm'),
                             dict(positive='portrait adult woman aged 18', negative='portrait 35mm'))
