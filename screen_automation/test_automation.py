"""Safety and resume gates; no real input or model weights are used in these unit checks."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from screen_automation.bootstrap import ROOT, dump
from screen_automation.checks import normalize, mismatches, saved_status, valid_fields
from screen_automation.control import Control, Stopped
from screen_automation.pipeline import Pipeline
from screen_automation.screen_driver import ScreenProblem
from screen_automation import win_input as win

VALUES = {'fio': 'Комаров Святослав Павлович', 'birth_date': '26.07.1994',
          'will_date': '20.10.2022', 'number': '77/195-н/77-2022-296-8673'}


class AutomationGates(unittest.TestCase):
    def test_unicode_and_number_comparison_preserves_real_errors(self):
        self.assertEqual(normalize('fio', 'Ручьёв  Артём'), normalize('fio', 'РУЧЬЕВ АРТЕМ'))
        changed = VALUES | {'number': VALUES['number'][:-1] + '4'}
        self.assertEqual(mismatches(changed, VALUES), ['number'])
        self.assertFalse(saved_status('Идёт сохранение'))
        self.assertTrue(saved_status('Дело № 5 сохранено'))

    def test_domain_check_stays_in_our_program(self):
        self.assertEqual(valid_fields(VALUES), [])
        self.assertTrue(valid_fields(VALUES | {'number': VALUES['number'].replace('2022', '2023')}))

    def test_focus_loss_blocks_keyboard_before_sendinput(self):
        with patch.object(win.user, 'GetForegroundWindow', return_value=999), patch.object(win, 'send') as send:
            with self.assertRaisesRegex(RuntimeError, 'Фокус'):
                win.type_text(123, 'Не отправлять')
            send.assert_not_called()

    def test_stop_blocks_before_next_action(self):
        control = Control(); control.stop()
        with patch.object(control, 'poll_keys'):
            with self.assertRaises(Stopped):
                control.check()

    def test_resume_saved_never_reenters_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / 'fixture.pdf'; pdf.write_bytes(b'unit-test fixture, not a PDF for inference')
            session = Path(folder) / 'run'
            pipeline = Pipeline([pdf], ROOT / 'models/donut_final_2000', session)
            pipeline.state['documents'][0].update(status='saved', values=VALUES)
            pipeline.save()
            resumed = Pipeline([], ROOT / 'models/donut_final_2000', session, resume=True)
            with patch.object(resumed.control, 'poll_keys'), patch.object(resumed, 'recognize') as recognize, patch('screen_automation.pipeline.ScreenDriver') as driver, patch('screen_automation.win_input.RunLock'):
                resumed.run()
                recognize.assert_not_called(); driver.assert_not_called()
            self.assertEqual(resumed.state['summary'], {'saved': 1})

    def test_uncertain_save_is_not_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / 'fixture.pdf'; pdf.write_bytes(b'unit test')
            pipeline = Pipeline([pdf], ROOT / 'models/donut_final_2000', Path(folder) / 'run',
                                review=lambda *a: {'action': 'skip', 'values': VALUES})
            pipeline.state['documents'][0].update(status='uncertain', values=VALUES)
            with patch.object(pipeline.control, 'poll_keys'), patch.object(pipeline, 'recognize') as recognize, patch('screen_automation.pipeline.ScreenDriver') as driver, patch('screen_automation.win_input.RunLock'):
                driver.return_value.connect.side_effect = ScreenProblem('No verified saved screen in this unit test')
                pipeline.run()
                recognize.assert_not_called(); driver.return_value.fill.assert_not_called()
            self.assertEqual(pipeline.state['documents'][0]['status'], 'skipped')


if __name__ == '__main__':
    unittest.main(verbosity=2)
