# Contributing

Thank you for helping other libraries run their own clipping service.

- **Bugs and questions**: open a GitHub issue with the newspaper, the date, the operating system and the
  relevant lines of `logs/scheduler.log` or `logs/server.log`. Never paste passwords, cookies or
  `settings.json`.
- **A new newspaper**: most titles can be added without code from the *Newspapers & access* page (URL
  pattern with date/page placeholders). Share a working pattern in an issue so it can be documented. A
  publisher that needs a dedicated reader goes in `python_backend/` beside the existing ones
  (`amar_ujala_scraper.py`, `amrit_vichar_scraper.py`); keep the three access models (open pages,
  institutional login, browser session) and never add paywall circumvention (see ETHICAL_USE.md).
- **Code**: Python 3.12, type hints, no new heavy dependencies without discussion. Run
  `python -m pyflakes python_backend` before a pull request. Front-end changes go in `src/` and are built
  with `build_ui.bat` / `build_ui.sh` (esbuild); commit the rebuilt `python_backend/dist/`.
- **Licence**: contributions are accepted under the AGPL-3.0-or-later, the same licence as the project.
  Add the SPDX header found at the top of every source file to any new file.
