@echo off
rem Builds the packaged app (dist\CCEditz\CCEditz.exe), then install.ps1 can install it for the current user.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run setup.bat first.
    exit /b 1
)
".venv\Scripts\python.exe" tools\build.py
