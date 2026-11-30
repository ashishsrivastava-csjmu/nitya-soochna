# नित्य सूचना · Nitya Soochna

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24676047.svg)](https://doi.org/10.5281/zenodo.24676047) [![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)

**An open-source, AI-assisted daily newspaper clipping service for institutions.**
Built and run at the Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur (India).

Every morning Nitya Soochna reads the day's e-paper pages of the newspapers your institution subscribes
to, recognises the text (Hindi and English), finds every story that mentions your institution, cuts the
story out of the page, and e-mails a dated PDF of clippings to your officers before office hours. A
searchable archive, a web dashboard and a one-click Windows installer are included.

| | |
| --- | --- |
| Licence | GNU AGPL-3.0-or-later (see `LICENSE`) |
| Platform | Windows 10/11 or Windows Server 2016+ (one machine; no cloud services) |
| Languages | Hindi (Devanagari) and English OCR; any script Tesseract supports with its trained data |
| Newspapers built in | Dainik Jagran, Hindustan, Amar Ujala, Amrit Vichar, Inext, Hindustan Times — any other title can be added from the *Newspapers & access* page by URL pattern |
| Status | In daily production at CSJMU since 2025; replicated at a second site in one working day |

## How it works

1. **Retrieve** — at the scheduled time (06:30 IST by default) the pages of each enabled newspaper are listed and downloaded from the publisher's e-paper, using the institution's own subscription where the publisher requires a login.
2. **Recognise** — each page is OCR'd with Tesseract (`hin+eng`), or the publisher's article map is used where one exists.
3. **Match** — a bilingual keyword list (institution names, abbreviations, officers, policy terms, with spelling and transliteration variants) is matched with Devanagari normalisation.
4. **Clip** — the story is cut by the first method that succeeds: the publisher's article map → a YOLOv8 layout-detection model → a keyword-anchored crop that grows from the matching line to the surrounding column gutters and rules → the whole page as a last resort.
5. **Filter** — a relevance model rejects namesakes and advertisements and grades the rest.
6. **Deliver** — a PDF with one section per newspaper is e-mailed and archived; failed days are re-scanned automatically for three days; subscription expiry reminders and "no pages" alerts are sent by e-mail.

## Install (about 15 minutes)

1. Download the latest release zip from the *Releases* page and extract it into a permanent folder, e.g. `C:\NityaSoochna`.
2. Right-click `Install.bat` → *Run as administrator*. The installer downloads Python, Tesseract and the Visual C++ runtime if they are missing, creates the environment, asks for the run time, sender e-mail (Gmail App Password) and recipients, registers a hidden background service that starts with Windows, opens the firewall port and creates shortcuts.
3. Open `http://localhost:3000` → *Admin Portal* → keywords and recipients; → *Newspapers & access* → tick your newspapers, choose the city edition (paste any page URL of your city's e-paper and the fields fill themselves), choose the access model and press *Test access*.
4. For subscription papers that check the subscriber (Hindustan, Hindustan Times): sign in once at the publisher's e-paper site in Firefox on the server, or enter the institution's login on the page (stored encrypted with Windows DPAPI).

Full instructions: `docs/INSTALL_GUIDE.md`, `docs/OPERATIONS.md`, `docs/NEWSPAPERS_PAGE.txt`.
Day-to-day: `Start.bat`, `Stop.bat`, `Status.bat`, `RunScanNow.bat`, `Upgrade.bat`, `Uninstall.bat`.

## Ethical use

The software reads only newspapers the institution subscribes to and only through the institution's own
access. It does not circumvent paywalls, and changes that would are not accepted. Clippings are for the
institution's internal current-awareness use and always carry their source. Read `ETHICAL_USE.md` before
deploying.

## Repository layout

```
python_backend/      server, scheduler, newspaper readers, OCR, clipping, PDF, archive (Python 3.12)
python_backend/dist/ built dashboard (React, esbuild) served by the server
src/                 dashboard source (TypeScript/React)
scripts/             installer and service scripts (PowerShell)
installer/           Inno Setup script for a Setup.exe (optional)
docs/                installation and operations guides
```

## Citation

If you use Nitya Soochna in your institution or research, please cite it (see `CITATION.cff`):

> Srivastava, A. K. (2026). *Nitya Soochna: an open-source daily newspaper clipping service for institutions* (Version 1.0.0) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.24676047

Source code: https://github.com/ashishsrivastava-csjmu/nitya-soochna

A paper describing the design and its evaluation is in preparation.

## Acknowledgements

Developed by Ashish Kumar Srivastava, University Librarian, CSJM University, Kanpur, with the
encouragement of Prof. Vinay Kumar Pathak, Vice-Chancellor. Built on Tesseract OCR, Ultralytics YOLOv8,
ONNX Runtime, PyMuPDF, Pillow and React.

## Licence

Copyright (C) 2025–2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur.
This program is free software: you can redistribute it and/or modify it under the terms of the GNU Affero
General Public License as published by the Free Software Foundation, either version 3 of the License, or
(at your option) any later version. It is distributed WITHOUT ANY WARRANTY. See `LICENSE`.
