"""Populate the offline comparison workbook from the same rows as the CSV."""
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Font, PatternFill

from .comparison import FIELDS, TITLES, VERSIONS


MATCH_LABELS = {'Да': 'Совпали', 'Нет': 'Расхождение', 'Нет данных': 'Нет данных'}
PDF_LABELS = {'Да': 'Полное совпадение', 'Нет': 'Есть расхождения', 'Нет данных': 'Только пропуски'}
PALETTE = {'Да': ('DCEEE8', '175C4D'), 'Нет': ('F9DFD2', '8C3E24'),
           'Нет данных': ('F9EDC8', '78571C')}


def write_line(sheet, row, values, shaded):
    fill = PatternFill('solid', fgColor='F1F5F7' if shaded else 'FFFFFF')
    for col, value in enumerate(values, 1):
        cell = sheet.cell(row, col, str(value))
        cell.data_type = 's'  # Preserve leading zeros and literal model output.
        cell.fill = fill
        cell.font = Font(name='Calibri', size=11, color='19334C')
        cell.alignment = Alignment(vertical='center', wrap_text=True)


def badge(cell, status):
    bg, fg = PALETTE[status]
    cell.fill = PatternFill('solid', fgColor=bg)
    cell.font = Font(name='Calibri', size=11, bold=True, color=fg)
    cell.alignment = Alignment(horizontal='center', vertical='center')


def write_workbook(path, rows):
    book = load_workbook(Path(__file__).with_name('report_template.xlsx'))
    overview, detail, raw = book.worksheets
    totals = Counter()
    by_field = {key: Counter() for key, _ in FIELDS}
    for index, record in enumerate(rows):
        if 6 * (index + 1) + 2 > 1048576:
            raise ValueError('Отчёт превышает предел строк Excel. Сохраните его в CSV.')
        pdf = record['Файл']
        overall = record['Все поля совпали']
        totals[overall] += 1
        for offset, (key, label) in enumerate(FIELDS):
            status = record[f'{label} — совпадение']
            by_field[key][status] += 1
            row = 3 + index * 4 + offset
            write_line(detail, row, (pdf, label, record[f'{label} A'], record[f'{label} B'],
                                    MATCH_LABELS[status], PDF_LABELS[overall]), index % 2 == 0)
            badge(detail.cell(row, 5), status)
            detail.row_dimensions[row].height = 31
        for group, version in enumerate(VERSIONS):
            for offset, title in enumerate(TITLES.values()):
                prefix = f'{version} {title} — '
                row = 3 + index * 6 + group * 3 + offset
                message = record[prefix + 'статус']
                write_line(raw, row, (pdf, VERSIONS[version], title, message,
                                      record[prefix + 'исходный ответ']), index % 2 == 0)
                if message != 'Готово':
                    badge(raw.cell(row, 2), 'Нет данных')
                raw.row_dimensions[row].height = 46

    count = sum(totals.values())
    for address, value in zip(('A5', 'C5', 'E5', 'G5'),
                              (count, totals['Да'], totals['Нет'], totals['Нет данных'])):
        overview[address] = value
    for row, (key, label) in enumerate(FIELDS, 9):
        stats = by_field[key]
        for col, value in zip(('A', 'C', 'E', 'F', 'G'),
                              (label, stats['Да'], stats['Нет'], stats['Нет данных'],
                               stats['Да'] / count if count else None)):
            overview[f'{col}{row}'] = value
        overview[f'G{row}'].number_format = '0.0%'
    overview.conditional_formatting.add('G9:G12', DataBarRule(start_type='num', start_value=0,
        end_type='num', end_value=1, color='9CCEC6', showValue=True))
    for sheet, last_col in ((detail, 'F'), (raw, 'E')):
        sheet.freeze_panes = 'B3'
        sheet.auto_filter.ref = f'A2:{last_col}{max(2, sheet.max_row)}'
    for sheet in book:
        sheet.sheet_view.showGridLines = False
    book.save(path)
