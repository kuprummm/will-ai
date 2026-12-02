"""Read-only update/base check. Does not recognize documents or send any input."""
from bootstrap import ROOT
import hashlib
import json
import sys


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    manifest = json.loads((ROOT / 'UPDATE_MANIFEST.json').read_text(encoding='utf-8'))
    errors = []
    for relative, expected in manifest['files'].items():
        path = ROOT / relative
        if not path.is_file() or digest(path) != expected['sha256']:
            errors.append('Missing/changed update file: ' + relative)
    for relative, expected in manifest['base_models'].items():
        path = ROOT / relative
        if not path.is_file() or digest(path) != expected['sha256']:
            errors.append('Missing/changed base model: ' + relative)
    for relative in ['runtime/python.exe', 'runtime/pythonw.exe', '.venv/Lib/site-packages']:
        if not (ROOT / relative).exists():
            errors.append('Missing base component: ' + relative)
    if errors:
        print(json.dumps({'status': 'FAIL', 'errors': errors}, ensure_ascii=False, indent=2))
        return 1
    import fitz
    import PIL
    import torch
    import transformers
    import huggingface_hub
    import tkinter
    # Check the viewer's transitive imports as well as the automation entrypoint.
    # This catches a missing json_review/report_folder.py before GUI startup.
    import app as pdf_viewer
    from json_review.report_folder import choose_report_file
    from will_automation.model_layout import ModelLayout
    from screen_automation.checks import image_text
    layout_errors = ModelLayout.from_models_dir(ROOT / 'models').validate()
    from PIL import Image
    with Image.new('RGB', (100, 50), 'white') as blank:
        image_text(blank)
    print(json.dumps({'status': 'PASS' if not layout_errors else 'FAIL', 'root': str(ROOT),
                      'checked_update_files': len(manifest['files']), 'checked_model_files': len(manifest['base_models']),
                      'errors': layout_errors, 'torch': torch.__version__, 'transformers': transformers.__version__,
                      'huggingface_hub': huggingface_hub.__version__, 'pymupdf': fitz.VersionBind,
                      'pillow': PIL.__version__, 'cuda_available': torch.cuda.is_available(),
                      'scope': 'integrity, imports and local OCR only; real screen/input/save must be checked on the target laptop'},
                     ensure_ascii=False, indent=2))
    return bool(layout_errors)


if __name__ == '__main__':
    raise SystemExit(main())
