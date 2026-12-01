"""Save one complete three-model response per PDF."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .comparison import FIELDS, TITLES


def save_document(path: Path, record: dict, *, overwrite: bool):
    data = {key: '' for key, _ in FIELDS}
    errors = {}
    for task in TITLES:
        event = record['A', task]
        data.update(event.get('values', {}))
        if event.get('message'):
            errors[task] = event['message']
    if errors:
        data['_errors'] = errors

    temp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        if overwrite:
            os.replace(temp, path)
        elif os.name == 'nt':
            os.rename(temp, path)  # On Windows an existing destination raises FileExistsError.
        else:
            os.link(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
