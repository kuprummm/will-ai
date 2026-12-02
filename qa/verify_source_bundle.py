"""Verify the source snapshot without extracting it or changing the checkout."""
from pathlib import Path, PurePosixPath
import hashlib
import zipfile

root = Path(__file__).resolve().parents[1]
archive = root / 'SOURCE_BUNDLE.zip'
expected = (root / 'SOURCE_BUNDLE.sha256').read_text(encoding='ascii').split()[0]
actual = hashlib.sha256(archive.read_bytes()).hexdigest()
assert actual == expected, 'Source archive checksum differs'
required = {'json_review/report_folder.py', 'screen_automation/checks.py',
            'screen_automation/document_checks.py', 'screen_automation/check_transfer.py',
            'report/Отчёт_Will_AI_черновик.docx', 'README.md'}
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None, 'ZIP CRC failed'
    names = set(z.namelist())
    assert required <= names, 'Required files missing: ' + str(required-names)
    assert len(names) == len(z.infolist()), 'Duplicate archive members'
    for member in z.infolist():
        path = PurePosixPath(member.filename)
        assert not path.is_absolute() and '..' not in path.parts
        assert path.parts[0] not in {'.git','.github','runtime','.venv','runs','datasets'}
        assert path.suffix.casefold() not in {'.sqlite','.sqlite3','.log','.safetensors','.bin'}
        target = root.joinpath(*path.parts)
        assert target.is_file(), 'Archive file missing from main: ' + member.filename
        assert z.read(member) == target.read_bytes(), 'Archive/main differ: ' + member.filename
print('PASS: checksum, CRC and', len(names), 'source files match main; checkout unchanged.')
