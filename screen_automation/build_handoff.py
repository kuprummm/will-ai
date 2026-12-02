"""Build a small, audited update for the existing portable Kirr24l release."""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent.parent
BASE = Path('C:/Users/user/Documents/Codex/Will AI - пакет для Kirr24l/WillAI')
OUT = ROOT / 'deliveries/kirr24l_20261130'
STAGE = OUT / 'WillAI'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    STAGE.mkdir(parents=True, exist_ok=False)
    selected = [ROOT / name for name in (
        'WillAI.exe', 'WillAutomation.exe', 'WillArchive.exe', 'automation_app.py', 'app.py',
        'Launch.cs', 'Automation.bat', 'run.bat', 'PDF Viewer.bat', 'README.txt')]
    selected += [ROOT / 'archive_demo' / name for name in (
        'server.py', 'archive.py', 'fields.py', 'test_desktop_workflow.py',
        'ArchiveDesktop.cs', 'ArchiveWindow.cs', 'Build Desktop.ps1', 'README.md', 'automation_contract.json')]
    selected += list((ROOT / 'archive_demo/examples').glob('*'))
    selected += [p for p in (ROOT / 'will_automation').rglob('*') if p.is_file()
                 and '__pycache__' not in p.parts and p.suffix in ('.py', '.xlsx')]
    selected += [ROOT / 'json_review/compare.py', ROOT / 'json_review/report_folder.py']
    selected += [p for p in (ROOT / 'screen_automation').glob('*')
                 if p.is_file() and p.name != 'diagnose_ocr.py']
    selected += list((ROOT / 'screen_automation/ocr-data').glob('*'))
    for source in sorted(set(selected)):
        if not source.is_file():
            raise FileNotFoundError(source)
        target = STAGE / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    (STAGE / 'settings.json').write_text(json.dumps({'models': 'models'}, indent=2), encoding='utf-8')
    shutil.copy2(ROOT / 'screen_automation/KIRILL_SETUP.txt', STAGE / 'KIRILL_SETUP.txt')
    shutil.copy2(ROOT / 'screen_automation/KIRILL_SETUP.txt', OUT / 'KIRILL_SETUP.txt')
    model_files = {}
    for task in ('name', 'date', 'number_general', 'number_modern'):
        for current in sorted((ROOT / 'models/donut_final_2000' / task).iterdir()):
            if not current.is_file() or current.suffix not in ('.json', '.model', '.safetensors', '.bin'):
                continue
            relative = Path('models') / task / current.name
            expected = digest(current)
            if digest(BASE / relative) != expected:
                raise ValueError('Previous portable model differs: ' + str(relative))
            model_files[relative.as_posix()] = {'sha256': expected, 'bytes': current.stat().st_size}
    files = {p.relative_to(STAGE).as_posix(): {'sha256': digest(p), 'bytes': p.stat().st_size}
             for p in sorted(STAGE.rglob('*')) if p.is_file()}
    manifest = {'version': '2026-11-30', 'kind': 'update_for_existing_portable_WillAI',
                'base_required': ['runtime', '.venv/Lib/site-packages', 'models/name', 'models/date',
                                  'models/number_general', 'models/number_modern'],
                'base_models_match_current_project': True, 'base_models': model_files, 'files': files,
                'excluded': ['archive database', 'user documents', 'runs', 'datasets', 'training checkpoints',
                             'runtime/dependencies/model weights already present in the base release']}
    (STAGE / 'UPDATE_MANIFEST.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    archive = OUT / 'WillAI_update_20261130.zip'
    with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(STAGE.rglob('*')):
            if p.is_file():
                z.write(p, 'WillAI/' + p.relative_to(STAGE).as_posix())
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError('ZIP CRC failed')
    report = {'archive': archive.name, 'bytes': archive.stat().st_size, 'sha256': digest(archive),
              'crc': 'PASS', 'files': len(files) + 1, 'base_model_files_verified': len(model_files)}
    (OUT / 'PACKAGE_READY.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
