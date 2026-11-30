# Building CSJMU_MediaReport_Setup.exe

The package installs fine with `Install.bat`. If you prefer a single Setup.exe (for example to hand to
another college unit), build it once on any Windows PC:

1. Download and install **Inno Setup 6** (free): https://jrsoftware.org/isdl.php
2. Extract `CSJMU_MediaReport_v2.1.zip`.
3. Double-click `CSJMU_MediaReport\installer\CSJMU_MediaReport.iss` — it opens in the Inno Setup editor.
4. Press **Ctrl+F9** (Build → Compile). After ~1 minute the file
   `CSJMU_MediaReport\installer\Output\CSJMU_MediaReport_Setup_2.1.exe` (≈55 MB) is created.

Running that Setup.exe on a server:
- copies the files to `C:\CSJMU_MediaReport`,
- then runs the same `Install.bat` (Python packages, questions, service, shortcuts),
- and adds "CSJMU Daily Media Report" to Apps & Features (uninstall removes the service; data stays).

Prerequisites on the target PC are unchanged: Python 3.10+ and Tesseract (installed automatically with
winget when missing, otherwise install them first).
