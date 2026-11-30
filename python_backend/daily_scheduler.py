# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""
daily_scheduler.py - command-line helper for the CSJMU news clipper.

The daily schedule itself now runs INSIDE server.py (one scheduler, one e-mail
per day, claimed in the database), so this file is only used for manual runs:

    python daily_scheduler.py --now               # scan + e-mail today's papers
    python daily_scheduler.py --date 2026-10-17   # scan + e-mail a specific date
    python daily_scheduler.py --date 2026-10-17 --no-email   # scan only
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

os.environ.setdefault("PYTHONNOUSERSITE", "1")
os.environ.setdefault("PYTHONUNBUFFERED", "1")

import server  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="CSJMU daily newspaper scan (manual run)")
    parser.add_argument("--now", action="store_true", help="Run for today's date (IST)")
    parser.add_argument("--date", type=str, help="Run for a specific date (YYYY-MM-DD)")
    parser.add_argument("--no-email", action="store_true", help="Build the PDF but do not send e-mail")
    parser.add_argument("--schedule", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.schedule:
        print("The daily schedule runs inside server.py now. Start the server instead.")
        sys.exit(2)

    date_ymd = args.date or dt.datetime.now(server.IST_TZ).strftime("%Y-%m-%d")
    server.COOKIE_STORE = server.FirefoxCookieStore(None)
    server.CLIENT = server.HindustanClient(server.COOKIE_STORE)
    server.CLIP_DIR.mkdir(parents=True, exist_ok=True)
    server.init_archive_db()
    server.init_scheduler_db()
    server.load_settings()

    if not server.claim_run(date_ymd, "manual-cli", force=True):
        print(f"A run for {date_ymd} is in progress right now. Try again later.")
        sys.exit(1)
    try:
        result = server.run_daily_dispatch(date_ymd, send_email=not args.no_email)
        status = "done" if (result["email_sent"] or args.no_email) else "done_no_email"
        server.finish_run(date_ymd, status, result["total"], result["email_sent"], result["email_error"])
        print(f"Finished {date_ymd}: {result['total']} clipping(s); email_sent={result['email_sent']}")
        if result["email_error"]:
            print("Email error:", result["email_error"])
    except Exception as exc:  # noqa: BLE001
        server.finish_run(date_ymd, "failed", 0, False, str(exc))
        raise


if __name__ == "__main__":
    main()
