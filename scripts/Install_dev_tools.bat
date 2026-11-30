@echo off
REM Only for developers who want to change the dashboard source (src\). Requires Node.js 18+.
cd /d "%~dp0.."
npm install --no-audit --no-fund
echo Now run build_ui.bat after editing files in src\.
