"""Package smoke check: construct the real Tk viewer and save one edited field.

Uses supplied previously obtained values; does not run or measure the models.
Only the save-dialog destination and the event-loop entry are provided by this test.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdf', required=True)
    parser.add_argument('--results', required=True, help='QA results.json containing screen.existing.model_values')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    destination = Path(args.output).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    original = json.loads(Path(args.results).read_text(encoding='utf-8'))['screen']['existing']['model_values']
    import app
    import tkinter as tk
    from tkinter import filedialog
    import fitz
    captured = {}
    outcome = {}
    saved_mainloop = tk.Tk.mainloop
    saved_dialog = filedialog.asksaveasfilename
    saved_profile = sys.getprofile()

    def profile(frame, event, result):
        obj = frame.f_locals.get('self')
        if event == 'return' and frame.f_code.co_name == '__init__' and obj is not None:
            if obj.__class__.__name__ == 'Application' and frame.f_globals.get('__name__') == 'app':
                captured['application'] = obj

    def check_loop(window, *unused):
        window.withdraw()
        viewer = captured['application']
        try:
            viewer.pdf_path = Path(args.pdf).resolve()
            viewer.document = fitz.open(viewer.pdf_path)
            viewer.has_result = True
            for key, value in original.items():
                viewer.values[key].set(value)
            viewer.set_busy(False)
            window.update_idletasks()
            viewer.render()
            assert window.winfo_exists() and len(viewer.field_entries) == 4
            before_path = destination / 'before.json'
            after_path = destination / 'after.json'
            filedialog.asksaveasfilename = lambda **kw: str(before_path)
            viewer.save_button.invoke()
            viewer.values['fio'].set('Примеров Иван Петрович')
            filedialog.asksaveasfilename = lambda **kw: str(after_path)
            viewer.save_button.invoke()
            before = json.loads(before_path.read_text(encoding='utf-8'))
            after = json.loads(after_path.read_text(encoding='utf-8'))
            assert before == original
            assert after['fio'] == 'Примеров Иван Петрович'
            assert [key for key in before if before[key] != after[key]] == ['fio']
            outcome.update(status='PASS', gui_constructed=True, original_pdf_opened=True,
                saved_through_button=True, changed_fields=['fio'], before=before, after=after,
                inference='not run; supplied QA values used to verify editing and saving')
        finally:
            viewer.close()

    try:
        sys.setprofile(profile)
        tk.Tk.mainloop = check_loop
        app.start_gui()
    finally:
        sys.setprofile(saved_profile)
        tk.Tk.mainloop = saved_mainloop
        filedialog.asksaveasfilename = saved_dialog
    (destination / 'viewer-check.json').write_text(json.dumps(outcome, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(outcome, ensure_ascii=False))


if __name__ == '__main__':
    main()
