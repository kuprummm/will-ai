"""The archive stores UI input and must remain independent of the AI pipeline."""
from pathlib import Path
import base64
import json
import sys
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server
from archive import Archive

FIELDS = {'fio': 'Ручьёв Артём Ильич', 'birth_date': 'None',
          'will_date': '21.11.2026', 'number': '77/195-н/77-2026-5-1842'}


def pdf_bytes(pages=2):
    with server.fitz.open() as pdf:
        for index in range(pages):
            pdf.new_page().insert_text((50, 70), 'ARCHIVE FORM TEST PAGE ' + str(index + 1))
        return pdf.tobytes()


class DesktopWorkflow(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='archive-form-test-')
        self.path = Path(self.folder.name) / 'archive.sqlite3'
        self.archive = Archive(self.path)

    def tearDown(self):
        self.folder.cleanup()

    def test_archive_imports_no_ai_pipeline(self):
        forbidden = ('torch', 'transformers', 'recognition', 'pytesseract', 'will_automation')
        self.assertFalse([name for name in sys.modules if any(name == prefix or name.startswith(prefix + '.') for prefix in forbidden)])

    def test_save_restart_edit_preserves_original_pdf(self):
        pdf = pdf_bytes()
        saved = self.archive.save_card(fields=FIELDS, pdf=pdf, filename='образец.pdf', page_count=2)
        restored = Archive(self.path)
        self.assertEqual(restored.scan(saved['document_id']), (pdf, 'образец.pdf'))
        card = next(row for row in restored.snapshot()['cards'] if row['id'] == saved['card_id'])
        self.assertEqual(card['fields'], FIELDS)
        restored.save_card(fields=dict(FIELDS, birth_date='26.07.1994'), card_id=saved['card_id'])
        self.assertEqual(restored.scan(saved['document_id'])[0], pdf)

    def test_duplicate_scan_and_replacement_fail_atomically(self):
        pdf = pdf_bytes()
        saved = self.archive.save_card(fields=FIELDS, pdf=pdf, filename='one.pdf', page_count=2)
        before = self.archive.snapshot()
        other = dict(FIELDS, fio='Леснов Олег Ильич', number='99991')
        with self.assertRaisesRegex(ValueError, 'уже сохранён'):
            self.archive.save_card(fields=other, pdf=pdf, filename='copy.pdf', page_count=2)
        with self.assertRaisesRegex(ValueError, 'другой PDF'):
            self.archive.save_card(fields=other, card_id=saved['card_id'], pdf=pdf_bytes(1), filename='other.pdf', page_count=1)
        self.assertEqual(self.archive.snapshot(), before)

    def test_invalid_dates_and_empty_values_not_saved(self):
        before = self.archive.snapshot()
        for change in ({'birth_date': ''}, {'will_date': '31.02.2026'}, {'fio': ''}):
            with self.assertRaises(ValueError):
                self.archive.save_card(fields=dict(FIELDS, **change))
        self.assertEqual(self.archive.snapshot(), before)

    def test_archive_does_not_apply_ai_domain_rules(self):
        # The external archive stores entered text. Model/OCR/year checks belong to our app.
        entered = dict(FIELDS, number='77/195-н/77-2025-5-1842')
        saved = self.archive.save_card(fields=entered)
        card = next(row for row in self.archive.snapshot()['cards'] if row['id'] == saved['card_id'])
        self.assertEqual(card['fields'], entered)

    def test_existing_opaque_metadata_is_preserved_but_not_exposed(self):
        saved = self.archive.save_card(fields=FIELDS, pdf=pdf_bytes(), filename='old.pdf', page_count=2)
        old_data = {'pages': 2, 'legacy_record': {'keep': 'original value'}}
        with self.archive.connect(write=True) as db:
            db.execute('UPDATE documents SET data=? WHERE id=?', (json.dumps(old_data), saved['document_id']))
        self.archive.save_card(fields=dict(FIELDS, fio='Леснов Олег Ильич'), card_id=saved['card_id'])
        with self.archive.connect() as db:
            actual = json.loads(db.execute('SELECT data FROM documents WHERE id=?', (saved['document_id'],)).fetchone()['data'])
        self.assertEqual(actual, old_data)
        self.assertEqual(self.archive.snapshot()['documents'][0]['data'], {'pages': 2})

    def test_storage_preview_and_removed_routes(self):
        http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        http.archive = self.archive
        host = '127.0.0.1:' + str(http.server_port)
        http.hostnames = {host}
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            def post(path, body):
                request = Request('http://' + host + path, data=body, headers={'X-Archive-Demo': '1'}, method='POST')
                with urlopen(request, timeout=10) as response:
                    return json.load(response)
            pdf = pdf_bytes()
            preview = post('/api/preview?n=2', pdf)
            self.assertEqual(preview['page_count'], 2)
            self.assertTrue(base64.b64decode(preview['png_base64']).startswith(b'\x89PNG'))
            saved = post('/api/cards/save', json.dumps({'fields': FIELDS, 'filename': 'form.pdf',
                         'pdf_base64': base64.b64encode(pdf).decode()}).encode())
            self.assertEqual(self.archive.scan(saved['document_id'])[0], pdf)
            before = self.archive.snapshot()
            for obsolete in ('/api/intake', '/api/review/1'):
                with self.assertRaises(HTTPError) as error:
                    post(obsolete, b'{}')
                self.assertEqual(error.exception.code, 404)
            self.assertEqual(self.archive.snapshot(), before)
        finally:
            http.shutdown()
            http.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main(verbosity=2)
