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
# Ask the running service to scan a date now (same as the Admin tab button).
$date = Read-Host "Date to scan (YYYY-MM-DD) [today]"
if (-not $date) { $date = (Get-Date).ToString("yyyy-MM-dd") }
$send = Read-Host "Send the e-mail when finished? (y/N)"
$sec = Read-Host "Administrator password" -AsSecureString
$pwd = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$body = @{ admin_password = $pwd; date = $date; send_email = ($send -match "^y") } | ConvertTo-Json
try {
    $r = Invoke-RestMethod -Method Post -Uri "http://localhost:$Port/api/scheduler/run-now" -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))
    Write-Host $r.message -ForegroundColor Green
    Write-Host "Progress: logs\scheduler.log  (or Status.bat). A full scan takes 10-20 minutes."
} catch { Write-Host ("Failed: " + $_.Exception.Message) -ForegroundColor Red }
