@echo off
schtasks /Run /TN "CSJMU Media Report Service"
timeout /t 5 >nul
call "%~dp0Status.bat"
