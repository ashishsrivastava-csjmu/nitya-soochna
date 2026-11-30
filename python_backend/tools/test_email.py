# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Try to connect and log in to the configured SMTP server and explain what fails."""
from __future__ import annotations
import json, smtplib, socket, ssl, sys
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / "settings.json"
s = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
host = (s.get("smtp_server") or "smtp.gmail.com").strip()
port = int(s.get("smtp_port") or 587)
user = (s.get("smtp_user") or "").strip()
pwd = (s.get("smtp_pass") or "").replace(" ", "").strip()
print(f"Server: {host}:{port}   Sender: {user or '(not set)'}   App password: {'set (' + str(len(pwd)) + ' chars)' if pwd else 'NOT SET'}")
if not user or not pwd:
    print("-> Enter the sender e-mail and its app password in Admin -> E-mail gateway, then run this again.")
    sys.exit(1)
try:
    ip = socket.gethostbyname(host)
    print(f"DNS: {host} -> {ip}")
except Exception as e:
    print(f"-> DNS failed ({e}). The server has no internet or DNS is blocked.")
    sys.exit(1)

def attempt(p: int, ssl_mode: bool) -> bool:
    print(f"Trying port {p} ({'SSL' if ssl_mode else 'STARTTLS'}) ...", end=" ")
    try:
        if ssl_mode:
            srv = smtplib.SMTP_SSL(host, p, timeout=20, context=ssl.create_default_context())
        else:
            srv = smtplib.SMTP(host, p, timeout=20)
            srv.ehlo(); srv.starttls(context=ssl.create_default_context()); srv.ehlo()
        srv.login(user, pwd)
        srv.quit()
        print("OK - login successful")
        return True
    except smtplib.SMTPAuthenticationError as e:
        print(f"connected, but LOGIN REJECTED: {e.smtp_error!r}")
        print("-> The app password is wrong/expired, or 2-Step Verification is off for this account.")
        return False
    except (socket.timeout, TimeoutError):
        print("TIMEOUT - port blocked by a firewall/antivirus")
        return False
    except ConnectionRefusedError:
        print("REFUSED - port blocked")
        return False
    except smtplib.SMTPServerDisconnected as e:
        print(f"connection closed by the other side ({e}) - usually a firewall/antivirus 'mail shield' or a proxy")
        return False
    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}")
        return False

ok = attempt(port, port == 465) or attempt(465 if port != 465 else 587, port != 465)
if ok:
    print("\nE-mail gateway works. If the dashboard still fails, restart the service (Stop.bat, Start.bat).")
else:
    print("\nE-mail still blocked. If both ports time out or close, ask the university IT to allow outbound TCP 587/465")
    print("from this server to smtp.gmail.com, or to whitelist venv\\Scripts\\python.exe in the antivirus.")
sys.exit(0 if ok else 2)
