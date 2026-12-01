"""Read-only acceptance audit after real screen automation; not used by production input."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3

from bootstrap import ROOT, dump


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    args = parser.parse_args()
    state = json.loads((args.session / 'session.json').read_text(encoding='utf-8'))
    checked = []
    with sqlite3.connect('file:' + args.database.resolve().as_posix() + '?mode=ro', uri=True) as db:
        cards = db.execute('SELECT id,fields,document FROM cards').fetchall()
        for index, record in enumerate(state['documents']):
            assert record['status'] == 'saved' and record['screen_verified'], record
            values = record['values']
            matched = [(case_id, doc_id) for case_id, fields, doc_id in cards if json.loads(fields) == values and doc_id is not None]
            assert len(matched) == 1, matched
            case_id, doc_id = matched[0]
            pdf, filename = db.execute('SELECT pdf,filename FROM documents WHERE id=?', (doc_id,)).fetchone()
            source = Path(record['pdf'])
            assert pdf == source.read_bytes() and filename == source.name
            directory = args.session / f'{index + 1:04d}'
            model = json.loads((directory / 'model_output.json').read_text(encoding='utf-8'))
            assert model['values'] == record['model_values']
            assert all(model['raw'].values()) and not model['warnings']
            confirmation = json.loads((directory / 'screen_confirmation.json').read_text(encoding='utf-8'))
            assert (directory / 'saved.png').exists() and (directory / 'filled_before_save.png').exists()
            checked.append({'file': filename, 'case_id': case_id, 'model_values': model['values'],
                            'stored_values': values, 'operator_decisions': record.get('operator_decisions', []),
                            'document_check': record['document_check'], 'screen_confirmation': confirmation,
                            'source_pdf_sha256': hashlib.sha256(pdf).hexdigest(), 'original_pdf_bytes_equal': True})
    report = {'status': 'PASS', 'scope': 'real model + OCR + screen-input acceptance on synthetic PDFs; not a real-document accuracy estimate',
              'session': str(args.session.resolve()), 'database_read_only_audit': str(args.database.resolve()),
              'production_integration': 'screenshots, actual mouse and Unicode keyboard; no archive API or SQLite access by production driver',
              'mode': state['mode'], 'documents': checked,
              'source_sha256': {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in [ROOT / 'automation_app.py', ROOT / 'screen_automation/pipeline.py', ROOT / 'screen_automation/screen_driver.py', ROOT / 'screen_automation/win_input.py']}}
    dump(args.session / 'acceptance.json', report)
    print(json.dumps({'status': 'PASS', 'mode': state['mode'], 'documents': len(checked), 'original_pdf_bytes_equal': True}))


if __name__ == '__main__':
    main()
