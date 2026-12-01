"""Ordinary archive form validation; no recognition or automation dependencies."""
from datetime import datetime

FIELDS = ('fio', 'birth_date', 'will_date', 'number')


def form_fields(values):
    if not isinstance(values, dict):
        raise ValueError('Заполните реквизиты дела.')
    result = {}
    for field in FIELDS:
        value = values.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 100:
            raise ValueError('Заполните все реквизиты. Если даты рождения нет, отметьте её отсутствие.')
        result[field] = ' '.join(value.split())
    for field in ('birth_date', 'will_date'):
        value = result[field]
        if field == 'birth_date' and value == 'None':
            continue
        try:
            parsed = datetime.strptime(value, '%d.%m.%Y')
        except ValueError as error:
            raise ValueError('Введите дату в формате ДД.ММ.ГГГГ.') from error
        if parsed.strftime('%d.%m.%Y') != value:
            raise ValueError('Введите дату в формате ДД.ММ.ГГГГ.')
    return result


def same_case(left, right):
    """Ordinary duplicate lookup; preserves the entered values without correcting them."""
    number = lambda value: ''.join(value.get('number', '').casefold().split())
    return number(left) == number(right) or (
        left.get('fio', '').casefold() == right.get('fio', '').casefold()
        and left.get('will_date') == right.get('will_date'))
