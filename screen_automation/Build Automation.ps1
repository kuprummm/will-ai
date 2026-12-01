$ErrorActionPreference = 'Stop'
$automationRoot = Split-Path -Parent $PSScriptRoot
$automationCompiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
& $automationCompiler /nologo /target:winexe /platform:anycpu /codepage:65001 `
    /reference:System.Windows.Forms.dll ("/out:" + (Join-Path $automationRoot 'WillAutomation.exe')) `
    (Join-Path $PSScriptRoot 'AutomationLaunch.cs')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать WillAutomation.exe' }
& $automationCompiler /nologo /target:winexe /platform:anycpu /codepage:65001 `
    /reference:System.Windows.Forms.dll ("/out:" + (Join-Path $automationRoot 'WillAI.exe')) `
    (Join-Path $automationRoot 'Launch.cs')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать WillAI.exe' }
