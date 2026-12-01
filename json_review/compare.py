"""Compare saved Will AI results locally. No model runtime required."""
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
import unicodedata

FIELDS = (
    ('ФИО', 'testator_full_name', 'fio'),
    ('Дата рождения', 'birth_date', 'birth_date'),
    ('Дата завещания', 'will_date', 'will_date'),
    ('Реестровый номер', 'registry_numbers', 'number'),
)
MISSING = object()
LONG_PREFIX = '77/195-н/77-'
LONG_TAIL = re.compile(r'(?P<year>(?:19|20)[0-9]{2})-[0-9]+-[0-9]+\Z')
YEAR = re.compile(r'(?<![0-9])(?:19|20)[0-9]{2}(?![0-9])')


def comparable_number(value):
    """Only a slash identifies the modern form; preserve its three-part suffix."""
    if '/' not in value:
        return value
    tail = LONG_TAIL.search(value)
    if not tail:
        return None
    prefix = value[:tail.start()]
    # Never discard an earlier year or a second number in a composite string.
    if YEAR.search(prefix) or any(char in prefix for char in '|,;\n'):
        return None
    return LONG_PREFIX + tail.group()


def normalized(s):
    return unicodedata.normalize('NFC', s.strip())


def number_string(value):
    if type(value) is int:
        return str(value)
    return normalized(value) if isinstance(value, str) else ''


def present(value):
    return bool(value) and value.casefold() not in ('none', 'null')


def shown(value):
    if value is MISSING:
        return 'Нет поля'
    if isinstance(value, str):
        return value if value.strip() else 'Пустая строка'
    return json.dumps(value, ensure_ascii=False)


def compare_field(old, new, key):
    if old is MISSING or new is MISSING:
        return 'missing'
    if key == 'number':
        candidate = number_string(new)
        if not isinstance(old, list) or not present(candidate):
            return 'missing'
        comparable = comparable_number(candidate)
        if comparable is None:
            return 'missing'
        allowed = [comparable_number(number_string(item)) for item in old]
        if comparable in allowed:
            return 'yes'
        if not allowed or any(s and present(s) for s in allowed):
            return 'no'
        return 'missing'
    if key == 'birth_date':
        # In the old schema the empty DOB denotes an absent birth date. In
        # the app export a blank string is an unanswered field, "None" is explicit.
        absent_old = old is None or isinstance(old, str) and not present(normalized(old))
        if isinstance(new, str) and normalized(new).casefold() == 'none':
            if absent_old:
                return 'yes'
            return 'no' if isinstance(old, str) else 'missing'
        if absent_old and isinstance(new, str) and present(normalized(new)):
            return 'no'
    if not isinstance(old, str) or not isinstance(new, str):
        return 'missing'
    left, right = normalized(old), normalized(new)
    if not present(left) or not present(right):
        return 'missing'
    return 'yes' if left == right else 'no'


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Повтор ключа «{key}»')
        result[key] = value
    return result


def index_folder(folder):
    indexed = defaultdict(list)
    for path in folder.iterdir():
        if path.is_file() and path.suffix.casefold() == '.json':
            indexed[unicodedata.normalize('NFC', path.name).casefold()].append(path)
    return indexed


def number_year_check(ai_number, ai_will_date):
    raw = number_string(ai_number)
    if '/' not in raw:
        return None
    years = YEAR.findall(ai_will_date) if isinstance(ai_will_date, str) else []
    expected = years[0] if len(years) == 1 else ''
    if not expected:
        flag = 'missing'
    else:
        flag = 'yes' if expected in raw else 'no'
    return {'flag': flag, 'year': expected, 'raw': shown(ai_number), 'normalized': comparable_number(raw)}


def read_side(paths, label, issues):
    if not paths:
        issues.append(f'{label}: файл отсутствует')
        return {}
    if len(paths) != 1:
        issues.append(f'{label}: неоднозначные имена — ' + ', '.join(p.name for p in paths))
        return {}
    try:
        value = json.loads(paths[0].read_bytes(), object_pairs_hook=unique_keys)
        if not isinstance(value, dict):
            raise ValueError('Ожидается объект JSON')
        if value.get('_errors'):
            issues.append(f'{label}: ошибки обработки — ' + shown(value['_errors']))
        return value
    except (ValueError, OSError, RecursionError) as exc:
        issues.append(f'{label}: {exc}')
        return {}


def build_data(old_folder, new_folder):
    if old_folder.samefile(new_folder):
        raise ValueError('Выберите две разные папки.')
    old, new = index_folder(old_folder), index_folder(new_folder)
    if not old and not new:
        raise ValueError('В выбранных папках нет JSON-файлов.')
    documents = []
    for name in sorted(old.keys() | new.keys()):
        issues = []
        earlier = read_side(old.get(name), 'Старый JSON', issues)
        current = read_side(new.get(name), 'Новый JSON', issues)
        fields = []
        for _, old_key, new_key in FIELDS:
            left, right = earlier.get(old_key, MISSING), current.get(new_key, MISSING)
            fields.append([compare_field(left, right, new_key), shown(left), shown(right)])
        year_check = number_year_check(current.get('number', MISSING), current.get('will_date'))
        flags = [field[0] for field in fields]
        if year_check is not None:
            flags.append(year_check['flag'])
        status = 'yes'
        if issues or 'missing' in flags:
            status = 'missing'
        elif 'no' in flags:
            status = 'no'
        path = (old.get(name) or new[name])[0]
        documents.append({'name': path.name, 'status': status, 'fields': fields, 'issues': issues,
                          'number_year': year_check})
    documents.sort(key=lambda d: ({'no': 0, 'missing': 1, 'yes': 2}[d['status']], d['name'].casefold()))
    return {'documents': documents, 'fields': [f[0] for f in FIELDS],
            'totals': Counter(d['status'] for d in documents),
            'byField': [Counter(d['fields'][i][0] for d in documents) for i in range(len(FIELDS))],
            'oldCount': sum(map(len, old.values())), 'newCount': sum(map(len, new.values())),
            'created': datetime.now().strftime('%d.%m.%Y · %H:%M')}


def save_html(destination, data):
    template = Path(__file__).with_name('report.html').read_text(encoding='utf-8')
    payload = json.dumps(data, ensure_ascii=True, separators=(',', ':')).replace('<', '\\u003c')
    temp = None
    try:
        with NamedTemporaryFile('w', dir=destination.parent, delete=False, encoding='utf-8') as stream:
            temp = Path(stream.name)
            stream.write(template.replace('/*REPORT_DATA*/', payload))
        os.replace(temp, destination)
    finally:
        if temp:
            temp.unlink(missing_ok=True)

