@echo off
rem Start Hoardling3D on Windows, without a console window.
rem To see error messages instead, run:  run.bat --console
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (echo Run setup.bat first. & pause & exit /b 1)
if /i "%~1"=="--console" (shift & .venv\Scripts\python -m hoardling & exit /b)
start "" ".venv\Scripts\pythonw.exe" -m hoardling %*
