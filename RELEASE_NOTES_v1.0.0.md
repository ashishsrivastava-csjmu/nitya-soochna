# Nitya Soochna v1.0.0 — first public release

First open-source release of the daily newspaper clipping service that has run at the Central Library,
CSJM University, Kanpur since 2025. Internal builds 2.0–2.3 preceded it in production; this release corresponds
to internal build 2.3.9 and the numbering restarts at 1.0.0 for the public.

## Highlights
- **Any institution, any newspaper.** *Newspapers & access* page: switch titles on/off, choose the city edition by pasting a page URL, pick an access model (open pages / institutional login stored with DPAPI / browser session), add any other newspaper by URL pattern; subscription expiry reminders and same-morning alerts.
- **Built-in readers** for Dainik Jagran, Hindustan, Amar Ujala, Amrit Vichar, Inext and Hindustan Times (HT Media platform).
- **Three-stage clipping**: publisher article map → YOLOv8 layout model → keyword-anchored crop (no training data needed) → whole page only as a last resort.
- **Self-installing**: `Install.bat` downloads Python, Tesseract and the VC++ runtime if missing, imports an earlier installation, registers a hidden background service, asks for the port if 3000 is taken, and leaves other software on the machine alone.
- **One-click updater** (`ApplyUpdate.bat`) for existing installations.
- **Server-grade**: runs as SYSTEM, finds the Firefox session of any user on the machine, re-reads cookies without a restart, automatic 3-day catch-up, retry of failed e-mails.
- Hindi + English OCR, searchable archive, screen-reader-friendly dashboard and PDF.

## Known limitations
- Windows only (DPAPI, scheduled task). A Linux service is planned.
- Hindi display type in headlines is OCR'd less reliably than body text.
- A failed e-mail currently re-scans the papers on retry; a re-send of the finished report is planned for 2.4.

## Upgrade
Existing installations: extract the zip over the installation folder and run `Install.bat` again (data is kept), or use `ApplyUpdate.bat` from the update package.

Licence: GNU AGPL-3.0-or-later. Please read `ETHICAL_USE.md`.
