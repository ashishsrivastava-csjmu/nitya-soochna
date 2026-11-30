# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
# CSJMU Daily Media Report - installer / re-installer (Windows, run as Administrator)
# Installs Python packages, imports data from an older installation, asks for the
# first settings, registers the background service and creates desktop shortcuts.
param(
    [string]$ImportFrom = "",
    [switch]$NoPrompt
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
Set-Location $Root
$TaskName = "CSJMU Media Report Service"
$Port = 3000
$Backend = Join-Path $Root "python_backend"
$Logs = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null

function Say($msg, $color = "Cyan") { Write-Host ""; Write-Host "==> $msg" -ForegroundColor $color }
# Run a native command whose failure is acceptable (returns exit code, never throws)
function Quiet([string]$cmdline) {
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { cmd /c "$cmdline >nul 2>&1"; return $LASTEXITCODE } finally { $ErrorActionPreference = $old }
}
function Ask($prompt, $default = "") {
    if ($NoPrompt) { return $default }
    $label = $prompt
    if ($default) { $label = "$prompt [$default]" }
    $v = Read-Host $label
    if ([string]::IsNullOrWhiteSpace($v)) { return $default }
    return $v.Trim()
}

Write-Host "=====================================================" -ForegroundColor Yellow
Write-Host "  Nitya Soochna (नित्य सूचना) - Daily Media Report - Installation" -ForegroundColor Yellow
Write-Host "  Central Library, CSJM University, Kanpur" -ForegroundColor Yellow
Write-Host "=====================================================" -ForegroundColor Yellow
Write-Host "Install folder: $Root"

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Please right-click Install.bat and choose 'Run as administrator'."
}
if ($Root -match "\s" ) { Write-Host "Note: the folder path contains spaces; that is fine." }

# ------------------------------------------------------------------ helpers: download + silent install
function Download($url, $dest) {
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Write-Host "  downloading $url"
        Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing -TimeoutSec 600
        return (Test-Path $dest) -and ((Get-Item $dest).Length -gt 1MB)
    } catch { Write-Host "  download failed: $($_.Exception.Message)" -ForegroundColor DarkYellow; return $false }
}
function RefreshPath { $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") }
function Find-Python {
    foreach ($cand in @("py -3.12", "py -3.11", "py -3.10", "py -3", "python")) {
        $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        try {
            $v = cmd /c "$cand -c `"import sys;print(sys.version_info[0]*100+sys.version_info[1])`" 2>nul"
            if ($LASTEXITCODE -eq 0 -and $v -and [int]"$v".Trim() -ge 310) { return $cand }
        } catch {} finally { $ErrorActionPreference = $old }
    }
    foreach ($exe in @("C:\Program Files\Python312\python.exe", "C:\Program Files\Python311\python.exe", "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe")) {
        if (Test-Path $exe) { return "`"$exe`"" }
    }
    return $null
}

# ------------------------------------------------------------------ 1. Python
Say "Checking Python"
$python = Find-Python
if (-not $python) {
    Say "Python 3 not found - installing it automatically" "Yellow"
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Quiet "winget install --id Python.Python.3.12 -e --silent --scope machine --accept-package-agreements --accept-source-agreements" | Out-Null
        RefreshPath; $python = Find-Python
    }
    if (-not $python) {
        $pyExe = Join-Path $env:TEMP "python-3.12.10-amd64.exe"
        if (Download "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" $pyExe) {
            Write-Host "  installing Python (silent, 2-3 minutes)..."
            Start-Process $pyExe -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0 Include_launcher=1" -Wait
            RefreshPath; $python = Find-Python
        }
    }
}
if (-not $python) { throw "Python could not be installed automatically. Install Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') and run Install.bat again." }
Write-Host "Using: $python"

# ------------------------------------------------------------------ 2. Tesseract
Say "Checking Tesseract OCR"
$tess = "C:\Program Files\Tesseract-OCR\tesseract.exe"
if (-not (Test-Path $tess)) {
    Say "Tesseract not found - installing it automatically" "Yellow"
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Quiet "winget install --id UB-Mannheim.TesseractOCR -e --silent --accept-package-agreements --accept-source-agreements" | Out-Null
    }
    if (-not (Test-Path $tess)) {
        $tessExe = Join-Path $env:TEMP "tesseract-setup.exe"
        $urls = @(
            "https://github.com/UB-Mannheim/tesseract/releases/download/v5.5.0.20241111/tesseract-ocr-w64-setup-5.5.0.20241111.exe",
            "https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe",
            "https://digi.bib.uni-mannheim.de/tesseract/tesseract-ocr-w64-setup-5.5.0.20241111.exe"
        )
        foreach ($u in $urls) {
            if (Download $u $tessExe) {
                Write-Host "  installing Tesseract (silent)..."
                Start-Process $tessExe -ArgumentList "/S" -Wait
                if (Test-Path $tess) { break }
            }
        }
    }
}
if (-not (Test-Path $tess)) { throw "Tesseract OCR could not be installed automatically. Install it from https://github.com/UB-Mannheim/tesseract/wiki (default folder) and run Install.bat again." }
# Hindi + English language data: bundled with the app, copied into Tesseract if missing
$tessdata = "C:\Program Files\Tesseract-OCR\tessdata"
foreach ($lang in @("hin", "eng")) {
    $dst = Join-Path $tessdata "$lang.traineddata"
    $src = Join-Path $Root ".cache\tesseract\$lang.traineddata"
    if (-not (Test-Path $dst) -and (Test-Path $src)) { Copy-Item $src $dst -Force; Write-Host "  installed $lang language data" }
}
Write-Host "Tesseract OK (Hindi + English)."

# ------------------------------------------------------------------ 2b. Microsoft Visual C++ runtime (needed by onnxruntime)
Say "Checking Microsoft Visual C++ runtime"
function VCRedistPresent {
    $k = "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
    if (Test-Path $k) { $v = (Get-ItemProperty $k).Installed; if ($v -eq 1) { return $true } }
    return (Test-Path "$env:SystemRoot\System32\vcruntime140_1.dll") -and (Test-Path "$env:SystemRoot\System32\msvcp140.dll")
}
if (-not (VCRedistPresent)) {
    Say "Visual C++ runtime not found - installing it automatically" "Yellow"
    $vc = Join-Path $env:TEMP "vc_redist.x64.exe"
    if (Download "https://aka.ms/vs/17/release/vc_redist.x64.exe" $vc) {
        Start-Process $vc -ArgumentList "/install /quiet /norestart" -Wait
    }
    if (-not (VCRedistPresent)) { Write-Host "  could not confirm the runtime install; continuing - the package check below will tell." -ForegroundColor DarkYellow }
} else { Write-Host "Visual C++ runtime OK." }

# ------------------------------------------------------------------ 3. Older copies of THIS app only (never other software)
Say "Checking for an older copy of Nitya Soochna"
# Only this app's own task name is ever touched; anything else on the server is left alone.
if ((Quiet "schtasks /Query /TN `"$TaskName`"") -eq 0) {
    $ans = Ask "A scheduled task '$TaskName' already exists (an earlier installation). Replace it with this one? (y/N)" "N"
    if ($ans -match "^y") {
        Quiet "schtasks /End /TN `"$TaskName`"" | Out-Null
        Quiet "schtasks /Delete /TN `"$TaskName`" /F" | Out-Null
        Write-Host "Removed scheduled task '$TaskName'"
    } else { throw "Stopped: the existing '$TaskName' task was kept. Uninstall the old copy first, or install this one on another computer." }
}
# Processes are stopped only when they run THIS app from THIS folder (same server.py path).
$mine = Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -match "^(python|pythonw)\.exe$") -and ($_.CommandLine -match [regex]::Escape($Backend))
}
foreach ($p in $mine) { Write-Host "Stopping this app's old process $($p.ProcessId)"; Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
$others = Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -match "^(python|pythonw|node)\.exe$") -and ($_.CommandLine -match "server\.py|daily_scheduler\.py") -and -not ($_.CommandLine -match [regex]::Escape($Backend))
}
if ($others) {
    Write-Host "Other programs are running on this server and are NOT touched:" -ForegroundColor Yellow
    foreach ($p in $others) { Write-Host ("   PID {0}: {1}" -f $p.ProcessId, ($p.CommandLine -replace '\s+', ' ').Substring(0, [Math]::Min(110, ($p.CommandLine -replace '\s+', ' ').Length))) }
}
Start-Sleep -Seconds 1

# ------------------------------------------------------------------ 3b. Dashboard port (another program may already use 3000)
$busy = $false
try { $busy = [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) } catch {}
if ($busy) { Write-Host "Port $Port is already in use by another program on this server." -ForegroundColor Yellow; $suggest = 3001 } else { $suggest = $Port }
$Port = [int](Ask "Port for the Nitya Soochna dashboard" $suggest)
Set-Content -Path (Join-Path $Root "port.txt") -Value $Port -Encoding ASCII

# ------------------------------------------------------------------ 4. Import data from the old installation
$oldSettings = $null
if (-not $ImportFrom -and -not $NoPrompt) {
    $ImportFrom = Ask "Folder of the OLD installation to import archive/settings from (Enter to skip)" ""
}
if ($ImportFrom -and (Test-Path $ImportFrom)) {
    Say "Importing data from $ImportFrom"
    $oldBackend = if (Test-Path (Join-Path $ImportFrom "python_backend")) { Join-Path $ImportFrom "python_backend" } else { $ImportFrom }
    foreach ($item in @("archive.db", "clippings", "reports")) {
        $src = Join-Path $oldBackend $item
        $dst = Join-Path $Backend $item
        if ((Test-Path $src) -and -not (Test-Path $dst)) {
            Copy-Item $src $dst -Recurse -Force
            Write-Host "Copied $item"
        }
    }
    $oldSettingsFile = Join-Path $oldBackend "settings.json"
    if (Test-Path $oldSettingsFile) {
        try { $oldSettings = Get-Content $oldSettingsFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch {}
    }
}

# ------------------------------------------------------------------ 5. Virtual environment + packages
Say "Creating Python environment and installing packages (needs internet, 2-5 minutes)"
$venv = Join-Path $Root "venv"
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    if ((Quiet "$python -m venv `"$venv`"") -ne 0) { throw "Could not create the virtual environment." }
}
$venvPy = Join-Path $venv "Scripts\python.exe"
$ErrorActionPreference = "Continue"
& $venvPy -m pip install --upgrade pip --quiet 2>&1 | Out-Host
& $venvPy -m pip install -r (Join-Path $Backend "requirements.txt") --quiet 2>&1 | Out-Host
if ($LASTEXITCODE -ne 0) { $ErrorActionPreference = "Stop"; throw "Package installation failed. Check the internet connection and run Install.bat again." }
& $venvPy -c "import onnxruntime, pytesseract, PIL, fitz, bs4; print('Python packages OK')" 2>&1 | Out-Host
if ($LASTEXITCODE -ne 0) {
    Write-Host "  package check failed - installing the Visual C++ runtime and retrying once..." -ForegroundColor DarkYellow
    $vc = Join-Path $env:TEMP "vc_redist.x64.exe"
    if (Download "https://aka.ms/vs/17/release/vc_redist.x64.exe" $vc) { Start-Process $vc -ArgumentList "/install /quiet /norestart" -Wait }
    & $venvPy -m pip install --force-reinstall "onnxruntime==1.19.2" --quiet 2>&1 | Out-Host
    & $venvPy -c "import onnxruntime, pytesseract, PIL, fitz, bs4; print('Python packages OK')" 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { $ErrorActionPreference = "Stop"; throw "A required Python package is missing (see the message above)." }
}
$ErrorActionPreference = "Stop"

# ------------------------------------------------------------------ 6. Settings
Say "Settings"
$settingsFile = Join-Path $Backend "settings.json"
if (Test-Path $settingsFile) {
    Write-Host "Existing settings.json found - keeping it (change anything later in the dashboard)."
    $scheduleShown = "(see dashboard)"
} else {
    $settings = @{
        email_recipients = @()
        schedule_time    = "06:30"
        smtp_server      = "smtp.gmail.com"
        smtp_port        = 587
        smtp_user        = ""
        smtp_pass        = ""
        branding         = @{
            organisation = "Central Library, CSJM University, Kanpur"
            university   = "Chhatrapati Shahu Ji Maharaj University, Kanpur"
            report_title = "Daily Media Report"
            sender_name  = "Central Library, CSJMU"
        }
    }
    if ($oldSettings) {
        Write-Host "Recipients and schedule taken from the old installation (the sender e-mail must be entered again)."
        if ($oldSettings.email_recipients) { $settings.email_recipients = @($oldSettings.email_recipients) }
        if ($oldSettings.schedule_time) { $settings.schedule_time = [string]$oldSettings.schedule_time }
    }
    if (-not $NoPrompt) {
        $settings.schedule_time = Ask "Time to run every morning (24h, IST)" $settings.schedule_time
        $settings.smtp_user = Ask "Sender e-mail address" "library@csjmu.ac.in"
        $sec = Read-Host "App password for that e-mail (typing is hidden; Enter to set later in the dashboard)" -AsSecureString
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
        if ($plain) { $settings.smtp_pass = ($plain -replace "\s", "") }
        if ($settings.email_recipients.Count -eq 0) {
            $r = Ask "Recipient e-mail addresses, separated by commas (can be changed later)" ""
            if ($r) { $settings.email_recipients = @($r -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }
        }
    }
    [IO.File]::WriteAllText($settingsFile, ($settings | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding $false))
    $scheduleShown = $settings.schedule_time
}

# administrator password
$ErrorActionPreference = "Continue"
$check = (& $venvPy (Join-Path $Backend "tools\set_admin_password.py") --check 2>&1 | Out-String).Trim()
if ($check -ne "set") {
    Say "Create the dashboard administrator password"
    & $venvPy (Join-Path $Backend "tools\set_admin_password.py")
    if ($LASTEXITCODE -ne 0) { $ErrorActionPreference = "Stop"; throw "Administrator password was not set." }
}
$ErrorActionPreference = "Stop"

# ------------------------------------------------------------------ 7. Firewall
Say "Opening port $Port on the Windows firewall (library network access)"
Quiet "netsh advfirewall firewall delete rule name=`"CSJMU Media Report ($Port)`"" | Out-Null
Quiet "netsh advfirewall firewall add rule name=`"CSJMU Media Report ($Port)`" dir=in action=allow protocol=TCP localport=$Port" | Out-Null
# outbound e-mail + the service's Python (university firewalls often block outbound SMTP by default)
foreach ($r in @(@("CSJMU MediaReport SMTP 587", "remoteport=587"), @("CSJMU MediaReport SMTP 465", "remoteport=465"), @("CSJMU MediaReport SMTP 25", "remoteport=25"))) {
    Quiet "netsh advfirewall firewall delete rule name=`"$($r[0])`"" | Out-Null
    Quiet "netsh advfirewall firewall add rule name=`"$($r[0])`" dir=out action=allow protocol=TCP $($r[1])" | Out-Null
}
foreach ($d in @("in", "out")) {
    Quiet "netsh advfirewall firewall delete rule name=`"CSJMU MediaReport Python $d`"" | Out-Null
    Quiet "netsh advfirewall firewall add rule name=`"CSJMU MediaReport Python $d`" dir=$d action=allow program=`"$venvPy`" enable=yes" | Out-Null
}

# ------------------------------------------------------------------ 8. Background service (Scheduled Task)
Say "Registering the background service"
$runner = Join-Path $Root "scripts\run_server.bat"
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$runner`"`"" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtStartup
$settingsTask = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 99 -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settingsTask -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "Service registered: starts at boot, restarts itself if it stops."

# ------------------------------------------------------------------ 9. Shortcuts
Say "Creating desktop shortcuts"
$desktop = [Environment]::GetFolderPath("CommonDesktopDirectory")
$ws = New-Object -ComObject WScript.Shell
function Shortcut($name, $target, $arguments = "", $icon = "") {
    $sc = $ws.CreateShortcut((Join-Path $desktop "$name.lnk"))
    $sc.TargetPath = $target; $sc.Arguments = $arguments; $sc.WorkingDirectory = $Root
    if ($icon) { $sc.IconLocation = $icon }
    $sc.Save()
}
Shortcut "Nitya Soochna - Dashboard" "http://localhost:$Port/"
Shortcut "Nitya Soochna - Status" (Join-Path $Root "Status.bat")
Shortcut "Nitya Soochna - Run scan now" (Join-Path $Root "RunScanNow.bat")

# ------------------------------------------------------------------ 10. Wait for the service and finish
Say "Waiting for the dashboard to come up"
$ok = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Seconds 2
    try { $r = Invoke-WebRequest -UseBasicParsing "http://localhost:$Port/api/scheduler/status" -TimeoutSec 3; if ($r.StatusCode -eq 200) { $ok = $true; break } } catch {}
}
$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.*" } | Select-Object -First 1).IPAddress
Write-Host ""
if ($ok) {
    Write-Host "=====================================================" -ForegroundColor Green
    Write-Host "  Installation complete." -ForegroundColor Green
    Write-Host "  Dashboard on this computer : http://localhost:$Port/" -ForegroundColor Green
    if ($ip) { Write-Host "  Dashboard on the network   : http://${ip}:$Port/" -ForegroundColor Green }
    Write-Host "  Daily run at $scheduleShown IST. Logs in $Logs" -ForegroundColor Green
    Write-Host "=====================================================" -ForegroundColor Green
    Start-Process "http://localhost:$Port/"
} else {
    Write-Host "The service was registered but the dashboard did not answer yet." -ForegroundColor Yellow
    Write-Host "Run Status.bat in a minute; if it is still down, send logs\server.log for help." -ForegroundColor Yellow
}
