@echo off
REM CSJMU Daily Media Report - installer. Right-click -> Run as administrator.
cd /d "%~dp0"
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" (
  echo Windows PowerShell was not found on this computer. Install "Windows Management Framework 5.1" from Microsoft and run this again.
  pause
  exit /b 1
)
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo Requesting administrator rights...
  "%PS%" -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Install.ps1"
echo.
pause
