"""Production integration uses visible pixels and actual input, never archive internals."""
from __future__ import annotations
import json
from pathlib import Path
import subprocess
import time
import re

from .bootstrap import ROOT
from .checks import checkbox_checked, image_text, mismatches, read_screen_fields, saved_status
from . import win_input as win


class ScreenProblem(RuntimeError):
    pass


class SaveUncertain(ScreenProblem):
    pass


class ScreenDriver:
    def __init__(self, profile, control, emit, evidence, pid=None, operator=None):
        self.profile = profile
        self.control = control
        self.emit = emit
        self.evidence = Path(evidence)
        self.evidence.mkdir(parents=True, exist_ok=True)
        self.pid = pid
        self.hwnd = None
        self.operator = operator
        self.saving = False

    def connect(self):
        self.control.check()
        choices = win.windows(self.profile['title'], self.pid)
        if not choices:
            if self.pid is not None:
                raise ScreenProblem('Тестовое окно архива закрыто.')
            subprocess.Popen([str(ROOT / 'WillArchive.exe')], cwd=ROOT)
            deadline = time.monotonic() + 15
            while not choices and time.monotonic() < deadline:
                self.control.sleep(.2)
                choices = win.windows(self.profile['title'])
        if len(choices) != 1:
            raise ScreenProblem('Должно быть открыто одно целевое окно архива. Сейчас: ' + str(len(choices)))
        self.hwnd = choices[0]['hwnd']
        win.activate(self.hwnd)
        actual = win.geometry(self.hwnd)
        if actual['client_size'] != self.profile['client_size'] or actual['dpi'] != self.profile['dpi']:
            raise ScreenProblem('Нужна калибровка экрана. Фактически: ' + str(actual) +
                                '; профиль: ' + str(self.profile['client_size']) + ', DPI ' + str(self.profile['dpi']))
        self.control.sleep(.3)

    def capture(self, name=None):
        self.control.check()
        image = win.capture(self.hwnd)
        if name:
            image.save(self.evidence / (name + '.png'))
        return image

    def click(self, target, double=False):
        self.control.check()
        win.click(self.hwnd, self.profile['points'][target], double)
        self.control.sleep(self.profile.get('delay', .25))

    def type(self, target, value):
        self.click(target)
        self.control.check()
        win.hotkey(self.hwnd, 0x11, 0x41)
        win.type_text(self.hwnd, str(value))
        self.control.sleep(self.profile.get('delay', .25))

    def text(self, image, region):
        with image.crop(self.profile['regions'][region]) as crop:
            return image_text(crop)

    def wait_page(self, word):
        deadline = time.monotonic() + self.profile.get('timeout', 18)
        while time.monotonic() < deadline:
            with self.capture() as image:
                text = self.text(image, 'heading').casefold()
            if word in text:
                return
            self.control.sleep(.25)
        raise ScreenProblem('Не подтверждён экран «' + word + '». Проверьте окно архива.')

    def list_page(self):
        self.control.check()
        win.hotkey(self.hwnd, 0x1B)
        self.control.sleep(.3)
        self.wait_page('дела')

    def prepare_form(self, values, mode, allow_existing_edit=False):
        self.connect()
        self.list_page()
        if mode == 'new':
            self.click('new_case')
            self.wait_page('новое дело')
            return
        self.type('search', values['number'])
        self.control.sleep(.35)
        with self.capture('search_results') as image:
            first = self.text(image, 'list_first')
            second = self.text(image, 'list_second')
        if not first.strip():
            raise ScreenProblem('Поиск не показал дело. Проверьте номер и экран архива.')
        if second.strip():
            if self.operator is None:
                raise ScreenProblem('Найдено несколько дел. Выбор нужен в нашей программе.')
            self.operator('selection', 'Найдено несколько дел. Выберите нужную строку в архиве и продолжите.', values)
            win.activate(self.hwnd)
            self.click('open_case')
        else:
            self.click('first_row', double=True)
        self.wait_page('дело')
        with self.capture('existing_case') as image:
            current = read_screen_fields(image, self.profile['regions'])
            attachment = self.text(image, 'attachment')
        if 'скан:' in attachment.casefold():
            raise ScreenProblem('К выбранному делу уже прикреплён скан. Повторное сохранение остановлено.')
        differences = mismatches(current, values)
        if differences and not allow_existing_edit:
            raise ScreenProblem('Реквизиты выбранного дела расходятся с ответом ИИ: ' + ', '.join(differences) + '. На экране: ' + str(current))

    def enter_fields(self, values, pdf):
        self.emit('step', text='Ввод реквизитов в окно архива')
        self.type('fio', values['fio'])
        with self.capture() as image:
            checked = checkbox_checked(image, self.profile['regions']['absent'])
        wanted_absent = values['birth_date'] == 'None'
        if checked != wanted_absent:
            self.click('absent')
        if not wanted_absent:
            self.type('birth_date', values['birth_date'])
        self.type('will_date', values['will_date'])
        self.type('number', values['number'])
        self.type('pdf_path', str(Path(pdf).resolve()))
        self.control.sleep(.3)
        with self.capture('filled_before_save') as image:
            actual = read_screen_fields(image, self.profile['regions'])
        self.emit('screen_values', values=actual)
        different = mismatches(actual, values)
        if different:
            raise ScreenProblem('OCR заполненных полей не совпал: ' + ', '.join(different) + '. Прочитано: ' + str(actual))

    def confirm_save(self, expected_pdf, expected_values=None):
        import fitz
        with fitz.open(expected_pdf) as source:
            expected_pages = len(source)
        clean_filename = lambda value: ''.join(ch for ch in value.casefold() if ch.isalnum())
        deadline = time.monotonic() + self.profile.get('timeout', 18)
        texts = []
        while time.monotonic() < deadline:
            with self.capture() as image:
                text = self.text(image, 'status')
                if saved_status(text):
                    attachment = self.text(image, 'attachment')
                    page_label = self.text(image, 'page_count')
                    count = re.search(r'\d+\s*/\s*(\d+)', page_label)
                    visible_name = attachment.split(':', 1)[-1].strip()
                    visible_stem = visible_name.rsplit('.', 1)[0]
                    fields_ok = expected_values is None or not mismatches(
                        read_screen_fields(image, self.profile['regions']), expected_values)
                    if (clean_filename(Path(expected_pdf).stem) == clean_filename(visible_stem)
                            and count and int(count[1]) == expected_pages):
                        if not fields_ok:
                            image.save(self.evidence / 'save_unconfirmed.png')
                            raise SaveUncertain('На сохранённой карточке не совпали реквизиты. Требуется проверка.')
                        image.save(self.evidence / 'saved.png')
                        from .bootstrap import dump
                        dump(self.evidence / 'screen_confirmation.json', {
                            'saved_status': text, 'attachment_ocr': attachment, 'page_label_ocr': page_label,
                            'expected_filename': Path(expected_pdf).name, 'expected_pages': expected_pages})
                        self.saving = False
                        return text
                    text += '; файл: ' + attachment + '; страницы: ' + page_label
                    image.save(self.evidence / 'save_unconfirmed.png')
            texts.append(text)
            self.control.sleep(.2)
        raise SaveUncertain('Нажатие сохранения выполнено, но подтверждение на экране не прочитано. Не нажимайте сохранить повторно вслепую. Последний статус: ' + (texts[-1] if texts else ''))

    def fill(self, values, pdf, mode='new', allow_existing_edit=False):
        self.saving = False
        self.prepare_form(values, mode, allow_existing_edit)
        self.enter_fields(values, pdf)
        self.emit('step', text='Сохранение и проверка результата по экрану')
        self.saving = True
        self.click('save')
        try:
            return self.confirm_save(pdf, values)
        except SaveUncertain:
            raise
        except RuntimeError as error:
            raise SaveUncertain('После нажатия сохранения проверка экрана прервалась: ' + str(error)) from error
