# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
# Copy a newer package over an existing installation, keeping all data and settings.
param([string]$Target = "")
$ErrorActionPreference = "Stop"
$Src = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$TaskName = "CSJMU Media Report Service"
if (-not $Target) { $Target = Read-Host "Folder of the EXISTING installation [C:\CSJMU_MediaReport]"; if (-not $Target) { $Target = "C:\CSJMU_MediaReport" } }
if (-not (Test-Path (Join-Path $Target "python_backend\server.py"))) { throw "No installation found at $Target" }
$Port = 3000; if (Test-Path (Join-Path $Target "port.txt")) { $Port = [int](Get-Content (Join-Path $Target "port.txt") | Select-Object -First 1).Trim() }
if ((Resolve-Path $Src).Path -eq (Resolve-Path $Target).Path) { throw "Run Upgrade.bat from the NEW package folder, not from the installation folder." }

Write-Host "Stopping service..." -ForegroundColor Cyan
cmd /c "schtasks /End /TN `"$TaskName`" >nul 2>&1"
Get-CimInstance Win32_Process | Where-Object { $_.Name -match "^python(w)?\.exe$" -and $_.CommandLine -match [regex]::Escape((Join-Path $Target "python_backend")) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2

Write-Host "Backing up settings and database..." -ForegroundColor Cyan
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$bk = Join-Path $Target "backup_$stamp"
New-Item -ItemType Directory -Force -Path $bk | Out-Null
foreach ($f in @("python_backend\settings.json", "python_backend\archive.db")) { if (Test-Path (Join-Path $Target $f)) { Copy-Item (Join-Path $Target $f) $bk -Force } }

Write-Host "Copying new files..." -ForegroundColor Cyan
$keep = @("settings.json", "archive.db", "clippings", "reports", "logs", "venv", "backup_*", "node_modules")
# code folders: mirror; data folders: untouched
foreach ($dir in @("python_backend\dist", "python_backend\tools", "python_backend\models", "scripts", "src", "public", ".cache")) {
    $s = Join-Path $Src $dir; $d = Join-Path $Target $dir
    if (Test-Path $s) { robocopy $s $d /MIR /NFL /NDL /NJH /NJS /NP | Out-Null }
}
Get-ChildItem (Join-Path $Src "python_backend") -File | ForEach-Object { Copy-Item $_.FullName (Join-Path $Target "python_backend") -Force }
Get-ChildItem $Src -File | Where-Object { $_.Name -notin @("settings.json") } | ForEach-Object { Copy-Item $_.FullName $Target -Force }
Remove-Item (Join-Path $Target "python_backend\settings.json.tmp") -ErrorAction SilentlyContinue

Write-Host "Updating Python packages..." -ForegroundColor Cyan
$ErrorActionPreference = "Continue"
& (Join-Path $Target "venv\Scripts\python.exe") -m pip install -r (Join-Path $Target "python_backend\requirements.txt") --quiet 2>&1 | Out-Host
$ErrorActionPreference = "Stop"

Write-Host "Starting service..." -ForegroundColor Cyan
cmd /c "schtasks /Run /TN `"$TaskName`" >nul 2>&1"
Start-Sleep -Seconds 5
try { Invoke-WebRequest -UseBasicParsing "http://localhost:$Port/api/scheduler/status" -TimeoutSec 5 | Out-Null; Write-Host "Upgrade complete. Dashboard: http://localhost:$Port/" -ForegroundColor Green }
catch { Write-Host "Upgrade copied, but the service is not answering yet. Run Status.bat in a minute." -ForegroundColor Yellow }
