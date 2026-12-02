"""Package the self-contained patcher, never a recipient's screen configuration."""
from bootstrap import ROOT, dump
from pathlib import Path
import hashlib
import zipfile

out = ROOT / 'deliveries/kirr24l_none_fix_20261202'
files = [out / 'WillAI_None_Fix.exe', out / 'ПОПРАВКА_NONE.txt']
archive = out / 'WillAI_NONE_fix_20261202.zip'
with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
    for path in files:
        z.write(path, path.name)
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    assert len(z.infolist()) == 2
report = {'fix': 'none-birth-date-20261202', 'archive': archive.name, 'bytes': archive.stat().st_size,
          'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'zip_crc': 'PASS',
          'files': {path.name: {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size}
                    for path in files},
          'contains_screen_profile': False, 'contains_settings_or_model_weights': False,
          'regression_report': 'REGRESSION.json'}
dump(out / 'PACKAGE_READY.json', report)
print(report)
