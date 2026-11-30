@echo off
REM Rebuild the dashboard (only needed after editing files in src\). Requires Node.js.
cd /d "%~dp0"
set STAMP=%date:~-4%%date:~3,2%%date:~0,2%%time:~0,2%%time:~3,2%%time:~6,2%
set STAMP=%STAMP: =0%
if exist python_backend\dist rmdir /s /q python_backend\dist
mkdir python_backend\dist\assets
copy /y public\csjmu-logo-main.png python_backend\dist\ >nul
call node_modules\.bin\esbuild.cmd src\main.tsx --bundle --minify --format=esm --target=es2020 --jsx=automatic --loader:.png=file --loader:.svg=dataurl --define:process.env.NODE_ENV=\"production\" --drop:console --drop:debugger --outfile=python_backend\dist\assets\index-%STAMP%.js
if errorlevel 1 ( echo Build failed. Run install_dev_tools.bat first. & exit /b 1 )
(
echo ^<!doctype html^>
echo ^<html lang="en"^>^<head^>^<meta charset="UTF-8" /^>^<meta name="viewport" content="width=device-width, initial-scale=1.0" /^>
echo ^<title^>Nitya Soochna^</title^>^<link rel="icon" href="/csjmu-logo-main.png" /^>
echo ^<script type="module" src="/assets/index-%STAMP%.js"^>^</script^>^<link rel="stylesheet" href="/assets/index-%STAMP%.css"^>
echo ^</head^>^<body^>^<div id="root"^>^</div^>^<a href="/admin/newspapers" style="position:fixed;right:14px;bottom:14px;z-index:9999;background:#0b2545;color:#fff;font:600 13px Segoe UI,sans-serif;padding:8px 12px;border-radius:999px;text-decoration:none;box-shadow:0 4px 14px rgba(0,0,0,.3)"^>Newspapers ^&amp; access^</a^>^</body^>^</html^>
) > python_backend\dist\index.html
echo Dashboard built.
