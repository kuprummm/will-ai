$ErrorActionPreference = 'Stop'
$archiveSource = Join-Path $PSScriptRoot 'ArchiveDesktop.cs'
$archiveRoot = Split-Path -Parent $PSScriptRoot
$archiveCompiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (-not (Test-Path -LiteralPath $archiveCompiler)) {
    $archiveCompiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
}
& $archiveCompiler /nologo /target:winexe /platform:anycpu /optimize+ /codepage:65001 `
    /reference:System.Windows.Forms.dll /reference:System.Drawing.dll `
    /reference:System.Web.Extensions.dll /reference:System.Net.Http.dll `
    ("/out:" + (Join-Path $archiveRoot 'WillArchive.exe')) $archiveSource (Join-Path $PSScriptRoot 'ArchiveWindow.cs')
if ($LASTEXITCODE -ne 0) { throw 'Не удалось собрать WillArchive.exe' }
Get-Item -LiteralPath (Join-Path $archiveRoot 'WillArchive.exe') | Select-Object FullName, Length
