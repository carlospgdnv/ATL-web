@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if %ERRORLEVEL% NEQ 0 (echo Python 3 no encontrado. Instala Python 3.11+ y prueba de nuevo.& pause & exit /b 1)
if not exist .venv\Scripts\python.exe (py -3 -m venv .venv || goto :error)
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto :error
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0preparar-editor.ps1" || goto :error
.venv\Scripts\python.exe start_atlweb.py
exit /b %ERRORLEVEL%
:error
echo No se pudo iniciar ATL Web. Comprueba Python y el acceso a PyPI.
pause
exit /b 1
