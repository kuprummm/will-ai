"""Independent electronic archive: cards and original PDF bytes only."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from fields import form_fields, same_case

HERE = Path(__file__).resolve().parent


class Archive:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect(write=True) as db:
            # Keep the existing schema and database; unused historical rows are not removed.
            db.execute('''CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY, digest TEXT NOT NULL UNIQUE, filename TEXT NOT NULL,
                pdf BLOB NOT NULL, scenario TEXT NOT NULL, status TEXT NOT NULL,
                data TEXT NOT NULL, created TEXT NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS cards (
                id INTEGER PRIMARY KEY, fields TEXT NOT NULL,
                document INTEGER UNIQUE REFERENCES documents(id))''')
            db.execute('CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY)')
            if db.execute("INSERT OR IGNORE INTO settings VALUES ('demo-seeded')").rowcount:
                seed = json.loads((HERE / 'examples' / 'existing-cards.json').read_text(encoding='utf-8'))
                db.executemany('INSERT INTO cards(fields) VALUES (?)', [(encode(value),) for value in seed])

    @contextmanager
    def connect(self, *, write=False):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
        finally:
            db.close()

    def snapshot(self):
        with self.connect() as db:
            attached = db.execute('''SELECT d.id,d.filename,d.data,d.created
                                     FROM documents d JOIN cards c ON c.document=d.id ORDER BY d.id''')
            return {'cards': cards(db), 'documents': [document_info(row) for row in attached]}

    def scan(self, doc_id):
        with self.connect() as db:
            row = db.execute('SELECT pdf,filename FROM documents WHERE id=?', (doc_id,)).fetchone()
            if row is None:
                raise KeyError('Скан не найден.')
            return row['pdf'], row['filename']

    def save_card(self, *, fields, card_id=None, pdf=None, filename='', page_count=0):
        fields = form_fields(fields)
        with self.connect(write=True) as db:
            existing = cards(db)
            card = next((item for item in existing if item['id'] == card_id), None)
            if card_id is not None and card is None:
                raise ValueError('Дело не найдено.')
            if card is None and any(same_case(item['fields'], fields) for item in existing):
                raise ValueError('В архиве уже есть подходящее дело. Откройте его из списка.')
            document_id = card['document'] if card else None
            if pdf is not None:
                digest = hashlib.sha256(pdf).hexdigest()
                previous = db.execute('SELECT id FROM documents WHERE digest=?', (digest,)).fetchone()
                if previous and previous['id'] != document_id:
                    owner = next((item for item in existing if item['document'] == previous['id']), None)
                    place = 'в деле № ' + str(owner['id']) if owner else 'в базе архива'
                    raise ValueError('Этот PDF уже сохранён ' + place + '.')
                if document_id is not None and previous is None:
                    raise ValueError('К делу уже прикреплён другой PDF. Исходный скан сохранён.')
                if document_id is None:
                    payload = {'pages': page_count, 'entry_method': 'form', 'saved': timestamp()}
                    cursor = db.execute('''INSERT INTO documents(digest,filename,pdf,scenario,status,data,created)
                                           VALUES (?,?,?,?,?,?,?)''',
                                        (digest, filename, pdf, 'form', 'archived', encode(payload), timestamp()))
                    document_id = cursor.lastrowid
            if card is None:
                cursor = db.execute('INSERT INTO cards(fields,document) VALUES (?,?)', (encode(fields), document_id))
                card_id = cursor.lastrowid
            else:
                db.execute('UPDATE cards SET fields=?,document=? WHERE id=?', (encode(fields), document_id, card_id))
            return {'card_id': card_id, 'document_id': document_id}


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def timestamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def cards(db):
    return [{'id': row['id'], 'fields': json.loads(row['fields']), 'document': row['document']}
            for row in db.execute('SELECT id,fields,document FROM cards ORDER BY id')]


def document_info(row):
    # The form exposes only scan metadata, never historical analysis fields.
    return {'id': row['id'], 'filename': row['filename'], 'created': row['created'],
            'data': {'pages': json.loads(row['data']).get('pages', 1)}}
