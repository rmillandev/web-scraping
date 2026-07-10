@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "PYTHON=%SCRIPT_DIR%.tools\python-3.14.6\python.exe"

if not exist "%PYTHON%" (
    set "PYTHON=python"
)

"%PYTHON%" "%SCRIPT_DIR%image_scraper.py" %*
exit /b %ERRORLEVEL%
