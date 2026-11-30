# नित्य सूचना · Nitya Soochna — CSJMU Daily Media Report

Automated newspaper-clipping service of the **Central Library, CSJM University, Kanpur**.

Every morning the Kanpur editions of **Dainik Jagran, Hindustan (Kanpur + Kanpur Smart), Amar Ujala,
Amrit Vichar and Inext** are scanned, news about the University is clipped, compiled into one PDF and e-mailed to the
configured recipients. Every report is kept in an archive and can be downloaded again from the dashboard.

Version 1.0.0 (first public release) — see `CHANGELOG.md` for what changed.

---

## 1. Installing on the library server (first time)

Requirements: Windows 10/11 or Windows Server, internet access, about 2 GB free disk.
Nothing else needs to be installed beforehand: the installer detects whether **Python** and **Tesseract OCR**
are present and, if not, downloads them from their official sites and installs them silently
(via winget where available, otherwise directly). If the internet is restricted, install them yourself first:
Python 3.12 from python.org with *"Add python.exe to PATH"* ticked, and Tesseract from
https://github.com/UB-Mannheim/tesseract/wiki in its default folder.

1. Copy this whole folder to **`C:\CSJMU_MediaReport`** (any folder works; avoid the Desktop).
2. If the old version is running, open its folder and run `stop_server.bat` once.
3. Right-click **`Install.bat`** → **Run as administrator**. The installer will:
   - install Python packages (2–5 minutes),
   - ask for the **folder of the old installation** so the archive since 23 September is imported (press Enter to skip),
   - ask for the **morning run time**, the **sender e-mail** (`library@csjmu.ac.in`) and its **app password**, and the **recipients**,
   - ask you to create the **administrator password** (at least 8 characters — write it down),
   - register the background service (starts at boot, restarts itself), open the firewall port and create desktop shortcuts.
4. The dashboard opens at **http://localhost:3000/**. On other computers in the library network use
   `http://<server-ip>:3000/` (the installer prints the address).

Nothing else needs to be started by hand. There is exactly **one** background service; it runs the dashboard
and the daily schedule together, so a day can never be e-mailed twice.

### Gmail app password
Sign in to the library Google account → *Manage your Google Account* → *Security* → turn on
*2-Step Verification* → open https://myaccount.google.com/apppasswords → create a password named
"Media Report" → paste the 16 letters into the installer (or later into *Admin → E-mail gateway*).

---

## 2. Daily use

| What | Where |
|---|---|
| See today's clippings, scan a date by hand, download the PDF, send by e-mail | **Scanner** tab |
| Find any news (not only University news) by word, date range and newspaper; clip it; e-mail it | **Search** tab |
| Download any previous day's report, or a complete newspaper of that day | **Archive** tab |
| Change recipients, keywords, report title, schedule, e-mail settings, password | **Admin Portal** tab |
| Check that everything is running | Desktop shortcut **Status** (or `Status.bat`) |
| Re-run today's (or any) scan | Admin tab → *Scan now*, or desktop shortcut **Run scan now** |

The **Full PDF** button on the Scanner tab downloads the complete newspaper live from the website (one paper
at a time); the **Archive** tab's *Full paper* buttons build it from the pages stored during the morning scan,
which also works for past dates.

### Searching other news
**Search** tab → type a word or phrase (Hindi or English), optionally a date range and newspaper → *Search*.
Each hit shows the newspaper, date, page and a highlighted extract. *Open page* shows the whole page;
*Clip this story* cuts out the story containing your words and puts it in the **clipping basket**, from where
you can download a PDF or e-mail it to the recipients. Pages are stored from the first morning scan after
this version was installed (earlier dates cannot be searched). Page images are kept for the number of days
set in *Admin → Daily schedule* (default 365); the text stays searchable forever.

### When the Vice-Chancellor or another officer changes
Admin Portal → **Keyword Manager** → *People*: remove the old name, add the new name in the spellings the
newspapers use (e.g. `प्रो. राम कुमार`, `राम कुमार`, `Ram Kumar`). Takes effect from the next scan.
The same card holds the University's names, context words and the institutions to ignore
(HBTU, CSA, IIT Kanpur …). *Restore defaults* brings back the original lists.

### Report identity
Admin Portal → **Report identity** sets the "Prepared by" line (default *Central Library, CSJM University,
Kanpur*), the University name, the report title (English or Hindi) and the e-mail sender name. These appear
on the PDF cover, every page footer, the e-mail and the dashboard.

---

## 3. If something goes wrong

- **No e-mail arrived** → run **Status**. It shows whether the service is running, when today's run happened,
  how many clippings were found and whether the e-mail was sent. The last log lines are printed too.
- **"Dashboard not responding"** → `Start.bat`. If it still fails, send `logs\server.log` for help.
- **E-mail error "Authentication failed"** → the app password is wrong or expired; create a new one and save it
  in *Admin → E-mail gateway*.
- **E-mail error "Connection unexpectedly closed" / timed out** → the server's firewall or antivirus is blocking
  outbound mail. Right-click **`FixEmail.bat`** → *Run as administrator*: it adds the firewall rules and runs a
  live test that says exactly what is wrong. *Admin → E-mail gateway → Send test e-mail* does the same test
  from the dashboard.
- **Forgot the administrator password** → on the server open a command window in the installation folder and run
  `venv\Scripts\python.exe python_backend\tools\set_admin_password.py`.
- **A newspaper gives 0 pages for several days** → its website has probably changed; keep the logs and ask for a fix.

Logs: `logs\scheduler.log` (daily runs) and `logs\server.log` (service). Both are plain text.

---

## 4. Upgrading to a newer version

1. Extract the new package to a *separate* folder (e.g. `C:\Downloads\CSJMU_MediaReport_v2.1.4`).
2. Right-click its **`Upgrade.bat`** → *Run as administrator* and confirm the installation folder.
3. Settings, archive, clippings and reports are kept; a backup copy of `settings.json` and `archive.db` is made first.

---

## 5. Files and folders

```
C:\CSJMU_MediaReport\
├── Install.bat / Upgrade.bat / Uninstall.bat / FixEmail.bat   one-click administration
├── Status.bat / Start.bat / Stop.bat / RunScanNow.bat
├── python_backend\
│   ├── server.py              dashboard API, PDF/e-mail, built-in daily scheduler
│   ├── search_index.py        full-text index of scanned pages (Search tab)
│   ├── pages\                 stored page images, one folder per date
│   ├── *_scraper.py, layout_detector.py, models\   newspaper readers and the trained layout models (unchanged)
│   ├── unified_keywords.py    keyword engine (lists come from settings.json)
│   ├── settings.json          recipients, keywords, identity, schedule, e-mail  (never share this file)
│   ├── archive.db             report history and run log
│   ├── clippings\  reports\   images and PDFs
│   └── dist\                  the dashboard (pre-built)
├── .cache\tesseract\          Hindi + English OCR language data
├── logs\
└── src\, public\, build_ui.bat   dashboard source — only for developers (needs Node.js)
```

Advanced: `venv\Scripts\python.exe python_backend\daily_scheduler.py --date 2026-10-01 --no-email`
scans a past date from the command line.

---

Prepared by the Central Library, CSJM University, Kanpur.
