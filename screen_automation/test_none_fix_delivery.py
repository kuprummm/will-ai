"""Exercise the shipped EXE on a customized old installation and real PDF OCR."""
from bootstrap import ROOT, dump
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import tempfile
from screen_automation.checks import validate_document

DELIVERY = ROOT / 'deliveries/kirr24l_none_fix_20261202'
UPDATER = DELIVERY / 'WillAI_None_Fix.exe'
OLD = ROOT / 'deliveries/kirr24l_20261130/WillAI'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def invoke(root, action):
    result = subprocess.run([str(UPDATER), '--root', str(root), action], capture_output=True,
                            text=True, encoding='utf-8', timeout=30)
    return result.returncode, json.loads(result.stdout)


def installation(root):
    (root / 'screen_automation').mkdir(parents=True)
    (root / 'runtime').mkdir()
    for relative in ('WillAI.exe', 'WillArchive.exe', 'screen_automation/checks.py',
                     'screen_automation/document_checks.py', 'screen_automation/screen_driver.py'):
        shutil.copy2(OLD / relative, root / relative)
    # Real Python runtime; the updater only uses ast, not model dependencies.
    for path in (ROOT / 'runtime').iterdir():
        if path.is_file():
            shutil.copy2(path, root / 'runtime' / path.name)
    shutil.copytree(ROOT / 'runtime/Lib', root / 'runtime/Lib',
                    ignore=shutil.ignore_patterns('site-packages', '__pycache__', 'test', 'idlelib', 'tkinter'))
    shutil.copytree(ROOT / 'runtime/DLLs', root / 'runtime/DLLs')
    profile = json.loads((OLD / 'screen_automation/archive_screen_profile.json').read_text(encoding='utf-8'))
    profile['points']['fio'] = [444, 215]
    profile['kirill_custom_calibration'] = 'must remain byte-for-byte unchanged'
    dump(root / 'screen_automation/archive_screen_profile.json', profile)
    dump(root / 'settings.json', {'models': 'D:/Кирилл/Мои модели', 'device': 'cpu'})
    (root / 'screen_automation/screen_driver.py').open('a', encoding='utf-8').write('\n# Recipient custom screen flow\n')
    for relative in ('screen_automation/checks.py', 'screen_automation/document_checks.py'):
        with (root / relative).open('a', encoding='utf-8') as stream:
            stream.write('\n# Recipient custom setting outside the fix must survive\n')
    dump(root / 'UPDATE_MANIFEST.json', {'recipient': 'custom manifest must survive', 'files': {
        relative: {'sha256': sha(root / relative), 'bytes': (root / relative).stat().st_size}
        for relative in ('screen_automation/checks.py', 'screen_automation/document_checks.py',
                         'settings.json', 'screen_automation/archive_screen_profile.json')}})
    (root / 'runs/old').mkdir(parents=True)
    (root / 'runs/old/session.json').write_bytes(b'{"status":"stopped","keep":"unchanged"}')


def main():
    protected = ['screen_automation/archive_screen_profile.json', 'settings.json',
                 'screen_automation/screen_driver.py', 'WillAI.exe', 'WillArchive.exe', 'runs/old/session.json']
    with tempfile.TemporaryDirectory(prefix='WillAI_Кирилл_None_') as folder:
        target = Path(folder)
        installation(target)
        before = {relative: sha(target / relative) for relative in protected}
        original_code = {relative: (target / relative).read_bytes() for relative in
                         ('screen_automation/checks.py', 'screen_automation/document_checks.py')}
        code, dry = invoke(target, '--check')
        assert code == 0 and dry['status'] == 'compatible', dry
        assert all((target / relative).read_bytes() == data for relative, data in original_code.items())
        assert not (target / 'updates').exists(), 'Dry run must not mutate the installation'
        code, applied = invoke(target, '--apply')
        assert code == 0 and applied['status'] == 'installed', applied
        assert before == {relative: sha(target / relative) for relative in protected}
        for relative, data in original_code.items():
            assert (target / applied['backup'] / relative).read_bytes() == data
            assert 'Recipient custom setting outside the fix must survive' in (target / relative).read_text(encoding='utf-8')
        manifest = json.loads((target / 'UPDATE_MANIFEST.json').read_text(encoding='utf-8'))
        assert manifest['recipient'] == 'custom manifest must survive'
        assert all(manifest['files'][relative]['sha256'] == sha(target / relative) for relative in original_code)
        code, again = invoke(target, '--apply')
        assert code == 0 and again['status'] == 'already_installed', again
        assert len(list((target / 'updates').iterdir())) == 1
        # An unknown second file must not cause a partial change to the first.
        for relative, data in original_code.items():
            (target / relative).write_bytes(data)
        (target / 'screen_automation/document_checks.py').write_text('# unknown recipient version\n', encoding='utf-8')
        code, refused = invoke(target, '--apply')
        assert code == 1 and refused['status'] == 'error', refused
        assert (target / 'screen_automation/checks.py').read_bytes() == original_code['screen_automation/checks.py']
        assert before == {relative: sha(target / relative) for relative in protected}
        # The updater also preserves Windows newlines and a UTF-8 BOM.
        for relative, data in original_code.items():
            text = data.decode('utf-8-sig').replace('\r\n', '\n').replace('\n', '\r\n')
            (target / relative).write_bytes(b'\xef\xbb\xbf' + text.encode('utf-8'))
        code, windows = invoke(target, '--apply')
        assert code == 0 and windows['status'] == 'installed', windows
        for relative in original_code:
            data = (target / relative).read_bytes()
            assert data.startswith(b'\xef\xbb\xbf')
            assert b'\n' not in data.replace(b'\r\n', b'')
        assert before == {relative: sha(target / relative) for relative in protected}
    original = json.loads((ROOT / 'runs/acceptance_existing_84f572db9d2644cfb2305bdc3594cae6/0001/model_output.json').read_text(encoding='utf-8'))
    values = original['values']
    pdf = ROOT / 'archive_demo/examples/01_Цифровой_номер.pdf'
    errors, evidence = validate_document(pdf, values)
    assert errors == [], errors
    assert evidence['birth_date'] == {'status': 'skipped', 'reason': 'model_returned_none'}
    checks = [{'case': 'original genuine model output with None', 'errors': errors, 'evidence': evidence}]
    for field, value in [('birth_date', '01.01.1900'), ('number', '63341'), ('fio', 'Другой Завещатель Иванович')]:
        errors, evidence = validate_document(pdf, values | {field: value})
        assert 'OCR документа не подтвердил ' + field in errors, (field, errors)
        checks.append({'case': 'wrong ' + field, 'errors': errors})
    other = json.loads((ROOT / 'runs/acceptance_2a439eb81a864b3c8f434152a95a9ed3/0001/model_output.json').read_text(encoding='utf-8'))
    errors, evidence = validate_document(ROOT / 'archive_demo/examples/04_Длинный_номер_на_второй_странице.pdf', other['values'])
    assert errors == [] and evidence['birth_date']['text'] == '26 июля 1994', (errors, evidence)
    checks.append({'case': 'present birth date and long number on page two', 'errors': errors, 'evidence': evidence})
    report = {'status': 'PASS', 'date': '2026-12-02',
              'updater': {'custom_coordinates_settings_driver_sessions_unchanged': True,
                          'custom_code_outside_patch_preserved': True, 'dry_run_read_only': True,
                          'backups_equal_originals': True, 'manifest_code_hashes_refreshed': True,
                          'idempotent': True, 'unknown_version_no_partial_update': True,
                          'windows_newlines_and_utf8_bom_preserved': True, 'python_syntax': 'PASS'},
              'real_ocr_cases': checks,
              'scope': 'Actual OCR on two synthetic PDFs with previously saved genuine model outputs; installer on a customized old copy. No new GPU inference or real mouse/keyboard archive run in this regression.'}
    dump(DELIVERY / 'REGRESSION.json', report)
    print(json.dumps({'status': 'PASS', 'real_ocr_cases': len(checks), 'custom_calibration_preserved': True}))


if __name__ == '__main__':
    main()
