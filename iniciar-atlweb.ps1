Set-Location $PSScriptRoot
if (-not (Test-Path '.\.venv\Scripts\python.exe')) { py -3 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'No se pudieron instalar las dependencias' }
& (Join-Path $PSScriptRoot 'preparar-editor.ps1')
if ($LASTEXITCODE -ne 0) { throw 'No se pudo preparar Monaco Editor' }
& .\.venv\Scripts\python.exe .\start_atlweb.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
