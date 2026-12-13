@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m open_webui.serve_local
) else (
    python -m open_webui.serve_local
)
exit /b %errorlevel%
