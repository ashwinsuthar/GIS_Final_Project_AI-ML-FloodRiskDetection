$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path $python)) { throw 'Create .venv and install requirements.txt using the README setup commands.' }
& $python -m uvicorn flood.api:app --host 127.0.0.1 --port 8000
exit $LASTEXITCODE
