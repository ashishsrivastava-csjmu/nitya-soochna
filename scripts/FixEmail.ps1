# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
# Allow the service's Python and the SMTP ports through Windows Firewall, then test the e-mail gateway.
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$venvPy = Join-Path $Root "venv\Scripts\python.exe"
function Quiet([string]$cmdline) { cmd /c "$cmdline >nul 2>&1"; return $LASTEXITCODE }
Write-Host "==> Firewall rules for e-mail" -ForegroundColor Cyan
foreach ($r in @(@("CSJMU MediaReport SMTP 587", "remoteport=587"), @("CSJMU MediaReport SMTP 465", "remoteport=465"), @("CSJMU MediaReport SMTP 25", "remoteport=25"))) {
    Quiet "netsh advfirewall firewall delete rule name=`"$($r[0])`"" | Out-Null
    $rc = Quiet "netsh advfirewall firewall add rule name=`"$($r[0])`" dir=out action=allow protocol=TCP $($r[1])"
    Write-Host ("  " + $(if ($rc -eq 0) { "[OK]" } else { "[WARN]" }) + " " + $r[0])
}
foreach ($d in @("in", "out")) {
    Quiet "netsh advfirewall firewall delete rule name=`"CSJMU MediaReport Python $d`"" | Out-Null
    $rc = Quiet "netsh advfirewall firewall add rule name=`"CSJMU MediaReport Python $d`" dir=$d action=allow program=`"$venvPy`" enable=yes"
    Write-Host ("  " + $(if ($rc -eq 0) { "[OK]" } else { "[WARN]" }) + " Python ($d)")
}
Write-Host ""
Write-Host "==> Live SMTP test with the saved settings" -ForegroundColor Cyan
& $venvPy -s (Join-Path $Root "python_backend\tools\test_email.py")
