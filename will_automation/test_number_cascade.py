from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from will_automation.comparison import looks_modern_number, recognize_files
from will_automation.model_layout import ModelLayout


class NumberCascadeTests(unittest.TestCase):
    def test_formats(self):
        for short in ('1в-7777', '9г-2022', '2018', '00001', 'None', ''):
            self.assertFalse(looks_modern_number(short), short)
        for modern in ('77/195-н/77-2018-17-826', '77195-н/777-2020-3-16',
                       '77/995-н/77/2020-3-1017', '77195-н77-2020-3-16'):
            self.assertTrue(looks_modern_number(modern), modern)
        self.assertTrue(looks_modern_number('77', '<s_number>77/</s>'))
        self.assertFalse(looks_modern_number('77', '<s_number>77</s>'))

    def run_batch(self, general, specialized):
        trace, results = [], []
        files = [Path(str(i)) for i in range(len(general))]

        class Extractor:
            def __init__(self, model, processor, **options):
                self.model = model.name
                self.runtime = self

            def load(self):
                trace.append(('load', self.model))

            def close(self):
                trace.append(('close', self.model))

            def prepare(self, path):
                trace.append((self.model, path.name))
                return nullcontext(int(path.name))

            def generate(self, i):
                value = {'name': 'Иванов', 'date': {'will_date': '01.01.2018'},
                         'general': general[i], 'modern': specialized.get(i)}[self.model]
                return SimpleNamespace(raw=str(value), value=value)

            def parse_generated(self, generated):
                return generated.value

        layout = ModelLayout(*map(Path, ['date', 'date', 'general', 'general', 'name', 'name', 'modern']))
        with patch.multiple('will_automation.ai', NameExtractor=Extractor, ScanExtractor=Extractor,
                            NumberExtractor=Extractor):
            recognize_files(files, {'A': layout}, 'cpu', lambda kind, **data: results.append((kind, data)))
        return trace, [r for kind, r in results if kind == 'result' and r['key'] == 'number']

    def test_specialist_runs_after_general_and_only_for_routed_pdfs(self):
        modern = '77/195-н/77-2020-4-44'
        trace, results = self.run_batch(['1в-7777', '77/995-н/77/2020-4-44', '99999'], {1: modern})
        self.assertLess(trace.index(('close', 'general')), trace.index(('load', 'modern')))
        self.assertEqual([i for model, i in trace if model == 'modern'], ['1'])
        self.assertEqual(len(results), 3)
        self.assertEqual({r['file_index']: r['values']['number'] for r in results},
                         {0: '1в-7777', 1: modern, 2: '99999'})

    def test_short_only_batch_skips_specialist(self):
        trace, _ = self.run_batch(['1', '1в-7777'], {})
        self.assertNotIn(('load', 'modern'), trace)

    def test_modern_suffix_over_five_uses_valid_general_answer(self):
        valid = '77/195-н/77-2022-76-44445'
        too_long = '77/195-н/77-2022-76-444445'
        _, results = self.run_batch([valid, too_long], {0: too_long, 1: too_long})
        self.assertEqual([r['values']['number'] for r in results], [valid, ''])
        self.assertIn(too_long, results[0]['raw'])
        self.assertIn('Проверьте скан вручную', results[1]['message'])
