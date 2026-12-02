"""Shared destination for user-generated Excel and CSV reports."""
from pathlib import Path
from tkinter import filedialog, messagebox


REPORTS = Path(__file__).resolve().parents[1] / "Reports"


def reports_folder():
    REPORTS.mkdir(exist_ok=True)
    return REPORTS


def choose_report_file(parent, **options):
    try:
        options["initialdir"] = reports_folder()
    except OSError as exc:
        messagebox.showwarning("Папка отчётов", f"{exc}\nВыберите другую папку для сохранения.", parent=parent)
    return filedialog.asksaveasfilename(parent=parent, **options)
