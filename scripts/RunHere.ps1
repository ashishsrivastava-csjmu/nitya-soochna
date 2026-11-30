# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
# Run Nitya Soochna from this folder in a console window (port 3001) - installs everything it needs first.
param([int]$Port = 3001)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
Set-Location $Root
$Backend = Join-Path $Root "python_backend"
function Say($msg, $color = "Cyan") { Write-Host ""; Write-Host "==> $msg" -ForegroundColor $color }
function Quiet([string]$cmdline) { $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"; try { cmd /c "$cmdline >nul 2>&1"; return $LASTEXITCODE } finally { $ErrorActionPreference = $old } }
function Download($url, $dest) {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Write-Host "  downloading $url"; Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing -TimeoutSec 600; return (Test-Path $dest) -and ((Get-Item $dest).Length -gt 1MB) }
    catch { Write-Host "  download failed: $($_.Exception.Message)" -ForegroundColor DarkYellow; return $false }
}
function RefreshPath { $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") }
function Find-Python {
    foreach ($cand in @("py -3.12", "py -3.11", "py -3.10", "py -3", "python")) {
        $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        try { $v = cmd /c "$cand -c `"import sys;print(sys.version_info[0]*100+sys.version_info[1])`" 2>nul"; if ($LASTEXITCODE -eq 0 -and $v -and [int]"$v".Trim() -ge 310) { return $cand } } catch {} finally { $ErrorActionPreference = $old }
    }
    foreach ($exe in @("C:\Program Files\Python312\python.exe", "C:\Program Files\Python311\python.exe", "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe")) { if (Test-Path $exe) { return "`"$exe`"" } }
    return $null
}
$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

# ---- Python
Say "Checking Python"
$python = Find-Python
if (-not $python) {
    Say "Python not found - installing (needs internet)" "Yellow"
    $pyExe = Join-Path $env:TEMP "python-3.12.10-amd64.exe"
    if (Download "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" $pyExe) {
        $scope = if ($IsAdmin) { "InstallAllUsers=1" } else { "InstallAllUsers=0" }
        Start-Process $pyExe -ArgumentList "/quiet $scope PrependPath=1 Include_test=0 Include_launcher=1" -Wait
        RefreshPath; $python = Find-Python
    }
}
if (-not $python) { throw "Python could not be installed automatically. Install Python 3.12 from python.org (tick 'Add python.exe to PATH') and run again." }
Write-Host "Using: $python"

# ---- Visual C++ runtime (onnxruntime needs it)
Say "Checking Microsoft Visual C++ runtime"
$vcOk = (Test-Path "$env:SystemRoot\System32\vcruntime140_1.dll") -and (Test-Path "$env:SystemRoot\System32\msvcp140.dll")
if (-not $vcOk) {
    if (-not $IsAdmin) { Write-Host "  (needs administrator rights to install - right-click RunHere.bat -> Run as administrator)" -ForegroundColor DarkYellow }
    $vc = Join-Path $env:TEMP "vc_redist.x64.exe"
    if (Download "https://aka.ms/vs/17/release/vc_redist.x64.exe" $vc) { Start-Process $vc -ArgumentList "/install /quiet /norestart" -Wait }
} else { Write-Host "Visual C++ runtime OK." }

# ---- Tesseract OCR + Hindi data
Say "Checking Tesseract OCR"
$tess = "C:\Program Files\Tesseract-OCR\tesseract.exe"
if (-not (Test-Path $tess)) {
    Say "Tesseract not found - installing it automatically" "Yellow"
    if (-not $IsAdmin) { Write-Host "  (needs administrator rights - right-click RunHere.bat -> Run as administrator)" -ForegroundColor DarkYellow }
    $tessExe = Join-Path $env:TEMP "tesseract-setup.exe"
    foreach ($u in @("https://github.com/UB-Mannheim/tesseract/releases/download/v5.5.0.20241111/tesseract-ocr-w64-setup-5.5.0.20241111.exe",
                     "https://digi.bib.uni-mannheim.de/tesseract/tesseract-ocr-w64-setup-5.5.0.20241111.exe")) {
        if (Download $u $tessExe) { Start-Process $tessExe -ArgumentList "/S" -Wait; if (Test-Path $tess) { break } }
    }
}
if (-not (Test-Path $tess)) { throw "Tesseract OCR could not be installed. Install it from https://github.com/UB-Mannheim/tesseract/wiki (default folder) and run again." }
foreach ($lang in @("hin", "eng")) {
    $dst = "C:\Program Files\Tesseract-OCR\tessdata\$lang.traineddata"; $src = Join-Path $Root ".cache\tesseract\$lang.traineddata"
    if (-not (Test-Path $dst) -and (Test-Path $src)) { try { Copy-Item $src $dst -Force; Write-Host "  installed $lang language data" } catch { Write-Host "  could not copy $lang data (run as administrator once)" -ForegroundColor DarkYellow } }
}
Write-Host "Tesseract OK."

# ---- Python environment + packages
Say "Python environment and packages"
$venv = Join-Path $Root "venv"; $venvPy = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $venvPy)) { if ((Quiet "$python -m venv `"$venv`"") -ne 0) { throw "Could not create the virtual environment." } }
$ErrorActionPreference = "Continue"
& $venvPy -c "import onnxruntime, pytesseract, PIL, fitz, bs4, requests, schedule" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  installing packages (2-5 minutes, needs internet)..."
    & $venvPy -m pip install --upgrade pip --quiet 2>&1 | Out-Host
    & $venvPy -m pip install -r (Join-Path $Backend "requirements.txt") --quiet 2>&1 | Out-Host
    & $venvPy -c "import onnxruntime, pytesseract, PIL, fitz, bs4; print('Python packages OK')" 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  retrying with onnxruntime 1.19.2 ..." -ForegroundColor DarkYellow
        & $venvPy -m pip install --force-reinstall "onnxruntime==1.19.2" --quiet 2>&1 | Out-Host
        & $venvPy -c "import onnxruntime, pytesseract, PIL, fitz, bs4; print('Python packages OK')" 2>&1 | Out-Host
        if ($LASTEXITCODE -ne 0) { $ErrorActionPreference = "Stop"; throw "A required Python package could not be loaded (see above). If it mentions a DLL, install https://aka.ms/vs/17/release/vc_redist.x64.exe and run again." }
    }
} else { Write-Host "Python packages OK." }
$ErrorActionPreference = "Stop"

# ---- Run
Say "Starting Nitya Soochna on http://localhost:$Port  (Ctrl+C to stop)" "Green"
Set-Location $Backend
& $venvPy server.py --host 0.0.0.0 --port $Port
