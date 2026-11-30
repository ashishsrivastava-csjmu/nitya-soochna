# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
$Root = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$Port = 3000; if (Test-Path (Join-Path $Root "port.txt")) { $Port = [int](Get-Content (Join-Path $Root "port.txt") | Select-Object -First 1).Trim() }
$TaskName = "CSJMU Media Report Service"
Write-Host "CSJMU Daily Media Report - status" -ForegroundColor Yellow
Write-Host "---------------------------------"
$t = cmd /c "schtasks /Query /TN `"$TaskName`" /FO LIST 2>nul" | Select-String "^Status"
Write-Host ("Service task : " + ($(if ($t) { ($t -split ":")[1].Trim() } else { "NOT INSTALLED" })))
$procs = Get-CimInstance Win32_Process | Where-Object { $_.Name -match "^python(w)?\.exe$" -and $_.CommandLine -match [regex]::Escape((Join-Path $Root "python_backend")) }
Write-Host ("Server process: " + $(if ($procs) { "running (PID " + (($procs | ForEach-Object { $_.ProcessId }) -join ", ") + ")" } else { "not running" }))
# The venv launcher (python.exe, ~2 MB) starts the real interpreter as a child with the same command line: that pair is ONE server.
$ids = @($procs | ForEach-Object { $_.ProcessId })
$roots = @($procs | Where-Object { $ids -notcontains $_.ParentProcessId })
if ($roots.Count -gt 1) { Write-Host "WARNING: more than one server process! Run Stop.bat then Start.bat." -ForegroundColor Red }
try {
    $s = Invoke-RestMethod "http://localhost:$Port/api/scheduler/status" -TimeoutSec 5
    Write-Host ("Dashboard     : OK  (server time " + $s.now_ist + ")")
    Write-Host ("Daily run at  : " + $s.schedule_time + " IST")
    if ($s.running) { Write-Host ("Today's run   : RUNNING since " + $s.started_at) -ForegroundColor Cyan }
    elseif ($s.today) { Write-Host ("Today's run   : " + $s.today.status + " - " + $s.today.total + " clippings, e-mail sent: " + [bool]$s.today.email_sent) ; if ($s.today.error) { Write-Host ("  error: " + $s.today.error) -ForegroundColor Red } }
    else { Write-Host "Today's run   : not yet" }
} catch { Write-Host "Dashboard     : NOT RESPONDING on http://localhost:$Port/" -ForegroundColor Red }
Write-Host ""
Write-Host "Last lines of logs\scheduler.log:" -ForegroundColor DarkGray
if (Test-Path "$Root\logs\scheduler.log") { Get-Content "$Root\logs\scheduler.log" -Tail 8 }
Write-Host "Last lines of logs\server.log:" -ForegroundColor DarkGray
if (Test-Path "$Root\logs\server.log") { Get-Content "$Root\logs\server.log" -Tail 5 }
