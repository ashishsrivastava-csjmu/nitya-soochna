@echo off
REM Nitya Soochna - run THIS folder in a console window on port 3001 (no scheduled task).
REM Installs Python, the Visual C++ runtime, Tesseract OCR (with Hindi) and the Python packages by itself.
REM First time: right-click -> Run as administrator (so Tesseract and the runtime can be installed).
cd /d "%~dp0"
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" (
  echo Windows PowerShell was not found on this computer. Install "Windows Management Framework 5.1" from Microsoft and run this again.
  pause
  exit /b 1
)
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\RunHere.ps1"
pause
