@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto setup
if not exist "%LOCALAPPDATA%\UniVPNPanel\profiles.json" goto setup
start "" ".venv\Scripts\pythonw.exe" -I -B "%~dp0watch.py"
exit /b 0
:setup
call setup.cmd
