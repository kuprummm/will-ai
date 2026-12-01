"""Model-major local inference and the comparison CSV used by the desktop viewer."""
from __future__ import annotations

import csv
from pathlib import Path
import os
import re
import sys
import tempfile
import time
import traceback

from .model_layout import ModelLayout

FIELDS = [('fio', 'ФИО'), ('birth_date', 'Дата рождения'),
          ('will_date', 'Дата завещания'), ('number', 'Реестровый номер')]
TASKS = {'fio': 'name', 'birth_date': 'scan', 'will_date': 'scan', 'number': 'number'}
TITLES = {'name': 'ФИО', 'scan': 'Даты', 'number': 'Номер'}
VERSIONS = {'A': 'Прежняя A', 'B': 'Новая B'}
MODERN_NUMBER = re.compile(r'77/195-н/77-(?:201[89]|20[2-9][0-9])-[1-9][0-9]{0,2}-[1-9][0-9]{0,4}')


def pdf_files(folder):
    return sorted((p for p in folder.iterdir() if p.suffix.casefold() == '.pdf' and p.is_file()),
                  key=lambda p: (p.name.casefold(), p.name))


def layouts(root, models, compare, *, reference_models=None):
    result = {'A': ModelLayout.from_models_dir(models)}
    if compare and reference_models is not None:
        result = {'A': ModelLayout.from_models_dir(reference_models), 'B': result['A']}
    elif compare:
        exports = root / 'experiments' / 'donut_independent_b' / 'exports'
        scan = exports / 'date_neutral_ft_v1' / 'candidate'
        name = exports / 'name_double_ft_v1' / 'candidate'
        number = exports / 'number_run_ft_v1' / 'candidate'
        result['B'] = ModelLayout(scan, scan, number, number, name, name)
    for version, layout in result.items():
        errors = layout.validate()
        if errors:
            raise ValueError(VERSIONS[version] + '\n' + '\n'.join(errors))
    return result


def looks_modern_number(value: str, raw: str = '') -> bool:
    """Route by the general model's answer, including a damaged modern prefix."""
    text = ''.join(value.lower().split()).replace('–', '-').replace('—', '-')
    # The native parser trims everything outside the first/last digit. A trailing
    # slash in a truncated "77/" is evidence too, unlike the slash in "</s>".
    decoded = re.sub(r'<[^>]*>', '', raw)
    return ('/' in text or bool(re.search(r'\d\s*/|/\s*\d', decoded))
            or bool(re.search(r'77\d{2,3}-?н|(?:19|20)\d{2}-\d+-\d+', text)))


def _stage_results(files, indices, key, factory, model, processor, device):
    options = {'start_fraction': .55} if key == 'number' else {'page_fraction': .4}
    extractor = factory(model, processor, device=device, precision='fp16', dpi=200, **options)
    try:
        try:
            extractor.runtime.load()
        except Exception as exc:
            traceback.print_exc()
            for index in indices:
                yield index, 'stage_error', {'message': str(exc), 'raw': ''}
            return
        for index in indices:
            raw = ''
            started = time.perf_counter()
            try:
                with extractor.prepare(files[index]) as image:
                    generated = extractor.runtime.generate(image)
                raw = generated.raw
                parsed = extractor.parse_generated(generated)
                values = parsed if key == 'scan' else {('fio' if key == 'name' else 'number'): parsed}
                result = dict(values=values, raw=raw, seconds=round(time.perf_counter() - started, 2))
                missing = [label for field, label in FIELDS if field in values and not values[field]]
                if missing:
                    result['message'] = 'Неполный ответ. Нет значения для поля: ' + ', '.join(missing)
                yield index, 'result', result
            except Exception as exc:
                print(f'{files[index].name} · {exc}', file=sys.stderr)
                traceback.print_exc()
                yield index, 'stage_error', {'message': str(exc), 'raw': raw}
    finally:
        extractor.runtime.close()


def recognize_files(files, model_sets, device, emit, *, version_titles=None):
    import torch
    from .ai import NameExtractor, ScanExtractor, NumberExtractor

    chosen = ('cuda' if torch.cuda.is_available() else 'cpu') if device == 'auto' else device
    emit('device', name=torch.cuda.get_device_name(0) if chosen == 'cuda' else 'CPU')
    factories = {'name': NameExtractor, 'scan': ScanExtractor, 'number': NumberExtractor}
    failed = 0
    for group, (version, layout) in enumerate(model_sets.items()):
        for step, (key, factory) in enumerate(factories.items()):
            title = f'{(version_titles or VERSIONS)[version]} · {TITLES[key]}'
            stage = group * len(factories) + step
            emit('stage', key=key, title=title, index=stage)
            routed = {}
            for index, kind, result in _stage_results(
                    files, range(len(files)), key, factory, getattr(layout, key + '_model'),
                    getattr(layout, key + '_processor'), chosen):
                if (key == 'number' and layout.modern_number and kind == 'result'
                        and looks_modern_number(result['values']['number'], result['raw'])):
                    routed[index] = result
                    continue
                emit(kind, key=key, version=version, file_index=index, title=title, **result)
                failed += kind == 'stage_error'
            if routed:
                title += ' · проверка современных номеров'
                emit('stage', key=key, title=title, index=stage)
                for index, kind, result in _stage_results(files, routed, key, factory, layout.modern_number,
                                                          layout.modern_number, chosen):
                    general = routed[index]
                    raw = f"Общая модель\n{general['raw']}\n\nМодель современных номеров\n{result['raw']}"
                    if kind == 'result':
                        result['seconds'] = round(result['seconds'] + general['seconds'], 2)
                    specialist_valid = kind == 'result' and MODERN_NUMBER.fullmatch(result['values']['number'])
                    if not specialist_valid:
                        if MODERN_NUMBER.fullmatch(general['values']['number']):
                            kind = 'result'
                            result = {**general, 'seconds': result.get('seconds', general['seconds']),
                                      'message': 'Ответ модели длинных номеров некорректен. Показан ответ общей модели.'}
                        elif kind == 'result':
                            result['values'] = {'number': ''}
                            result['message'] = 'Современный номер не подтверждён. Проверьте скан вручную.'
                    result['raw'] = raw
                    emit(kind, key=key, version=version, file_index=index, title=title, **result)
                    failed += kind == 'stage_error'
    emit('done', failed=failed)
    return failed


def field_comparison(results, field):
    values = []
    for version in VERSIONS:
        event = results.get((version, TASKS[field]), {})
        values.append(event.get('values', {}).get(field, ''))
    left, right = values
    match = 'Нет данных' if not left or not right else ('Да' if left == right else 'Нет')
    return left, right, match


def report_rows(files, results):
    for pdf, record in zip(files, results, strict=True):
        row = {'Файл': pdf.name}
        differences, missing = [], []
        for key, label in FIELDS:
            left, right, match = field_comparison(record, key)
            row[f'{label} A'] = left
            row[f'{label} B'] = right
            row[f'{label} — совпадение'] = match
            if match == 'Нет':
                differences.append(label)
            elif match == 'Нет данных':
                missing.append(label)
        row['Все поля совпали'] = 'Нет' if differences else 'Нет данных' if missing else 'Да'
        row['Расходятся поля'] = ', '.join(differences)
        row['Нет ответа по полям'] = ', '.join(missing)
        for version in VERSIONS:
            for task, title in TITLES.items():
                event = record.get((version, task), {})
                row[f'{version} {title} — исходный ответ'] = event.get('raw', '')
                row[f'{version} {title} — статус'] = event.get('message', 'Готово' if event else 'Не обработано')
        yield row


def save_report(path, files, results):
    temp_path = None
    path = Path(path)
    rows = report_rows(files, results)
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp_path = stream.name
        if path.suffix.lower() == '.xlsx':
            from .excel_report import write_workbook
            write_workbook(temp_path, rows)
        else:
            headers = ['Файл', 'Все поля совпали', 'Расходятся поля', 'Нет ответа по полям']
            for _, label in FIELDS:
                headers.extend([f'{label} A', f'{label} B', f'{label} — совпадение'])
            for version in VERSIONS:
                for title in TITLES.values():
                    headers.extend([f'{version} {title} — исходный ответ', f'{version} {title} — статус'])
            with open(temp_path, 'w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=headers, delimiter=';')
                writer.writeheader()
                writer.writerows(rows)
        os.replace(temp_path, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
