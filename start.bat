@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py server.py
) else (
  python server.py
)
if errorlevel 1 echo If Python is missing, install it from https://www.python.org/downloads/ and try again.
pause
