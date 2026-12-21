@echo off
setlocal
cd /d "%~dp0"
python iniciar.py open
if errorlevel 1 pause
