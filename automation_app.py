"""Our separate AI automation and monitoring window; the archive stays untouched."""
from __future__ import annotations
import argparse
from datetime import datetime
import json
from pathlib import Path
import queue
import subprocess
import threading
import uuid

from screen_automation.bootstrap import ROOT, dump
from screen_automation import win_input as win
win.dpi_aware()

import fitz
from PIL import Image, ImageTk
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from screen_automation.checks import FIELDS, valid_fields
from screen_automation.control import Stopped
from screen_automation.pipeline import Pipeline

LABELS = {'fio': 'ФИО', 'birth_date': 'Дата рождения', 'will_date': 'Дата составления', 'number': 'Реестровый номер'}
STATUSES = {'pending': 'В очереди', 'recognizing': 'ИИ распознаёт', 'checking': 'Проверка OCR',
            'filling': 'Заполнение архива', 'saved': 'Сохранено', 'saved_by_operator': 'Подтверждено оператором',
            'skipped': 'Пропущено', 'failed': 'Ошибка', 'stopped': 'Остановлено', 'uncertain': 'Проверить сохранение'}


class AutomationApp:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.files = list(args.pdf or [])
        self.records = [{} for _ in self.files]
        self.pipeline = None
        self.thread = None
        self.events = queue.Queue()
        self.pending_review = None
        self.resume = None
        self.page = 0
        self.selected = 0
        self.photo = None
        self.profile_path = args.profile or ROOT / 'screen_automation/archive_screen_profile.json'
        settings = json.loads((ROOT / 'settings.json').read_text(encoding='utf-8')) if (ROOT / 'settings.json').exists() else {}
        self.models = Path(args.models or settings.get('models', ROOT / 'models/donut_final_2000'))
        self.mode = tk.StringVar(value='Новое дело' if args.mode == 'new' else 'Прикрепить к существующему')
        self.device = tk.StringVar(value=args.device)
        self.status = tk.StringVar(value='Выберите PDF. Архив заполняется через экран, отдельно от этой программы.')
        self.phase = tk.StringVar(value='Готово к работе')
        self.model_label = tk.StringVar(value=str(self.models))
        self.values = {key: tk.StringVar() for key in FIELDS}
        self.allow_edit = tk.BooleanVar()
        self.saved_confirmed = tk.BooleanVar()
        self.checked = tk.BooleanVar()
        if args.resume_session:
            saved = json.loads((args.resume_session / 'session.json').read_text(encoding='utf-8'))
            self.resume = args.resume_session
            self.files = [Path(record['pdf']) for record in saved['documents']]
            self.records = saved['documents']
            self.models = Path(saved['models']); self.model_label.set(str(self.models))
            self.mode.set('Новое дело' if saved['mode'] == 'new' else 'Прикрепить к существующему')
            self.device.set(saved['device'])
        root.title('Will AI — автоматизация архива')
        root.geometry('1380x900'); root.minsize(1120, 760)
        root.configure(bg='#f2f5fa')
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.build()
        self.refresh_queue()
        root.after(100, self.poll)

    def build(self):
        style = ttk.Style(); style.theme_use('clam')
        style.configure('.', font=('Segoe UI', 10))
        style.configure('TButton', padding=(10, 7))
        header = tk.Frame(self.root, bg='#15233d', padx=20, pady=14); header.pack(fill='x')
        tk.Label(header, text='WILL AI', font=('Segoe UI', 19, 'bold'), bg='#15233d', fg='white').pack(side='left')
        tk.Label(header, text='  /  Автоматизация и отслеживание', font=('Segoe UI', 13), bg='#15233d', fg='#b9c8df').pack(side='left')
        ttk.Button(header, text='Открыть электронный архив', command=self.open_archive).pack(side='right')
        toolbar = ttk.Frame(self.root, padding=(12, 8)); toolbar.pack(fill='x')
        self.pick = ttk.Button(toolbar, text='Добавить PDF', command=self.choose_files); self.pick.pack(side='left')
        self.pick_folder = ttk.Button(toolbar, text='Папка PDF', command=self.choose_folder); self.pick_folder.pack(side='left', padx=5)
        self.mode_box = ttk.Combobox(toolbar, textvariable=self.mode, state='readonly', width=27,
                                   values=['Новое дело', 'Прикрепить к существующему']); self.mode_box.pack(side='left', padx=5)
        self.start_button = ttk.Button(toolbar, text='Начать обработку', command=self.start); self.start_button.pack(side='left', padx=5)
        self.pause_button = ttk.Button(toolbar, text='Пауза · F8', command=self.pause, state='disabled'); self.pause_button.pack(side='left')
        self.stop_button = ttk.Button(toolbar, text='Остановить · F9', command=self.stop, state='disabled'); self.stop_button.pack(side='left', padx=5)
        self.resume_button = ttk.Button(toolbar, text='Продолжить сеанс', command=self.resume_session); self.resume_button.pack(side='right')
        settings = ttk.Frame(self.root, padding=(12, 0, 12, 8)); settings.pack(fill='x')
        self.model_button = ttk.Button(settings, text='Модели…', command=self.choose_models); self.model_button.pack(side='left')
        ttk.Label(settings, textvariable=self.model_label, width=80).pack(side='left', padx=8)
        self.device_box = ttk.Combobox(settings, textvariable=self.device, state='readonly', width=7, values=['auto', 'cuda', 'cpu']); self.device_box.pack(side='right', padx=4)
        self.profile_button = ttk.Button(settings, text='Настройка экрана', command=self.configure_screen); self.profile_button.pack(side='right')
        panes = ttk.Panedwindow(self.root, orient='horizontal'); panes.pack(fill='both', expand=True, padx=12)
        left = ttk.Frame(panes); center = ttk.Frame(panes); right = ttk.Frame(panes, padding=(10, 0))
        panes.add(left, weight=1); panes.add(center, weight=3); panes.add(right, weight=3)
        ttk.Label(left, text='Документы', font=('Segoe UI', 11, 'bold')).pack(anchor='w', pady=5)
        self.tree = ttk.Treeview(left, columns=('status',), show='tree headings', height=14)
        self.tree.heading('#0', text='PDF'); self.tree.heading('status', text='Состояние')
        self.tree.column('#0', width=150, minwidth=90); self.tree.column('status', width=130, minwidth=90)
        self.tree.pack(fill='both', expand=True); self.tree.bind('<<TreeviewSelect>>', self.select_document)
        ttk.Label(center, text='Исходный скан', font=('Segoe UI', 11, 'bold')).pack(anchor='w', pady=5)
        self.canvas = tk.Canvas(center, bg='#dfe5eb', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True); self.canvas.bind('<Configure>', lambda _: self.render_pdf())
        navigation = ttk.Frame(center); navigation.pack(fill='x', pady=5)
        ttk.Button(navigation, text='Предыдущая страница', command=lambda: self.turn(-1)).pack(side='left')
        self.page_label = ttk.Label(navigation, text='0 / 0'); self.page_label.pack(side='left', padx=8)
        ttk.Button(navigation, text='Следующая', command=lambda: self.turn(1)).pack(side='right')
        ttk.Label(right, text='Наша проверка и управление', font=('Segoe UI', 11, 'bold')).pack(anchor='w', pady=5)
        notebook = ttk.Notebook(right); notebook.pack(fill='both', expand=True)
        form = ttk.Frame(notebook, padding=10); raw = ttk.Frame(notebook); log = ttk.Frame(notebook)
        notebook.add(form, text='Данные и решение'); notebook.add(raw, text='Ответы ИИ / OCR'); notebook.add(log, text='Ход работы')
        self.entries = []
        for key in FIELDS:
            ttk.Label(form, text=LABELS[key]).pack(anchor='w', pady=(6, 2))
            entry = ttk.Entry(form, textvariable=self.values[key], font=('Segoe UI', 11), state='readonly'); entry.pack(fill='x'); self.entries.append(entry)
        self.review_message = tk.Text(form, height=5, wrap='word', bg='#fff7e9', relief='flat', font=('Segoe UI', 10))
        self.review_message.pack(fill='both', expand=True, pady=8); self.review_message.insert('1.0', 'Здесь появятся расхождения и запросы нашей программы.'); self.review_message.configure(state='disabled')
        ttk.Checkbutton(form, text='Я сверил реквизиты со сканом', variable=self.checked).pack(anchor='w')
        ttk.Checkbutton(form, text='Разрешаю исправить реквизиты существующего дела', variable=self.allow_edit).pack(anchor='w')
        ttk.Checkbutton(form, text='Подтверждаю сохранение в архиве', variable=self.saved_confirmed).pack(anchor='w')
        decisions = ttk.Frame(form); decisions.pack(fill='x', pady=8)
        self.approve_button = ttk.Button(decisions, text='Продолжить с этими данными', command=lambda: self.decide('continue'), state='disabled'); self.approve_button.pack(side='left')
        self.skip_button = ttk.Button(decisions, text='Пропустить PDF', command=lambda: self.decide('skip'), state='disabled'); self.skip_button.pack(side='left', padx=5)
        self.raw = tk.Text(raw, wrap='word', font=('Consolas', 10), state='disabled'); self.raw.pack(fill='both', expand=True)
        self.log = tk.Text(log, wrap='word', font=('Consolas', 9), state='disabled'); self.log.pack(fill='both', expand=True)
        footer = ttk.Frame(self.root, padding=(14, 8)); footer.pack(fill='x')
        self.progress = ttk.Progressbar(footer, maximum=100); self.progress.pack(fill='x')
        ttk.Label(footer, textvariable=self.phase, font=('Segoe UI', 10, 'bold')).pack(anchor='w', pady=(5, 0))
        ttk.Label(footer, textvariable=self.status, wraplength=1320).pack(anchor='w')
        ttk.Label(footer, text='F8 — пауза/продолжение · F9 — аварийная остановка · Исходные PDF не перемещаются').pack(anchor='w', pady=(3, 0))

    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def open_archive(self):
        subprocess.Popen([str(ROOT / 'WillArchive.exe')], cwd=ROOT)

    def choose_files(self):
        chosen = filedialog.askopenfilenames(parent=self.root, title='PDF для обработки', filetypes=[('PDF', '*.pdf')])
        if chosen:
            self.files = list(dict.fromkeys(self.files + [Path(path) for path in chosen])); self.records = [{} for _ in self.files]; self.resume = None; self.refresh_queue()

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self.root, title='Папка с PDF')
        if folder:
            self.files = sorted(Path(folder).glob('*.pdf'), key=lambda p: p.name.casefold()); self.records = [{} for _ in self.files]; self.resume = None; self.refresh_queue()

    def choose_models(self):
        selected = filedialog.askdirectory(parent=self.root, initialdir=self.models, title='Папка с экспортами моделей')
        if selected:
            self.models = Path(selected); self.model_label.set(str(self.models))

    def refresh_queue(self):
        self.tree.delete(*self.tree.get_children())
        for index, pdf in enumerate(self.files):
            self.tree.insert('', 'end', iid=str(index), text=Path(pdf).name, values=(STATUSES.get(self.records[index].get('status', 'pending'), 'В очереди'),))
        if self.files:
            self.tree.selection_set(str(min(self.selected, len(self.files) - 1)))

    def select_document(self, _=None):
        selected = self.tree.selection()
        if not selected:
            return
        if self.pending_review:
            expected = str(self.pending_review['index'])
            if selected != (expected,):
                self.tree.selection_set(expected)
            return
        self.selected = int(selected[0]); self.page = 0
        record = self.records[self.selected]
        for key in FIELDS:
            self.values[key].set(record.get('values', {}).get(key, ''))
        self.render_pdf()

    def render_pdf(self):
        if not self.files or not self.canvas.winfo_exists():
            return
        try:
            with fitz.open(self.files[self.selected]) as pdf:
                self.page = min(max(0, self.page), len(pdf) - 1)
                page = pdf[self.page]
                scale = min(max(200, self.canvas.winfo_width() - 18) / page.rect.width,
                            max(200, self.canvas.winfo_height() - 18) / page.rect.height, 2)
                pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                image = Image.frombytes('RGB', [pixmap.width, pixmap.height], pixmap.samples)
                self.photo = ImageTk.PhotoImage(image); image.close()
                self.canvas.delete('all'); self.canvas.create_image(self.canvas.winfo_width() // 2, 8, image=self.photo, anchor='n')
                self.page_label.configure(text=f'{self.page + 1} / {len(pdf)}')
        except Exception as error:
            self.status.set('Не удалось показать PDF: ' + str(error))

    def turn(self, delta):
        self.page += delta; self.render_pdf()

    def resume_session(self):
        path = filedialog.askopenfilename(parent=self.root, title='Сохранённый session.json', initialdir=ROOT / 'runs', filetypes=[('Сеанс', 'session.json')])
        if not path:
            return
        try:
            state = json.loads(Path(path).read_text(encoding='utf-8'))
            self.files = [Path(record['pdf']) for record in state['documents']]; self.records = state['documents']
            self.models = Path(state['models']); self.model_label.set(str(self.models)); self.device.set(state['device'])
            self.mode.set('Новое дело' if state['mode'] == 'new' else 'Прикрепить к существующему')
            self.resume = Path(path).parent; self.refresh_queue(); self.status.set('Сеанс загружен. Нажмите «Начать обработку».')
        except Exception as error:
            messagebox.showerror('Сеанс', str(error), parent=self.root)

    def emit(self, kind, **data):
        self.events.put((kind, data))

    def review(self, kind, message, values, control):
        event = threading.Event()
        request = {'kind': kind, 'message': message, 'values': values, 'event': event, 'index': self.pipeline.current, 'answer': None}
        self.events.put(('_review', request))
        while not event.wait(.1):
            control.check()
        control.check()
        return request['answer']

    def hide_for_screen(self, control):
        ready = threading.Event()
        self.events.put(('_hide', {'event': ready}))
        while not ready.wait(.1):
            control.check()
        control.sleep(.3)

    def set_running(self, running):
        for widget in (self.pick, self.pick_folder, self.start_button, self.model_button, self.profile_button, self.resume_button):
            widget.configure(state='disabled' if running else 'normal')
        self.mode_box.configure(state='disabled' if running else 'readonly'); self.device_box.configure(state='disabled' if running else 'readonly')
        self.pause_button.configure(state='normal' if running else 'disabled'); self.stop_button.configure(state='normal' if running else 'disabled')

    def start(self):
        if not self.files:
            messagebox.showinfo('PDF', 'Добавьте хотя бы один PDF.', parent=self.root); return
        if self.active():
            return
        try:
            session = self.resume or self.args.session or ROOT / 'runs' / ('automation_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:6])
            self.pipeline = Pipeline(self.files, self.models, session, emit=self.emit, review=self.review,
                hide=self.hide_for_screen, mode='new' if self.mode.get() == 'Новое дело' else 'existing',
                device=self.device.get(), profile=self.profile_path, target_pid=self.args.target_pid,
                resume=self.resume is not None)
            self.records = self.pipeline.state['documents']
            self.status.set('Сеанс: ' + str(session)); self.phase.set('Начало обработки'); self.progress['value'] = 0
            self.set_running(True)
            self.thread = threading.Thread(target=self.pipeline.run, daemon=True); self.thread.start()
        except Exception as error:
            messagebox.showerror('Не удалось начать', str(error), parent=self.root)

    def pause(self):
        if self.pipeline:
            self.pipeline.control.toggle_pause()

    def stop(self):
        if self.pipeline:
            self.pipeline.control.stop(); self.status.set('Остановка. Ожидается завершение текущего атомарного действия…')

    def decide(self, action):
        request = self.pending_review
        if not request:
            return
        values = {key: self.values[key].get().strip() for key in FIELDS}
        if action == 'continue':
            errors = valid_fields(values)
            if errors:
                messagebox.showwarning('Реквизиты', '\n'.join(errors), parent=self.root); return
            if request['kind'] == 'uncertain' and not self.saved_confirmed.get():
                messagebox.showwarning('Сохранение', 'Проверьте архив и отметьте подтверждение сохранения либо пропустите PDF.', parent=self.root); return
            if request['kind'] not in ('uncertain', 'selection') and not self.checked.get():
                messagebox.showwarning('Проверка', 'Отметьте, что сверили данные со сканом.', parent=self.root); return
        request['answer'] = {'action': action, 'values': values, 'allow_existing_edit': self.allow_edit.get(), 'saved_confirmed': self.saved_confirmed.get()}
        self.pending_review = None
        self.approve_button.configure(state='disabled'); self.skip_button.configure(state='disabled')
        for entry in self.entries:
            entry.configure(state='readonly')
        request['event'].set()

    def text(self, widget, value, append=False):
        widget.configure(state='normal')
        if not append:
            widget.delete('1.0', 'end')
        widget.insert('end', value); widget.see('end'); widget.configure(state='disabled')

    def poll(self):
        try:
            while True:
                kind, event = self.events.get_nowait()
                if kind == '_hide':
                    self.root.iconify(); event['event'].set(); continue
                if kind == '_review':
                    self.pending_review = event
                    self.selected = event['index']; self.tree.selection_set(str(self.selected)); self.tree.see(str(self.selected)); self.page = 0; self.render_pdf()
                    for key in FIELDS:
                        self.values[key].set(event['values'].get(key, ''))
                    for entry in self.entries:
                        entry.configure(state='normal')
                    self.checked.set(False); self.allow_edit.set(False); self.saved_confirmed.set(False)
                    self.text(self.review_message, event['message'])
                    self.approve_button.configure(state='normal'); self.skip_button.configure(state='normal')
                    self.root.deiconify(); self.root.lift(); self.root.bell(); self.phase.set('Требуется решение в нашей программе'); continue
                index = event.get('file_index')
                if index is not None and 0 <= index < len(self.files):
                    self.selected = index; self.tree.selection_set(str(index)); self.tree.see(str(index))
                    if kind == 'job_status':
                        self.tree.set(str(index), 'status', STATUSES.get(event['status'], event['status']))
                        if event['status'] == 'recognizing':
                            self.page = 0; self.render_pdf()
                        if event['status'].startswith('saved'):
                            self.progress['value'] = (index + 1) / len(self.files) * 100
                    if kind == 'values':
                        for key in FIELDS:
                            self.values[key].set(event['values'].get(key, ''))
                        self.text(self.raw, json.dumps(event, ensure_ascii=False, indent=2))
                    if kind in ('document_check', 'screen_values'):
                        self.text(self.raw, '\n\n' + json.dumps(event, ensure_ascii=False, indent=2), append=True)
                message = event.get('text') or event.get('message') or event.get('title') or kind
                if kind == 'model_event':
                    message = event.get('title') or event.get('message') or event.get('name') or event.get('model_event')
                    if event.get('model_event') in ('stage', 'validation_stage'):
                        self.phase.set(message)
                elif kind in ('step', 'status'):
                    self.phase.set(message)
                self.text(self.log, datetime.now().strftime('%H:%M:%S') + '  ' + str(message) + '\n', append=True)
                if kind == 'finished':
                    self.root.deiconify(); self.root.lift(); self.phase.set('Обработка завершена')
                    self.status.set(' · '.join(STATUSES.get(key, key) + ': ' + str(value) for key, value in event['counts'].items()) + ' · ' + str(self.pipeline.session))
                elif kind in ('fatal', 'stopped'):
                    self.root.deiconify(); self.root.lift(); self.phase.set('Ошибка' if kind == 'fatal' else 'Остановлено'); self.status.set(str(message))
                elif kind == 'run_closed':
                    self.set_running(False); self.resume = self.pipeline.session
                    self.pending_review = None; self.approve_button.configure(state='disabled'); self.skip_button.configure(state='disabled')
                    for entry in self.entries:
                        entry.configure(state='readonly')
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            if self.active() and self.pipeline:
                paused = self.pipeline.control.paused.is_set()
                self.pause_button.configure(text='Продолжить · F8' if paused else 'Пауза · F8')
                if paused:
                    self.phase.set('Пауза · F8 — продолжить, F9 — остановить')
            self.root.after(100, self.poll)

    def configure_screen(self):
        from screen_automation.profile_editor import open_editor
        open_editor(self.root, self.profile_path, self.args.target_pid)

    def close(self):
        if self.active():
            if not messagebox.askyesno('Остановка', 'Остановить обработку и закрыть окно? Сеанс останется на диске.', parent=self.root):
                return
            self.stop(); self.root.after(150, self.close_after_stop)
        else:
            self.root.destroy()

    def close_after_stop(self):
        if self.active():
            self.root.after(150, self.close_after_stop)
        else:
            self.root.destroy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pdf', type=Path, action='append')
    parser.add_argument('--models', type=Path)
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--session', type=Path)
    parser.add_argument('--resume-session', type=Path)
    parser.add_argument('--mode', choices=('new', 'existing'), default='new')
    parser.add_argument('--device', choices=('auto', 'cpu', 'cuda'), default='auto')
    parser.add_argument('--target-pid', type=int)
    args = parser.parse_args()
    root = tk.Tk(); AutomationApp(root, args); root.mainloop()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        (ROOT / 'automation_startup_error.log').write_text(traceback.format_exc(), encoding='utf-8')
        raise
