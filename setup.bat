@echo off
rem One-time setup on Windows: create .venv, install the packages Hoardling3D needs,
rem and add a Start menu shortcut with the Hoardling icon.
rem Needs 64-bit Python 3.10 or newer from python.org (it installs the "py" launcher).
rem To pick a Python version, set PY_PYTHON first, e.g.  set PY_PYTHON=3.12
cd /d "%~dp0"
where py >nul 2>nul || (echo Python was not found. Install it from https://www.python.org/downloads/ and run this again. & goto :fail)
py -3 -m venv .venv || goto :fail
.venv\Scripts\python -m pip install --upgrade pip || goto :fail
.venv\Scripts\python -m pip install -r requirements.txt || goto :fail
echo.
echo Building Prusa's libbgcode, to read .bgcode files (optional; takes a few minutes the first time)...
.venv\Scripts\python -m pip install -r requirements-bgcode.txt || echo Could not build libbgcode, so .bgcode files won't open. Everything else works. See "Binary G-code" in the README.
.venv\Scripts\python tools\windows\make_shortcut.py || goto :fail
echo.
echo Done. Start Hoardling3D from the Start menu, or with run.bat
if not defined CI pause
exit /b 0

:fail
echo.
echo Setup did not finish. See the messages above.
if not defined CI pause
exit /b 1
