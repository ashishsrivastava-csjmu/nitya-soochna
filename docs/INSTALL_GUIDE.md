# नित्य सूचना · Nitya Soochna — Installation Guide (v2.1.4)

Automated daily newspaper-clipping service of the Central Library, CSJM University, Kanpur.
Every morning it scans the Kanpur editions of Dainik Jagran, Hindustan, Amar Ujala, Amrit Vichar and Inext,
clips the news about the University, compiles a PDF and e-mails it to the configured recipients.

## 1. What you need

| Item | Requirement |
|---|---|
| Computer | Windows 10 / 11 or Windows Server, 64-bit, 8 GB RAM, 5 GB free disk. It must stay **powered on** every morning (a locked screen is fine; sleep/shutdown is not). |
| Internet | Working internet on that computer, with outgoing mail (port 587/465) not blocked. |
| Package | `CSJMU_MediaReport_v2.1.4.zip` (this package). |
| E-mail account | A Google (Gmail / Google Workspace) account to send from, with 2-Step Verification on and an **App password** (see §4). |
| Rights | A Windows account with **administrator** rights for the installation only. |

Python and Tesseract OCR are installed automatically by the installer if they are missing. Nothing else needs to be installed first.

## 2. Install (about 10 minutes)

1. Extract the zip. Copy the folder `CSJMU_MediaReport` to **`C:\CSJMU_MediaReport`** (any local folder is fine; avoid the Desktop and network drives).
2. Right-click **`Install.bat`** → **Run as administrator**.
3. Answer the questions when asked:
   - *Folder of an old installation to import* → press **Enter** to skip (only used when upgrading from the earlier intern version).
   - *Morning run time* → e.g. `06:30` (24-hour, Indian time).
   - *Sender e-mail* and its **16-letter app password** (§4).
   - *Recipients* → e-mail addresses that should receive the report, separated by commas.
   - *Administrator password* for the dashboard's Admin Portal (at least 8 characters — write it down).
4. The installer installs the Python packages, registers the background service (starts at boot, restarts itself), opens firewall port 3000 and creates desktop shortcuts. At the end it prints the dashboard address.
5. Open **http://localhost:3000** — the dashboard should appear. From other computers on the same network use `http://<IP of this computer>:3000` (type `http://` explicitly; the site has no https).

## 3. First checks after installing

1. Desktop shortcut **Status** → service must show *Running*.
2. Dashboard → **Admin Portal** (log in with the administrator password) → *E-mail gateway* → **Send test e-mail** → the sender's inbox receives a test mail.
3. Admin Portal → **Scan now and e-mail** → within about 10 minutes the recipients receive today's report. (Note: on a newspaper holiday, e.g. the day after Dussehra/Diwali/Holi, there are no editions and the report will be empty.)
4. Admin Portal → **Keyword Manager** → check the University names, people (e.g. the Vice-Chancellor's name in the spellings newspapers use) and institutions to ignore. These can be changed any time without reinstalling.
5. Admin Portal → **Report identity** → "Prepared by" line, report title and application name shown on the PDF and e-mail.

## 4. Gmail app password (one time)

Sign in to the sending Google account → *Manage your Google Account* → **Security** → turn on **2-Step Verification** → open <https://myaccount.google.com/apppasswords> → create an app password named "Media Report" → copy the 16 letters (spaces don't matter) into the installer or later into *Admin → E-mail gateway*. Never use the account's normal password.

## 5. Daily use

| Task | Where |
|---|---|
| Today's clippings, scan a date by hand, PDF, e-mail | **Scanner** tab |
| Search any news (any topic) by word, date range, newspaper; clip it; e-mail | **Search** tab |
| Earlier reports, complete newspaper of a past day | **Archive** tab |
| Recipients, keywords, schedule, identity, e-mail settings, password | **Admin Portal** tab |
| Is everything running? | Desktop shortcut **Status** |
| Re-run today's scan | Admin → *Scan now*, or shortcut **Run scan now** |

The **Full PDF** button downloads today's complete newspaper live from the website; for past dates it is built from the pages stored during that day's scan.

## 6. If something goes wrong

| Symptom | What to do |
|---|---|
| No e-mail in the morning | Run **Status**. It shows whether the service runs, when today's run happened, clippings found and the e-mail result, plus the last log lines. |
| Computer was off / no internet at run time | The service runs the missed job as soon as the computer and internet are back, and retries a failed e-mail every 15 minutes. Keep the computer on; set Windows *Sleep* to *Never*. |
| "Authentication failed" | Wrong/expired app password → create a new one, save it in *Admin → E-mail gateway*. |
| "Connection closed / timed out" when e-mailing | Firewall/antivirus blocks outgoing mail → right-click **FixEmail.bat** → Run as administrator; it adds the rules and runs a live test. |
| Dashboard not responding | **Start.bat**; if it still fails, send `logs\server.log`. |
| Forgot administrator password | Command window in the installation folder: `venv\Scripts\python.exe python_backend\tools\set_admin_password.py` |
| A newspaper gives 0 pages for several days | Its website changed; keep `logs\scheduler.log` and ask for a fix. |

## 7. Upgrading later

Extract the new package to a *separate* folder and run its **`Upgrade.bat`** as administrator; settings, archive and reports are kept (a backup is made first). For a one-file hotfix, run the supplied `ApplyHotfix.bat`.

## 8. Uninstall

Run **`Uninstall.bat`** as administrator. It removes the service, firewall rules and shortcuts; the folder with the archive and reports is left for you to delete or keep.

## 9. Important notes

- Only **one** installation should e-mail the Vice-Chancellor; on a second (test/backup) computer leave the recipients empty.
- `python_backend\settings.json` contains the e-mail app password — do not copy it to other people.
- The trained layout models in `python_backend\models` must not be modified; they control the cropping quality.

— Central Library, CSJM University, Kanpur
