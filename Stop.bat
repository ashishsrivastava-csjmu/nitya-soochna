@echo off
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" (
  echo Windows PowerShell was not found on this computer. Install "Windows Management Framework 5.1" from Microsoft and run this again.
  pause
  exit /b 1
)
echo Stopping the CSJMU Media Report service...
schtasks /End /TN "CSJMU Media Report Service" >nul 2>&1
"%PS%" -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match [regex]::Escape('%~dp0python_backend') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Stopped. It will start again automatically at the next reboot, or with Start.bat.
pause
