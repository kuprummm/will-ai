"""Private storage/preview service for the independent archive window."""
import argparse
import base64
import binascii
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / '.venv' / 'Lib' / 'site-packages'), str(ROOT)]

import fitz
from archive import Archive

MAX_SIZE = 16 * 1024 * 1024
MAX_PAGES = 8


class Handler(BaseHTTPRequestHandler):
    def response(self, body, content_type, status=200, *, attachment=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if attachment is not None:
            self.send_header('Content-Disposition', "attachment; filename=scan.pdf; filename*=UTF-8''" + quote(attachment, safe=''))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, value, status=200):
        self.response(json.dumps(value, ensure_ascii=False).encode(), 'application/json; charset=utf-8', status)

    def permitted(self):
        host = self.headers.get('Host')
        return host in self.server.hostnames and self.headers.get('Origin', 'http://' + host) == 'http://' + host

    def do_GET(self):
        if not self.permitted():
            self.send_json({'error': 'Доступ только с этого компьютера.'}, 403)
            return
        path = urlsplit(self.path)
        try:
            if path.path == '/api/state':
                self.send_json(self.server.archive.snapshot())
            elif path.path.startswith('/api/scan/'):
                _, _, _, doc_id, action = path.path.split('/')
                pdf, filename = self.server.archive.scan(int(doc_id))
                if action in ('pdf', 'download'):
                    self.response(pdf, 'application/pdf', attachment=filename if action == 'download' else None)
                elif action == 'page':
                    number = int(parse_qs(path.query).get('n', ['1'])[0])
                    with fitz.open(stream=pdf, filetype='pdf') as doc:
                        if not 1 <= number <= len(doc):
                            raise ValueError('Страница не найдена.')
                        self.response(doc[number - 1].get_pixmap(dpi=100, alpha=False).tobytes('png'), 'image/png')
                else:
                    raise KeyError()
            else:
                raise KeyError()
        except (KeyError, ValueError):
            self.send_json({'error': 'Страница или скан не найдены.'}, 404)

    def body(self, limit):
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= limit:
            raise ValueError('Размер файла превышает лимит или файл пуст.')
        result = self.rfile.read(length)
        if len(result) != length:
            raise ValueError('Не удалось прочитать входные данные целиком.')
        return result

    def do_POST(self):
        if not self.permitted() or self.headers.get('X-Archive-Demo') != '1':
            self.send_json({'error': 'Запрос отклонён.'}, 403)
            return
        try:
            if self.path.startswith('/api/preview?'):
                pdf = self.body(MAX_SIZE)
                count = validate_pdf(pdf)
                number = int(parse_qs(urlsplit(self.path).query).get('n', ['1'])[0])
                if not 1 <= number <= count:
                    raise ValueError('Страница не найдена.')
                with fitz.open(stream=pdf, filetype='pdf') as document:
                    png = document[number - 1].get_pixmap(dpi=100, alpha=False).tobytes('png')
                self.send_json({'page_count': count, 'png_base64': base64.b64encode(png).decode('ascii')})
            elif self.path == '/api/cards/save':
                values = json.loads(self.body(MAX_SIZE * 4 // 3 + 10000))
                if not isinstance(values, dict):
                    raise ValueError('Некорректные реквизиты дела.')
                card_id = values.get('card_id')
                if card_id is not None and (type(card_id) is not int or card_id < 1):
                    raise ValueError('Некорректный номер дела.')
                pdf, count = None, 0
                filename = values.get('filename', '')
                if values.get('pdf_base64'):
                    try:
                        pdf = base64.b64decode(values['pdf_base64'], validate=True)
                    except (binascii.Error, ValueError, TypeError) as error:
                        raise ValueError('Не удалось прочитать PDF.') from error
                    if not isinstance(filename, str):
                        raise ValueError('Выберите PDF.')
                    filename = filename.replace('\\', '/').split('/')[-1]
                    if not filename.lower().endswith('.pdf') or len(filename) > 200:
                        raise ValueError('Выберите PDF.')
                    count = validate_pdf(pdf)
                self.send_json(self.server.archive.save_card(fields=values.get('fields', {}),
                               card_id=card_id, pdf=pdf, filename=filename, page_count=count))
            else:
                self.send_json({'error': 'Действие не найдено.'}, 404)
        except (ValueError, RuntimeError) as error:
            self.send_json({'error': str(error)}, 400)


def validate_pdf(pdf):
    if not pdf or len(pdf) > MAX_SIZE or b'%PDF-' not in pdf[:1024]:
        raise ValueError('Выберите PDF размером не более 16 МБ.')
    try:
        with fitz.open(stream=pdf, filetype='pdf') as document:
            if document.needs_pass or not 1 <= len(document) <= MAX_PAGES:
                raise ValueError('Допустим PDF без пароля, от одной до восьми страниц.')
            if any(max(page.rect.width, page.rect.height) > 1600 for page in document):
                raise ValueError('Страница слишком велика для макета.')
            return len(document)
    except (RuntimeError, fitz.FileDataError) as error:
        raise ValueError('Не удалось открыть PDF.') from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=HERE / 'data' / 'archive.sqlite3')
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), Handler) as http:
        http.archive = Archive(args.db.resolve())
        http.hostnames = {f'127.0.0.1:{http.server_port}', f'localhost:{http.server_port}'}
        print(f'Archive storage: http://127.0.0.1:{http.server_port}/', flush=True)
        http.serve_forever()


if __name__ == '__main__':
    main()
