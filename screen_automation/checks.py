"""Our validation gates. Never import anything from the target archive."""
from __future__ import annotations
from datetime import datetime
import io
import re
import unicodedata

from .bootstrap import ROOT
from .document_checks import FIELDS, canonical, read_ocr


def normalize(field, value):
    value = unicodedata.normalize('NFC', str(value or '')).strip()
    if field == 'birth_date' and value.casefold() in ('none', 'null', 'отсутствует', 'сведения отсутствуют'):
        return 'None'
    if field in ('fio', 'number'):
        return ''.join(value.casefold().replace('ё', 'е').replace('–', '-').replace('—', '-').split())
    return re.sub(r'\s+', '', value).replace('/', '.').replace('-', '.')


def valid_fields(values):
    errors = []
    for field in FIELDS:
        value = values.get(field, '')
        if not isinstance(value, str) or not value or not canonical(field, value):
            errors.append('Некорректное или пустое поле: ' + field)
    if '/' in values.get('number', '') and canonical('number', values['number']):
        if values['number'].split('-')[2] != values.get('will_date', '')[-4:]:
            errors.append('Год длинного номера расходится с датой составления')
    return errors


def validate_document(pdf, values):
    errors = valid_fields(values)
    evidence = {}
    try:
        confirmed, evidence = read_ocr(pdf.read_bytes(), values)
        for field in FIELDS:
            if field == 'birth_date' and canonical(field, values.get(field)) == 'None':
                # None is an allowed model answer, not an OCR claim about the scan.
                evidence[field] = {'status': 'skipped', 'reason': 'model_returned_none'}
                continue
            if not confirmed[field] or normalize(field, confirmed[field]) != normalize(field, values.get(field)):
                errors.append('OCR документа не подтвердил ' + field)
    except Exception as error:
        errors.append('Не удалось выполнить OCR документа: ' + str(error))
    return errors, evidence


def image_text(image, language='rus', dpi=144):
    """OCR only screenshot pixels, using the locally supplied Tesseract data."""
    import fitz
    stream = io.BytesIO()
    image.convert('RGB').save(stream, format='PNG')
    with fitz.open() as pdf:
        page = pdf.new_page(width=image.width, height=image.height)
        page.insert_image(page.rect, stream=stream.getvalue())
        textpage = page.get_textpage_ocr(language=language, dpi=dpi, full=True,
                                      tessdata=str(ROOT / 'screen_automation/ocr-data'))
        return page.get_text(textpage=textpage).strip()


def read_screen_fields(image, regions):
    result = {}
    for field in FIELDS:
        crop = image.crop(regions[field])
        # White margins keep tiny native textbox glyphs away from the OCR page boundary.
        from PIL import Image
        canvas = Image.new('RGB', (crop.width + 40, crop.height + 40), 'white')
        canvas.paste(crop, (20, 20))
        result[field] = ' '.join(image_text(canvas).split())
        canvas.close(); crop.close()
    if checkbox_checked(image, regions['absent']):
        result['birth_date'] = 'None'
    return result


def checkbox_checked(image, region):
    crop = image.crop(region).convert('RGB')
    count = sum(1 for r, g, b in crop.getdata() if b > 120 and b > r * 1.25 and g > r * 1.1)
    crop.close()
    return count >= 15


def mismatches(actual, expected):
    return [field for field in FIELDS if normalize(field, actual.get(field)) != normalize(field, expected.get(field))]


def saved_status(text):
    return bool(re.search(r'дело\s*[№#nN]?\s*\d+\s*сохран[её]но', ' '.join(text.casefold().split())))
