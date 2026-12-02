"""Independent document OCR checks in our automation application."""
import os
import re
import tempfile
import unicodedata
from datetime import date
from pathlib import Path
from threading import Lock

import fitz

from json_review.compare import comparable_number
from will_automation.comparison import MODERN_NUMBER

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ('fio', 'birth_date', 'will_date', 'number')
OCR_DATA = ROOT / "screen_automation" / "ocr-data"
INFERENCE_LOCK = Lock()

MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
ORDINALS = dict(enumerate(
    'первого второго третьего четвертого пятого шестого седьмого восьмого девятого десятого одиннадцатого '
    'двенадцатого тринадцатого четырнадцатого пятнадцатого шестнадцатого семнадцатого восемнадцатого девятнадцатого'.split(), 1))
ORDINALS.update(zip(range(20, 100, 10),
    'двадцатого тридцатого сорокового пятидесятого шестидесятого семидесятого восьмидесятого девяностого'.split()))
TENS = dict(zip(range(20, 100, 10),
    'двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто'.split()))
NUMERIC_DATE = r'\d{1,2}[./-]\d{1,2}[./-]\d{4}'
SHORT_NUMBER = r'[1-9][0-9]{0,4}|[1-9][вгеилмнпс]-[0-9]{1,5}'
DASHES = str.maketrans('‐‑‒–—−', '------')
OCR_SEPARATORS = r"[\s,.;:«»\"'()]+"
BIRTH_NAME_GAP = 19
OCR_NUMBER_CHARS = {'0': '[0оo]', '1': '[1іil|]', '2': '[2z]', '5': '[5s]',
                    '6': '[6б]', '8': '[8вb]', '9': '[9g]', 'н': '[нnh]',
                    '/': r'\s*[/\\]\s*', '-': r'\s*-\s*'}


def text(value):
    return ' '.join(unicodedata.normalize('NFKC', value).translate(DASHES).split())


def lower(value):
    return text(value).casefold().replace('ё', 'е')


def day_words(day):
    if day in ORDINALS:
        return ORDINALS[day]
    return TENS[day // 10 * 10] + ' ' + ORDINALS[day % 10]


def year_words(year):
    exact = {1700: ('тысяча семисотого', 'тысяча семьсотого'),
             1800: ('тысяча восьмисотого', 'тысяча восемьсотого'),
             1900: ('тысяча девятисотого', 'тысяча девятьсотого'),
             2000: ('двухтысячного', 'две тысячи нулевого')}
    if year in exact:
        return exact[year]
    prefix = {17: 'тысяча семьсот', 18: 'тысяча восемьсот',
              19: 'тысяча девятьсот', 20: 'две тысячи'}.get(year // 100)
    return (prefix + ' ' + day_words(year % 100),) if prefix else ()


def date_value(day, month, year):
    try:
        return date(int(year), int(month), int(day)).strftime('%d.%m.%Y')
    except ValueError:
        return ''


def canonical(field, value):
    if not isinstance(value, str):
        return ''
    value = lower(value)
    if field == 'birth_date' and value == 'none':
        return 'None'
    if field == 'fio':
        return value if re.fullmatch(r'[а-я-]+(?: [а-я-]+){1,3}', value) else ''
    if field == 'number':
        value = re.sub(r'\s+', '', value).replace('\\', '/')
        value = comparable_number(value) if '/' in value else value
        return value if value and (MODERN_NUMBER.fullmatch(value) or re.fullmatch(SHORT_NUMBER, value)) else ''
    if re.fullmatch(NUMERIC_DATE, value):
        return date_value(*re.split(r'[./-]', value))
    return ''


def phrase_pattern(value):
    tokens = (re.escape(token).replace(r'\-', r'\s*-\s*') for token in value.split())
    return r'(?<!\w)' + OCR_SEPARATORS.join(tokens) + r'(?!\w)'


def number_pattern(value):
    parts = ''.join(OCR_NUMBER_CHARS.get(char, re.escape(char)) for char in value)
    return rf'(?<![\w/\\-]){parts}(?![\w/\\-])'


def will_phrase_pattern(value):
    day, month, year = map(int, value.split('.'))
    genitive = day_words(day)
    nominative = genitive.removesuffix('третьего') + 'третье' if genitive.endswith('третьего') else genitive[:-3] + 'ое'
    # The trailing boundary also prevents a shorter day from matching inside a
    # word. The explicit prefix checks below handle compound days such as 21.
    return '|'.join(phrase_pattern(f'{form} {MONTHS[month - 1]} {written_year}')
                    for form in (genitive, nominative) for written_year in year_words(year))


def birth_pattern(value):
    if value == 'None':
        return r'\b(?:дата рождения не указана|сведения о дате рождения отсутствуют)\b'
    day, month, year = map(int, value.split('.'))
    numeric = rf'0?{day}\s*[./-]\s*0?{month}\s*[./-]\s*{year}'
    by_month = rf'0?{day}\s+{MONTHS[month - 1]}\s+{year}'
    return rf'(?<![\d./-])(?:{numeric}|{by_month})(?!\d|[./-]\d)'


def first_evidence(pages, pattern, *, reject_compound_day=False):
    for index, page in enumerate(pages, 1):
        for match in re.finditer(pattern, page):
            if reject_compound_day and re.search(r'\b(?:двадцать|тридцать)\W+$', page[:match.start()]):
                continue
            return {'page': index, 'text': match.group()}
    return None


def verify_ocr(pages, ai):
    """Find OCR evidence for each Donut answer, using the historical proximity rule."""
    pages = [lower(page.replace('№', ' № ')) for page in pages]
    values = {field: canonical(field, ai.get(field)) for field in FIELDS}
    confirmed = dict.fromkeys(FIELDS, '')
    evidence = {}
    if values['fio']:
        name_pattern = phrase_pattern(values['fio'])
        found = first_evidence(pages, name_pattern)
        if found:
            # The historical pattern allows punctuation between name tokens.
            confirmed['fio'] = values['fio']
            evidence['fio'] = found
    if 'fio' in evidence and values['birth_date'] and values['birth_date'] != 'None':
        closest = None
        for index, page in enumerate(pages, 1):
            names = list(re.finditer(name_pattern, page))
            for dob in re.finditer(birth_pattern(values['birth_date']), page):
                previous = next((name for name in reversed(names) if name.end() <= dob.start()), None)
                if previous:
                    gap = dob.start() - previous.end()
                    if closest is None or gap < closest['gap']:
                        closest = {'page': index, 'text': dob.group(), 'gap': gap}
        if closest:
            evidence['birth_date'] = closest
            if closest['gap'] <= BIRTH_NAME_GAP:
                confirmed['birth_date'] = values['birth_date']
    if values['will_date']:
        words = will_phrase_pattern(values['will_date'])
        found = first_evidence(pages, words, reject_compound_day=True) if words else None
        if found:
            confirmed['will_date'] = values['will_date']
            evidence['will_date'] = found
    if values['number']:
        found = first_evidence(pages, number_pattern(values['number']))
        if found:
            confirmed['number'] = values['number']
            evidence['number'] = found
    return confirmed, evidence


def read_ocr(pdf, ai):
    """Render PDFs to Tesseract. Search only the text read from the scan."""
    with fitz.open(stream=pdf, filetype='pdf') as doc:
        pages = []
        for page in doc:
            page_text = page.get_textpage_ocr(language='rus+eng', dpi=250, full=True, tessdata=str(OCR_DATA))
            pages.append(page.get_text(textpage=page_text))
    return verify_ocr(pages, ai)


