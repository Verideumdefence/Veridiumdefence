@echo off
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -File "%~dp0run_site.ps1"
pause
