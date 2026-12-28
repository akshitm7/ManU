@echo off
rem Installs on first use, then starts the app.
if not exist "%USERPROFILE%\.united\venv\Scripts\pythonw.exe" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" || exit /b 1
cd /d "%~dp0"
"%USERPROFILE%\.united\venv\Scripts\python.exe" -m united %*
