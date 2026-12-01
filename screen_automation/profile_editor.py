"""Screenshot and client-coordinate editor for adapting our program on another laptop."""
import json
from pathlib import Path
import subprocess
import tkinter as tk
from tkinter import messagebox, ttk
from PIL import ImageTk

from .bootstrap import ROOT, dump
from . import win_input as win


def open_editor(root, path, target_pid=None):
    dialog = tk.Toplevel(root); dialog.title('Will AI — настройка экрана'); dialog.geometry('1250x830')
    profile = json.loads(Path(path).read_text(encoding='utf-8'))
    instruction = tk.StringVar(value='Снимите главный экран и карточку. Щелчок по изображению показывает координаты клиента. Исправьте точки и области справа.')
    ttk.Label(dialog, textvariable=instruction, wraplength=1200).pack(fill='x', padx=10, pady=8)
    toolbar = ttk.Frame(dialog); toolbar.pack(fill='x', padx=10)
    panes = ttk.Panedwindow(dialog, orient='horizontal'); panes.pack(fill='both', expand=True, padx=10, pady=8)
    canvas = tk.Canvas(panes, bg='#dfe5eb'); editor = tk.Text(panes, width=48, font=('Consolas', 10), wrap='none')
    panes.add(canvas, weight=3); panes.add(editor, weight=2)
    editor.insert('1.0', json.dumps(profile, ensure_ascii=False, indent=2))
    state = {'photo': None, 'scale': 1, 'size': None}
    def snapshot(card=False):
        try:
            choices = win.windows(profile['title'], target_pid)
            if len(choices) != 1:
                raise ValueError('Откройте одно целевое окно архива.')
            hwnd = choices[0]['hwnd']
            dialog.withdraw(); root.iconify()
            def capture():
                try:
                    win.activate(hwnd)
                    if card:
                        win.hotkey(hwnd, 0x11, 0x4E)
                    else:
                        win.hotkey(hwnd, 0x1B)
                    def read():
                        try:
                            image = win.capture(hwnd)
                            geometry = win.geometry(hwnd)
                            scale = min(850 / image.width, 670 / image.height)
                            resized = image.resize((round(image.width * scale), round(image.height * scale)))
                            state.update(scale=scale, size=image.size, photo=ImageTk.PhotoImage(resized))
                            canvas.delete('all'); canvas.create_image(0, 0, anchor='nw', image=state['photo'])
                            resized.close(); image.close()
                            instruction.set('Клиент: ' + str(geometry['client_size']) + ', DPI: ' + str(geometry['dpi']) + '. Запишите эти значения и координаты в профиль. Сохранение не подтверждает правильность калибровки.')
                        except Exception as error:
                            instruction.set(str(error))
                        finally:
                            root.deiconify(); dialog.deiconify(); dialog.lift()
                    dialog.after(450, read)
                except Exception as error:
                    root.deiconify(); dialog.deiconify(); messagebox.showerror('Снимок', str(error), parent=dialog)
            dialog.after(200, capture)
        except Exception as error:
            dialog.deiconify(); messagebox.showerror('Снимок', str(error), parent=dialog)
    def point(event):
        if state['size']:
            instruction.set(f'Точка клиента: [{round(event.x / state["scale"])}, {round(event.y / state["scale"])}]. Области OCR задаются [left, top, right, bottom].')
    canvas.bind('<Button-1>', point)
    def save():
        try:
            changed = json.loads(editor.get('1.0', 'end'))
            for key in profile['points']:
                assert len(changed['points'][key]) == 2, key
            for key in profile['regions']:
                left, top, right, bottom = changed['regions'][key]
                assert 0 <= left < right <= changed['client_size'][0] and 0 <= top < bottom <= changed['client_size'][1], key
            assert changed['dpi'] > 0
            dump(path, changed); profile.update(changed)
            instruction.set('Профиль сохранён. Проверьте один документ в тестовой базе перед рабочим запуском.')
        except Exception as error:
            messagebox.showerror('Профиль', 'Некорректная конфигурация: ' + str(error), parent=dialog)
    ttk.Button(toolbar, text='Снимок списка дел', command=lambda: snapshot(False)).pack(side='left')
    ttk.Button(toolbar, text='Снимок новой карточки', command=lambda: snapshot(True)).pack(side='left', padx=6)
    ttk.Button(toolbar, text='Сохранить профиль', command=save).pack(side='right')
