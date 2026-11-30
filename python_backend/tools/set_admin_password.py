# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Set (or reset) the dashboard administrator password from the server console.

Usage:  python tools/set_admin_password.py            (asks for the password)
        python tools/set_admin_password.py --check    (only reports whether one is set)

Used by the installer, and by the librarian if the password is forgotten.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import sys
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / "settings.json"


def hash_password(password: str) -> str:
    salt = hashlib.sha256(os.urandom(16)).hexdigest()[:16]
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2${salt}${digest.hex()}"


def main() -> int:
    data: dict = {}
    if SETTINGS.exists():
        try:
            data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    if "--check" in sys.argv:
        print("set" if data.get("admin_password") else "missing")
        return 0
    pwd = os.environ.get("CSJMU_ADMIN_PASSWORD")
    if not pwd:
        while True:
            pwd = getpass.getpass("New administrator password (min 8 characters): ")
            if len(pwd) < 8:
                print("Too short, try again.")
                continue
            if getpass.getpass("Repeat password: ") != pwd:
                print("Passwords do not match, try again.")
                continue
            break
    if len(pwd) < 8:
        print("Password must be at least 8 characters.")
        return 1
    data["admin_password"] = hash_password(pwd)
    tmp = SETTINGS.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS)
    print("Administrator password saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
