@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto verify
where py >nul 2>&1
if errorlevel 1 goto pathpython
py -3 -m venv .venv
if not errorlevel 1 goto verify
:pathpython
python -m venv .venv
if errorlevel 1 goto fail
:verify
"%PY%" -c "import sys; assert sys.version_info >= (3,11)" 2>nul
if errorlevel 1 goto fail
"%PY%" -c "import fastapi,uvicorn,httpx,multipart,pypdf,docx,reportlab" >nul 2>&1
if not errorlevel 1 goto run
"%PY%" -m pip install -e ".[dev]"
if errorlevel 1 goto fail
:run
echo Open http://127.0.0.1:8765/ after startup. Press Ctrl+C to stop.
"%PY%" -m uvicorn masar_app.app:app --host 127.0.0.1 --port 8765
if errorlevel 1 pause
exit /b
:fail
echo Setup failed. Check Python 3.11 or newer and internet access. See HANDOFF.md.
pause
exit /b 1
