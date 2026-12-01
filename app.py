"""Local PDF viewer and three-model Donut inference. No network services."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import traceback

ROOT = Path(__file__).resolve().parent
# Reuse the original project's Python 3.12 packages with a fresh local interpreter.
PACKAGES = ROOT / '.venv' / 'Lib' / 'site-packages'
if PACKAGES.is_dir():
    sys.path.insert(0, str(PACKAGES))
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['TOKENIZERS_PARALLELISM'] = 'false'

from will_automation.comparison import (
    FIELDS, TITLES, VERSIONS, field_comparison, layouts, pdf_files, recognize_files, save_report,
)


from will_automation.json_export import save_document
from json_review.report_folder import choose_report_file


def emit(kind, **data):
    print(json.dumps({'event': kind, **data}, ensure_ascii=False), flush=True)


def recognize(pdf: Path, models: Path, device='auto'):
    return recognize_files([pdf], layouts(ROOT, models, False), device, emit)


def read_settings(folder):
    try:
        return json.loads((folder / 'settings.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def run_worker(args, app_dir=ROOT):
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    try:
        if args.batch_worker or args.json_worker:
            sys.stdin.reconfigure(encoding='utf-8')
            files = [Path(path) for path in json.load(sys.stdin)]
            if not files:
                raise ValueError('Папка не содержит выбранных PDF.')
        else:
            files = [Path(args.worker)]
        reference = None
        version_titles = None
        if app_dir != ROOT:
            if args.batch_worker:
                reference = Path(read_settings(ROOT).get('models', ROOT / 'models'))
            else:
                version_titles = {'A': 'Тестовые модели'}
        model_sets = layouts(ROOT, Path(args.models), compare=args.batch_worker, reference_models=reference)
        failed = recognize_files(files, model_sets, args.device, emit, version_titles=version_titles)
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        emit('fatal', message=str(exc))
        return 1
    return 2 if failed else 0


def start_gui(initial_pdf=None, *, app_dir=ROOT):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    import fitz
    from PIL import Image, ImageTk

    class Application:
        def __init__(self, window):
            self.window = window
            self.document = None
            self.batch_files = []
            self.batch_results = []
            self.batch_index = 0
            self.batch_steps = 0
            self.output_folder = None
            self.overwrite_paths = set()
            self.saved_count = 0
            self.write_errors = {}
            self.stage_title = ''
            self.batch_summary = tk.StringVar()
            self.pdf_path = None
            self.page = 0
            self.zoom = 1.0
            self.fit_mode = 'page'
            self.process = None
            self.events = queue.Queue()
            self.session = 0
            self.busy = False
            self.completed = False
            self.has_result = False
            self.cancelled = False
            self.raw = {}
            self.errors = {}
            self.render_timer = None
            self.started = 0
            self.values = {key: tk.StringVar() for key, _ in FIELDS}
            self.status = tk.StringVar(value='Откройте PDF, чтобы начать')
            self.device = tk.StringVar(value='Локальные модели · автоматический выбор GPU / CPU')
            self.filename = tk.StringVar(value='Документ не выбран')
            self.page_label = tk.StringVar(value='0 / 0')
            self.zoom_label = tk.StringVar(value='Вся страница')
            self.model_path = app_dir / 'models'
            self.device_choice = tk.StringVar(value='auto')
            config = read_settings(app_dir)
            self.model_path = Path(config.get('models', str(self.model_path)))
            self.device_choice.set(config.get('device', 'auto'))
            window.title('Will AI — тест новых моделей' if app_dir != ROOT else 'Will AI — распознавание PDF')
            window.geometry('1380x880')
            window.minsize(1000, 640)
            window.configure(bg='#f2f5fa')
            self.style()
            self.build()
            window.protocol('WM_DELETE_WINDOW', self.close)
            window.bind('<Control-o>', lambda _: self.open_pdf())
            window.bind('<Control-s>', lambda _: self.save())
            window.after(100, self.poll)
            if initial_pdf:
                window.after(200, lambda: self.open_pdf(initial_pdf))

        def style(self):
            style = ttk.Style()
            style.theme_use('clam')
            style.configure('.', font=('Segoe UI', 10), background='#f2f5fa',
                            foreground='#24334a')
            style.configure('TButton', padding=(12, 8), background='#e4eaf3',
                            borderwidth=0)
            style.map('TButton', background=[('active', '#d2ddec')])
            style.configure('Primary.TButton', background='#2864df', foreground='white')
            style.map('Primary.TButton', background=[('active', '#1f50b4'),
                                                     ('disabled', '#acbbd7')])
            style.configure('TEntry', padding=9, fieldbackground='white')
            style.configure('TNotebook', borderwidth=0)
            style.configure('TNotebook.Tab', padding=(15, 10))
            style.configure('TProgressbar', background='#2864df', troughcolor='#e1e7f0')

        def build(self):
            header = tk.Frame(self.window, bg='#15233d', padx=24, pady=17)
            header.pack(fill='x')
            tk.Label(header, text='WILL AI', bg='#15233d', fg='white',
                     font=('Segoe UI', 19, 'bold')).pack(side='left')
            tk.Label(header, text='  /  Тест новых моделей' if app_dir != ROOT else '  /  Документы', bg='#15233d', fg='#afc0df',
                     font=('Segoe UI', 13)).pack(side='left')
            tk.Label(header, text='ЛОКАЛЬНОЕ РАСПОЗНАВАНИЕ', bg='#15233d',
                     fg='#afc0df', font=('Segoe UI', 9)).pack(side='right')
            toolbar = ttk.Frame(self.window, padding=(20, 14))
            toolbar.pack(fill='x')
            self.open_button = ttk.Button(toolbar, text='Открыть PDF',
                                          style='Primary.TButton', command=self.open_pdf)
            self.open_button.pack(side='left')
            self.json_folder_button = ttk.Button(toolbar, text='Папка PDF → JSON',
                style='Primary.TButton', command=lambda: self.open_folder(export_json=True))
            self.json_folder_button.pack(side='left', padx=(8, 0))
            self.folder_button = ttk.Button(toolbar, text='Папка PDF · сравнить', command=self.open_folder)
            self.folder_button.pack(side='left', padx=(8, 0))
            self.run_button = ttk.Button(toolbar, text='Распознать повторно',
                                         command=self.run, state='disabled')
            self.run_button.pack(side='left', padx=8)
            self.stop_button = ttk.Button(toolbar, text='Остановить', command=self.stop,
                                          state='disabled')
            self.stop_button.pack(side='left')
            self.settings_button = ttk.Button(toolbar, text='Модели и устройство',
                                              command=self.settings)
            self.settings_button.pack(side='right')
            self.demo_button = ttk.Button(toolbar, text='Демо-PDF',
                command=lambda: self.open_pdf(initialdir=ROOT / 'demo_pdfs'))
            self.demo_button.pack(side='right', padx=8)
            panes = ttk.Panedwindow(self.window, orient='horizontal')
            panes.pack(fill='both', expand=True, padx=20)
            left = ttk.Frame(panes)
            right = ttk.Frame(panes, padding=(18, 0, 0, 0))
            panes.add(left, weight=3)
            panes.add(right, weight=2)
            self.window.after(100, lambda: panes.sashpos(0, int(self.window.winfo_width() * .60)))
            title = ttk.Frame(left)
            title.pack(fill='x', pady=(0, 10))
            ttk.Label(title, text='СКАН ДОКУМЕНТА', font=('Segoe UI', 10, 'bold')).pack(side='left')
            ttk.Label(left, textvariable=self.filename, wraplength=700).pack(anchor='w', pady=(0, 10))
            self.file_picker = ttk.Combobox(title, state='readonly', width=35)
            self.file_picker.bind('<<ComboboxSelected>>', lambda _: self.select_file(self.file_picker.current()))
            viewer = ttk.Frame(left)
            viewer.pack(fill='both', expand=True)
            self.canvas = tk.Canvas(viewer, background='#dde4ee', highlightthickness=0)
            vertical = ttk.Scrollbar(viewer, orient='vertical', command=self.canvas.yview)
            horizontal = ttk.Scrollbar(viewer, orient='horizontal', command=self.canvas.xview)
            self.canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
            self.canvas.grid(row=0, column=0, sticky='nsew')
            vertical.grid(row=0, column=1, sticky='ns')
            horizontal.grid(row=1, column=0, sticky='ew')
            viewer.rowconfigure(0, weight=1)
            viewer.columnconfigure(0, weight=1)
            self.canvas.bind('<Configure>', self.schedule_render)
            self.canvas.bind('<MouseWheel>', self.wheel)
            navigation = ttk.Frame(left, padding=(0, 10))
            navigation.pack(fill='x')
            ttk.Button(navigation, text='‹', width=3, command=lambda: self.turn(-1)).pack(side='left')
            ttk.Label(navigation, textvariable=self.page_label, width=10, anchor='center').pack(side='left')
            ttk.Button(navigation, text='›', width=3, command=lambda: self.turn(1)).pack(side='left')
            ttk.Button(navigation, text='−', width=3, command=lambda: self.set_zoom(-.25)).pack(side='right')
            ttk.Button(navigation, textvariable=self.zoom_label, command=self.fit).pack(side='right', padx=5)
            ttk.Button(navigation, text='+', width=3, command=lambda: self.set_zoom(.25)).pack(side='right')
            ttk.Button(navigation, text='По ширине', command=self.fit_width).pack(side='right', padx=5)
            ttk.Label(right, text='РЕЗУЛЬТАТЫ РАСПОЗНАВАНИЯ',
                      font=('Segoe UI', 10, 'bold')).pack(anchor='w', pady=(0, 10))
            self.form_hint = ttk.Label(right, text='Проверьте значения по скану. Поля можно исправить.',
                      wraplength=430)
            self.form_hint.pack(anchor='w', pady=(0, 12))
            notebook = ttk.Notebook(right)
            notebook.pack(fill='both', expand=True)
            form = ttk.Frame(notebook, padding=16)
            json_page = ttk.Frame(notebook)
            raw_page = ttk.Frame(notebook)
            notebook.add(form, text='Данные')
            notebook.add(json_page, text='JSON')
            notebook.add(raw_page, text='Ответы моделей')
            self.notebook, self.form, self.json_page = notebook, form, json_page
            self.compare_page = ttk.Frame(notebook, padding=8)
            self.compare_table = ttk.Treeview(self.compare_page,
                columns=('field', 'old', 'new', 'match'), show='headings', height=5)
            for key, label, width in [('field', 'Поле', 100), ('old', 'Прежняя A', 150),
                                      ('new', 'Новая B', 150), ('match', 'Совпали', 82)]:
                self.compare_table.heading(key, text=label)
                self.compare_table.column(key, width=width, minwidth=70, stretch=True)
            for key, _ in FIELDS:
                self.compare_table.insert('', 'end', iid=key)
            self.compare_table.pack(fill='x')
            ttk.Label(self.compare_page, textvariable=self.batch_summary, wraplength=420).pack(anchor='w', pady=10)
            self.field_entries = []
            for key, label in FIELDS:
                ttk.Label(form, text=label, font=('Segoe UI', 10, 'bold')).pack(anchor='w', pady=(12, 5))
                entry = ttk.Entry(form, textvariable=self.values[key], font=('Segoe UI', 12))
                entry.pack(fill='x')
                self.field_entries.append(entry)
                self.values[key].trace_add('write', lambda *_: self.update_json())
            ttk.Label(form, text='ФИО и даты — верх первой страницы.\nНомер — низ первой и вторая страница.\nОдин PDF должен содержать один документ.',
                      wraplength=390, foreground='#65738a').pack(anchor='w', pady=(25, 0))
            ttk.Label(form, text='Пустое поле — ещё нет результата.\nNone — модель не нашла значение.',
                      wraplength=390, foreground='#65738a').pack(anchor='w', pady=(12, 0))
            self.json_text = self.text_widget(json_page)
            self.raw_text = self.text_widget(raw_page)
            actions = ttk.Frame(right, padding=(0, 12, 0, 10))
            actions.pack(fill='x')
            self.save_button = ttk.Button(actions, text='Сохранить JSON',
                                          style='Primary.TButton', command=self.save, state='disabled')
            self.save_button.pack(side='left')
            self.copy_button = ttk.Button(actions, text='Копировать', command=self.copy, state='disabled')
            self.copy_button.pack(side='left', padx=8)
            self.csv_button = ttk.Button(actions, text='Сохранить отчёт…', command=self.export_batch,
                                         style='Primary.TButton')
            footer = ttk.Frame(self.window, padding=(20, 8, 20, 14))
            footer.pack(fill='x')
            self.progress = ttk.Progressbar(footer, maximum=3)
            self.progress.pack(fill='x', pady=(0, 8))
            ttk.Label(footer, textvariable=self.status, wraplength=1250).pack(anchor='w')
            ttk.Label(footer, textvariable=self.device, foreground='#65738a').pack(anchor='w', pady=(4, 0))
            self.update_json()

        def text_widget(self, parent):
            widget = tk.Text(parent, wrap='word', font=('Consolas', 10),
                             bg='white', fg='#24334a', borderwidth=0, padx=12, pady=12)
            scroll = ttk.Scrollbar(parent, command=widget.yview)
            widget.configure(yscrollcommand=scroll.set)
            scroll.pack(side='right', fill='y')
            widget.pack(fill='both', expand=True)
            widget.configure(state='disabled')
            return widget

        def replace_text(self, widget, text):
            widget.configure(state='normal')
            widget.delete('1.0', 'end')
            widget.insert('1.0', text)
            widget.configure(state='disabled')

        def data(self):
            return {key: var.get() for key, var in self.values.items()}

        def update_json(self):
            if hasattr(self, 'json_text'):
                self.replace_text(self.json_text, json.dumps(self.data(), ensure_ascii=False, indent=2))

        def open_folder(self, export_json=False):
            if self.busy:
                return
            folder = filedialog.askdirectory(parent=self.window, title='Папка с PDF')
            if not folder:
                return
            try:
                files = pdf_files(Path(folder))
            except OSError as exc:
                messagebox.showerror('Не удалось прочитать папку', str(exc))
                return
            if not files:
                messagebox.showinfo('Папка пуста', 'В выбранной папке нет PDF.')
                return
            count = simpledialog.askinteger('Количество PDF',
                f'В папке {len(files)} PDF. Сколько обработать?\nФайлы выбираются по имени.',
                initialvalue=len(files), minvalue=1, maxvalue=len(files), parent=self.window)
            if count is None:
                return
            output = None
            if export_json:
                selected = filedialog.askdirectory(parent=self.window, title='Отдельная папка для JSON')
                if not selected:
                    return
                output = Path(selected).resolve()
                if output == Path(folder).resolve():
                    messagebox.showerror('Папка для JSON', 'Выберите отдельную папку для результатов.')
                    return
            self.output_folder = output
            self.batch_files = files[:count]
            self.batch_index = 0
            self.batch_results = [{} for _ in self.batch_files]
            self.file_picker.configure(values=[pdf.name for pdf in self.batch_files])
            self.file_picker.pack(side='right', padx=8)
            self.notebook.hide(self.form)
            self.notebook.hide(self.json_page)
            self.compare_table.configure(displaycolumns=('field', 'old') if output else '#all')
            self.compare_table.heading('old', text='Результат' if output else 'Прежняя A')
            self.notebook.insert(0, self.compare_page, text='Результат' if output else 'Сравнение')
            self.notebook.select(self.compare_page)
            self.form_hint.configure(text=f'Папка результатов: {output}' if output else
                                     'Выберите файл над сканом, чтобы увидеть ответы обеих моделей.')
            self.save_button.pack_forget()
            self.copy_button.pack_forget()
            if output:
                self.csv_button.pack_forget()
            else:
                self.csv_button.pack(side='left')
            self.run_button.configure(text='Повторить серию')
            self.select_file(0)
            self.set_busy(False)
            self.run()

        @property
        def model_count(self):
            return 3 if self.output_folder else 6

        def select_file(self, index):
            if index < 0 or index >= len(self.batch_files):
                return
            self.batch_index = index
            self.file_picker.current(index)
            path = self.batch_files[index]
            if self.document is not None:
                self.document.close()
            self.document = None
            self.pdf_path = path
            self.page, self.zoom, self.fit_mode = 0, 1.0, 'page'
            self.zoom_label.set('Вся страница')
            self.page_label.set('0 / 0')
            self.filename.set(path.name)
            try:
                self.document = fitz.open(path)
                self.document.load_page(0)
            except Exception as exc:
                if self.document is not None:
                    self.document.close()
                self.document = None
                self.filename.set(f'{path.name} · Просмотр недоступен: {exc}')
            self.render()
            self.show_comparison()

        def show_comparison(self):
            record = self.batch_results[self.batch_index]
            for key, label in FIELDS:
                self.compare_table.item(key, values=(label, *field_comparison(record, key)))
            self.batch_summary.set(f'Файл {self.batch_index + 1} из {len(self.batch_files)} · '
                                   f'обработано моделей: {len(record)} из {self.model_count}')
            versions = {'A': 'Тестовые модели'} if self.output_folder and app_dir != ROOT else VERSIONS
            details = {f'{versions[v]} · {TITLES[t]}': event.get('raw', '') if 'message' not in event
                       else {'ошибка': event['message'], 'ответ': event.get('raw', '')}
                       for (v, t), event in record.items()}
            if self.batch_index in self.write_errors:
                details['Сохранение JSON'] = self.write_errors[self.batch_index]
            self.replace_text(self.raw_text, json.dumps(details, ensure_ascii=False, indent=2))

        def export_batch(self):
            if self.busy or not self.batch_files:
                return
            path = choose_report_file(parent=self.window, title='Сохранить сравнение моделей',
                initialfile='Сравнение моделей', defaultextension='.xlsx',
                filetypes=[('Отчёт Excel', '*.xlsx'), ('CSV', '*.csv')])
            if path:
                try:
                    save_report(path, self.batch_files, self.batch_results)
                    self.status.set('Отчёт сохранён: ' + path)
                except (OSError, ValueError) as exc:
                    messagebox.showerror('Не удалось сохранить отчёт', str(exc))

        def open_pdf(self, path=None, initialdir=None):
            if self.busy:
                return
            initialdir = initialdir or (self.pdf_path.parent if self.pdf_path else
                ROOT / 'demo_pdfs' if (ROOT / 'demo_pdfs').is_dir() else ROOT)
            path = path or filedialog.askopenfilename(title='Выберите PDF',
                initialdir=str(initialdir), filetypes=[('PDF', '*.pdf')])
            if not path:
                return
            candidate = None
            try:
                candidate = fitz.open(path)
                if not candidate.is_pdf:
                    raise ValueError('Выберите файл PDF.')
                if candidate.needs_pass:
                    raise ValueError('PDF защищён паролем. Сохраните копию без пароля и откройте её.')
                if not len(candidate):
                    raise ValueError('PDF не содержит страниц.')
                candidate.load_page(0)
            except Exception as exc:
                if candidate is not None:
                    candidate.close()
                messagebox.showerror('Не удалось открыть PDF', str(exc))
                return
            if self.batch_files:
                self.batch_files = []
                self.batch_results = []
                self.output_folder = None
                self.file_picker.pack_forget()
                self.notebook.hide(self.compare_page)
                self.notebook.insert(0, self.form, text='Данные')
                self.notebook.insert(1, self.json_page, text='JSON')
                self.notebook.select(self.form)
                self.form_hint.configure(text='Проверьте значения по скану. Поля можно исправить.')
                self.csv_button.pack_forget()
                self.save_button.pack(side='left')
                self.copy_button.pack(side='left', padx=8)
                self.run_button.configure(text='Распознать повторно')
            if self.document is not None:
                self.document.close()
            self.document = candidate
            self.pdf_path = Path(path).resolve()
            self.page, self.zoom = 0, 1.0
            self.fit_mode = 'page'
            self.filename.set(self.pdf_path.name)
            self.zoom_label.set('Вся страница')
            self.has_result = False
            self.raw, self.errors = {}, {}
            for var in self.values.values():
                var.set('')
            self.set_busy(False)
            self.render()
            self.run()

        def schedule_render(self, _=None):
            if self.render_timer:
                self.window.after_cancel(self.render_timer)
            self.render_timer = self.window.after(130, self.render)

        def render(self):
            self.render_timer = None
            self.canvas.delete('all')
            if self.document is None:
                self.canvas.create_text(max(100, self.canvas.winfo_width() // 2),
                    max(100, self.canvas.winfo_height() // 2),
                    text='Откройте PDF\n\nСкан появится здесь', justify='center',
                    fill='#64748b', font=('Segoe UI', 16))
                return
            try:
                page = self.document.load_page(self.page)
                width = max(250, self.canvas.winfo_width() - 32)
                height = max(100, self.canvas.winfo_height() - 32)
                base = width / page.rect.width
                if self.fit_mode == 'page':
                    base = min(base, height / page.rect.height)
                scale = min(base * self.zoom, 3.5,
                            8000 / max(page.rect.width, page.rect.height))
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
                image = Image.frombytes('RGB', (pix.width, pix.height), pix.samples)
                self.photo = ImageTk.PhotoImage(image)
                x = max(16, (self.canvas.winfo_width() - pix.width) // 2)
                self.canvas.create_image(x, 16, image=self.photo, anchor='nw')
                self.canvas.configure(scrollregion=(0, 0, max(x + pix.width + 16,
                                      self.canvas.winfo_width()), pix.height + 32))
                if self.fit_mode == 'page' and self.zoom == 1.0:
                    self.canvas.xview_moveto(0)
                    self.canvas.yview_moveto(0)
                self.page_label.set(f'{self.page + 1} / {len(self.document)}')
            except Exception as exc:
                self.canvas.create_text(24, 24, anchor='nw', text=f'Ошибка просмотра: {exc}',
                                        width=500, fill='#a63434')

        def wheel(self, event):
            if event.state & 0x4:
                self.set_zoom(.25 if event.delta > 0 else -.25)
            else:
                self.canvas.yview_scroll(-int(event.delta / 120), 'units')

        def turn(self, delta):
            if self.document is not None:
                self.page = min(max(0, self.page + delta), len(self.document) - 1)
                self.render()
                self.canvas.yview_moveto(0)

        def set_zoom(self, delta):
            self.zoom = min(3.0, max(.5, self.zoom + delta))
            self.zoom_label.set(f'{round(self.zoom * 100)}%')
            self.render()

        def fit(self):
            self.zoom = 1.0
            self.fit_mode = 'page'
            self.zoom_label.set('Вся страница')
            self.render()

        def fit_width(self):
            self.zoom = 1.0
            self.fit_mode = 'width'
            self.zoom_label.set('Вся страница')
            self.render()

        def set_busy(self, busy):
            self.busy = busy
            for button in (self.open_button, self.folder_button, self.json_folder_button, self.settings_button, self.demo_button):
                button.configure(state='disabled' if busy else 'normal')
            self.run_button.configure(state='normal' if self.pdf_path and not busy else 'disabled')
            self.stop_button.configure(state='normal' if busy else 'disabled')
            self.csv_button.configure(state='normal' if not busy and self.batch_steps and self.batch_files else 'disabled')
            for entry in self.field_entries:
                entry.configure(state='readonly' if busy else 'normal')
            for button in (self.save_button, self.copy_button):
                button.configure(state='normal' if self.has_result and not busy else 'disabled')

        def run(self):
            if self.busy or not self.pdf_path:
                return
            from will_automation.model_layout import ModelLayout
            errors = ModelLayout.from_models_dir(self.model_path).validate()
            if errors:
                self.status.set('Модели не найдены. Укажите папку в «Модели и устройство».')
                self.run_button.configure(state='normal')
                messagebox.showerror('Проверьте папку моделей', '\n'.join(errors))
                return
            self.overwrite_paths = set()
            if self.output_folder:
                self.overwrite_paths = {self.output_folder / pdf.with_suffix('.json').name
                                        for pdf in self.batch_files
                                        if (self.output_folder / pdf.with_suffix('.json').name).exists()}
                if self.overwrite_paths and not messagebox.askyesno('Заменить готовые JSON?',
                        f'В папке уже есть {len(self.overwrite_paths)} файлов с такими именами. Заменить их?',
                        default='no', parent=self.window):
                    self.status.set('Запуск отменён. Существующие JSON сохранены.')
                    return
            self.saved_count = 0
            self.write_errors = {}
            self.session += 1
            session = self.session
            self.raw, self.errors = {}, {}
            self.completed, self.has_result, self.cancelled = False, False, False
            for var in self.values.values():
                var.set('')
            self.replace_text(self.raw_text, 'Ожидание ответов моделей…')
            self.started = time.monotonic()
            self.batch_steps = 0
            if self.batch_files:
                self.batch_results = [{} for _ in self.batch_files]
                self.show_comparison()
            self.progress.configure(maximum=self.model_count * len(self.batch_files) if self.batch_files else 3, value=0)
            self.set_busy(True)
            self.status.set('Загрузка библиотек и проверка устройства…')
            self.device.set('Автоматический выбор GPU / CPU' if self.device_choice.get() == 'auto' else 'CPU')
            try:
                interpreter = Path(sys.executable).with_name('python.exe')
                mode = ['--worker', str(self.pdf_path)]
                if self.batch_files:
                    mode = ['--json-worker' if self.output_folder else '--batch-worker']
                entry = app_dir / ('viewer.py' if app_dir != ROOT else 'app.py')
                command = [str(interpreter), str(entry), *mode, '--models', str(self.model_path),
                           '--device', self.device_choice.get()]
                with open(app_dir / 'last_run.log', 'w', encoding='utf-8') as log:
                    self.process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=log,
                        stdin=subprocess.PIPE if self.batch_files else subprocess.DEVNULL,
                        text=True, encoding='utf-8', errors='replace', cwd=ROOT,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except Exception as exc:
                self.set_busy(False)
                self.status.set(f'Не удалось запустить распознавание: {exc}')
                messagebox.showerror('Ошибка запуска', str(exc))
                return
            process = self.process

            files = [str(pdf) for pdf in self.batch_files]
            def read_events():
                try:
                    if files:
                        try:
                            with process.stdin:
                                json.dump(files, process.stdin, ensure_ascii=False)
                        except (BrokenPipeError, OSError):
                            pass
                    for line in process.stdout:
                        try:
                            self.events.put((session, json.loads(line)))
                        except ValueError:
                            pass  # Some third-party packages print non-protocol messages.
                    code = process.wait()
                    self.events.put((session, {'event': 'exit', 'code': code}))
                finally:
                    process.stdout.close()
            threading.Thread(target=read_events, daemon=True).start()

        def poll(self):
            try:
                while True:
                    session, event = self.events.get_nowait()
                    if session == self.session:
                        self.handle(event)
            except queue.Empty:
                pass
            self.window.after(100, self.poll)

        def handle(self, event):
            kind = event.get('event')
            if self.cancelled and kind != 'exit':
                return
            if self.batch_files:
                if kind == 'stage':
                    self.stage_title = event['title']
                    self.status.set(f"Модель {event['index'] + 1}/{self.model_count} · {self.stage_title} · загрузка…")
                    return
                if kind in ('result', 'stage_error'):
                    index = event['file_index']
                    self.batch_results[index][event['version'], event['key']] = event
                    self.batch_steps += 1
                    self.progress.configure(value=self.batch_steps)
                    self.status.set(f'{self.stage_title} · PDF {index + 1}/{len(self.batch_files)} · '
                                    f'{self.batch_files[index].name}')
                    if self.output_folder and len(self.batch_results[index]) == self.model_count:
                        dest = self.output_folder / self.batch_files[index].with_suffix('.json').name
                        try:
                            save_document(dest, self.batch_results[index], overwrite=dest in self.overwrite_paths)
                            self.saved_count += 1
                        except OSError as exc:
                            self.write_errors[index] = str(exc)
                    if index == self.batch_index:
                        self.show_comparison()
                    if event.get('message'):
                        self.errors.setdefault(event['title'], event['message'])
                    return
                if kind == 'done':
                    self.completed = True
                    return
            if kind == 'device':
                self.device.set('Устройство: ' + event['name'])
            elif kind == 'stage':
                self.progress.configure(value=event['index'])
                self.status.set(f"Этап {event['index'] + 1} из 3 · {event['title']} · загрузка и распознавание…")
            elif kind == 'result':
                self.has_result = True
                for key, value in event['values'].items():
                    if key in self.values:
                        self.values[key].set(str(value))
                self.raw[event['key']] = {'raw': event['raw'], 'seconds': event['seconds']}
                if event.get('message'):
                    self.errors[event['key']] = event['message']
                    self.raw[event['key']]['статус'] = event['message']
                self.refresh_raw()
            elif kind in ('stage_error', 'fatal'):
                key = event.get('key', 'fatal')
                self.errors[key] = event['message']
                self.raw[key] = {'error': event['message'], 'raw': event.get('raw', '')}
                self.refresh_raw()
            elif kind == 'done':
                self.completed = True
                self.progress.configure(value=3)
            elif kind == 'exit':
                self.process = None
                self.set_busy(False)
                seconds = round(time.monotonic() - self.started)
                if self.cancelled:
                    self.status.set(f'Остановлено. Сохранено JSON: {self.saved_count} из {len(self.batch_files)}.'
                                    if self.output_folder else 'Остановлено. Полученные результаты сохранены на экране.')
                elif self.output_folder and self.completed:
                    affected = sum(any(item.get('message') for item in rec.values()) for rec in self.batch_results)
                    self.status.set(f'Сохранено JSON: {self.saved_count} из {len(self.batch_files)}. '
                                    f'Требуют сверки: {affected}. Папка: {self.output_folder}')
                    if self.write_errors:
                        first, detail = next(iter(self.write_errors.items()))
                        messagebox.showerror('Ошибка записи JSON',
                            f'Не сохранено файлов: {len(self.write_errors)}.\n{self.batch_files[first].name}: {detail}')
                elif self.batch_files and self.completed and self.errors and 'fatal' not in self.errors:
                    affected = sum(any(item.get('message') for item in rec.values()) for rec in self.batch_results)
                    self.status.set(f'Готово. Требуют сверки {affected} из {len(self.batch_files)} PDF. '
                                    'Подробности во вкладке «Ответы моделей» и в отчёте.')
                elif self.errors:
                    self.status.set('Обработка завершена с ошибками. См. «Ответы моделей» и last_run.log.')
                    messagebox.showwarning('Не все поля распознаны',
                        '\n\n'.join(self.errors.values())[:2000] + '\n\nПодробности: last_run.log')
                elif not self.completed or event['code'] != 0:
                    self.status.set('Процесс прерван. Подробности: last_run.log')
                    messagebox.showerror('Ошибка распознавания',
                        'Процесс завершился до получения всех результатов. См. last_run.log в папке программы.')
                else:
                    self.status.set(f'Готово за {seconds} с. Проверьте данные по скану перед сохранением.')

        def refresh_raw(self):
            self.replace_text(self.raw_text, json.dumps(self.raw, ensure_ascii=False, indent=2))

        def stop(self):
            if self.process and self.process.poll() is None:
                self.cancelled = True
                self.process.terminate()
                self.stop_button.configure(state='disabled')
                self.status.set('Остановка распознавания…')

        def save(self):
            if self.batch_files or not self.has_result or self.busy:
                return
            path = filedialog.asksaveasfilename(title='Сохранить результат',
                initialfile=self.pdf_path.stem + '.json', defaultextension='.json',
                filetypes=[('JSON', '*.json')])
            if path:
                try:
                    Path(path).write_text(json.dumps(self.data(), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                    self.status.set('Результат сохранён: ' + str(path))
                except OSError as exc:
                    messagebox.showerror('Ошибка сохранения', str(exc))

        def copy(self):
            if self.has_result and not self.busy:
                self.window.clipboard_clear()
                self.window.clipboard_append(json.dumps(self.data(), ensure_ascii=False, indent=2))
                self.status.set('JSON скопирован в буфер обмена.')

        def settings(self):
            dialog = tk.Toplevel(self.window)
            dialog.title('Модели и устройство')
            dialog.geometry('680x340')
            dialog.minsize(600, 340)
            dialog.transient(self.window)
            dialog.grab_set()
            body = ttk.Frame(dialog, padding=20)
            body.pack(fill='both', expand=True)
            ttk.Label(body, text='Папка моделей или папка exports с четырьмя моделями').pack(anchor='w')
            path = tk.StringVar(value=str(self.model_path))
            ttk.Entry(body, textvariable=path).pack(fill='x', pady=8)
            def browse():
                chosen = filedialog.askdirectory(parent=dialog, title='Выберите папку models')
                if chosen:
                    path.set(chosen)
            ttk.Button(body, text='Выбрать папку…', command=browse).pack(anchor='w')
            device = tk.StringVar(value=self.device_choice.get())
            ttk.Radiobutton(body, text='Автоматически: NVIDIA CUDA, иначе CPU',
                            variable=device, value='auto').pack(anchor='w', pady=(12, 4))
            ttk.Radiobutton(body, text='Только CPU (медленнее)', variable=device, value='cpu').pack(anchor='w')
            def save_settings():
                selected = Path(path.get()).expanduser().resolve()
                from will_automation.model_layout import ModelLayout
                errors = ModelLayout.from_models_dir(selected).validate()
                if errors:
                    messagebox.showerror('Проверьте папку моделей', '\n'.join(errors), parent=dialog)
                    return
                try:
                    (app_dir / 'settings.json').write_text(json.dumps({'models': str(selected),
                        'device': device.get()}, ensure_ascii=False, indent=2), encoding='utf-8')
                except OSError as exc:
                    messagebox.showerror('Ошибка сохранения настроек', str(exc), parent=dialog)
                    return
                self.model_path = selected
                self.device_choice.set(device.get())
                dialog.destroy()
            ttk.Button(body, text='Сохранить', command=save_settings,
                       style='Primary.TButton').pack(anchor='e')

        def close(self):
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            if self.document is not None:
                self.document.close()
            self.window.destroy()

    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    window = tk.Tk()
    Application(window)
    window.mainloop()


def main(app_dir=ROOT):
    parser = argparse.ArgumentParser()
    parser.add_argument('pdf', nargs='?')
    parser.add_argument('--worker')
    parser.add_argument('--batch-worker', action='store_true')
    parser.add_argument('--json-worker', action='store_true')
    parser.add_argument('--models', default=read_settings(app_dir).get('models', str(app_dir / 'models')))
    parser.add_argument('--device', default='auto', choices=['auto', 'cpu'])
    args = parser.parse_args()
    if args.worker or args.batch_worker or args.json_worker:
        return run_worker(args, app_dir)
    try:
        start_gui(args.pdf, app_dir=app_dir)
    except Exception:
        error = traceback.format_exc()
        (app_dir / 'startup_error.log').write_text(error, encoding='utf-8')
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, error[-2500:], 'Will AI — ошибка запуска', 0x10)
        except Exception:
            pass
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
