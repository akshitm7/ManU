@echo off
rem Installs on first use, then starts the app.
if exist "%USERPROFILE%\.united\installed" goto run
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1"
if not errorlevel 1 goto run
echo Setup did not finish. Check your internet connection, then start this again.
pause
exit /b 1

:run
cd /d "%~dp0"
"%USERPROFILE%\.united\venv\Scripts\python.exe" -m united %*
if not errorlevel 1 exit /b 0
pause
exit /b 1
