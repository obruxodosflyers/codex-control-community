@echo off
setlocal
cd /d "%~dp0"
set "CODEX_CONTROL_DATA=%~dp0dados"
"%LocalAppData%\Programs\Python\Python311\pythonw.exe" "%~dp0main.py"
