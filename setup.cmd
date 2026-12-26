@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
python -I -c "import sys,tkinter,struct; assert (3,11) <= sys.version_info < (3,15) and struct.calcsize('P') == 8" >nul 2>&1
if not errorlevel 1 (
  python -I -m venv .venv
) else (
  py -3 -I -c "import sys,tkinter,struct; assert (3,11) <= sys.version_info < (3,15) and struct.calcsize('P') == 8" >nul 2>&1
  if errorlevel 1 goto needpython
  py -3 -I -m venv .venv
)
if errorlevel 1 goto failed
:install
".venv\Scripts\python.exe" -I -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed
if /i "%~1"=="--install-only" exit /b 0
".venv\Scripts\python.exe" -I -B configure.py
if errorlevel 1 goto failed
exit /b 0
:needpython
echo Please install Python 3.11-3.14 x64 with pip and Tcl/Tk and add Python to PATH.
echo https://www.python.org/downloads/release/python-31411/
:failed
echo Setup did not finish. See the README.
pause
exit /b 1
