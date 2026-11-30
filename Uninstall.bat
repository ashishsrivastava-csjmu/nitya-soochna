@echo off
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" (
  echo Windows PowerShell was not found on this computer. Install "Windows Management Framework 5.1" from Microsoft and run this again.
  pause
  exit /b 1
)
REM Removes the background service and shortcuts. Files, archive and settings are NOT deleted.
net session >nul 2>&1 || ("%PS%" -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs" & exit /b)
call "%~dp0Stop.bat" >nul
schtasks /Delete /TN "CSJMU Media Report Service" /F
set "PORT=3000"
if exist "%~dp0port.txt" set /p PORT=<"%~dp0port.txt"
netsh advfirewall firewall delete rule name="CSJMU Media Report (%PORT%)" >nul
del "%PUBLIC%\Desktop\CSJMU Media Report - *.lnk" 2>nul
echo Service removed. The folder, archive and settings were kept.
pause
