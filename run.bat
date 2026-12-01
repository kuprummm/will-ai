@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0runtime\pythonw.exe" (
    echo Python runtime is missing. Keep the entire WillAI folder together.
    pause
    exit /b 1
)
start "" "%~dp0runtime\pythonw.exe" "%~dp0automation_app.py" %*
