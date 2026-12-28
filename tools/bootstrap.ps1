param([Parameter(Mandatory=$true)][string]$Python)
$ErrorActionPreference = "Stop"
$base = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $base "runtime"
if (Test-Path -LiteralPath $runtime) { throw "The runtime folder already exists. Build in a clean checkout." }
$source = & $Python -X utf8 -c "import sys,struct; assert sys.platform=='win32' and sys.version_info[:2]==(3,12) and struct.calcsize('P')==8; print(sys.base_prefix)"
if ($LASTEXITCODE) { throw "Use Windows x64 CPython 3.12." }
$site = Join-Path $runtime 'Lib\site-packages'
New-Item -ItemType Directory -Path $site -Force | Out-Null
foreach ($file in @('python.exe','pythonw.exe','python3.dll','python312.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt')) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination $runtime
}
Copy-Item -LiteralPath (Join-Path $source 'DLLs') -Destination $runtime -Recurse
Get-ChildItem -Path (Join-Path $source "Lib") -Exclude site-packages,__pycache__,test,ensurepip,idlelib,tkinter,turtledemo |
    Copy-Item -Destination (Join-Path $runtime 'Lib') -Recurse
@('Lib','DLLs','Lib\site-packages','.','..') | Set-Content -LiteralPath (Join-Path $runtime 'python312._pth') -Encoding Ascii
& $Python -X utf8 -m pip install --disable-pip-version-check --only-binary=:all: --no-deps --no-compile --target $site -r (Join-Path $base 'requirements.txt')
if ($LASTEXITCODE) { throw "Failed to prepare runtime." }
foreach ($tool in @('fetch_ocr.py','fetch_translation.py')) {
    & $Python -X utf8 (Join-Path $PSScriptRoot $tool)
    if ($LASTEXITCODE) { throw "Failed at $tool" }
}
if (!(Test-Path -LiteralPath (Join-Path $base 'assets\fonts\fusion-pixel-12px-proportional-zh_hans.ttf'))) {
    & $Python -X utf8 (Join-Path $PSScriptRoot 'fetch_font.py')
    if ($LASTEXITCODE) { throw "Font unavailable" }
}
& (Join-Path $PSScriptRoot 'launcher.ps1')
