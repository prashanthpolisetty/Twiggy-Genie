@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto failure
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 goto failure
)
if not exist "frontend\static\app.js" goto build
if not exist "frontend\static\app.css" goto build
goto launch
:build
call npm.cmd --prefix frontend ci
if errorlevel 1 goto failure
call npm.cmd --prefix frontend run build
if errorlevel 1 goto failure
:launch
.venv\Scripts\python.exe -B run.py --open
if errorlevel 1 goto failure
exit /b 0
:failure
echo Startup failed. See README.md for local setup.
pause
exit /b 1
