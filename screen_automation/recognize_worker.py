"""Cancellable inference process. Emits only genuine model output and stages."""
import argparse
import json
from pathlib import Path
import sys

from bootstrap import ROOT
from will_automation.comparison import layouts, recognize_files
from screen_automation.checks import FIELDS, validate_document

values = dict.fromkeys(FIELDS, '')


def emit(kind, **data):
    if kind == 'result':
        values.update(data.get('values', {}))
    print(json.dumps({'event': kind, **data}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pdf', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--device', choices=('auto', 'cpu', 'cuda'), default='auto')
    args = parser.parse_args()
    try:
        failed = recognize_files([args.pdf], layouts(ROOT, args.models, False), args.device, emit)
        emit('validation_stage', title='Проверка ответов ИИ по OCR документа')
        errors, evidence = validate_document(args.pdf, values)
        emit('document_check', errors=errors, evidence=evidence)
        return failed
    except Exception as error:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit('fatal', message=str(error))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
