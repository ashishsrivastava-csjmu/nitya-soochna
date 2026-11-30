# Changelog

## 1.0.0 — first public release (29 November 2026)

Public numbering starts here. Internal builds 2.0–2.3.9 ran in production at CSJM University, Kanpur from
September 2025; their entries are kept below as history. 1.0.0 is identical to internal build 2.3.9:
Newspapers & access page, six built-in newspapers (incl. Hindustan Times), three-stage clipping with the
keyword-anchored crop, self-installing service and one-click updater, AGPL-3.0 licence.

## Internal versions before the public release


## 2.1.4 — Hotfixes (22 October 2026)

### Fixed
- **Full PDF for a past date** showed an error (Hindustan 404, Amar Ujala/Inext "no page images") or even a *different*
  edition (Jagran returned today's Bhagalpur paper for yesterday's date): the newspaper websites only serve today's
  edition at those addresses. For any date other than today the Full PDF button now builds the paper from the pages
  stored by that day's scan (same as Archive → Full paper) and, if none exist, shows a clear explanation instead of
  raw JSON. For today it falls back to the stored pages when the website is unreachable.
- **Inext did not work at all** (no pages found in the daily scan, Full PDF failed). Inext's e-paper names its page
  images like Jagran (`…-pgN-0ss.png`, large version `m-…-pgN-0.png`) but keeps them outside the `/EpaperImages/`
  folder the reader looked for. Page images are now recognised by name, so the scan and Full PDF work for Inext.
- **Full PDF for Amar Ujala and Amrit Vichar** always failed with "No … page images were available".
  The live full-paper builder looked for image fields these two readers never provide; it now resolves
  every page image the same way the scanner does.
- **Run after a reboot with no network.** If the computer starts (or the service restarts) before the
  network is up, the daily run no longer records "0 clippings, e-mail failed" and gives up. The scheduler
  now waits until the internet is reachable (checked every 30 s) before running, and if the e-mail still
  fails it retries the run/e-mail every 15 minutes (up to 8 times) during the day.

## 2.1.0 — Phase 2 + Inext (October 2026)

### Added
- Application name **नित्य सूचना · Nitya Soochna** on the dashboard, PDF cover/footers and e-mail (editable in Admin → Report identity).
- Installer now downloads and silently installs Python and Tesseract when missing (winget or direct download).
- `FixEmail.bat` (firewall rules for outbound SMTP + live mail test) and *Send test e-mail* button in Admin.
- **Search tab**: full-text search of every scanned newspaper page (any topic), by word/phrase, date range
  and newspaper; Hindi spelling/OCR tolerant. Results show a highlighted snippet, *Open page* (stored page
  image) and *Clip this story*, which cuts the matching story with the existing cropping pipeline and adds it
  to a **clipping basket** that can be downloaded as a PDF or e-mailed. Pages are indexed from the first scan
  after this version is installed.
- **Inext** (epaper.inextlive.com, Kanpur) added as the fifth newspaper, using the same platform code as
  Dainik Jagran (article map + OCR). No layout model needed.
- **Archive tab**: *Full paper* buttons per date and newspaper, built from the stored page images
  (works offline and for past dates, unlike the live *Full PDF* button).
- Setting *Keep page images (days)* (default 365) with automatic clean-up after each daily run.

### Changed
- PDF article pages no longer print the OCR'd headline; the clipping itself is enlarged to fill the page.
- Report cover and e-mail list all five newspapers.


## 2.0.0 — Phase 1 (October 2026)

### Fixed
- **Duplicate e-mails.** Two copies of the scheduler could run at once and the VC received every report twice.
  The schedule now runs inside the server process and claims each date in the database before scanning;
  a second copy, a reboot or a manual re-run can never send a second e-mail for the same day.
- **Archive showed several entries per day.** One entry per date; clippings index is replaced, not appended.
- **Stories about other universities** could pass with "confidence 50". Without a University name or a listed
  person a story is now never reported automatically.
- **Report quality:** near-duplicate clippings removed, OCR-garbage and date-line titles cleaned,
  Hindustan *Kanpur Smart* edition included (configurable).

### Changed
- All credits replaced by **Central Library, CSJM University, Kanpur** (PDF cover and footers, e-mail,
  dashboard header/footer, About page). The wording is editable in *Admin → Report identity*.
- Sender account, recipients and admin password are no longer hard-coded; nothing personal remains in the code.
- Administrator password: created at install, stored hashed, minimum 8 characters, login throttled.
  Existing plain-text passwords are upgraded automatically on first login.
- Node.js is no longer needed at run time; the Python server serves the pre-built dashboard on port 3000.
- Anti-inspection script removed from the dashboard.

### Added
- **Keyword Manager** (Admin): University names, People, Context words, Institutions to ignore —
  editable without programming; applied from the next scan. *Restore defaults* button.
- **Report identity** settings and **Daily schedule & status** card with *Scan now* buttons.
- `/api/keywords`, `/api/branding`, `/api/scheduler/status`, `/api/scheduler/run-now`, `/api/admin-setup`.
- One-click `Install.bat` (imports the old archive), `Upgrade.bat`, `Status.bat`, `Start/Stop.bat`,
  `RunScanNow.bat`, `Uninstall.bat`; Windows service via Scheduled Task with automatic restart.

### Unchanged on purpose
- `layout_detector.py`, both `models/*/best.onnx` files and the cropping code in
  `amar_ujala_scraper.py` / `amrit_vichar_scraper.py` are byte-for-byte identical to the previous version.

## Planned
- Phase 2: full-text search of all news (not only University news) by date range, with "Clip this".
- Phase 3: automatic full-newspaper archive per day, Inext, retention settings.
