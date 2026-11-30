# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Newspaper access management for Nitya Soochna.

One place for everything an institution changes when it adopts the app:
  * which papers are scanned and for which city/edition,
  * how each paper is accessed - public e-paper, the institution's own login (username/password),
    the browser session on the server PC, or a public RSS feed,
  * subscription expiry dates with e-mail reminders, lapse alerts and automatic catch-up.

Nothing here reads a subscription e-paper without the institution's own credentials.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import json
import logging
import os
import re
import secrets
import smtplib
import sys
import threading
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any, Callable

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

logger = logging.getLogger("newspapers")

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "newspapers_state.json"

ACCESS_MODES = {
    "public": "Public e-paper (no login needed)",
    "login": "Institution login (username & password)",
    "browser": "Browser session on this PC (sign in once in Firefox)",
    "feed": "Public RSS feed (headlines & summaries)",
}

# Kanpur defaults = the CSJMU installation. Another library only changes editions / access on the admin page.
DEFAULTS: dict[str, Any] = {
    "institution": {"name": "Central Library", "city": "Kanpur", "city_hi": "कानपुर", "email": ""},
    "papers": {
        "jagran": {"name": "Dainik Jagran", "platform": "jagran", "enabled": True, "access": "public",
                   "edition_code": "64", "edition_slug": "kanpur", "edition_name": "Kanpur"},
        "hindustan": {"name": "Hindustan", "platform": "hindustan", "enabled": True, "access": "browser",
                      "edition_id": "21", "edition_code": "KNP_NGR", "edition_slug": "kanpur", "edition_name": "Kanpur",
                      "edition2_id": "1064", "edition2_code": "KNP_KNP", "edition2_slug": "kanpur-smart", "edition2_name": "Kanpur Smart"},
        "amarujala": {"name": "Amar Ujala", "platform": "amarujala", "enabled": True, "access": "browser",
                      "edition_slug": "kanpur-city", "edition_name": "Kanpur City"},
        "amritvichar": {"name": "Amrit Vichar", "platform": "amritvichar", "enabled": True, "access": "public",
                        "category_id": "18", "edition_slug": "kanpur-city", "edition_name": "Kanpur City"},
        "inext": {"name": "Inext", "platform": "jagran", "enabled": True, "access": "public",
                  "edition_code": "6", "edition_slug": "kanpur", "edition_name": "Kanpur"},
        # Hindustan Times (English) - same HT Media e-paper platform as Hindustan; off until a library switches it on.
        "ht": {"name": "Hindustan Times", "platform": "htmedia", "enabled": False, "access": "browser",
               "base": "https://epaper.hindustantimes.com", "edition_slug": "lucknow-city", "edition_name": "Lucknow City"},
    },
}
COMMON_FIELDS = {"username": "", "password_enc": "", "login_url": "", "expires": "", "feeds": "", "notes": ""}
ORDER = ["jagran", "hindustan", "amarujala", "amritvichar", "inext", "ht"]

# Where each platform's sign-in page lives (used by the "login" mode; editable on the page).
LOGIN_URLS = {
    "hindustan": "https://epaper.livehindustan.com/",
    "htmedia": "https://epaper.hindustantimes.com/",
    "amarujala": "https://epaper.amarujala.com/login",
    "jagran": "https://epaper.jagran.com/",
    "amritvichar": "https://epaper.amritvichar.com/",
}
PLATFORM_HOME = {
    "jagran": "https://epaper.jagran.com", "hindustan": "https://epaper.livehindustan.com", "htmedia": "https://epaper.hindustantimes.com",
    "amarujala": "https://epaper.amarujala.com", "amritvichar": "https://epaper.amritvichar.com",
}
INEXT_HOME = "https://epaper.inextlive.com"


# --------------------------------------------------------------------------- config
def _deep_merge(base: dict, over: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load(settings: dict) -> dict:
    """Merged newspaper configuration (defaults + settings['newspapers'])."""
    cfg = _deep_merge(DEFAULTS, settings.get("newspapers") or {})
    for slug, p in cfg["papers"].items():
        for k, v in COMMON_FIELDS.items():
            p.setdefault(k, v)
        p.setdefault("slug", slug)
        if not p.get("login_url"):
            p["login_url"] = LOGIN_URLS.get(p.get("platform", slug), "") if slug != "inext" else INEXT_HOME
    return cfg


def paper_order(cfg: dict) -> list[str]:
    """Built-in papers first (fixed order), then custom papers in the order they were added."""
    return [s for s in ORDER if s in cfg["papers"]] + [s for s in cfg["papers"] if s not in ORDER]


def enabled_papers(cfg: dict) -> list[tuple[str, str]]:
    return [(cfg["papers"][s]["name"], s) for s in paper_order(cfg) if cfg["papers"][s].get("enabled")]


def custom_papers(cfg: dict) -> list[str]:
    return [s for s in cfg["papers"] if s not in ORDER]


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "", name.lower()) or "paper"
    return base[:24]


def add_custom_paper(cfg: dict, form: dict[str, list[str]]) -> str:
    g = lambda k, d="": (form.get(k) or [d])[0].strip()  # noqa: E731
    name = g("new_name")
    if not name or not g("new_pattern"):
        raise ValueError("Newspaper name and page URL pattern are required.")
    slug = _slugify(name); i = 2
    while slug in cfg["papers"]:
        slug = f"{_slugify(name)}{i}"; i += 1
    cfg["papers"][slug] = {"slug": slug, "name": name, "platform": "generic", "enabled": True, "access": g("new_access", "public") if g("new_access") in ACCESS_MODES else "public",
                           "pattern": g("new_pattern"), "edition_slug": g("new_city"), "edition_name": g("new_edition_name") or g("new_city").title() or "Main",
                           "username": g("new_username"), "password_enc": encrypt(g("new_password")) if g("new_password") else "", "login_url": g("new_login_url"),
                           "expires": g("new_expires"), "feeds": "", "notes": g("new_notes")}
    return slug


def home_url(p: dict) -> str:
    return INEXT_HOME if p.get("slug") == "inext" else PLATFORM_HOME.get(p.get("platform", ""), "")


# --------------------------------------------------------------------------- edition detection
def detect_edition(platform: str, url: str, slug: str = "") -> dict[str, str]:
    """Pull the edition identifiers out of any e-paper page URL the admin pastes."""
    u = (url or "").strip()
    out: dict[str, str] = {}
    if platform == "jagran":
        # https://epaper.jagran.com/03-Nov-2026-64-kanpur-edition-kanpur-page-1.html
        # https://epaper.inextlive.com/mepaper/24-sep-2026-6-kanpur-edition-kanpur-page-6.html
        m = re.search(r"/(?:mepaper/)?\d{1,2}-[A-Za-z]{3}-\d{4}-(\d+)-([a-z0-9-]+?)-edition-([a-z0-9-]+?)-page-\d+", u, re.I)
        if m:
            out = {"edition_code": m.group(1), "edition_slug": m.group(2).lower(), "edition_name": m.group(2).replace("-", " ").title()}
    elif platform == "amarujala":
        # https://epaper.amarujala.com/kanpur-city/my-city/03112026/01.html?format=img&ed_code=kanpur-city
        m = re.search(r"ed_code=([a-z0-9-]+)", u, re.I) or re.search(r"amarujala\.com/([a-z0-9-]+)/", u, re.I)
        if m:
            out = {"edition_slug": m.group(1).lower(), "edition_name": m.group(1).replace("-", " ").title()}
    elif platform == "amritvichar":
        # https://epaper.amritvichar.com/category/18/kanpur-city   or   /view/24249/amrit-vichar-kanpur-city-epaper-...
        m = re.search(r"/category/(\d+)/([a-z0-9-]+)", u, re.I)
        if m:
            out = {"category_id": m.group(1), "edition_slug": m.group(2).lower(), "edition_name": m.group(2).replace("-", " ").title()}
        else:
            m = re.search(r"amrit-vichar-([a-z0-9-]+?)-epaper", u, re.I)
            if m:
                out = {"edition_slug": m.group(1).lower(), "edition_name": m.group(1).replace("-", " ").title()}
    elif platform == "htmedia":
        # https://epaper.hindustantimes.com/edition/lucknow-city?date=2026-11-27   or   /lucknow-city/...
        m = re.search(r"hindustantimes\.com/(?:edition/)?([a-z0-9-]+)", u, re.I)
        if m and m.group(1) not in ("edition", "home", "epaper", "login", "be"):
            out = {"edition_slug": m.group(1).lower(), "edition_name": m.group(1).replace("-", " ").title()}
    elif platform == "hindustan":
        # https://epaper.livehindustan.com/kanpur/... or ?edition=21 / editioncode=KNP_NGR style links
        m = re.search(r"[?&](?:edition(?:id)?|ed)=(\d+)", u, re.I)
        if m:
            out["edition_id"] = m.group(1)
        m = re.search(r"[?&](?:editioncode|code)=([A-Z_]+)", u, re.I)
        if m:
            out["edition_code"] = m.group(1)
        m = re.search(r"livehindustan\.com/([a-z-]+)/", u, re.I)
        if m and m.group(1) not in ("edition", "home", "epaper"):
            out["edition_slug"] = m.group(1).lower(); out["edition_name"] = m.group(1).replace("-", " ").title()
    return out


# --------------------------------------------------------------------------- credentials (encrypted at rest)
def _dpapi(data: bytes, encrypt: bool) -> bytes | None:
    """Windows DPAPI - the secret can only be read by the same Windows user on the same PC."""
    if not sys.platform.startswith("win"):
        return None
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    inp, outp = BLOB(len(data), buf), BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inp), "NityaSoochna", None, None, None, 0, ctypes.byref(outp)):
        return None
    try:
        return ctypes.string_at(outp.pbData, outp.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(outp.pbData)


_KEY_FILE = ROOT / ".credkey"


def _xor_key() -> bytes:
    """Fallback for non-Windows hosts: a random key file next to the app (keeps secrets out of settings.json)."""
    if not _KEY_FILE.exists():
        _KEY_FILE.write_bytes(secrets.token_bytes(32))
    return _KEY_FILE.read_bytes()


def encrypt(secret: str) -> str:
    if not secret:
        return ""
    raw = secret.encode("utf-8")
    enc = _dpapi(raw, True)
    if enc is not None:
        return "dpapi:" + base64.b64encode(enc).decode()
    k = _xor_key()
    return "xor:" + base64.b64encode(bytes(b ^ k[i % len(k)] for i, b in enumerate(raw))).decode()


def decrypt(token: str) -> str:
    if not token:
        return ""
    try:
        kind, b64 = token.split(":", 1)
        raw = base64.b64decode(b64)
        if kind == "dpapi":
            out = _dpapi(raw, False)
            return out.decode("utf-8") if out else ""
        k = _xor_key()
        return bytes(b ^ k[i % len(k)] for i, b in enumerate(raw)).decode("utf-8")
    except Exception:
        return ""


# --------------------------------------------------------------------------- access sessions
class LoginSession:
    """Signs in to a publisher site with the institution's own account (generic HTML-form login)."""

    def __init__(self) -> None:
        self._sessions: dict[str, Any] = {}
        self._lock = threading.Lock()
        self.last: dict[str, dict[str, Any]] = {}

    def _find_form(self, html_text: str) -> tuple[str, dict[str, str], str, str] | None:
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            return None
        soup = BeautifulSoup(html_text, "html.parser")
        for form in soup.find_all("form"):
            pw = form.find("input", {"type": "password"})
            if not pw:
                continue
            user_field = None
            for inp in form.find_all("input"):
                n = (inp.get("name") or "").lower()
                t = (inp.get("type") or "text").lower()
                if t in ("text", "email", "tel") and re.search(r"user|email|mobile|phone|login|id", n):
                    user_field = inp.get("name"); break
            if not user_field:
                for inp in form.find_all("input"):
                    if (inp.get("type") or "text").lower() in ("text", "email", "tel") and inp.get("name"):
                        user_field = inp.get("name"); break
            hidden = {i.get("name"): i.get("value", "") for i in form.find_all("input", {"type": "hidden"}) if i.get("name")}
            return form.get("action") or "", hidden, user_field or "username", pw.get("name") or "password"
        return None

    def login(self, p: dict) -> dict[str, Any]:
        slug = p["slug"]
        if requests is None:
            return {"ok": False, "detail": "python 'requests' not installed"}
        user, pwd, url = p.get("username", ""), decrypt(p.get("password_enc", "")), p.get("login_url") or home_url(p)
        if not (user and pwd and url):
            return {"ok": False, "detail": "username, password and login URL are required"}
        s = requests.Session()
        s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"})
        try:
            r = s.get(url, timeout=25)
            form = self._find_form(r.text)
            if not form:
                res = {"ok": False, "detail": "No username/password form found on the login page - this site may use OTP or a pop-up login. Use 'Browser session' instead."}
            else:
                action, hidden, uf, pf = form
                from urllib.parse import urljoin
                data = dict(hidden); data[uf] = user; data[pf] = pwd
                r2 = s.post(urljoin(r.url, action or r.url), data=data, timeout=25, allow_redirects=True)
                body = r2.text.lower()
                ok = ("logout" in body or "sign out" in body or user.lower() in body) and "invalid" not in body[:20000]
                res = {"ok": ok, "detail": "Signed in" if ok else "Login submitted but the site did not confirm sign-in (check username/password)"}
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "detail": f"{exc}"}
        with self._lock:
            if res["ok"]:
                self._sessions[slug] = s
            self.last[slug] = {**res, "at": dt.datetime.now().isoformat(timespec="seconds")}
        return res

    def cookie_header(self, p: dict, url: str) -> str:
        s = self._sessions.get(p["slug"])
        if s is None:
            if not self.login(p).get("ok"):
                return ""
            s = self._sessions.get(p["slug"])
        if s is None:
            return ""
        from requests.utils import dict_from_cookiejar
        jar = s.cookies
        from urllib.parse import urlparse
        host = urlparse(url).hostname or ""
        pairs = [f"{c.name}={c.value}" for c in jar if not c.domain or host.endswith(c.domain.lstrip("."))]
        return "; ".join(pairs)

    def forget(self, slug: str) -> None:
        with self._lock:
            self._sessions.pop(slug, None)


LOGIN = LoginSession()
_browser_cookie_fn: Callable[[str], str] | None = None


def set_browser_cookie_source(fn: Callable[[str], str]) -> None:
    """server.py gives us its Firefox cookie store's header_for(url)."""
    global _browser_cookie_fn
    _browser_cookie_fn = fn


_browser_cookie_info = lambda: {}  # noqa: E731  (set by the server: FirefoxCookieStore.info)


def set_browser_cookie_info(fn) -> None:
    global _browser_cookie_info
    _browser_cookie_info = fn


def cookie_header_for(p: dict, url: str) -> str:
    """The Cookie header a request to `url` for paper `p` must carry, according to its access mode."""
    mode = p.get("access", "public")
    if mode == "login":
        return LOGIN.cookie_header(p, url)
    if mode == "browser" and _browser_cookie_fn:
        return _browser_cookie_fn(url) or ""
    return ""


# --------------------------------------------------------------------------- state: expiry, lapses, catch-up
def _load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    except Exception:
        return {}


def _save_state(st: dict) -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def days_left(p: dict) -> int | None:
    try:
        return (dt.date.fromisoformat(p.get("expires", "")) - dt.date.today()).days
    except Exception:
        return None


REMIND_AT = (15, 7, 3, 1, 0)


def expiry_reminders_due(cfg: dict) -> list[tuple[dict, int]]:
    """Papers whose subscription reminder should go out today (each milestone is sent once)."""
    st = _load_state(); sent = st.setdefault("reminders", {})
    due = []
    for slug, p in cfg["papers"].items():
        if not p.get("enabled") or p.get("access") not in ("login", "browser"):
            continue
        dl = days_left(p)
        if dl is None:
            continue
        pending = [m for m in REMIND_AT if dl <= m and f"{slug}:{p['expires']}:{m}" not in sent]
        if pending:
            due.append((p, dl))
            for m in pending:                      # one mail per day; every milestone already passed counts as sent
                sent[f"{slug}:{p['expires']}:{m}"] = dt.date.today().isoformat()
    _save_state(st)
    return due


def record_run(date_ymd: str, slug: str, ok: bool, detail: str = "") -> bool:
    """Remember whether a paper worked on a date. Returns True when a lapse has just begun (for the alert)."""
    st = _load_state(); runs = st.setdefault("runs", {}).setdefault(date_ymd, {})
    was_lapsed = st.get("lapsed", {}).get(slug)
    runs[slug] = {"ok": ok, "detail": detail[:300], "at": dt.datetime.now().isoformat(timespec="seconds")}
    lapsed = st.setdefault("lapsed", {})
    if ok:
        lapsed.pop(slug, None)
    else:
        lapsed[slug] = lapsed.get(slug) or date_ymd
    _save_state(st)
    return (not ok) and not was_lapsed


def failed_dates(slug: str, back_days: int = 3) -> list[str]:
    st = _load_state(); out = []
    for i in range(1, back_days + 1):
        d = (dt.date.today() - dt.timedelta(days=i)).isoformat()
        r = st.get("runs", {}).get(d, {}).get(slug)
        if r and not r.get("ok"):
            out.append(d)
    return out


def status_summary(cfg: dict) -> list[dict[str, Any]]:
    st = _load_state(); today = dt.date.today().isoformat()
    rows = []
    for slug in paper_order(cfg):
        p = cfg["papers"].get(slug)
        if not p:
            continue
        run = st.get("runs", {}).get(today, {}).get(slug) or {}
        dl = days_left(p)
        if not p.get("enabled"):
            state, label = "off", "Switched off"
        elif st.get("lapsed", {}).get(slug):
            state, label = "lapsed", f"Not accessible since {st['lapsed'][slug]} - check subscription / sign-in"
        elif dl is not None and dl < 0:
            state, label = "expired", f"Subscription expired on {p['expires']}"
        elif run.get("ok"):
            state, label = "ok", "Scanned today"
        elif dl is not None and dl <= 7:
            state, label = "warn", f"Subscription expires in {dl} day(s)"
        else:
            state, label = "idle", ACCESS_MODES.get(p.get("access", "public"), "")
        rows.append({"slug": slug, "name": p["name"], "edition": p.get("edition_name", ""), "access": p.get("access"),
                     "enabled": bool(p.get("enabled")), "expires": p.get("expires", ""), "days_left": dl, "state": state, "label": label,
                     "last_login": LOGIN.last.get(slug)})
    return rows


# --------------------------------------------------------------------------- mail
def send_mail(settings: dict, subject: str, body: str, to: list[str] | None = None) -> bool:
    host, port = settings.get("smtp_server", "smtp.gmail.com"), int(settings.get("smtp_port") or 587)
    user, pwd = settings.get("smtp_user", ""), settings.get("smtp_pass", "")
    rcpt = [r for r in (to or settings.get("email_recipients") or []) if r]
    inst_mail = (settings.get("newspapers") or {}).get("institution", {}).get("email")
    if inst_mail and inst_mail not in rcpt:
        rcpt.append(inst_mail)
    if not (user and pwd and rcpt):
        return False
    msg = MIMEText(body, "plain", "utf-8"); msg["Subject"], msg["From"], msg["To"] = subject, user, ", ".join(rcpt)
    try:
        if port == 465:
            srv = smtplib.SMTP_SSL(host, port, timeout=60)
        else:
            srv = smtplib.SMTP(host, port, timeout=60); srv.starttls()
        with srv:
            srv.login(user, pwd); srv.sendmail(user, rcpt, msg.as_string())
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("mail failed: %s", exc)
        return False


# --------------------------------------------------------------------------- admin page
_PAGE_TOKENS: set[str] = set()


def new_page_token() -> str:
    t = secrets.token_urlsafe(24); _PAGE_TOKENS.add(t); return t


def page_token_ok(cookie: str) -> bool:
    m = re.search(r"nsadmin=([A-Za-z0-9_\-]+)", cookie or "")
    return bool(m and m.group(1) in _PAGE_TOKENS)


def parse_form(cfg: dict, form: dict[str, list[str]]) -> dict:
    """Apply a submitted admin form to the configuration. Passwords are stored encrypted; blank keeps the old one."""
    g = lambda k, d="": (form.get(k) or [d])[0].strip()  # noqa: E731
    inst = cfg["institution"]
    for k in ("name", "city", "city_hi", "email"):
        if g(f"inst_{k}") or k != "name":
            inst[k] = g(f"inst_{k}", inst.get(k, ""))
    for slug in list(cfg["papers"]):
        if form.get(f"{slug}_remove") and slug not in ORDER:
            del cfg["papers"][slug]; LOGIN.forget(slug)
    for slug, p in cfg["papers"].items():
        p["enabled"] = bool(form.get(f"{slug}_enabled"))
        p["access"] = g(f"{slug}_access", p.get("access", "public")) if g(f"{slug}_access") in ACCESS_MODES else p.get("access", "public")
        for k in ("edition_code", "edition_slug", "edition_name", "edition_id", "category_id", "edition2_id", "edition2_code",
                  "edition2_slug", "edition2_name", "username", "login_url", "expires", "feeds", "notes", "pattern"):
            if f"{slug}_{k}" in form:
                p[k] = g(f"{slug}_{k}")
        url = g(f"{slug}_detect_url")
        if url:
            p.update(detect_edition(p.get("platform", slug), url, slug))
        pw = g(f"{slug}_password")
        if pw:
            p["password_enc"] = encrypt(pw); LOGIN.forget(slug)
        if form.get(f"{slug}_clear_password"):
            p["password_enc"] = ""; LOGIN.forget(slug)
    return cfg


def render_admin_page(cfg: dict, message: str = "", test_results: dict[str, dict] | None = None, login_required: bool = False) -> str:
    e = html.escape
    if login_required:
        return f"""<!doctype html><html><head><meta charset="utf-8"><title>Newspapers · Nitya Soochna</title>{_CSS}</head><body>
<div class="wrap"><h1>Newspapers &amp; access</h1><form method="post" class="card"><p>Enter the admin password to open this page.</p>
<input type="password" name="admin_password" autofocus> <button class="btn">Open</button>{('<p class="err">' + e(message) + '</p>') if message else ''}</form></div></body></html>"""
    rows = []
    status = {r["slug"]: r for r in status_summary(cfg)}
    for slug in paper_order(cfg):
        p = cfg["papers"].get(slug)
        if not p:
            continue
        st = status[slug]; tr = (test_results or {}).get(slug)
        opts = "".join(f'<option value="{k}"{" selected" if p.get("access") == k else ""}>{e(v)}</option>' for k, v in ACCESS_MODES.items()
                       if not (k == "feed" and p.get("platform") != "hindustan"))
        ed_fields = ""
        if p["platform"] == "jagran":
            ed_fields = f'<label>Edition code <input name="{slug}_edition_code" value="{e(p.get("edition_code",""))}" size="6"></label> <label>City slug <input name="{slug}_edition_slug" value="{e(p.get("edition_slug",""))}"></label>'
        elif p["platform"] == "hindustan":
            ed_fields = (f'<label>Edition id <input name="{slug}_edition_id" value="{e(p.get("edition_id",""))}" size="6"></label> <label>Code <input name="{slug}_edition_code" value="{e(p.get("edition_code",""))}" size="10"></label> '
                         f'<label>Slug <input name="{slug}_edition_slug" value="{e(p.get("edition_slug",""))}"></label><br><small>Optional 2nd edition:</small> '
                         f'<label>id <input name="{slug}_edition2_id" value="{e(p.get("edition2_id",""))}" size="6"></label> <label>code <input name="{slug}_edition2_code" value="{e(p.get("edition2_code",""))}" size="10"></label> '
                         f'<label>slug <input name="{slug}_edition2_slug" value="{e(p.get("edition2_slug",""))}"></label> <label>name <input name="{slug}_edition2_name" value="{e(p.get("edition2_name",""))}"></label>')
        elif p["platform"] == "htmedia":
            ed_fields = (f'<label>Edition slug <input name="{slug}_edition_slug" value="{e(p.get("edition_slug",""))}" placeholder="lucknow"></label>'
                         f'<small class="note">English e-paper of HT Media (epaper.hindustantimes.com). Needs the library\'s HT subscription: sign in at that site in Firefox on this PC (access = Browser session) or give the login here.</small>')
        elif p["platform"] == "amarujala":
            ed_fields = f'<label>City slug <input name="{slug}_edition_slug" value="{e(p.get("edition_slug",""))}"></label>'
        elif p["platform"] == "amritvichar":
            ed_fields = f'<label>Category id <input name="{slug}_category_id" value="{e(p.get("category_id",""))}" size="6"></label> <label>City slug <input name="{slug}_edition_slug" value="{e(p.get("edition_slug",""))}"></label>'
        elif p["platform"] == "generic":
            ed_fields = (f'<label>Page URL pattern<br><input name="{slug}_pattern" value="{e(p.get("pattern",""))}" size="78"></label>'
                         f'<label>{{city}} value <input name="{slug}_edition_slug" value="{e(p.get("edition_slug",""))}"></label>'
                         f'<small class="note">Placeholders: {{page}} {{page2}} {{d}} {{dd}} {{m}} {{mm}} {{yyyy}} {{yy}} {{mon}} {{Mon}} {{month}} {{Month}} {{city}}</small>')
        feeds = f'<label>RSS feed URL(s), one per line<br><textarea name="{slug}_feeds" rows="2" cols="70">{e(p.get("feeds",""))}</textarea></label>' if p["platform"] == "hindustan" else ""
        testline = ""
        if tr:
            testline = f'<p class="{"ok" if tr.get("ok") else "err"}">Test: {e(tr.get("detail",""))}</p>'
            if tr.get("thumb"):
                testline += f'<img src="{e(tr["thumb"])}" alt="page 1" style="max-width:220px;border:1px solid #c7d1de;border-radius:8px">'
        detect_box = (f'<br><label>…or paste any page URL of your city\'s e-paper and save; the app fills the fields:<br><input name="{slug}_detect_url" size="70" placeholder="{e(home_url(p))}/…"></label>'
                      if p["platform"] != "generic" else "")
        remove_btn = f'<label class="err"><input type="checkbox" name="{slug}_remove"> remove this newspaper</label>' if slug not in ORDER else ""
        rows.append(f"""
<section class="card paper {st['state']}">
  <div class="head"><label class="big"><input type="checkbox" name="{slug}_enabled"{' checked' if p.get('enabled') else ''}> {e(p['name'])}</label>
    <span class="pill {st['state']}">{e(st['label'])}</span></div>
  <div class="grid">
    <div><b>Edition</b><br><label>Name <input name="{slug}_edition_name" value="{e(p.get('edition_name',''))}"></label><br>{ed_fields}
      {detect_box}{remove_btn}</div>
    <div><b>Access</b><br><select name="{slug}_access">{opts}</select>
      <div class="cred"><label>Username / e-mail / mobile <input name="{slug}_username" value="{e(p.get('username',''))}"></label>
      <label>Password <input type="password" name="{slug}_password" placeholder="{'•••••• (saved)' if p.get('password_enc') else ''}"></label>
      <label><input type="checkbox" name="{slug}_clear_password"> clear saved password</label>
      <label>Login page <input name="{slug}_login_url" value="{e(p.get('login_url',''))}" size="40"></label></div>
      <label>Subscription expires <input type="date" name="{slug}_expires" value="{e(p.get('expires',''))}"></label>
      {feeds}
      <button class="btn small" name="test" value="{slug}" formaction="/admin/newspapers/test">Test access</button>{testline}</div>
  </div>
  <label>Notes <input name="{slug}_notes" value="{e(p.get('notes',''))}" size="80"></label>
</section>""")
    inst = cfg["institution"]
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Newspapers · Nitya Soochna</title>{_CSS}</head><body>
<div class="wrap"><h1>Newspapers &amp; access <a class="back" href="/">← dashboard</a></h1>
{('<p class="msg">' + e(message) + '</p>') if message else ''}
<form method="post">
<section class="card"><b>Institution</b><div class="grid4">
 <label>Name <input name="inst_name" value="{e(inst.get('name',''))}"></label>
 <label>City <input name="inst_city" value="{e(inst.get('city',''))}"></label>
 <label>City (Hindi) <input name="inst_city_hi" value="{e(inst.get('city_hi',''))}"></label>
 <label>Alerts e-mail <input name="inst_email" value="{e(inst.get('email',''))}"></label></div>
 <p class="note">Nitya Soochna only reads newspapers your institution is entitled to. Public e-papers are read as any reader would; subscription titles are read
 through your own login, and the app e-mails you 15, 7, 3 and 1 day before a subscription expires, alerts you the morning a login stops working, and scans the missed days automatically once access returns.</p></section>
{''.join(rows)}
<p><button class="btn">Save settings</button> <span class="note">Changes apply to the next scan; no restart needed.</span></p>
</form>
<form method="post" action="/admin/newspapers/add" class="card add">
 <b>➕ Add another newspaper</b>
 <p class="note">For a newspaper not on the five built-in platforms. Open one page of its e-paper in your browser, copy the address, and replace the
 date and page number with placeholders. Example: <code>https://epaper.example.com/{{city}}/{{dd}}-{{mm}}-{{yyyy}}/page-{{page}}.jpg</code> — the address may point
 to the page image or to the HTML page that shows it. The app requests pages 1, 2, 3… until they stop, reads them with OCR, and cuts out matching
 articles with the layout model.</p>
 <div class="grid4"><label>Newspaper name <input name="new_name" required></label><label>Edition / city name <input name="new_edition_name" placeholder="Lucknow"></label>
 <label>{{city}} value (if used) <input name="new_city" placeholder="lucknow"></label><label>Subscription expires <input type="date" name="new_expires"></label></div>
 <label>Page URL pattern <input name="new_pattern" size="100" required placeholder="https://…/{{dd}}-{{mm}}-{{yyyy}}/page-{{page}}.jpg"></label>
 <div class="grid4"><label>Access <select name="new_access">{''.join(f'<option value="{k}">{e(v)}</option>' for k, v in ACCESS_MODES.items() if k != "feed")}</select></label>
 <label>Username <input name="new_username"></label><label>Password <input type="password" name="new_password"></label><label>Login page <input name="new_login_url"></label></div>
 <label>Notes <input name="new_notes" size="80"></label>
 <p><button class="btn">Add newspaper and test</button></p>
</form></div></body></html>"""


_CSS = """<style>body{font-family:Segoe UI,Inter,sans-serif;background:#f3f5f8;color:#17202a;margin:0}.wrap{max-width:1100px;margin:0 auto;padding:20px}
h1{color:#0b2545;font-size:26px}.back{font-size:14px;margin-left:14px;color:#0b4f9c}.card{background:#fff;border:1px solid #e3e8ef;border-radius:14px;padding:16px 18px;margin:12px 0}
.paper.ok{border-left:6px solid #2e9e4f}.paper.warn{border-left:6px solid #e0a800}.paper.lapsed,.paper.expired{border-left:6px solid #c0392b}.paper.off{opacity:.6}.card.add{border:2px dashed #e0a800}code{background:#f3f5f8;padding:1px 5px;border-radius:5px}
.head{display:flex;justify-content:space-between;align-items:center;gap:10px}.big{font-size:19px;font-weight:700}.pill{font-size:13px;padding:4px 10px;border-radius:999px;background:#eef2f7}
.pill.ok{background:#e3f6e8;color:#1e6b36}.pill.warn{background:#fff3cd;color:#7a5a00}.pill.lapsed,.pill.expired{background:#fde2e1;color:#8a1c1c}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:10px}.grid4{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:8px}
label{display:block;margin:4px 0;font-size:14px}input,select,textarea{font:inherit;padding:5px 7px;border:1px solid #c7d1de;border-radius:7px;max-width:100%;box-sizing:border-box}
.cred{background:#f8fafc;border-radius:10px;padding:8px 10px;margin:6px 0}.btn{background:#0b2545;color:#fff;border:0;border-radius:9px;padding:9px 16px;font-weight:700;cursor:pointer}
.btn.small{padding:6px 12px;font-size:13px;margin-top:6px}.msg{background:#e3f6e8;padding:8px 12px;border-radius:9px}.err{color:#b7322c}.ok{color:#1e6b36}.note{color:#5b6774;font-size:13px}
@media(max-width:800px){.grid,.grid4{grid-template-columns:1fr}}</style>"""


def test_access(p: dict, probe: Callable[[dict], tuple[bool, str]] | None = None) -> dict[str, Any]:
    """Check that the paper can be reached with its configured access mode."""
    mode = p.get("access", "public")
    if mode == "login":
        res = LOGIN.login(p)
        if not res.get("ok"):
            return res
    elif mode == "browser":
        hdr = cookie_header_for(p, home_url(p))
        if not hdr:
            where = (_browser_cookie_info() or {}).get("profile_path") or "no Firefox profile found on this PC"
            return {"ok": False, "detail": f"No browser cookies found for this site - sign in to the e-paper in Firefox on this PC, then try again. (Cookie file read: {where})"}
    elif mode == "feed":
        if not p.get("feeds", "").strip():
            return {"ok": False, "detail": "Add at least one RSS feed URL."}
    if probe:
        try:
            ok, detail = probe(p)
            return {"ok": ok, "detail": detail}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": f"{exc}"}
    return {"ok": True, "detail": "Access settings look valid."}
