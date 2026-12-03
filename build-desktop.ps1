$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$taskPython = Join-Path $PSScriptRoot '.venv-desktop/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    python -m venv .venv-desktop
    if ($LASTEXITCODE -ne 0) { throw 'Unable to create the build environment.' }
}
& $taskPython -m pip install -r requirements-desktop.txt
if ($LASTEXITCODE -ne 0) { throw 'Unable to install desktop build dependencies.' }
& $taskPython -m PyInstaller --clean --noconfirm desktop.spec
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed.' }
Write-Output "Built: $PSScriptRoot/dist/RoleArchive.exe"
