NITYA SOOCHNA v2.2 - complete folder
====================================
Daily newspaper clipping service with the new "Newspapers & access" page.

TWO WAYS TO RUN
---------------
A) Try it next to an existing installation (no changes to the live service):
   double-click RunHere.bat  -> http://localhost:3001  (admin page: http://localhost:3001/admin/newspapers)
   First time: right-click RunHere.bat -> Run as administrator. It installs by itself whatever is missing:
   Python 3.12, the Microsoft Visual C++ runtime, Tesseract OCR with Hindi, and the Python packages
   (internet needed once, 5-10 minutes). After that a double-click is enough.

B) Install as the permanent service on a new PC (scheduled task on port 3000, starts with Windows):
   right-click Install.bat -> Run as administrator. Then Start.bat / Stop.bat / Status.bat as before.
   Do NOT run Install.bat on a PC that already runs the live service - it replaces that task.

FIRST-TIME SETTINGS
-------------------
1. Admin Portal -> set the admin password (settings.json ships without one, and without the SMTP password).
2. Admin Portal -> Branding, Keywords, E-mail (SMTP user + app password, recipients).
3. /admin/newspapers -> editions (paste any page URL of your city's e-paper), access mode per paper,
   subscription expiry dates, alerts e-mail. Press "Test access" on each paper, then Save.
   See README_NEWSPAPERS_PAGE.txt for details.

ETHICAL USE
-----------
This software reads only newspapers the institution is entitled to: public e-papers as any reader would,
subscription titles through the institution's own login. All articles remain the property of their publishers
and every clipping carries its source.
