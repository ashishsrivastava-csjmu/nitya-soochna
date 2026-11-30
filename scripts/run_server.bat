@echo off
REM Started by the "CSJMU Media Report Service" scheduled task. Do not run by hand (use Start.bat).
cd /d "%~dp0.."
set PYTHONNOUSERSITE=1
set PYTHONUNBUFFERED=1
set PYTHONIOENCODING=utf-8
set "PORT=3000"
if exist "%~dp0..\port.txt" set /p PORT=<"%~dp0..\port.txt"
if not exist logs mkdir logs
REM keep the log from growing without limit
for %%F in (logs\server.log) do if %%~zF GTR 20000000 move /y logs\server.log logs\server.old.log >nul
echo [%date% %time%] starting server >> logs\server.log
"%~dp0..\venv\Scripts\python.exe" -s -u python_backend\server.py --host 0.0.0.0 --port %PORT% >> logs\server.log 2>&1
echo [%date% %time%] server stopped with code %errorlevel% >> logs\server.log
