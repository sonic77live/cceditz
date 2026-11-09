@echo off
rem Installs the packaged app (build it first with build.bat) for the current user, with a desktop shortcut.
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "installer\install.ps1" -Desktop
