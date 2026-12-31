@echo off
cd /d "%~dp0"
wsl --exec python3 mad.py quotes
pause
