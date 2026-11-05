@echo off
rem One-time setup: creates a private Python environment and installs the editor's libraries.
cd /d "%~dp0"
python -m venv .venv || goto :error
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || goto :error
echo.
echo Done. Start the editor with CCEditz.bat
exit /b 0
:error
echo Setup failed. Make sure Python 3.10 or newer is installed.
exit /b 1
