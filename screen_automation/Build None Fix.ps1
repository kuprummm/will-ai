$ErrorActionPreference = 'Stop'
$fixRoot = Split-Path -Parent $PSScriptRoot
$fixOut = Join-Path $fixRoot 'deliveries\kirr24l_none_fix_20261202'
$fixExe = Join-Path $fixOut 'WillAI_None_Fix.exe'
$fixSource = Join-Path $PSScriptRoot 'NoneFixUpdate.cs'
New-Item -ItemType Directory -Force -Path $fixOut | Out-Null
& 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe' /nologo /target:winexe /platform:anycpu /reference:System.Windows.Forms.dll /reference:System.Web.Extensions.dll "/out:$fixExe" $fixSource
if ($LASTEXITCODE -ne 0) { throw 'None-fix build failed' }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'NONE_FIX_README.txt') -Destination (Join-Path $fixOut 'ПОПРАВКА_NONE.txt')
Push-Location $fixRoot
try {
    & (Join-Path $fixRoot 'runtime\python.exe') -B 'screen_automation\test_automation.py'
    if ($LASTEXITCODE -ne 0) { throw 'Automation regression failed' }
    & (Join-Path $fixRoot 'runtime\python.exe') -B 'screen_automation\test_none_fix_delivery.py'
    if ($LASTEXITCODE -ne 0) { throw 'Updater/OCR regression failed' }
    & (Join-Path $fixRoot 'runtime\python.exe') -B 'screen_automation\package_none_fix.py'
    if ($LASTEXITCODE -ne 0) { throw 'Packaging failed' }
} finally { Pop-Location }
