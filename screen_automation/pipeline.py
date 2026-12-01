"""Our real PDF -> model -> document checks -> screen -> saved-screen pipeline."""
from __future__ import annotations
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import queue
import subprocess
import threading
import time

from .bootstrap import ROOT, dump
from .checks import FIELDS, valid_fields, validate_document
from .control import Control, Stopped
from .screen_driver import ScreenDriver, ScreenProblem, SaveUncertain


def sha(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


class SkipDocument(Exception):
    pass


class Pipeline:
    def __init__(self, files, models, session, *, emit=lambda *a, **kw: None,
                 review=None, hide=None, mode='new', device='auto', profile=None,
                 target_pid=None, resume=False):
        self.files = [Path(path).resolve() for path in files]
        self.models = Path(models).resolve()
        self.session = Path(session).resolve()
        self.session.mkdir(parents=True, exist_ok=True)
        self.on_event = emit
        self.review = review
        self.hide = hide
        self.mode, self.device, self.pid = mode, device, target_pid
        self.profile = json.loads(Path(profile or ROOT / 'screen_automation/archive_screen_profile.json').read_text(encoding='utf-8'))
        self.control = Control(self.emit)
        self.worker = None
        self.current = None
        self.driver = None
        manifest = self.session / 'session.json'
        if resume:
            self.state = json.loads(manifest.read_text(encoding='utf-8'))
            if self.state['models'] != str(self.models) or self.state['mode'] != mode:
                raise ValueError('Для продолжения нужны тот же набор моделей и режим.')
            self.files = [Path(record['pdf']) for record in self.state['documents']]
        else:
            if manifest.exists():
                raise ValueError('Папка уже содержит сеанс. Выберите «Продолжить сеанс».')
            self.state = {'version': 1, 'created': datetime.now().astimezone().isoformat(),
                          'models': str(self.models), 'mode': mode, 'device': device,
                          'integration': 'screen_mouse_keyboard_ocr_only',
                          'profile': self.profile, 'documents': [
                              {'pdf': str(path), 'pdf_sha256': sha(path), 'status': 'pending'} for path in self.files]}
        if self.state.get('profile') != self.profile:
            self.state.setdefault('profile_history', []).append(self.state.get('profile'))
            self.state['profile'] = self.profile
        self.save()

    def save(self):
        dump(self.session / 'session.json', self.state)

    def emit(self, kind, **data):
        event = {'time': datetime.now().astimezone().isoformat(), 'event': kind, **data}
        if self.current is not None:
            event.setdefault('file_index', self.current)
        with (self.session / 'events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + '\n')
        self.on_event(kind, **data, **({} if 'file_index' in data or self.current is None else {'file_index': self.current}))

    def request_review(self, kind, message, values):
        self.emit('status', text='Ожидается решение в нашей программе: ' + message)
        if self.review is None:
            raise ScreenProblem(message)
        answer = self.review(kind, message, dict(values), self.control)
        self.control.check()
        if answer.get('action') != 'continue':
            raise SkipDocument(message)
        approved = answer.get('values', values)
        errors = valid_fields(approved)
        if errors:
            raise ScreenProblem('Исправленные значения некорректны: ' + '; '.join(errors))
        record = self.state['documents'][self.current]
        record.setdefault('operator_decisions', []).append({'kind': kind, 'reason': message,
            'values': approved, 'allow_existing_edit': bool(answer.get('allow_existing_edit')),
            'saved_confirmed': bool(answer.get('saved_confirmed')),
            'time': datetime.now().astimezone().isoformat()})
        self.save()
        if self.hide:
            self.hide(self.control)
        return answer | {'values': approved}

    def recognize(self, pdf, directory):
        self.emit('step', text='Загрузка локальных моделей и распознавание PDF')
        command = [str(ROOT / 'runtime/python.exe'), '-B', str(ROOT / 'screen_automation/recognize_worker.py'),
                   '--pdf', str(pdf), '--models', str(self.models), '--device', self.device]
        inbox = queue.Queue()
        values = dict.fromkeys(FIELDS, '')
        raw = {}
        warnings = []
        document_check = {'errors': ['Проверка OCR не завершена'], 'evidence': {}}
        with (directory / 'model_stderr.log').open('w', encoding='utf-8') as error_log:
            process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=error_log,
                                       text=True, encoding='utf-8', creationflags=subprocess.CREATE_NO_WINDOW)
            self.worker = process
            def read():
                try:
                    for line in process.stdout:
                        inbox.put(line)
                finally:
                    inbox.put(None)
            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            finished = False
            try:
                while not finished or process.poll() is None:
                    self.control.check()
                    try:
                        line = inbox.get(timeout=.1)
                    except queue.Empty:
                        continue
                    if line is None:
                        finished = True
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    kind = event.pop('event')
                    self.emit('model_event', model_event=kind, **event)
                    if kind == 'result':
                        values.update(event.get('values', {}))
                        raw[event['key']] = event.get('raw', '')
                    if kind == 'document_check':
                        document_check = event
                    if kind in ('stage_error', 'fatal') or event.get('message'):
                        warnings.append(event.get('message', 'Ошибка этапа модели'))
                if process.returncode and not warnings:
                    warnings.append('Процесс распознавания завершился с кодом ' + str(process.returncode))
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=15)
                if process.stdout:
                    process.stdout.close()
                reader.join(timeout=2)
                self.worker = None
        dump(directory / 'model_output.json', {'values': values, 'raw': raw, 'warnings': warnings})
        return values, raw, warnings, document_check

    def run(self):
        from .win_input import RunLock
        run_lock = RunLock()
        try:
            run_lock.acquire()
            for index, (pdf, record) in enumerate(zip(self.files, self.state['documents'], strict=True)):
                self.current = index
                self.driver = None
                self.control.check()
                if record['status'] in ('saved', 'saved_by_operator', 'skipped'):
                    self.emit('job_status', status=record['status'], values=record.get('values', {}))
                    continue
                if not pdf.is_file() or sha(pdf) != record['pdf_sha256']:
                    raise ValueError('PDF отсутствует или изменён после начала сеанса: ' + str(pdf))
                directory = self.session / f'{index + 1:04d}'
                directory.mkdir(exist_ok=True)
                try:
                    if record['status'] == 'uncertain':
                        self.emit('step', text='Повторная проверка сохранения по экрану без повторного ввода')
                        if self.hide:
                            self.hide(self.control)
                        self.driver = ScreenDriver(self.profile, self.control, self.emit, directory, self.pid)
                        try:
                            self.driver.connect()
                            text = self.driver.confirm_save(pdf, record['values'])
                            record.update(status='saved', screen_verified=True, saved_status=text)
                        except RuntimeError as error:
                            answer = self.request_review('uncertain', 'Предыдущий сеанс остановился около сохранения. Проверьте архив. ' + str(error), record['values'])
                            if not answer.get('saved_confirmed'):
                                raise SkipDocument('Сохранение не подтверждено')
                            record.update(status='saved_by_operator', screen_verified=False)
                        self.save(); self.emit('job_status', status=record['status'], values=record['values'])
                        continue
                    record.update(status='recognizing')
                    self.save(); self.emit('job_status', status='recognizing')
                    values, raw, warnings, document_check = self.recognize(pdf, directory)
                    record.update(model_values=dict(values), raw=raw, values=dict(values), warnings=warnings, status='checking')
                    self.save(); self.emit('values', values=values, raw=raw)
                    self.emit('step', text='Проверка реквизитов по OCR исходного PDF')
                    self.control.check()
                    errors, evidence = document_check['errors'], document_check['evidence']
                    record.update(document_check={'errors': errors, 'evidence': evidence})
                    self.save(); self.emit('document_check', errors=errors, evidence=evidence)
                    allow_edit = False
                    if warnings or errors:
                        answer = self.request_review('document', '\n'.join(warnings + errors), values)
                        values = answer['values']; allow_edit = answer.get('allow_existing_edit', False)
                    record['values'] = dict(values)
                    while True:
                        self.control.check()
                        if self.hide:
                            self.hide(self.control)
                        self.emit('job_status', status='filling')
                        record['status'] = 'filling'; self.save()
                        self.driver = ScreenDriver(self.profile, self.control, self.emit, directory, self.pid,
                            operator=lambda kind, message, fields: self.request_review(kind, message, fields))
                        try:
                            text = self.driver.fill(values, pdf, self.mode, allow_edit)
                            record.update(status='saved', screen_verified=True, saved_status=text)
                            break
                        except SaveUncertain as error:
                            record.update(status='uncertain'); self.save()
                            answer = self.request_review('uncertain', str(error), values)
                            if not answer.get('saved_confirmed'):
                                raise SkipDocument('Сохранение не подтверждено')
                            record.update(status='saved_by_operator', screen_verified=False)
                            break
                        except (ScreenProblem, RuntimeError) as error:
                            self.emit('screen_error', message=str(error))
                            answer = self.request_review('screen', str(error), values)
                            values = answer['values']; allow_edit = answer.get('allow_existing_edit', allow_edit)
                            record['values'] = dict(values)
                    self.save()
                    self.emit('job_status', status=record['status'], values=record['values'])
                except SkipDocument as error:
                    record.update(status='skipped', reason=str(error)); self.save()
                    self.emit('job_status', status='skipped', message=str(error))
                except Stopped:
                    record.update(status='uncertain' if self.driver and self.driver.saving else 'stopped')
                    self.save()
                    self.emit('job_status', status=record['status'])
                    raise
                except Exception as error:
                    record.update(status='failed', reason=str(error)); self.save()
                    self.emit('job_status', status='failed', message=str(error))
                    # Unexpected failures stop the run so no later documents are entered blindly.
                    raise
            self.current = None
            counts = dict(Counter(record['status'] for record in self.state['documents']))
            self.state['summary'] = counts; self.save(); self.emit('finished', counts=counts)
        except Stopped:
            self.current = None
            self.emit('stopped', text='Остановлено. Сеанс сохранён, исходные PDF не перемещались.')
        except Exception as error:
            self.current = None
            self.emit('fatal', message=str(error))
        finally:
            run_lock.release()
            self.current = None
            self.emit('run_closed')
