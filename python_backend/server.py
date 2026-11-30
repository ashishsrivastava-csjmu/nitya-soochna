#!/usr/bin/env python3
# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Local Hindustan e-paper CSJMU clipping finder."""

from __future__ import annotations

# Enforce IPv4 socket connections globally to prevent Windows IPv6 blackholing
# and 21+ second connection hangs against CloudFront, Cloudflare & CDN endpoints
import socket
try:
    import urllib3.util.connection as urllib_conn
    urllib_conn.allowed_gai_family = lambda: socket.AF_INET
except ImportError:
    pass

# Import ONNX Runtime first before other native extensions
try:
    import onnxruntime
except ImportError:
    pass

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import warnings
warnings.filterwarnings("ignore", category=FutureWarning, module="fitz")
warnings.filterwarnings("ignore", message=".*fitz.*deprecated.*")
import hashlib
import html
import io
import json
import logging
import mimetypes
import os
import re
import secrets
import smtplib
import sqlite3
import sys
import threading
import time
import unicodedata
from email.header import Header
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlencode, urlparse
from urllib.request import Request, urlopen

# Ensure UTF-8 output encoding for console stdout/stderr on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    import requests
except ImportError:  # pragma: no cover - urllib fallback keeps the app runnable
    requests = None

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover - regex fallbacks keep the app runnable
    BeautifulSoup = None

def _enable_hindi_shaping() -> None:
    """Pillow's Windows wheel contains libraqm (proper Devanagari shaping: matras, conjuncts) but it only
    activates when a FriBiDi DLL can be found. Look in the usual places and put that folder on the DLL path
    BEFORE Pillow is imported. Without it 'नित्य' is drawn as 'नित्िय' in the PDF report."""
    import glob
    here = os.path.dirname(os.path.abspath(__file__))
    roots = [here, os.path.join(here, "dlls"), os.path.dirname(sys.executable), sys.prefix]
    try:
        import site
        roots += site.getsitepackages() + [site.getusersitepackages()]
    except Exception:  # noqa: BLE001
        pass
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    roots += glob.glob(os.path.join(pf, "Inkscape", "bin")) + glob.glob(os.path.join(pf, "GIMP*", "bin"))
    names = ("fribidi.dll", "fribidi-0.dll", "libfribidi-0.dll", "libfribidi.dll")
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for pattern in ["*"] + ["*/*", "*/*/*"]:
            for n in names:
                hits = glob.glob(os.path.join(root, pattern, n)) if pattern != "*" else glob.glob(os.path.join(root, n))
                if hits:
                    folder = os.path.dirname(hits[0])
                    os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
                    if hasattr(os, "add_dll_directory"):
                        try:
                            os.add_dll_directory(folder)
                        except Exception:  # noqa: BLE001
                            pass
                    return


if os.name == "nt":
    _enable_hindi_shaping()

try:
    from PIL import Image, ImageDraw, ImageFont
    try:
        from PIL import features as _pil_features
        HINDI_SHAPING = bool(_pil_features.check("raqm"))
    except Exception:  # noqa: BLE001
        HINDI_SHAPING = False
    if not HINDI_SHAPING:
        # Devanagari is rendered through PyMuPDF (render_devanagari_image) when raqm is absent, so this is informational only.
        logging.getLogger("hindi").info("Pillow raqm shaping not available; Devanagari is rendered via PyMuPDF instead.")
except ImportError:  # pragma: no cover - cropping/export gracefully reports the missing dependency
    Image = None
    ImageDraw = None
    ImageFont = None
    HINDI_SHAPING = False

try:
    import fitz  # PyMuPDF, used only for PDF text/image fallback extraction
except ImportError:  # pragma: no cover - app still works without PDF fallback
    fitz = None

CURRENT_DIR = Path(__file__).resolve().parent
if str(CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(CURRENT_DIR))

from amar_ujala_scraper import (
    AMAR_UJALA_EDITION,
    amar_ujala_date_for_api,
    amar_ujala_list_pages,
    scan_amar_ujala_page,
)
from amrit_vichar_scraper import (
    AMRIT_VICHAR_EDITION,
    amrit_vichar_date_for_api,
    amrit_vichar_list_pages,
    scan_amrit_vichar_page,
)
import search_index
import amar_ujala_scraper as _au_mod
import amrit_vichar_scraper as _av_mod
import newspapers as NP
import generic_paper as _gp_mod
import live_hindustan_scraper as _lh_mod
from unified_keywords import (
    COMPETING_UNIVERSITY_CONTEXT,
    DEFAULT_KEYWORDS,
    DEFAULT_KEYWORD_GROUPS,
    KEYWORD_GROUPS,
    STRONG_IDENTITY,
    UNIVERSITY_CONTEXT,
    analyze_csjmu_context,
    apply_keyword_settings,
    keyword_matches,
    merged_keyword_groups,
)


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "dist"
CLIP_DIR = ROOT / "clippings"
CLIPPINGS_DIR = CLIP_DIR
ARCHIVE_DB = ROOT / "archive.db"


# --------------- Report Archive Database ---------------

def init_archive_db() -> None:
    """Create the archive database and tables if they don't exist."""
    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                report_date TEXT NOT NULL,
                pdf_filename TEXT NOT NULL,
                total_articles INTEGER DEFAULT 0,
                jagran_count   INTEGER DEFAULT 0,
                hindustan_count INTEGER DEFAULT 0,
                amarujala_count INTEGER DEFAULT 0,
                amritvichar_count INTEGER DEFAULT 0,
                created_at  TEXT DEFAULT (datetime('now', 'localtime')),
                UNIQUE(report_date, pdf_filename)
            )
        """)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(reports)").fetchall()}
        if "inext_count" not in cols:
            conn.execute("ALTER TABLE reports ADD COLUMN inext_count INTEGER DEFAULT 0")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clippings_index (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                report_date TEXT NOT NULL,
                newspaper   TEXT NOT NULL,
                edition     TEXT DEFAULT 'Kanpur',
                page_no     INTEGER DEFAULT 0,
                title       TEXT,
                snippet     TEXT,
                image_path  TEXT,
                created_at  TEXT DEFAULT (datetime('now', 'localtime'))
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_reports_date ON reports(report_date)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_clippings_date ON clippings_index(report_date)
        """)
        conn.commit()


def archive_report(
    date_ymd: str,
    pdf_filename: str,
    results: list[dict[str, Any]],
) -> None:
    """Store a generated report and its clippings into the archive DB."""
    order_slugs = ["jagran", "hindustan", "amarujala", "amritvichar", "inext"] + [s for s in PAPERS if PAPERS[s].get("platform") in ("generic", "htmedia")]
    counts = {s: 0 for s in order_slugs}
    for item in results:
        r_paper = item.get("paper", {})
        slug = (r_paper.get("slug") if isinstance(r_paper, dict) else str(r_paper)) or "hindustan"
        slug = slug.strip().lower().replace("_", "").replace("-", "")
        if slug in counts:
            counts[slug] += 1

    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.execute("""
            INSERT OR REPLACE INTO reports
                (report_date, pdf_filename, total_articles,
                 jagran_count, hindustan_count, amarujala_count, amritvichar_count, inext_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            date_ymd, pdf_filename, len(results),
            counts["jagran"], counts["hindustan"],
            counts["amarujala"], counts["amritvichar"], counts["inext"],
        ))

        conn.execute("DELETE FROM clippings_index WHERE report_date = ?", (date_ymd,))
        for item in results:
            r_paper = item.get("paper", {})
            newspaper = (r_paper.get("name") if isinstance(r_paper, dict) else str(r_paper)) or "Unknown"
            edition = (item.get("edition", {}).get("name", "Kanpur")
                       if isinstance(item.get("edition"), dict) else "Kanpur")
            page_no = (item.get("page", {}).get("pageNo", 0)
                       if isinstance(item.get("page"), dict) else 0)
            title = item.get("title", "")[:500]
            snippet = (item.get("snippet") or item.get("text") or "")[:1000]
            image_path = item.get("localImage", "")

            conn.execute("""
                INSERT INTO clippings_index
                    (report_date, newspaper, edition, page_no, title, snippet, image_path)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (date_ymd, newspaper, edition, page_no, title, snippet, image_path))
        conn.commit()


def get_report_history(limit: int = 60) -> list[dict[str, Any]]:
    """Retrieve recent archived reports ordered by date descending."""
    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT r.report_date, r.pdf_filename, r.total_articles,
                   r.jagran_count, r.hindustan_count, r.amarujala_count, r.amritvichar_count, r.inext_count,
                   r.created_at
            FROM reports r
            JOIN (SELECT report_date, MAX(id) AS max_id FROM reports GROUP BY report_date) latest
              ON latest.max_id = r.id
            ORDER BY r.report_date DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [dict(row) for row in rows]


def get_report_clippings(date_ymd: str) -> list[dict[str, Any]]:
    """Retrieve all archived clippings for a specific date."""
    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""
            SELECT newspaper, edition, page_no, title, snippet, image_path
            FROM clippings_index
            WHERE report_date = ?
            ORDER BY newspaper, page_no
        """, (date_ymd,)).fetchall()
        return [dict(row) for row in rows]


def load_env_file() -> dict[str, str]:
    """Parse key=value pairs from .env files in ROOT or parent directory."""
    env_vars: dict[str, str] = {}
    candidates = [ROOT / ".env", ROOT.parent / ".env"]
    for path in candidates:
        if path.exists():
            try:
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        env_vars[k.strip()] = v.strip().strip("\"'")
            except Exception:
                pass
    return env_vars

EPAPER_BASE = "https://epaper.livehindustan.com"
EPBETA_BASE = "https://epbeta.livehindustan.com"
EPAPER_INHOUSE_BASE = "https://epaperinhouse.livehindustan.com"
EPAPER_INHOUSE_BE_BASE = f"{EPAPER_INHOUSE_BASE}/be"
REFERER = f"{EPAPER_BASE}/Home/Index"
JAGRAN_BASE = "https://epaper.jagran.com"

PAPERS = {
    "hindustan": {"slug": "hindustan", "name": "Hindustan", "editionName": "Kanpur"},
    "jagran": {"slug": "jagran", "name": "Dainik Jagran", "editionName": "Kanpur"},
    "amarujala": {"slug": "amarujala", "name": "Amar Ujala", "editionName": "Kanpur City"},
    "amritvichar": {"slug": "amritvichar", "name": "Amrit Vichar", "editionName": "Kanpur"},
    "inext": {"slug": "inext", "name": "Inext", "editionName": "Kanpur"},
}

EDITIONS = {
    "kanpur": {
        "id": 21,
        "name": "Kanpur",
        "display": "कानपुर",
        "slug": "kanpur",
        "next_slug": "kanpur",
        "primaryEditionCode": "KNP_NGR",
    },
    "kanpur-smart": {
        "id": 1064,
        "name": "Kanpur Smart",
        "display": "कानपुर-स्मार्ट",
        "slug": "kanpur-smart",
        "next_slug": "kanpur-smart",
        "primaryEditionCode": "KNP_KNP",
    },
}

# Keyword lists live in unified_keywords.py and are editable from the dashboard.
CSJMU_STRONG_PATTERNS = STRONG_IDENTITY
UNIVERSITY_PATTERNS = UNIVERSITY_CONTEXT

ROLE_PATTERNS = [
    "कुलपति",
    "प्रति कुलपति",
    "कुलसचिव",
    "रजिस्ट्रार",
    "परीक्षा प्रभारी",
]

AD_PATTERNS = [
    "विज्ञापन",
    "advertisement",
    "classified",
    "tender",
    "invites tender",
    "निविदा",
    "business opportunity",
    "scan the qr code",
    "discount",
]

TARGET_COOKIE_HOSTS = [
    "livehindustan.com",
    "hindustantimes.com",
    "epbeta.livehindustan.com",
    "epsfs.hindustantimes.com",
    "amarujala.com",
    "jagran.com",
    "inextlive.com",
    "amritvichar.com",
]

SAFE_IMAGE_HOSTS = {
    "epsfs.hindustantimes.com",
    "epaper.hindustantimes.com",
    "epaperinhouse.hindustantimes.com",
    "epbeta.livehindustan.com",
    "www.livehindustan.com",
    "epaper-assets.livehindustan.com",
    "epaper.livehindustan.com",
    "epaperinhouse.livehindustan.com",
    "epaper.jagran.com",
    "epaperapi.jagran.com",
    "epaper.inextlive.com",
    "epaperapi.inextlive.com",
    "inextlive.com",
    "epaper.amarujala.com",
    "epaper.amritvichar.com",
    "amritvichar.com",
}

UPSTREAM_TIMEOUT = 15
UPSTREAM_RETRIES = 3
RETRY_HTTP_STATUSES = {429, 500, 502, 503, 504}

logger = logging.getLogger("hindustan_clipper")


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\u200c", "").replace("\u200d", "")
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def strip_html(value: Any) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def clean_keywords(raw: Any) -> list[str]:
    if raw is None:
        values = DEFAULT_KEYWORDS
    elif isinstance(raw, str):
        values = re.split(r"[\r\n,]+", raw)
    else:
        values = list(raw)

    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        text = str(item).strip()
        if not text:
            continue
        key = normalize_text(text)
        if key and key not in seen:
            seen.add(key)
            out.append(text)
    return out


def parse_date_for_api(value: str) -> str:
    parsed = dt.datetime.strptime(value, "%Y-%m-%d").date()
    return parsed.strftime("%d/%m/%Y")


def today_ymd() -> str:
    return dt.date.today().isoformat()


class FirefoxCookieStore:
    def __init__(self, explicit_path: str | None = None) -> None:
        self.explicit_path = Path(explicit_path).expanduser() if explicit_path else None
        self.loaded = False
        self.cookies: list[dict[str, Any]] = []
        self.profile_path: str | None = None
        self.errors: list[str] = []

    def refresh(self) -> None:
        self.loaded = True
        self._loaded_at = time.time()
        self.cookies = []
        self.profile_path = None
        self.errors = []

        candidates = self._candidate_cookie_dbs()
        for cookie_db in candidates:
            try:
                cookies = self._read_cookie_db(cookie_db)
            except Exception as exc:  # noqa: BLE001 - report cookie import failures in UI
                self.errors.append(f"{cookie_db}: {exc}")
                continue
            self.profile_path = str(cookie_db)
            self.cookies = cookies
            if cookies:
                break

    def ensure_loaded(self) -> None:
        if not self.loaded:
            self.refresh()

    def refresh_if_stale(self, max_age: float = 300.0) -> None:
        """Re-read Firefox's cookie file when it is older than max_age seconds - a login made after the
        service started (e.g. just before pressing Test access) is picked up without a restart."""
        if not self.loaded or (time.time() - getattr(self, "_loaded_at", 0.0)) > max_age:
            self.refresh()

    def header_for_fresh(self, url: str) -> str:
        """Cookie header for url; if none is known, re-read the browser profile once and try again."""
        self.refresh_if_stale()
        hdr = self.header_for(url)
        if not hdr:
            self.refresh()
            hdr = self.header_for(url)
        return hdr

    def info(self) -> dict[str, Any]:
        self.ensure_loaded()
        return {
            "profile_path": self.profile_path,
            "cookie_count": len(self.cookies),
            "errors": self.errors[-5:],
            "loaded": self.loaded,
        }

    def header_for(self, url: str) -> str:
        self.ensure_loaded()
        parsed = urlparse(url)
        host = parsed.hostname or ""
        secure = parsed.scheme == "https"
        now = time.time()
        pairs: list[str] = []
        for item in self.cookies:
            exp = float(item.get("expiry") or 0)
            if exp > 1e11:
                exp = exp / 1000.0
            if exp and exp < now:
                continue
            if item.get("is_secure") and not secure:
                continue
            domain = str(item.get("host", "")).lstrip(".").lower()
            if host == domain or host.endswith("." + domain):
                pair = f"{item['name']}={item['value']}"
                try:
                    pair.encode("latin-1")
                except UnicodeEncodeError:
                    continue
                pairs.append(pair)
        return "; ".join(pairs)

    def _candidate_cookie_dbs(self) -> list[Path]:
        if self.explicit_path:
            if self.explicit_path.is_dir():
                return [self.explicit_path / "cookies.sqlite"]
            return [self.explicit_path]

        env_path = os.environ.get("FIREFOX_COOKIES")
        if env_path:
            path = Path(env_path).expanduser()
            return [path / "cookies.sqlite"] if path.is_dir() else [path]

        roots: list[Path] = []
        appdata = os.environ.get("APPDATA")
        if appdata:
            roots.append(Path(appdata) / "Mozilla" / "Firefox" / "Profiles")
        # The service runs as SYSTEM (scheduled task), whose own APPDATA has no Firefox profile:
        # look through every user's profile folder on this PC as well.
        users_dir = Path(os.environ.get("SystemDrive", "C:") + "\\Users") if os.name == "nt" else Path("/nonexistent")
        if users_dir.exists():
            for u in users_dir.iterdir():
                cand = u / "AppData" / "Roaming" / "Mozilla" / "Firefox" / "Profiles"
                if cand.exists() and cand not in roots:
                    roots.append(cand)

        dbs: list[Path] = []
        for profiles in roots:
            try:
                dbs += [p / "cookies.sqlite" for p in profiles.iterdir() if (p / "cookies.sqlite").exists()]
            except OSError:
                continue
        dbs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return dbs

    def _read_cookie_db(self, cookie_db: Path) -> list[dict[str, Any]]:
        uri = f"{cookie_db.resolve().as_uri()}?mode=ro&immutable=1"
        rows: list[dict[str, Any]] = []
        with sqlite3.connect(uri, uri=True) as conn:
            conn.row_factory = sqlite3.Row
            placeholders = " OR ".join(["host LIKE ?"] * len(TARGET_COOKIE_HOSTS))
            params = [f"%{host}" for host in TARGET_COOKIE_HOSTS]
            query = (
                "SELECT host, name, value, path, isSecure, expiry "
                f"FROM moz_cookies WHERE {placeholders}"
            )
            for row in conn.execute(query, params):
                rows.append(
                    {
                        "host": row["host"],
                        "name": row["name"],
                        "value": row["value"],
                        "path": row["path"],
                        "is_secure": bool(row["isSecure"]),
                        "expiry": int(row["expiry"] or 0),
                    }
                )
        return rows


COOKIE_STORE = FirefoxCookieStore()
NP.set_browser_cookie_source(COOKIE_STORE.header_for_fresh); NP.set_browser_cookie_info(COOKIE_STORE.info)


class HindustanClient:
    def __init__(self, cookies: FirefoxCookieStore, base: str = EPAPER_BASE, paper_slug: str = "hindustan") -> None:
        self.cookies = cookies
        self.base = base                      # HT Media platform: epaper.livehindustan.com (Hindustan) or epaper.hindustantimes.com (HT)
        self.paper_slug = paper_slug
        self.api_bases = (EPAPER_BASE, EPBETA_BASE)
        self.modern_base = EPAPER_INHOUSE_BE_BASE
        self.last_attempts: list[dict[str, Any]] = []
        if requests is not None:
            self.session = requests.Session()
            adapter = requests.adapters.HTTPAdapter(
                pool_connections=15,
                pool_maxsize=30,
                max_retries=1,
            )
            self.session.mount("https://", adapter)
            self.session.mount("http://", adapter)
        else:
            self.session = None

    def reset_attempts(self) -> None:
        self.last_attempts = []

    def diagnostics(self) -> list[dict[str, Any]]:
        return self.last_attempts[-30:]

    def note_attempt(self, label: str, url: str, ok: bool, detail: str = "") -> None:
        item = {"label": label, "url": url, "ok": ok, "detail": detail[:500]}
        self.last_attempts.append(item)
        if ok:
            logger.info("%s OK %s", label, url)
        else:
            # Downgrade 503 and 404 on fallback endpoints to debug level so console logs remain clean
            if "HTTP 503" in detail or "HTTP 404" in detail:
                logger.debug("%s fallback bypass %s %s", label, url, detail[:200])
            else:
                logger.warning("%s failed %s %s", label, url, detail[:200])

    def get_json(self, path: str, params: dict[str, Any], bases: tuple[str, ...] | None = None) -> Any:
        last_error: Exception | None = None
        for base in bases or self.api_bases:
            url = f"{base}{path}?{urlencode(params)}"
            try:
                text = self.get_text(url, ajax=True)
                self.note_attempt("json", url, True)
                break
            except RuntimeError as exc:
                last_error = exc
                self.note_attempt("json", url, False, str(exc))
        else:
            assert last_error is not None
            raise last_error
        if not text.strip():
            return None
        return json.loads(text)

    def get_json_url(self, url: str, ajax: bool = True) -> Any:
        text = self.get_text(url, ajax=ajax)
        self.note_attempt("json-url", url, True)
        if not text.strip():
            return None
        return json.loads(text)

    def get_text(self, url: str, ajax: bool = False) -> str:
        data = self.get_bytes(url, ajax=ajax)
        return data.decode("utf-8-sig", errors="replace")

    def get_bytes(self, url: str, ajax: bool = False) -> bytes:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Referer": REFERER if self.base == EPAPER_BASE else self.base + "/",
        }
        if ajax:
            headers["X-Requested-With"] = "XMLHttpRequest"
        cookie_header = NP.cookie_header_for(NP.load(load_settings())["papers"].get(self.paper_slug) or NP.load(load_settings())["papers"]["hindustan"], url)
        if cookie_header:
            headers["Cookie"] = cookie_header

        if self.session is not None:
            last_error: Exception | None = None
            for attempt in range(1, UPSTREAM_RETRIES + 1):
                try:
                    resp = self.session.get(url, headers=headers, timeout=(8, UPSTREAM_TIMEOUT))
                    if resp.status_code >= 400:
                        error = RuntimeError(f"HTTP {resp.status_code} for {url}: {resp.text[:500]}")
                        if resp.status_code in RETRY_HTTP_STATUSES and attempt < UPSTREAM_RETRIES:
                            last_error = error
                            time.sleep(0.3 * attempt)
                            continue
                        raise error
                    return resp.content
                except requests.RequestException as exc:
                    last_error = RuntimeError(f"Network error for {url}: {exc}")
                    if attempt < UPSTREAM_RETRIES:
                        time.sleep(0.3 * attempt)
                        continue
                    raise last_error from exc
            if last_error:
                raise last_error

        req = Request(url, headers=headers)
        last_error: Exception | None = None
        for attempt in range(1, UPSTREAM_RETRIES + 1):
            try:
                with urlopen(req, timeout=UPSTREAM_TIMEOUT) as resp:
                    return resp.read()
            except HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")[:500]
                last_error = RuntimeError(f"HTTP {exc.code} for {url}: {body}")
                if exc.code in RETRY_HTTP_STATUSES and attempt < UPSTREAM_RETRIES:
                    time.sleep(0.5 * attempt)
                    continue
                raise last_error from exc
            except URLError as exc:
                last_error = RuntimeError(f"Network error for {url}: {exc}")
                if attempt < UPSTREAM_RETRIES:
                    time.sleep(0.5 * attempt)
                    continue
                raise last_error from exc
        if last_error:
            raise last_error
        raise RuntimeError(f"Network error for {url}: no response")

    def list_pages(self, edition: dict[str, Any], date_ymd: str) -> list[dict[str, Any]]:
        self.reset_attempts()
        date_api = parse_date_for_api(date_ymd)
        return self._list_pages_from_next_html(edition, date_ymd, date_api)

    def list_stories(self, page_id: int | str) -> list[dict[str, Any]]:
        self.reset_attempts()
        rectangles = self._page_rectangles(page_id)
        story_refs: list[tuple[str, dict[str, Any]]] = []
        seen: set[str] = set()
        for rect in rectangles:
            if str(rect.get("ObjectType", "")).lower() != "story":
                continue
            story_id = str(rect.get("Storyid") or rect.get("StoryId") or "").strip()
            if not story_id or story_id in seen or story_id.lower() == "null":
                continue
            seen.add(story_id)
            story_refs.append((story_id, rect))

        stories: list[dict[str, Any]] = []
        if not story_refs:
            return stories
        with ThreadPoolExecutor(max_workers=min(8, len(story_refs))) as pool:
            details = list(pool.map(lambda item: self.article_detail(item[0]), story_refs))
        for (story_id, rect), detail in zip(story_refs, details):
            if detail:
                stories.append(self._story_from_modern_detail(story_id, detail, rect))
        return stories

    def article_detail(self, org_id: str) -> dict[str, Any] | None:
        try:
            result = self.get_json(
                "/Home/getstorydetail",
                {"Storyid": org_id},
                bases=(self.modern_base,),
            )
            if isinstance(result, dict) and result:
                return result
        except Exception:
            pass
        return None

    def _modern_page_param_candidates(
        self,
        edition: dict[str, Any],
        date_ymd: str,
        date_api: str,
    ) -> list[dict[str, Any]]:
        code = str(edition.get("primaryEditionCode") or "")
        codes = [code, code.replace("_", "x")] if code else []
        out: list[dict[str, Any]] = []
        for item in [str(edition["id"]), *codes, str(edition.get("next_slug") or edition["slug"])]:
            if not item:
                continue
            out.extend(
                [
                    {"editioncode": item, "editiondate": date_api},
                ]
            )
        return out

    def _list_pages_from_next_html(
        self,
        edition: dict[str, Any],
        date_ymd: str,
        date_api: str,
    ) -> list[dict[str, Any]]:
        slug = str(edition.get("next_slug") or edition["slug"])
        candidates = [
            f"{self.base}/edition/{slug}?{urlencode({'date': date_ymd})}",
            f"{self.base}/{slug}",
        ]
        errors: list[str] = []
        for url in candidates:
            try:
                text = self.get_text(url, ajax=False)
                pages = self._parse_next_html_pages(text, edition, date_ymd)
                if pages:
                    self.note_attempt("next-html", url, True, f"{len(pages)} pages")
                    return pages
                self.note_attempt("next-html", url, False, "No page records in HTML")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{url}: {exc}")
                self.note_attempt("next-html", url, False, str(exc))
        raise RuntimeError(
            "Could not load pages from Next HTML. "
            + "Recent attempts: "
            + " | ".join(errors[-2:])
        )

    def _parse_next_html_pages(
        self,
        text: str,
        edition: dict[str, Any],
        date_ymd: str,
    ) -> list[dict[str, Any]]:
        match = re.search(
            r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
            text,
            flags=re.DOTALL,
        )
        if not match:
            return []
        data = json.loads(html.unescape(match.group(1)))
        page_props = data.get("props", {}).get("pageProps", {})
        nodes = list(self._find_page_nodes(page_props))
        slug = str(edition.get("next_slug") or edition["slug"])
        for node in nodes:
            city = node.get("city") if isinstance(node.get("city"), dict) else {}
            node_slug = str(city.get("slug") or node.get("citySlug") or "")
            if node_slug and node_slug != slug:
                continue
            pages = node.get("pages")
            if isinstance(pages, list) and pages:
                return [self._normalize_next_page(page, edition) for page in pages if isinstance(page, dict)]
        return []

    def _find_page_nodes(self, value: Any) -> Any:
        if isinstance(value, dict):
            if isinstance(value.get("pages"), list):
                yield value
            for item in value.values():
                yield from self._find_page_nodes(item)
        elif isinstance(value, list):
            for item in value:
                yield from self._find_page_nodes(item)

    def _normalize_next_page(self, page: dict[str, Any], edition: dict[str, Any]) -> dict[str, Any]:
        page_no = page.get("pageNumber") or page.get("PageNo")
        return {
            "PageId": page.get("pageId") or page.get("PageId") or page.get("id"),
            "PageNo": page_no,
            "NewsProPageTitle": page.get("title") or page.get("section") or f"Page {page_no}",
            "TnImageUrl": page.get("thumbnailSrc") or page.get("TnImageUrl"),
            "MrImageUrl": page.get("viewerSrc") or page.get("MrImageUrl"),
            "PageWidth": page.get("viewerWidth") or page.get("PageWidth"),
            "PageHeight": page.get("viewerHeight") or page.get("PageHeight"),
            "pageImageWidth": page.get("thumbnailWidth") or page.get("pageImageWidth"),
            "pageImageHeight": page.get("thumbnailHeight") or page.get("pageImageHeight"),
            "NextEditionId": page.get("editionId"),
            "isJacket": bool(page.get("isJacket")),
            "pdfUrl": page.get("pdfUrl"),
            "_source": "next-html",
            "_edition": edition["slug"],
        }

    def _page_rectangles(self, page_id: int | str) -> list[dict[str, Any]]:
        try:
            result = self.get_json(
                "/Home/getingRectangleObject",
                {"pageid": page_id},
                bases=(self.modern_base,),
            )
        except Exception:
            return []
        return result if isinstance(result, list) else []

    def _story_from_modern_detail(
        self,
        story_id: str,
        detail: dict[str, Any],
        rect: dict[str, Any],
    ) -> dict[str, Any]:
        title = first_headline(detail) or detail.get("Caption") or f"Story {story_id}"
        return {
            **rect,
            "storyid": story_id,
            "OrgId": story_id,
            "storyTitle": title,
            "Summary": detail.get("Summary") or detail.get("Caption") or "",
            "Content": text_from_detail(detail),
            "LinkPicture": first_image_url(detail),
            "_detail": detail,
            "_source": "modern-rectangles",
        }

    def full_paper_url(self, edition: dict[str, Any], date_ymd: str) -> str | None:
        date_api = parse_date_for_api(date_ymd)
        code = str(edition.get("primaryEditionCode") or "")
        candidates = [
            str(edition.get("id") or ""),
            code,
            code.replace("_", "x"),
            str(edition.get("next_slug") or edition["slug"]),
        ]
        try:
            for page in self.list_pages(edition, date_ymd):
                next_id = str(page.get("NextEditionId") or "")
                if next_id and next_id not in candidates:
                    candidates.insert(0, next_id)
        except Exception as exc:  # noqa: BLE001
            self.note_attempt("full-paper-pages", str(edition.get("slug")), False, str(exc))
        for edition_id in [item for item in candidates if item]:
            params = urlencode({"editionid": edition_id, "editiondate": date_api})
            url = f"{self.modern_base}/downloadEditionUrl?{params}"
            found = self._download_url_from_endpoint(url)
            if found:
                return found

        for edition_code in [item for item in candidates if item]:
            params = urlencode({"editionCode": edition_code, "date": date_api, "ref": "lh"})
            url = f"{self.modern_base}/api/v1/legacy-download?{params}"
            found = self._download_url_from_endpoint(url)
            if found:
                return found
        return None

    def _download_url_from_endpoint(self, url: str) -> str | None:
        try:
            text = self.get_text(url, ajax=False).strip()
            self.note_attempt("download-url", url, True)
        except Exception as exc:  # noqa: BLE001
            self.note_attempt("download-url", url, False, str(exc))
            return None
        if not text:
            return None
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = text
        if isinstance(payload, dict):
            for key in (
                "url",
                "Url",
                "URL",
                "downloadUrl",
                "DownloadUrl",
                "download_url",
                "pdfUrl",
                "PDFUrl",
                "fileUrl",
                "data",
            ):
                found = payload.get(key)
                if isinstance(found, str) and found.startswith("http"):
                    return found
        if isinstance(payload, str) and payload.startswith("http"):
            return payload
        return None


CLIENT = HindustanClient(COOKIE_STORE)
HT_CLIENT = HindustanClient(COOKIE_STORE, base="https://epaper.hindustantimes.com", paper_slug="ht")


def headline_value(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("HeadlineText", "Text", "headline", "title", "value"):
            if value.get(key):
                return strip_html(value.get(key))
        return strip_html(" ".join(str(item) for item in value.values() if item))
    return strip_html(value)


def first_headline(detail: dict[str, Any] | None) -> str:
    if not detail:
        return ""
    for key in ("storyTitle", "Title", "Headline", "Caption"):
        text = strip_html(detail.get(key))
        if text:
            return text
    for block in detail.get("StoryContent") or []:
        for item in block.get("Headlines") or []:
            text = headline_value(item)
            if text:
                return text
    return ""


def first_image_url(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in (
            "filepathstorypic",
            "ImagePath",
            "ImageUrl",
            "PicturePath",
            "PhotoPath",
            "LinkPicture",
        ):
            url = normalize_image_url(value.get(key))
            if url:
                return url
        for key in ("Pictures", "LinkedPictures", "StoryPictures"):
            for item in value.get(key) or []:
                url = first_image_url(item)
                if url:
                    return url
        for block in value.get("StoryContent") or []:
            url = first_image_url(block)
            if url:
                return url
    elif isinstance(value, list):
        for item in value:
            url = first_image_url(item)
            if url:
                return url
    return None


def text_from_story(story: dict[str, Any]) -> str:
    return " ".join(
        strip_html(story.get(key, ""))
        for key in ("storyTitle", "Content", "Summary", "Date")
    )


def text_from_detail(detail: dict[str, Any] | None) -> str:
    if not detail:
        return ""
    parts = [
        strip_html(detail.get("HeadKicker")),
        strip_html(detail.get("Byline")),
        strip_html(detail.get("OtherEditionName")),
        strip_html(detail.get("Edname")),
    ]
    for block in detail.get("StoryContent") or []:
        parts.extend(headline_value(item) for item in block.get("Headlines") or [])
        parts.append(strip_html(block.get("Body") or block.get("BodyText") or ""))
        for sub in block.get("SubArticle") or []:
            for h in sub.get("SubHeadlines") or sub.get("headlines") or []:
                parts.append(headline_value(h))
            sub_body = (
                sub.get("SubBody")
                or sub.get("SubBodyText")
                or sub.get("matter")
                or sub.get("Body")
                or sub.get("BodyText")
                or ""
            )
            parts.append(strip_html(sub_body))
    return " ".join(p for p in parts if p)


def match_keywords(text: str, keywords: list[str]) -> list[str]:
    norm_text = normalize_text(text)
    matches: list[str] = []
    seen: set[str] = set()
    for keyword in keywords:
        norm_keyword = normalize_text(keyword)
        if norm_keyword and norm_keyword in norm_text and norm_keyword not in seen:
            seen.add(norm_keyword)
            matches.append(keyword)
    return matches


def contains_any(norm_text: str, patterns: list[str]) -> bool:
    return any(normalize_text(pattern) in norm_text for pattern in patterns)


def assess_csjmu_relevance(text: str, matched_keywords: list[str]) -> dict[str, Any]:
    norm_text = normalize_text(text)
    strong = contains_any(norm_text, CSJMU_STRONG_PATTERNS)
    has_role = contains_any(norm_text, ROLE_PATTERNS)
    ad_like = contains_any(norm_text, AD_PATTERNS)

    if strong:
        return {
            "related": not ad_like,
            "confidence": "high" if not ad_like else "rejected",
            "reason": "CSJMU-specific term found" if not ad_like else "Advertisement-like text",
        }
    people = [p for p in KEYWORD_GROUPS.get("people", []) if p]
    if has_role and contains_any(norm_text, people):
        return {
            "related": not ad_like,
            "confidence": "medium" if not ad_like else "rejected",
            "reason": "CSJMU office-holder context found" if not ad_like else "Advertisement-like text",
        }
    return {
        "related": False,
        "confidence": "low",
        "reason": "Only generic university context; no CSJMU-specific signal",
    }


def snippet_for(text: str, keywords: list[str], width: int = 180) -> str:
    plain = strip_html(text)
    norm = normalize_text(plain)
    index = -1
    for keyword in keywords:
        key = normalize_text(keyword)
        if key:
            index = norm.find(key)
            if index >= 0:
                break
    if index < 0:
        return plain[:width].strip()
    start = max(0, index - width // 3)
    end = min(len(plain), start + width)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(plain) else ""
    return f"{prefix}{plain[start:end].strip()}{suffix}"


def normalize_image_url(url: str | None) -> str | None:
    if not url:
        return None
    fixed = str(url).replace("\\", "/").strip()
    if fixed.startswith("http://") or fixed.startswith("https://"):
        return fixed
    return None


def story_clipping_url(story: dict[str, Any], detail: dict[str, Any] | None) -> tuple[str | None, str]:
    if detail:
        url = first_image_url(detail)
        if url:
            return url, "detail_image"
    if story.get("_detail"):
        url = first_image_url(story.get("_detail"))
        if url:
            return url, "story_detail_image"
    link_picture = normalize_image_url(story.get("LinkPicture"))
    if link_picture and "missing-image-logo" not in link_picture:
        return link_picture, "story_link_picture"
    return None, "none"


def sanitize_filename(value: str) -> str:
    value = re.sub(r"[^\w\- .]+", "_", value, flags=re.UNICODE)
    value = re.sub(r"\s+", "_", value.strip())
    return value[:80] or "clipping"


def unique_file_stem(*parts: Any, max_prefix: int = 56) -> str:
    raw = "_".join(str(part or "") for part in parts)
    digest = hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:12]
    prefix = sanitize_filename(raw)[:max_prefix].rstrip("_.-")
    return f"{prefix}_{digest}" if prefix else f"clipping_{digest}"


def download_clipping(url: str, date_ymd: str, edition_slug: str, page_no: str, story_id: str) -> str | None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in SAFE_IMAGE_HOSTS:
        return None
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    ext = Path(parsed.path).suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    filename = unique_file_stem(date_ymd, edition_slug, f"p{page_no}", story_id, url) + ext
    target = CLIP_DIR / filename
    if not target.exists():
        data = CLIENT.get_bytes(url)
        target.write_bytes(data)
    return f"/clippings/{filename}"


def story_bbox(story: dict[str, Any]) -> dict[str, int] | None:
    keys = ("rect_left", "rect_top", "rect_right", "rect_bottom")
    try:
        values = {key: int(float(story.get(key))) for key in keys}
    except (TypeError, ValueError):
        return None
    if values["rect_right"] <= values["rect_left"] or values["rect_bottom"] <= values["rect_top"]:
        return None
    return {
        "left": values["rect_left"],
        "top": values["rect_top"],
        "right": values["rect_right"],
        "bottom": values["rect_bottom"],
    }


def page_image_url(page: dict[str, Any]) -> str | None:
    return normalize_image_url(
        page.get("mediumImage")
        or page.get("MrImageUrl")
        or page.get("viewerSrc")
        or page.get("thumbnail")
        or page.get("TnImageUrl")
    )


def page_dimensions(page: dict[str, Any], story: dict[str, Any], image: Any) -> tuple[float, float]:
    paper_size = page.get("paperSize") if isinstance(page.get("paperSize"), dict) else {}
    width = (
        story.get("PageWidth")
        or page.get("PageWidth")
        or paper_size.get("width")
        or image.width
    )
    height = (
        story.get("PageHeight")
        or page.get("PageHeight")
        or paper_size.get("height")
        or image.height
    )
    try:
        return float(width), float(height)
    except (TypeError, ValueError):
        return float(image.width), float(image.height)


def crop_story_from_page(
    page: dict[str, Any],
    story: dict[str, Any],
    date_ymd: str,
    edition_slug: str,
) -> tuple[str | None, dict[str, int] | None, str]:
    bbox = story_bbox(story)
    image_url = page_image_url(page)
    if not bbox or not image_url or Image is None:
        return None, bbox, "no_bbox" if not bbox else "no_image_cropper"

    parsed = urlparse(image_url)
    if parsed.scheme != "https" or parsed.hostname not in SAFE_IMAGE_HOSTS:
        return None, bbox, "unsupported_page_image"

    data = CLIENT.get_bytes(image_url)
    with Image.open(io.BytesIO(data)) as raw:
        image = raw.convert("RGB")
        page_width, page_height = page_dimensions(page, story, image)
        x_scale = image.width / max(page_width, 1.0)
        y_scale = image.height / max(page_height, 1.0)
        pad_x = 12 / max(x_scale, 0.01)
        pad_y = 12 / max(y_scale, 0.01)
        left = max(0, int((bbox["left"] - pad_x) * x_scale))
        top = max(0, int((bbox["top"] - pad_y) * y_scale))
        right = min(image.width, int((bbox["right"] + pad_x) * x_scale))
        bottom = min(image.height, int((bbox["bottom"] + pad_y) * y_scale))
        if right <= left or bottom <= top:
            return None, bbox, "invalid_crop"
        crop = image.crop((left, top, right, bottom))

    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    page_no = str(page.get("pageNo") or page.get("PageNo") or "")
    story_id = str(story.get("storyid") or story.get("Storyid") or story.get("OrgId") or "")
    filename = unique_file_stem(date_ymd, edition_slug, f"p{page_no}", story_id, bbox, "crop") + ".jpg"
    target = CLIP_DIR / filename
    crop.save(target, "JPEG", quality=92)
    return f"/clippings/{filename}", bbox, "page_crop"



def render_story_news_card(
    story: dict[str, Any],
    detail: dict[str, Any] | None,
    page: dict[str, Any],
    date_ymd: str,
    edition_slug: str,
    paper_name: str = "Hindustan",
) -> str | None:
    """Generate a clean, high-resolution newspaper visual clipping card when story bbox is absent."""
    if Image is None or ImageDraw is None or ImageFont is None:
        return None
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    page_no = str(page.get("pageNo") or page.get("PageNo") or "")
    story_id = str(story.get("storyid") or story.get("Storyid") or story.get("OrgId") or "")
    title = strip_html(story.get("storyTitle") or first_headline(detail) or "CSJMU News Update")
    body = strip_html(story.get("storyBody") or (detail.get("storyBody") if detail else "") or story.get("storyAbstract") or "")

    filename = unique_file_stem(date_ymd, edition_slug, f"p{page_no}", story_id, title[:20], "card") + ".jpg"
    target = CLIP_DIR / filename
    if target.exists() and target.stat().st_size > 0:
        return f"/clippings/{filename}"

    card_w, card_h = 1000, 1200
    card = Image.new("RGB", (card_w, card_h), "#fcfbf7")
    draw = ImageDraw.Draw(card)

    header_font = load_pdf_font(34)
    meta_font = load_pdf_font(20)
    title_font = load_pdf_font(28)
    body_font = load_pdf_font(22)

    # Header border & brand
    draw.rectangle([(20, 20), (card_w - 20, card_h - 20)], outline="#d1c7b7", width=2)
    draw.rectangle([(28, 28), (card_w - 28, 100)], fill="#861c26")
    draw_text(draw, (45, 42), f"{paper_name} • Kanpur Edition", font=header_font, fill="#ffffff")

    # Meta
    meta_text = f"Date: {date_ymd}   |   Page: {page_no}   |   Article ID: {story_id or 'N/A'}"
    draw_text(draw, (45, 115), meta_text, font=meta_font, fill="#68717d")
    draw.line([(30, 150), (card_w - 30, 150)], fill="#d1c7b7", width=2)

    # Headline
    y = draw_wrapped(draw, title, (45, 175), card_w - 90, title_font, fill="#1c1917", max_lines=3, line_height=38)
    draw.line([(45, y + 10), (card_w - 45, y + 10)], fill="#e7e0d3", width=1)
    y += 25

    # Body
    if body:
        draw_wrapped(draw, body, (45, y), card_w - 90, body_font, fill="#2c2825", max_lines=20, line_height=32)

    card.save(target, "JPEG", quality=92)
    return f"/clippings/{filename}"

JAGRAN_EDITION = {
    "slug": "kanpur",
    "name": "Dainik Jagran Kanpur",
    "display": "Kanpur",
}

JAGRAN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Dainik Jagran and Inext (same publishing group) run the same e-paper platform; only the
# host, path and edition codes differ. Inext pages look like
#   https://epaper.inextlive.com/mepaper/24-sep-2026-6-kanpur-edition-kanpur-page-6.html
JAGRAN_SITES: dict[str, dict[str, Any]] = {
    "jagran": {
        "slug": "jagran",
        "base": "https://epaper.jagran.com",
        "page": "{base}/{date}-{code}-{city}-edition-{city}-page-{page}.html",
        "article": "{base}/epaper/article-{date}-edition-{city}-page_{page}-{aid}-111-{code}.html",
        "code": "64", "city": "kanpur",
        "zero_pad_day": True,
        "month_case": "title",
        "edition": {"slug": "kanpur", "name": "Dainik Jagran Kanpur", "display": "Kanpur"},
    },
    "inext": {
        "slug": "inext",
        "base": "https://epaper.inextlive.com",
        "page": "{base}/mepaper/{date}-{code}-{city}-edition-{city}-page-{page}.html",
        "article": "{base}/mepaper/article-{date}-edition-{city}-page_{page}-{aid}-111-{code}.html",
        "code": "6", "city": "kanpur",
        "zero_pad_day": False,
        "month_case": "lower",
        "edition": {"slug": "kanpur", "name": "Inext Kanpur", "display": "Kanpur"},
    },
}
_JAGRAN_SITE_LOCK = threading.RLock()
_CURRENT_JAGRAN_SITE: dict[str, Any] = JAGRAN_SITES["jagran"]


def jagran_site(slug: str | None = None) -> dict[str, Any]:
    if slug:
        key = str(slug).strip().lower().replace("_", "").replace("-", "")
        return JAGRAN_SITES.get("inext" if key.startswith("inext") else "jagran", JAGRAN_SITES["jagran"])
    return _CURRENT_JAGRAN_SITE


def use_jagran_site(slug: str | None) -> dict[str, Any]:
    """Select which Jagran-platform site the jagran_* helpers talk to (caller holds _JAGRAN_SITE_LOCK)."""
    global _CURRENT_JAGRAN_SITE
    _CURRENT_JAGRAN_SITE = jagran_site(slug)
    return _CURRENT_JAGRAN_SITE

# Jagran-specific HTTP session with persistent connection pooling.
# Without this, every image download opens a fresh TCP+TLS handshake (~30-65s each).
# With a session, subsequent requests reuse the existing connection (< 2s).
_jagran_session: "requests.Session | None" = None

def _get_jagran_session() -> "requests.Session":
    global _jagran_session
    if _jagran_session is None and requests is not None:
        _jagran_session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(
            max_retries=3,
            pool_connections=4,
            pool_maxsize=8,
        )
        _jagran_session.mount("https://", adapter)
        _jagran_session.mount("http://", adapter)
        _jagran_session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:139.0) Gecko/20100101 Firefox/139.0",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "hi,en-US;q=0.9,en;q=0.8",
            "Referer": "https://epaper.jagran.com/",
        })
    return _jagran_session  # type: ignore[return-value]

def jagran_fetch_url_bytes(url: str, timeout: int = 20) -> bytes:
    """Download bytes using the persistent Jagran session."""
    sess = _get_jagran_session()
    if sess is not None:
        res = sess.get(url, timeout=timeout)
        res.raise_for_status()
        return res.content
    # fallback to urllib
    import urllib.request
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()

def jagran_fetch_url_text(url: str, timeout: int = 30) -> str:
    """Download HTML text using the persistent Jagran session."""
    return jagran_fetch_url_bytes(url, timeout=timeout).decode("utf-8-sig", errors="replace")

# OCR target width: 1400px (Identical to Amar Ujala & Amrit Vichar).
# 1400px is the optimal balance: it keeps Hindi matras, ligatures, and conjuncts
# sharp enough for Tesseract while reducing processing time significantly compared to full 3000px+.
JAGRAN_OCR_TARGET_WIDTH = 1400

def jagran_ocr_image_bytes(img_bytes: bytes) -> str:
    """Run Tesseract OCR on raw image bytes.
    Matches the exact OCR pipeline of Amar Ujala & Amrit Vichar:
    1. Grayscale conversion ('L')
    2. Bilinear resize to 1400px max width
    3. Standard Tesseract OCR with lang='hin+eng' (default PSM)
    """
    if pytesseract is None or Image is None:
        return ""
    try:
        import io as _io
        img = Image.open(_io.BytesIO(img_bytes)).convert("RGB")
        w, h = img.size
        scale = min(1.0, JAGRAN_OCR_TARGET_WIDTH / max(1, w))
        if scale < 1.0:
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.BILINEAR)
        gray = img.convert("L")
        return pytesseract.image_to_string(gray, lang="hin+eng")
    except Exception as exc:
        print(f"Jagran OCR error: {exc}")
        return ""


def selected_paper(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        slug = str(raw.get("slug") or raw.get("id") or "hindustan")
    else:
        slug = str(raw or "hindustan")
    slug = slug.strip().lower().replace("_", "").replace("-", "")
    alias_map = {
        "all": "hindustan",
        "hindustan": "hindustan",
        "livehindustan": "hindustan",
        "jagran": "jagran",
        "dainikjagran": "jagran",
        "amarujala": "amarujala",
        "amritvichar": "amritvichar",
        "inext": "inext",
        "inextlive": "inext",
        "dainikinext": "inext",
        "ii": "inext",
    }
    canonical = alias_map.get(slug, slug)
    if canonical not in PAPERS:
        raise RuntimeError(f"Unsupported newspaper: {raw}")
    return PAPERS[canonical]


def jagran_date_for_api(date_ymd: str, site: dict[str, Any] | None = None) -> str:
    site = site or jagran_site()
    parsed = dt.datetime.strptime(date_ymd, "%Y-%m-%d").date()
    mon = JAGRAN_MONTHS[parsed.month - 1]
    if site.get("month_case") == "lower":
        mon = mon.lower()
    day = f"{parsed.day:02d}" if site.get("zero_pad_day", True) else str(parsed.day)
    return f"{day}-{mon}-{parsed.year}"


def jagran_page_url(date_token: str, page_no: int, site: dict[str, Any] | None = None) -> str:
    site = site or jagran_site()
    return site["page"].format(base=site["base"], date=date_token, page=page_no, code=site.get("code", "64"), city=site.get("city", "kanpur"))


def jagran_article_url(date_token: str, page_no: int, article_id: str, site: dict[str, Any] | None = None) -> str:
    site = site or jagran_site()
    return site["article"].format(base=site["base"], date=date_token, page=page_no, aid=article_id, code=site.get("code", "64"), city=site.get("city", "kanpur"))


def jagran_absolute_url(url: str | None) -> str | None:
    if not url:
        return None
    value = html.unescape(str(url)).strip()
    if value.startswith("//"):
        return f"https:{value}"
    if value.startswith("/"):
        return f"{jagran_site()['base']}{value}"
    if value.startswith("http://"):
        return "https://" + value.removeprefix("http://")
    if value.startswith("https://"):
        return value
    return None


def tag_attrs(tag: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in re.finditer(r"([\w:-]+)\s*=\s*(['\"])(.*?)\2", tag, flags=re.DOTALL):
        attrs[match.group(1).lower()] = html.unescape(match.group(3))
    return attrs


_PAGE_IMAGE_NAME_RE = re.compile(r"-pg\d+-\d+(ss)?\.(png|jpe?g|webp)(\?|$)", re.I)


def jagran_is_page_image(url: str) -> bool:
    """Page images on Jagran are under /EpaperImages/; Inext uses the same file naming (…-pgN-0ss.png) without that folder."""
    if "EpaperImages" in url:
        return True
    return bool(_PAGE_IMAGE_NAME_RE.search(url))


def jagran_high_res_image_url(url: str) -> str:
    high = re.sub(r"ss\.(png|jpe?g|webp)", r".\1", url, flags=re.I)
    name = Path(urlparse(high).path).name
    if name and not name.lower().startswith("m-"):
        prefix = "m-" if jagran_site().get("slug") == "inext" else "M-"
        return high.replace(f"/{name}", f"/{prefix}{name}")
    return high


def jagran_soup(page_html: str) -> Any | None:
    if BeautifulSoup is None:
        return None
    try:
        return BeautifulSoup(page_html, "lxml")
    except Exception:
        return BeautifulSoup(page_html, "html.parser")


def jagran_extract_next_data(page_html: str) -> dict[str, Any] | None:
    soup = jagran_soup(page_html)
    if soup:
        script = soup.find("script", id="__NEXT_DATA__")
        if script and script.string:
            try:
                return json.loads(script.string)
            except Exception:
                pass
    return None


def attrs_from_soup_tag(tag: Any) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for key, value in dict(getattr(tag, "attrs", {}) or {}).items():
        if isinstance(value, list):
            value = " ".join(str(item) for item in value)
        attrs[str(key).lower()] = html.unescape(str(value))
    return attrs


def numeric_attr(value: Any) -> float | None:
    if value is None:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)", str(value))
    return float(match.group(1)) if match else None


def width_from_attrs(attrs: dict[str, str]) -> float | None:
    for key in ("width", "data-width", "data-original-width", "naturalwidth"):
        found = numeric_attr(attrs.get(key))
        if found and found > 0:
            return found
    style = attrs.get("style") or ""
    match = re.search(r"(?:^|;)\s*width\s*:\s*(\d+(?:\.\d+)?)px", style, flags=re.IGNORECASE)
    return float(match.group(1)) if match else None


def jagran_image_candidates(page_html: str) -> list[tuple[dict[str, str], str]]:
    candidates: list[tuple[dict[str, str], str]] = []
    soup = jagran_soup(page_html)
    if soup is not None:
        tags = soup.find_all("img")
        for tag in tags:
            attrs = attrs_from_soup_tag(tag)
            for key in ("data-original", "data-src", "data-lazy", "src"):
                candidate = jagran_absolute_url(attrs.get(key))
                if not candidate or not jagran_is_page_image(candidate):
                    continue
                candidates.append((attrs, jagran_high_res_image_url(candidate)))
                break
    else:
        for tag in re.findall(r"<img\b[^>]*>", page_html, flags=re.IGNORECASE | re.DOTALL):
            attrs = tag_attrs(tag)
            for key in ("data-original", "data-src", "src"):
                candidate = jagran_absolute_url(attrs.get(key))
                if not candidate or not jagran_is_page_image(candidate):
                    continue
                candidates.append((attrs, jagran_high_res_image_url(candidate)))
                break
    for raw in re.findall(r"['\"]([^'\"]*EpaperImages[^'\"]+)['\"]", page_html):
        candidate = jagran_absolute_url(raw)
        if candidate:
            candidates.append(({}, jagran_high_res_image_url(candidate)))
    deduped: list[tuple[dict[str, str], str]] = []
    seen: set[str] = set()
    for attrs, candidate in candidates:
        if candidate not in seen:
            seen.add(candidate)
            deduped.append((attrs, candidate))
    return deduped


def jagran_main_image_url(page_html: str, page_no: int | None = None) -> str | None:
    data = jagran_extract_next_data(page_html)
    if data:
        try:
            return data["props"]["pageProps"]["currentData"]["page_largeimage"]
        except (KeyError, TypeError):
            pass

    candidates = jagran_image_candidates(page_html)
    if not candidates:
        return None
    if page_no is not None:
        image_id = f"img{page_no}"
        page_marker = f"pg{page_no}-"
        for attrs, candidate in candidates:
            if attrs.get("id") == image_id or page_marker in candidate.lower():
                return candidate
    return candidates[0][1]


def jagran_screen_image_url(page_html: str, page_no: int | None = None) -> str | None:
    """Return the smaller page_image URL (no M- prefix) for fast Phase 1 screening.
    Falls back to page_largeimage if page_image is not available."""
    data = jagran_extract_next_data(page_html)
    if data:
        try:
            small = data["props"]["pageProps"]["currentData"].get("page_image")
            if small:
                return small
            # fallback to large if no small
            return data["props"]["pageProps"]["currentData"]["page_largeimage"]
        except (KeyError, TypeError):
            pass
    return jagran_main_image_url(page_html, page_no)


def jagran_map_width(page_html: str, image_url: str | None, page_no: int | None = None) -> float | None:
    if not image_url:
        return None
    candidates = jagran_image_candidates(page_html)
    image_id = f"img{page_no}" if page_no is not None else ""
    page_marker = f"pg{page_no}-" if page_no is not None else ""
    for attrs, candidate in candidates:
        if candidate != image_url and not (page_marker and page_marker in candidate.lower()):
            continue
        if image_id and attrs.get("id") != image_id and page_marker not in candidate.lower():
            continue
        width = width_from_attrs(attrs)
        if width:
            return width
    for attrs, _candidate in candidates:
        width = width_from_attrs(attrs)
        if width:
            return width
    return None


def jagran_area_refs(page_html: str, target_page_no: int | None = None) -> list[dict[str, Any]]:
    areas: list[dict[str, Any]] = []
    story_map: dict[str, str] = {}
    raw_areas: list[dict[str, str]] = []

    data = jagran_extract_next_data(page_html)
    if data:
        try:
            currentData = data["props"]["pageProps"]["currentData"]
            map_html = currentData["fullxml_json"]["page"]["page_map_large"]
            stories = currentData["fullxml_json"].get("story", [])
            for story in stories:
                if "boxid" in story and "story_image_path" in story:
                    story_map[str(story["boxid"])] = str(story["story_image_path"])

            map_soup = jagran_soup(map_html)
            if map_soup:
                raw_areas = [attrs_from_soup_tag(tag) for tag in map_soup.find_all("area")]
        except Exception:
            pass

    if not raw_areas:
        soup = jagran_soup(page_html)
        if soup is not None:
            target_map = None
            if target_page_no:
                target_map = soup.find("map", attrs={"name": re.compile(rf"^Map{target_page_no}$", re.I)})
            
            if target_map is not None:
                raw_areas = [attrs_from_soup_tag(tag) for tag in target_map.find_all("area")]
            else:
                raw_areas = [attrs_from_soup_tag(tag) for tag in soup.find_all("area")]
        else:
            raw_areas = [
                tag_attrs(tag) for tag in re.findall(r"<area\b[^>]*>", page_html, flags=re.IGNORECASE | re.DOTALL)
            ]

    seen: set[str] = set()
    for attrs in raw_areas:
        article_id = (attrs.get("id") or attrs.get("data-id") or "").strip()
        coords_raw = attrs.get("coords") or ""
        onclick = attrs.get("onclick") or ""
        
        if not data and target_page_no and onclick:
            match = re.search(r"show_pop\([^,]+,[^,]+,[^,]+,[^,]+,\s*(\d+)", onclick)
            if match and int(match.group(1)) != int(target_page_no):
                continue

        try:
            coords = [int(float(item.strip())) for item in coords_raw.split(",") if item.strip()]
        except ValueError:
            continue
        if article_id and len(coords) >= 4 and article_id not in seen:
            seen.add(article_id)
            areas.append({
                "id": article_id,
                "coords": coords[:4],
                "story_image_path": story_map.get(article_id)
            })
    return areas


def clean_jagran_article_text(article_html: str) -> tuple[str, bool]:
    has_article_body = False
    soup = jagran_soup(article_html)
    if soup is not None:
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        content = soup.select_one(".container.imgcontent .text-contant") or soup.select_one(".imgcontent")
        if content is not None:
            for unwanted in content.select(".date-share, .share, script, style, noscript"):
                unwanted.decompose()
            parts: list[str] = []
            for h1 in content.find_all("h1"):
                heading = h1.get_text(" ", strip=True)
                if heading:
                    parts.append(heading)
            body = content.select_one(".labal_box") or content.find("article")
            if body is not None:
                body_text = body.get_text(" ", strip=True)
                if body_text:
                    has_article_body = True
                    parts.append(body_text)
            for para in content.find_all("p"):
                para_text = para.get_text(" ", strip=True)
                if para_text and para_text not in parts:
                    has_article_body = True
                    parts.append(para_text)
            text = " ".join(parts).strip() or content.get_text(" ", strip=True)
        else:
            text = soup.get_text(" ", strip=True)
    else:
        text = re.sub(r"<script\b.*?</script>", " ", article_html, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<style\b.*?</style>", " ", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<noscript\b.*?</noscript>", " ", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text)
    for pattern in (
        r"Feedback Form.*?OK",
        r"[A-Za-z]+\s+\d{2},\s+\d{4}",
        r"Jagran ePaper.*?आप के पास सीमित अधिकार है ।.*?-->",
        r"You have already added this edition as favourite.*?-->",
    ):
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE | re.DOTALL)
    marker = "आप के पास सीमित अधिकार है"
    marker_index = text.find(marker)
    if marker_index >= 0:
        end_index = text.find("-->", marker_index)
        if end_index >= 0:
            text = text[end_index + 3 :]
    text = re.sub(r"\s+", " ", text)
    return text.strip(), has_article_body


def is_jagran_noise_text(text: str) -> bool:
    normalized = normalize_text(text)
    if not normalized:
        return True
    login_noise = ("jagran epaper", "subscription", "login now", "सब्सक्रिप्शन")
    article_signals = ("जागरण संवाददाता", "कानपुर", "सीएसजेएमयू", "छत्रपति", "विश्वविद्यालय")
    return any(term in normalized for term in login_noise) and not any(
        normalize_text(signal) in normalized for signal in article_signals
    )


def jagran_detect_page_count(date_ymd: str) -> int:
    site = jagran_site()
    date_token = jagran_date_for_api(date_ymd)
    try:
        page_html = CLIENT.get_text(jagran_page_url(date_token, 1))
    except Exception:
        # try the other day format (e.g. 5-oct vs 05-oct)
        alt = dict(site, zero_pad_day=not site.get("zero_pad_day", True))
        alt_token = jagran_date_for_api(date_ymd, alt)
        if alt_token == date_token:
            raise
        page_html = CLIENT.get_text(jagran_page_url(alt_token, 1))
        site["zero_pad_day"] = alt["zero_pad_day"]

    data = jagran_extract_next_data(page_html)
    if data:
        try:
            return int(data["props"]["pageProps"]["currentData"]["etotal_page"])
        except (KeyError, TypeError, ValueError):
            pass

    m_total = re.search(r'id=["\']etotal["\'][^>]*value=["\'](\d+)["\']', page_html, flags=re.IGNORECASE) or \
              re.search(r'"total_pages"\s*:\s*"(\d+)"', page_html)
    if m_total:
        try:
            return int(m_total.group(1))
        except ValueError:
            pass
    max_page = 14
    soup = jagran_soup(page_html)
    raw_items = [attrs_from_soup_tag(tag) for tag in soup.find_all("li")] if soup is not None else [
        tag_attrs(tag) for tag in re.findall(r"<li\b[^>]*>", page_html, flags=re.IGNORECASE | re.DOTALL)
    ]
    for attrs in raw_items:
        title = attrs.get("title") or ""
        try:
            page_no = int(title)
        except ValueError:
            continue
        max_page = max(max_page, page_no)
    for raw in re.findall(r"page-(\d+)\.html", page_html, flags=re.IGNORECASE):
        try:
            max_page = max(max_page, int(raw))
        except ValueError:
            continue
    return max_page


def jagran_list_pages(date_ymd: str, site_slug: str = "jagran") -> list[dict[str, Any]]:
    with _JAGRAN_SITE_LOCK:
        site = use_jagran_site(site_slug)
        count = jagran_detect_page_count(date_ymd)
        date_token = jagran_date_for_api(date_ymd)
    edition = site["edition"]
    pages: list[dict[str, Any]] = []
    for page_no in range(1, count + 1):
        pages.append(
            {
                "paper": site["slug"],
                "edition": edition["slug"],
                "editionName": edition["name"],
                "editionDisplay": edition["display"],
                "pageId": f"{site['slug']}-{date_ymd}-p{page_no}",
                "pageNo": page_no,
                "title": f"Page {page_no}",
                "thumbnail": None,
                "mediumImage": None,
                "pageUrl": jagran_page_url(date_token, page_no, site),
                "source": f"{site['slug']}-html",
            }
        )
    return pages


def jagran_fetch_page_html(page: dict[str, Any], date_ymd: str) -> tuple[str, str, int]:
    page_no = int(page.get("pageNo") or 1)
    date_token = jagran_date_for_api(date_ymd)
    page_url = page.get("pageUrl") or jagran_page_url(date_token, page_no)
    return jagran_fetch_url_text(str(page_url)), date_token, page_no


def jagran_bbox(coords: list[int]) -> dict[str, int] | None:
    if len(coords) < 4:
        return None
    left, top, right, bottom = [int(value) for value in coords[:4]]
    if right <= left or bottom <= top:
        return None
    return {"left": left, "top": top, "right": right, "bottom": bottom}


def crop_jagran_article_from_page(
    page: dict[str, Any],
    image_url: str,
    coords: list[int],
    article_id: str,
    date_ymd: str,
    map_width: float | None = None,
) -> tuple[str | None, dict[str, int] | None, str]:
    bbox = jagran_bbox(coords)
    if not bbox or Image is None:
        return None, bbox, "no_bbox" if not bbox else "no_image_cropper"
    parsed = urlparse(image_url)
    if parsed.scheme != "https" or parsed.hostname not in SAFE_IMAGE_HOSTS:
        return None, bbox, "unsupported_page_image"
    data = CLIENT.get_bytes(image_url)
    with Image.open(io.BytesIO(data)) as raw:
        image = raw.convert("RGB")
        scale_map_width = map_width or numeric_attr(page.get("_jagranMapWidth")) or 914.184
        scale = image.width / scale_map_width
        pad = 8
        left = max(0, int((bbox["left"] * scale) - pad))
        top = max(0, int((bbox["top"] * scale) - pad))
        right = min(image.width, int((bbox["right"] * scale) + pad))
        bottom = min(image.height, int((bbox["bottom"] * scale) + pad))
        if right <= left or bottom <= top:
            return None, bbox, "invalid_crop"
        crop = image.crop((left, top, right, bottom))
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    page_no = str(page.get("pageNo") or "")
    filename = unique_file_stem(jagran_site()["slug"], date_ymd, f"p{page_no}", article_id, bbox, "crop") + ".jpg"
    target = CLIP_DIR / filename
    crop.save(target, "JPEG", quality=92)
    return f"/clippings/{filename}", bbox, "jagran_page_crop"


def first_sentence(text: str, limit: int = 90) -> str:
    plain = strip_html(text)
    if not plain:
        return ""
    sentence = re.split(r"[?.!?]", plain, maxsplit=1)[0].strip()
    return sentence[:limit].strip() or plain[:limit].strip()


try:
    import pytesseract
    try:
        from PIL import Image
    except ImportError:
        Image = None
    
    LOCAL_TESSERACT = Path(__file__).resolve().parent / "Tesseract-OCR" / "tesseract.exe"
    GLOBAL_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")

    if LOCAL_TESSERACT.exists():
        pytesseract.pytesseract.tesseract_cmd = str(LOCAL_TESSERACT)
    elif GLOBAL_TESSERACT.exists():
        pytesseract.pytesseract.tesseract_cmd = str(GLOBAL_TESSERACT)
except ImportError:
    pytesseract = None

# ---------------------------------------------------------------------------
# Page-text capture for the search index.
# The Amar Ujala / Amrit Vichar scrapers OCR the whole page first ("Fast Pass").
# We wrap pytesseract.image_to_string so that, during a scan, the text (and image)
# of the LARGEST image OCR'd in this thread is remembered - without changing the
# scrapers or their cropping in any way.
# ---------------------------------------------------------------------------
_OCR_CAPTURE = threading.local()

if pytesseract is not None and not getattr(pytesseract, "_csjmu_wrapped", False):
    _orig_image_to_string = pytesseract.image_to_string

    def _capturing_image_to_string(image, *args, **kwargs):  # type: ignore[no-untyped-def]
        text = _orig_image_to_string(image, *args, **kwargs)
        bucket = getattr(_OCR_CAPTURE, "bucket", None)
        if bucket is not None:
            try:
                area = int(getattr(image, "width", 0)) * int(getattr(image, "height", 0))
            except Exception:
                area = 0
            if area > bucket.get("area", 0):
                try:
                    bucket.update(area=area, text=text or "", image=image.copy())
                except Exception:
                    bucket.update(area=area, text=text or "", image=None)
        return text

    pytesseract.image_to_string = _capturing_image_to_string  # type: ignore[assignment]
    pytesseract._csjmu_wrapped = True  # type: ignore[attr-defined]


def _begin_page_capture() -> dict[str, Any]:
    bucket: dict[str, Any] = {"area": 0, "text": "", "image": None}
    _OCR_CAPTURE.bucket = bucket
    return bucket


def _end_page_capture() -> None:
    _OCR_CAPTURE.bucket = None


_SCAN_LOCK = threading.RLock()        # one page scan at a time (daily run, dashboard, clip)
RELAXED_RELEVANCE = False             # True only inside relaxed_relevance(): any keyword hit is accepted


def _relaxed_analyze(text: str, matched_keywords: list[str]) -> dict[str, Any]:
    ok = bool(matched_keywords)
    return {"status": "accepted" if ok else "rejected", "confidence": 90 if ok else 0,
            "reasons": ["search clip: keyword present"] if ok else ["no keyword"],
            "hasStrongIdentity": ok, "hasCompetingUniversity": False, "onlyGenericKeywords": False, "score": 10 if ok else 0}


class relaxed_relevance:
    """Context manager used by 'Clip this' in Search: accept any story containing the query.

    Swaps the relevance analyser seen by the scrapers for the duration of ONE page scan.
    Held under _SCAN_LOCK so the daily University scan is never affected.
    """

    def __enter__(self):
        global RELAXED_RELEVANCE
        _SCAN_LOCK.acquire()
        RELAXED_RELEVANCE = True
        self._saved = (_au_mod.analyze_csjmu_context, _av_mod.analyze_csjmu_context)
        _au_mod.analyze_csjmu_context = _relaxed_analyze
        _av_mod.analyze_csjmu_context = _relaxed_analyze
        return self

    def __exit__(self, *exc):
        global RELAXED_RELEVANCE
        _au_mod.analyze_csjmu_context, _av_mod.analyze_csjmu_context = self._saved
        RELAXED_RELEVANCE = False
        _SCAN_LOCK.release()
        return False


def extract_text_tesseract(image_path: str) -> str:
    if pytesseract is None or Image is None:
        return ""
    try:
        img = Image.open(image_path)
        return pytesseract.image_to_string(img, lang="hin+eng")
    except Exception as exc:
        print(f"OCR Error for {image_path}: {exc}")
        return ""

def layout_model_clippings(page_img: Any, keywords: list[str], site_slug: str, site_paper: dict[str, Any],
                           site_edition: dict[str, Any], page: dict[str, Any], date_ymd: str, page_no: int) -> list[dict[str, Any]]:
    """Cut University stories out of a page image with the YOLO layout model (used where no article map exists)."""
    from layout_detector import AMAR_UJALA_CLASSES, detect_layout
    model_path = _au_mod.MODEL_PATH
    if not model_path.exists():
        scan_logger.warning("%s %s p%s: layout model not found at %s", site_slug, date_ymd, page_no, model_path)
        return []
    detections = detect_layout(page_img, model_path, AMAR_UJALA_CLASSES)
    boxes = [d["bbox"] for d in detections if d.get("className") == "article"]
    scan_logger.info("%s %s p%s: layout model found %d region(s), %d article(s)", site_slug, date_ymd, page_no, len(detections), len(boxes))
    width, height = page_img.size
    out: list[dict[str, Any]] = []
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    for idx, box in enumerate(boxes):
        x0, y0 = max(0, int(box["x0"])), max(0, int(box["y0"]))
        x1, y1 = min(width, int(box["x1"])), min(height, int(box["y1"]))
        if (x1 - x0) < 60 or (y1 - y0) < 60:
            continue
        crop = page_img.crop((x0, y0, x1, y1))
        text = _au_mod.ocr_image_crop(crop)
        matched = keyword_matches(text, keywords)
        if not matched:
            continue
        ctx = analyze_csjmu_context(text, matched)
        if ctx.get("status") == "rejected" and not RELAXED_RELEVANCE:
            scan_logger.info("   model box %d rejected: %s", idx, "; ".join(ctx.get("reasons", []))[:120])
            continue
        filename = unique_file_stem(site_slug, date_ymd, f"p{page_no}", f"m{idx}", "model") + ".jpg"
        crop.save(CLIP_DIR / filename, "JPEG", quality=90)
        title = (text.strip().split("\n")[0] if text.strip() else f"{site_paper['name']} page {page_no}")[:100]
        out.append({
            "paper": site_paper, "edition": site_edition, "page": page,
            "storyid": f"{site_slug}-{page_no}-m{idx}", "orgId": f"{site_slug}-{page_no}-m{idx}",
            "title": title, "matchedKeywords": matched, "confidence": f"{ctx.get('confidence', 60)}%",
            "reason": "; ".join(ctx.get("reasons", []))[:160],
            "snippet": (text[:250] + "...") if len(text) > 250 else text,
            "clippingUrl": None, "clippingSource": "layout_model", "localImage": f"/clippings/{filename}",
            "bbox": {"left": x0, "top": y0, "right": x1, "bottom": y1}, "shareUrl": page.get("pageUrl"),
            "text": strip_html(text),
        })
        scan_logger.info("   model box %d accepted (%s): %s", idx, ctx.get("confidence"), title[:60])
    return out


def anchor_crop_clippings(page_img: Any, keywords: list[str], site_slug: str, site_paper: dict[str, Any],
                          site_edition: dict[str, Any], page: dict[str, Any], date_ymd: str, page_no: int) -> list[dict[str, Any]]:
    """Story-sized cuts around the keyword hits (grown to the surrounding white space) - used when neither an
    article map nor the layout model produced a clipping, instead of attaching the whole page."""
    import anchor_crop as _ac
    cuts = _ac.keyword_anchor_crops(page_img, keywords, keyword_matches)
    scan_logger.info("%s %s p%s: keyword-anchor crop found %d region(s)", site_slug, date_ymd, page_no, len(cuts))
    out: list[dict[str, Any]] = []
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    for idx, cut in enumerate(cuts):
        crop = cut["crop"]
        text = _au_mod.ocr_image_crop(crop) or cut.get("anchor_text", "")
        matched = keyword_matches(text, keywords) or cut["matched"]
        ctx = analyze_csjmu_context(text, matched)
        if ctx.get("status") == "rejected" and not RELAXED_RELEVANCE:
            scan_logger.info("   anchor box %d rejected: %s", idx, "; ".join(ctx.get("reasons", []))[:120])
            continue
        x0, y0, x1, y1 = cut["bbox"]
        filename = unique_file_stem(site_slug, date_ymd, f"p{page_no}", f"k{idx}", "anchor") + ".jpg"
        crop.save(CLIP_DIR / filename, "JPEG", quality=90)
        title = (text.strip().split("\n")[0] if text.strip() else f"{site_paper['name']} page {page_no}")[:100]
        out.append({
            "paper": site_paper, "edition": site_edition, "page": page,
            "storyid": f"{site_slug}-{page_no}-k{idx}", "orgId": f"{site_slug}-{page_no}-k{idx}",
            "title": title, "matchedKeywords": matched, "confidence": f"{ctx.get('confidence', 60)}%",
            "reason": "; ".join(ctx.get("reasons", []))[:160],
            "snippet": (text[:250] + "...") if len(text) > 250 else text,
            "clippingUrl": None, "clippingSource": "keyword_anchor", "localImage": f"/clippings/{filename}",
            "bbox": {"left": x0, "top": y0, "right": x1, "bottom": y1}, "shareUrl": page.get("pageUrl"),
            "text": strip_html(text),
        })
        scan_logger.info("   anchor box %d accepted (%s): %s", idx, ctx.get("confidence"), title[:60])
    return out


def _crop_area_from_page_image(page_img: Any, coords: list[int], map_width: float | None) -> Any | None:
    """Crop one <area> box out of the already-downloaded page image (Inext has no per-story images)."""
    bbox = jagran_bbox(list(coords or []))
    if not bbox or page_img is None:
        return None
    scale = page_img.width / float(map_width or 914.184)
    pad = 8
    left = max(0, int(bbox["left"] * scale) - pad)
    top = max(0, int(bbox["top"] * scale) - pad)
    right = min(page_img.width, int(bbox["right"] * scale) + pad)
    bottom = min(page_img.height, int(bbox["bottom"] * scale) + pad)
    if right - left < 40 or bottom - top < 40:
        return None
    return page_img.crop((left, top, right, bottom))


def fetch_jagran_area_article(
    area: dict[str, Any],
    date_token: str,
    page_no: int,
    keywords: list[str],
    page_img: Any = None,
    map_width: float | None = None,
) -> dict[str, Any]:
    article_id = str(area["id"])
    text_url = jagran_article_url(date_token, page_no, article_id)
    story_img = area.get("story_image_path")
    
    outcome: dict[str, Any] = {
        "articleId": article_id,
        "coords": area.get("coords"),
        "textUrl": text_url,
        "storyImage": story_img,
        "status": "failed",
    }
    
    article_text = ""
    has_article_body = False
    text_source = ""
    
    # 1. Per-story image published by the site (Dainik Jagran) -> OCR
    if story_img:
        try:
            art_bytes = jagran_fetch_url_bytes(story_img, timeout=15)
            article_text = jagran_ocr_image_bytes(art_bytes)
            has_article_body = bool(article_text.strip())
            text_source = "story_image"
        except Exception as exc:
            outcome["error"] = f"OCR failed: {exc}"
            story_img = None

    # 2. Crop the area out of the page image we already have (Inext: no story images) -> OCR
    if not has_article_body and page_img is not None:
        try:
            crop = _crop_area_from_page_image(page_img, area.get("coords") or [], map_width)
            if crop is not None:
                buf = io.BytesIO(); crop.save(buf, "JPEG", quality=92)
                article_text = jagran_ocr_image_bytes(buf.getvalue())
                has_article_body = bool(article_text.strip())
                text_source = "page_crop"
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = f"crop OCR failed: {exc}"

    # 3. The article's own text page
    if not has_article_body:
        try:
            article_text, has_article_body = clean_jagran_article_text(jagran_fetch_url_text(text_url, timeout=15))
            text_source = "article_html"
        except Exception as exc:  # noqa: BLE001
            outcome.setdefault("error", f"article page failed: {exc}")

    if not has_article_body:
        outcome["status"] = "no_image"
        return outcome
    outcome["textSource"] = text_source
    outcome.pop("error", None)

    outcome["textLength"] = len(article_text)
    outcome["hasBody"] = has_article_body
    if not has_article_body or is_jagran_noise_text(article_text):
        outcome["status"] = "noise"
        return outcome

    matched = keyword_matches(article_text, keywords)
    if not matched:
        outcome["status"] = "no_match"
        return outcome

    ctx = analyze_csjmu_context(article_text, matched)
    relevance = assess_csjmu_relevance(article_text, matched)
    is_related = RELAXED_RELEVANCE or (ctx.get("status") != "rejected") or relevance.get("related", False)

    if not is_related:
        outcome.update(
            {
                "status": "rejected",
                "matchedKeywords": matched,
                "confidence": ctx.get("confidence", 30),
                "reason": "; ".join(ctx.get("reasons", ["Generic university mention"]))[:200],
            }
        )
        return outcome

    conf = f"{ctx.get('confidence', 80)}%" if isinstance(ctx.get("confidence"), (int, float)) else str(ctx.get("confidence", "high"))
    reasons = "; ".join(ctx.get("reasons", [relevance.get("reason", "CSJMU relevant news")]))[:200]

    outcome.update(
        {
            "status": "matched",
            "matchedKeywords": matched,
            "confidence": conf,
            "reason": reasons,
            "text": strip_html(article_text),
            "snippet": (article_text[:250] + "...") if len(article_text) > 250 else article_text,
            "title": first_sentence(article_text) or f"Jagran article {article_id}",
        }
    )
    return outcome


def api_jagran_scan_page(payload: dict[str, Any]) -> dict[str, Any]:
    with _JAGRAN_SITE_LOCK:
        return _api_jagran_scan_page_locked(payload)


def _api_jagran_scan_page_locked(payload: dict[str, Any]) -> dict[str, Any]:
    date_ymd = payload.get("date") or today_ymd()
    keywords = clean_keywords(payload.get("keywords"))
    page = payload.get("page") or {}
    if not page.get("pageNo"):
        raise RuntimeError("Valid Jagran page is required")
    site = use_jagran_site(page.get("paper") or payload.get("paper") or "jagran")
    site_slug = site["slug"]
    site_paper = PAPERS[site_slug]
    site_edition = site["edition"]
    page_html, date_token, page_no = jagran_fetch_page_html(page, date_ymd)
    image_url = jagran_main_image_url(page_html, page_no)      # large image — for display & clipping fallback
    screen_url = jagran_screen_image_url(page_html, page_no)   # smaller image — for Phase 1 OCR screening
    map_width = jagran_map_width(page_html, image_url, page_no)
    areas = jagran_area_refs(page_html, page_no)
    results: list[dict[str, Any]] = []
    rejected = 0
    errors: list[str] = []
    crop_failures = 0
    if image_url:
        page["mediumImage"] = image_url
        page["thumbnail"] = image_url
    if map_width:
        page["_jagranMapWidth"] = map_width

    # Phase 1: Full-Page Keyword Screening (identical standard to Amar Ujala & Amrit Vichar)
    # 1. Broadsheet image downscaled to 1400px (preserves Hindi conjuncts and ligatures)
    # 2. Standard Tesseract OCR with lang='hin+eng'
    # 3. Fuzzy keyword matching using keyword_matches from unified_keywords
    page_has_keywords = False
    page_img_obj = None
    full_page_text = ""
    matched_page_keywords: list[str] = []
    ocr_target_url = image_url or screen_url
    if ocr_target_url:
        try:
            print(f"[{site_paper['name']}] Page {page_no}: Downloading page image for screening...", flush=True)
            img_bytes = jagran_fetch_url_bytes(ocr_target_url, timeout=25)
            print(f"[{site_paper['name']}] Page {page_no}: Running full-page OCR ({len(img_bytes)//1024} KB, 1400px)...", flush=True)
            full_page_text = jagran_ocr_image_bytes(img_bytes)
            try:
                page_img_obj = Image.open(io.BytesIO(img_bytes)).convert("RGB") if Image is not None else None
            except Exception:  # noqa: BLE001
                page_img_obj = None
            try:
                search_index.store_page(ARCHIVE_DB, date_ymd, site_slug, page_no, full_page_text, image_bytes=img_bytes)
            except Exception as exc:  # noqa: BLE001
                logger.warning("page index (%s p%s): %s", site_slug, page_no, exc)
            matched_page_keywords = keyword_matches(full_page_text, keywords)
            if matched_page_keywords:
                print(f"[{site_paper['name']}] Page {page_no}: Keywords found {matched_page_keywords}! Entering Phase 2 targeted extraction.", flush=True)
                page_has_keywords = True
            else:
                print(f"[{site_paper['name']}] Page {page_no}: No CSJMU keywords. Skipping page.", flush=True)
        except Exception as exc:
            errors.append(f"Full-page OCR failed: {exc}")
            page_has_keywords = True  # fallback: check all areas to be safe
    else:
        page_has_keywords = False

    # Inext pages carry the article map but no per-story images: if the map width is unknown use the
    # width the <map> was drawn for (image attrs), else the page image itself.
    if page_has_keywords and areas and not map_width and areas and page_img_obj is not None:
        max_x = max((a["coords"][2] for a in areas if len(a.get("coords") or []) >= 4), default=0)
        if max_x and max_x > page_img_obj.width * 0.5:
            map_width = float(page_img_obj.width) if max_x <= page_img_obj.width else float(max_x)
    if page_has_keywords and areas:
        with ThreadPoolExecutor(max_workers=min(6, len(areas))) as pool:
            outcomes = list(pool.map(lambda item: fetch_jagran_area_article(item, date_token, page_no, keywords, page_img_obj, map_width), areas))
    else:
        outcomes = []
    if page_has_keywords:
        tally: dict[str, int] = {}
        for o in outcomes:
            tally[str(o.get("status"))] = tally.get(str(o.get("status")), 0) + 1
        print(f"[{site_paper['name']}] Page {page_no}: {len(areas)} article region(s) on map; outcomes {tally or 'none'}", flush=True)
        try:
            scan_logger.info("%s %s p%s: keywords=%s map_width=%s image=%s areas=%d outcomes=%s", site_slug, date_ymd, page_no,
                             matched_page_keywords, map_width, (image_url or screen_url or "")[-60:], len(areas), tally or {})
            for o in outcomes:
                if o.get("status") != "no_match":
                    scan_logger.info("   area %s status=%s src=%s coords=%s err=%s reason=%s", o.get("articleId"), o.get("status"),
                                     o.get("textSource"), o.get("coords"), o.get("error"), (o.get("reason") or "")[:120])
        except Exception:  # noqa: BLE001
            pass

    for outcome in outcomes:
        article_id = str(outcome["articleId"])
        status = str(outcome.get("status") or "")
        if status == "failed":
            errors.append(f"Article {article_id}: {outcome.get('error') or 'fetch failed'}")
            continue
        if status == "rejected":
            rejected += 1
            continue
        if status != "matched":
            continue

        coords = list(outcome.get("coords") or [])
        bbox = jagran_bbox(coords)
        if bbox:
            box_w = bbox["right"] - bbox["left"]
            box_h = bbox["bottom"] - bbox["top"]
            # Reject sliver/headline-only ghost template crops (height < 60px with width > 200px)
            if box_h < 50 and box_w > 150:
                rejected += 1
                continue

        local_image, clipping_source = None, "no_page_image"
        story_img = outcome.get("storyImage")
        
        if story_img:
            try:
                filename = unique_file_stem(site_slug, date_ymd, f"p{page_no}", article_id, bbox or {}, "crop") + ".jpg"
                save_path = CLIPPINGS_DIR / filename
                save_path.write_bytes(jagran_fetch_url_bytes(story_img, timeout=15))
                local_image = f"/clippings/{filename}"
                clipping_source = "jagran_story_image"
            except Exception as exc:
                crop_failures += 1
                errors.append(f"StoryImage dl {article_id}: {exc}")

        if not local_image and image_url and bbox:
            try:
                local_image, bbox, clipping_source = crop_jagran_article_from_page(
                    page, image_url, coords, article_id, date_ymd, map_width
                )
            except Exception as exc:  # noqa: BLE001
                crop_failures += 1
                errors.append(f"Crop {article_id}: {exc}")
        results.append(
            {
                "paper": site_paper,
                "edition": site_edition,
                "page": page,
                "storyid": article_id,
                "orgId": article_id,
                "title": outcome.get("title"),
                "matchedKeywords": outcome.get("matchedKeywords") or [],
                "confidence": outcome.get("confidence"),
                "reason": outcome.get("reason"),
                "snippet": outcome.get("snippet"),
                "clippingUrl": None,
                "clippingSource": clipping_source,
                "localImage": local_image,
                "bbox": bbox,
                "shareUrl": outcome.get("textUrl"),
                "text": outcome.get("text") or "",
            }
        )
    if page_has_keywords and not results and matched_page_keywords and page_img_obj is not None and not areas:
        # No article map on this page (Inext never has one): cut the articles with the layout-detection model
        # trained for Amar Ujala, whose page design is close enough to Inext's to be useful.
        try:
            results.extend(layout_model_clippings(page_img_obj, keywords, site_slug, site_paper, site_edition, page, date_ymd, page_no))
            if results:
                print(f"[{site_paper['name']}] Page {page_no}: {len(results)} clipping(s) cut with the layout model.", flush=True)
                scan_logger.info("%s %s p%s: %d clipping(s) via layout model", site_slug, date_ymd, page_no, len(results))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"layout model: {exc}")
            scan_logger.warning("%s %s p%s: layout model failed: %s", site_slug, date_ymd, page_no, exc)
    if page_has_keywords and not results and matched_page_keywords and page_img_obj is not None:
        # Still nothing: cut the story around the keyword itself (grown to the surrounding white space).
        try:
            results.extend(anchor_crop_clippings(page_img_obj, keywords, site_slug, site_paper, site_edition, page, date_ymd, page_no))
            if results:
                print(f"[{site_paper['name']}] Page {page_no}: {len(results)} clipping(s) cut around the keyword.", flush=True)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"anchor crop: {exc}")
            scan_logger.warning("%s %s p%s: anchor crop failed: %s", site_slug, date_ymd, page_no, exc)
    if page_has_keywords and not results and matched_page_keywords and page_img_obj is not None:
        # Nothing could be cut out (no article map or every region failed) but the page itself mentions the
        # University: report the whole page as one clipping rather than silently dropping the news.
        try:
            ctx = analyze_csjmu_context(full_page_text, matched_page_keywords)
            if RELAXED_RELEVANCE or ctx.get("status") != "rejected":
                CLIP_DIR.mkdir(parents=True, exist_ok=True)
                filename = unique_file_stem(site_slug, date_ymd, f"p{page_no}", "fullpage", "page") + ".jpg"
                save_img = page_img_obj
                if save_img.width > 2000:
                    save_img = save_img.resize((2000, int(save_img.height * 2000 / save_img.width)))
                save_img.save(CLIP_DIR / filename, "JPEG", quality=85)
                results.append({
                    "paper": site_paper, "edition": site_edition, "page": page,
                    "storyid": f"{site_slug}-{page_no}-page", "orgId": f"{site_slug}-{page_no}-page",
                    "title": f"{site_paper['name']} page {page_no} (whole page - article could not be cut out)",
                    "matchedKeywords": matched_page_keywords, "confidence": f"{ctx.get('confidence', 60)}%",
                    "reason": "page-level clipping: " + "; ".join(ctx.get("reasons", []))[:160],
                    "snippet": full_page_text[:250], "clippingUrl": None, "clippingSource": "page_level",
                    "localImage": f"/clippings/{filename}", "bbox": None, "shareUrl": page.get("pageUrl"),
                    "text": strip_html(full_page_text),
                })
                print(f"[{site_paper['name']}] Page {page_no}: added whole-page clipping (fallback).", flush=True)
                scan_logger.info("%s %s p%s: whole-page fallback clipping added", site_slug, date_ymd, page_no)
            else:
                scan_logger.info("%s %s p%s: whole-page fallback REJECTED by relevance: %s", site_slug, date_ymd, page_no, ctx.get("reasons"))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"page-level fallback: {exc}")
            scan_logger.warning("%s %s p%s: page-level fallback error %s", site_slug, date_ymd, page_no, exc)
    if errors:
        scan_logger.warning("%s %s p%s: errors %s", site_slug, date_ymd, page_no, errors[:5])

    failed = sum(1 for item in outcomes if item.get("status") == "failed") + crop_failures
    noise = sum(1 for item in outcomes if item.get("status") == "noise")
    no_match = sum(1 for item in outcomes if item.get("status") == "no_match")
    fetched = len(outcomes) - sum(1 for item in outcomes if item.get("status") == "failed")
    diagnostics = [
        {
            "articleId": item.get("articleId"),
            "status": item.get("status"),
            "matchedKeywords": item.get("matchedKeywords") or [],
            "reason": item.get("reason"),
            "error": item.get("error"),
            "textUrl": item.get("textUrl"),
        }
        for item in outcomes
    ]
    return {
        "date": date_ymd,
        "page": page,
        "edition": site_edition,
        "paper": site_paper,
        "status": "partial" if failed else ("detected" if results else "no_match"),
        "summary": {
            "blocksSeen": len(areas),
            "storiesSeen": len(areas),
            "fetched": fetched,
            "matches": len(results),
            "rejected": rejected,
            "failed": failed,
            "noise": noise,
            "noMatch": no_match,
            "errors": len(errors),
        },
        "results": results,
        "errors": errors,
        "diagnostics": diagnostics,
    }


def api_amar_ujala_scan_page(payload: dict[str, Any]) -> dict[str, Any]:
    date_ymd = payload.get("date") or today_ymd()
    keywords = clean_keywords(payload.get("keywords"))
    page = payload.get("page") or {}
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    try:
        results = scan_amar_ujala_page(page, keywords, CLIP_DIR, _au_cookie())
    except Exception as exc:
        logger.error("Amar Ujala scan error: %s", exc)
        results = []
        errors.append(str(exc))
    summary = {
        "matches": len(results),
        "failed": len(errors),
    }
    return {
        "date": date_ymd,
        "page": page,
        "edition": AMAR_UJALA_EDITION,
        "paper": PAPERS["amarujala"],
        "status": "partial" if errors else ("detected" if results else "no_match"),
        "summary": summary,
        "results": results,
        "errors": errors,
        "diagnostics": [],
    }


def api_amrit_vichar_scan_page(payload: dict[str, Any]) -> dict[str, Any]:
    date_ymd = payload.get("date") or today_ymd()
    keywords = clean_keywords(payload.get("keywords"))
    page = payload.get("page") or {}
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    try:
        results = scan_amrit_vichar_page(page, keywords, CLIP_DIR)
    except Exception as exc:
        logger.error("Amrit Vichar scan error: %s", exc)
        results = []
        errors.append(str(exc))
    summary = {
        "matches": len(results),
        "failed": len(errors),
    }
    return {
        "date": date_ymd,
        "page": page,
        "edition": AMRIT_VICHAR_EDITION,
        "paper": PAPERS["amritvichar"],
        "status": "partial" if errors else ("detected" if results else "no_match"),
        "summary": summary,
        "results": results,
        "errors": errors,
        "diagnostics": [],
    }



def generate_jagran_full_paper_pdf(date_ymd: str, site_slug: str = "jagran") -> str:
    with _JAGRAN_SITE_LOCK:
        return _generate_jagran_full_paper_pdf_locked(date_ymd, site_slug)


def _generate_jagran_full_paper_pdf_locked(date_ymd: str, site_slug: str) -> str:
    if Image is None:
        raise RuntimeError("Pillow is required for local full-paper PDF generation")
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    site = use_jagran_site(site_slug)
    filename = sanitize_filename(f"{site['slug']}_full_{date_ymd}_kanpur") + ".pdf"
    target = CLIP_DIR / filename
    # Regenerate so older low-resolution PDFs are not reused after scraper fixes.
    date_token = jagran_date_for_api(date_ymd)
    images = []
    site_domain = urlparse(site["base"]).hostname.split(".", 1)[-1]   # jagran.com / inextlive.com
    skipped: list[str] = []
    for page_no in range(1, 41):
        try:
            page_url = jagran_page_url(date_token, page_no)
            page_html = CLIENT.get_text(page_url)
            image_url = jagran_main_image_url(page_html, page_no) or jagran_screen_image_url(page_html, page_no)
            if not image_url:
                if page_no == 1:
                    skipped.append(f"page 1: no page image found in {page_url}")
                break
            parsed = urlparse(image_url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not (host in SAFE_IMAGE_HOSTS or host == site_domain or host.endswith("." + site_domain)):
                skipped.append(f"page {page_no}: image host not allowed ({host})")
                continue
            data = CLIENT.get_bytes(image_url)
            with Image.open(io.BytesIO(data)) as raw:
                image = raw.convert("RGB")
                images.append(image.copy())
        except Exception as exc:  # noqa: BLE001
            skipped.append(f"page {page_no}: {exc}")
            if page_no == 1:
                raise
            break
    if skipped:
        logger.warning("%s full paper %s: %s", site["edition"]["name"], date_ymd, "; ".join(skipped[:5]))
    if not images:
        raise RuntimeError(f"No {site['edition']['name']} page images were available for full-paper PDF generation "
                           f"({skipped[0] if skipped else 'no pages'})")
    images[0].save(target, "PDF", save_all=True, append_images=images[1:], resolution=150)
    return f"/clippings/{filename}"


def _page_image_url_for(mod, page: dict) -> str | None:
    """Resolve the full-page image URL the way the scraper itself does (imageUrl, or parse the page HTML)."""
    img_url = page.get("imageUrl") or page.get("mediumImage") or page.get("thumbnail")
    if img_url:
        return img_url
    page_url = page.get("pageUrl")
    if not page_url or not hasattr(mod, "parse_page_html"):
        return None
    try:
        html_text = mod.fetch_text(page_url)
        img_url, _ = mod.parse_page_html(html_text, int(page.get("pageNo") or 0))
        return img_url
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not resolve page image for %s: %s", page_url, exc)
        return None


def _full_paper_from_scraper(mod, list_pages, label: str, filename_stem: str, date_ymd: str) -> str:
    if Image is None:
        raise RuntimeError("Pillow is required for local full-paper PDF generation")
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    filename = sanitize_filename(filename_stem) + ".pdf"
    target = CLIP_DIR / filename
    pages = list_pages(date_ymd)
    images = []
    for page in sorted(pages, key=lambda p: int(p.get("pageNo") or 0)):
        img_file = page.get("imageFile")
        img_url = None if img_file else _page_image_url_for(mod, page)
        if not img_url and not img_file:
            continue
        try:
            data = Path(img_file).read_bytes() if img_file else mod.fetch_binary(img_url)
            with Image.open(io.BytesIO(data)) as raw:
                image = raw.convert("RGB")
                if image.width > 2200:  # keep the PDF a sensible size
                    ratio = 2200 / image.width
                    image = image.resize((2200, int(image.height * ratio)))
                images.append(image.copy())
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s full paper: page %s image failed: %s", label, page.get("pageNo"), exc)
            continue
    if not images:
        raise RuntimeError(f"No {label} page images were available for full-paper PDF generation")
    images[0].save(target, "PDF", save_all=True, append_images=images[1:], resolution=150)
    return f"/clippings/{filename}"


def generate_amar_ujala_full_paper_pdf(date_ymd: str) -> str:
    return _full_paper_from_scraper(_au_mod, amar_ujala_list_pages, "Amar Ujala", f"amarujala_full_{date_ymd}_kanpur", date_ymd)


def generate_amrit_vichar_full_paper_pdf(date_ymd: str) -> str:
    return _full_paper_from_scraper(_av_mod, amrit_vichar_list_pages, "Amrit Vichar", f"amritvichar_full_{date_ymd}_kanpur", date_ymd)


def resolve_local_clipping(local_url: str) -> Path | None:
    if not local_url.startswith("/clippings/"):
        return None
    name = Path(unquote(local_url.removeprefix("/clippings/"))).name
    target = (CLIP_DIR / name).resolve()
    try:
        target.relative_to(CLIP_DIR.resolve())
    except ValueError:
        return None
    return target if target.exists() else None


def load_pdf_font(size: int = 22, bold: bool = False) -> Any:
    font_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    if bold:
        candidates = [
            (font_dir / "Nirmala.ttc", 1),
            (font_dir / "NirmalaB.ttc", 0),
            (font_dir / "Nirmalab.ttf", 0),
            (font_dir / "Mangalb.ttf", 0),
            (font_dir / "mangal.ttf", 0),
            (font_dir / "aparajb.ttf", 0),
            (font_dir / "aparaj.ttf", 0),
            (font_dir / "arialbd.ttf", 0),
            (font_dir / "segoeuib.ttf", 0),
        ]
    else:
        candidates = [
            (font_dir / "Nirmala.ttc", 0),
            (font_dir / "Nirmala.ttf", 0),
            (font_dir / "Mangal.ttf", 0),
            (font_dir / "mangal.ttf", 0),
            (font_dir / "aparaj.ttf", 0),
            (font_dir / "kokila.ttf", 0),
            (font_dir / "utsaah.ttf", 0),
            (font_dir / "arial.ttf", 0),
            (font_dir / "segoeui.ttf", 0),
        ]
    for path, idx in candidates:
        if path.exists():
            try:
                kwargs: dict[str, Any] = {}
                if str(path).lower().endswith(".ttc"):
                    kwargs["index"] = idx
                if HINDI_SHAPING:
                    kwargs["layout_engine"] = ImageFont.Layout.RAQM
                font = ImageFont.truetype(str(path), size=size, **kwargs)
                return font
            except Exception:
                continue
    return ImageFont.load_default()


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_HINDI_STORY_STATE: dict[str, Any] = {"checked": False, "font": None, "archive": None, "ok": False}


def _hindi_story_font(bold: bool) -> Path | None:
    font_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names = (["NirmalaB.ttf", "Nirmalab.ttf", "mangalb.ttf", "Mangalb.ttf", "Nirmala.ttf", "mangal.ttf", "Mangal.ttf"] if bold
             else ["Nirmala.ttf", "mangal.ttf", "Mangal.ttf", "NirmalaB.ttf", "mangalb.ttf", "aparaj.ttf", "kokila.ttf"])
    for n in names:
        if (font_dir / n).exists():
            return font_dir / n
    local = Path(__file__).resolve().parent / "fonts"
    for n in ("NotoSansDevanagari-Regular.ttf", "Nirmala.ttf", "mangal.ttf"):
        if (local / n).exists():
            return local / n
    return None


def _font_is_bold(font: Any) -> bool:
    try:
        name = " ".join(str(x) for x in font.getname()).lower()
        return "bold" in name or str(getattr(font, "path", "")).lower().endswith(("b.ttf", "bd.ttf", "b.ttc"))
    except Exception:  # noqa: BLE001
        return False


def render_devanagari_image(text: str, size: int, fill: str = "#20242a", bold: bool = False) -> Any | None:
    """Shape + rasterise Devanagari text with PyMuPDF (HarfBuzz inside MuPDF) -> RGBA PIL image, or None.
    Used when Pillow has no libraqm/FriBiDi (plain Pillow draws 'नित्य' as 'नित्िय')."""
    if fitz is None or Image is None or not text:
        return None
    try:
        fpath = _hindi_story_font(bold)
        if fpath is None:
            return None
        archive = fitz.Archive(str(fpath.parent))
        css = ("@font-face{font-family:hin;src:url(%s);}"
               "body{margin:0;padding:0}"
               "p{font-family:hin,sans-serif;font-size:%dpt;color:%s;margin:0;padding:0;line-height:1.25;white-space:nowrap;text-align:left;word-spacing:normal;%s}"
               % (fpath.name, int(size), fill, "font-weight:bold;" if bold else ""))
        story = fitz.Story(html="<p>%s</p>" % html.escape(text), user_css=css, archive=archive)
        big = fitz.Rect(0, 0, max(200, int(size) * max(4, len(text)) * 2), int(size) * 4)
        buf = io.BytesIO()
        writer = fitz.DocumentWriter(buf)
        dev = writer.begin_page(big)
        _more, filled = story.place(big)
        story.draw(dev)
        writer.end_page()
        writer.close()
        doc = fitz.open("pdf", buf.getvalue())
        fr = fitz.Rect(filled)            # place() returns a tuple in newer PyMuPDF, a Rect in older ones
        clip = fitz.Rect(fr.x0, fr.y0, fr.x1 + 2, fr.y1 + 1)
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(2, 2), clip=clip, alpha=True)
        img = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)
        img = img.resize((max(1, pix.width // 2), max(1, pix.height // 2)), Image.Resampling.LANCZOS)
        bbox = img.getbbox()
        if bbox:
            img = img.crop((0, 0, min(img.width, bbox[2] + 2), img.height))   # drop the empty space on the right only
        doc.close()
        return img
    except Exception as exc:  # noqa: BLE001
        if not _HINDI_STORY_STATE["checked"]:
            _HINDI_STORY_STATE["checked"] = True
            print(f"NOTE: PyMuPDF Hindi rendering unavailable ({exc}); falling back to Pillow.", flush=True)
        return None


def draw_text(draw: Any, xy: tuple[int, int], text: str, font: Any, fill: str = "#20242a") -> None:
    try:
        if _DEVANAGARI_RE.search(text or ""):
            if HINDI_SHAPING:
                try:
                    draw.text(xy, text, font=font, fill=fill, language="hi")
                    return
                except Exception:  # noqa: BLE001 - e.g. default bitmap font
                    pass
            target = getattr(draw, "_image", None)
            size = int(getattr(font, "size", 0) or 22)
            rendered = render_devanagari_image(text, size, fill, _font_is_bold(font)) if target is not None else None
            if rendered is not None:
                x, y = int(xy[0]), int(xy[1]) - max(1, size // 10)
                target.paste(rendered, (x, max(0, y)), rendered)
                return
        draw.text(xy, text, font=font, fill=fill)
    except UnicodeEncodeError:
        fallback = text.encode("ascii", errors="ignore").decode("ascii") or "Text unavailable"
        draw.text(xy, fallback, font=ImageFont.load_default(), fill=fill)


def draw_wrapped(
    draw: Any,
    text: str,
    xy: tuple[int, int],
    width: int,
    font: Any,
    fill: str = "#20242a",
    line_height: int = 28,
    max_lines: int | None = None,
) -> int:
    x, y = xy
    words = text.split()
    line = ""
    lines = 0
    for word in words:
        trial = f"{line} {word}".strip()
        box = draw.textbbox((x, y), trial, font=font)
        if box[2] - box[0] <= width or not line:
            line = trial
            continue
        if max_lines is not None and lines >= max_lines - 1:
            draw_text(draw, (x, y), f"{line}...", font=font, fill=fill)
            return y + line_height
        draw_text(draw, (x, y), line, font=font, fill=fill)
        y += line_height
        lines += 1
        line = word
    if line:
        draw_text(draw, (x, y), line, font=font, fill=fill)
        y += line_height
    return y


def clipping_path_from_url(local_url: str) -> Path | None:
    return resolve_local_clipping(local_url)


def get_csjmu_logo(size: tuple[int, int] = (100, 100)) -> Any | None:
    if Image is None:
        return None
    logo_candidates = [
        STATIC_DIR / "csjmu-logo-main.png",
        ROOT.parent / "public" / "csjmu-logo-main.png",
        ROOT / "csjmu-logo-main.png",
        ROOT.parent / "csjmu-logo-main.png",
    ]
    for path in logo_candidates:
        if path.exists():
            try:
                with Image.open(path) as img:
                    resample = getattr(Image, "Resampling", None)
                    method = resample.LANCZOS if resample is not None else getattr(Image, "LANCZOS", Image.NEAREST)
                    return img.convert("RGBA").resize(size, method)
            except Exception:
                pass
    return None


PAPER_THEMES = {
    "jagran": {
        "name": "Dainik Jagran",
        "badge_bg": "#861C26",
        "badge_fg": "#FFFFFF",
        "symbol": "DAINIK JAGRAN",
        "tag": "दैनिक जागरण",
    },
    "hindustan": {
        "name": "Hindustan",
        "badge_bg": "#B91C1C",
        "badge_fg": "#FFFFFF",
        "symbol": "HINDUSTAN",
        "tag": "हिन्दुस्तान",
    },
    "amarujala": {
        "name": "Amar Ujala",
        "badge_bg": "#C2410C",
        "badge_fg": "#FFFFFF",
        "symbol": "AMAR UJALA",
        "tag": "अमर उजाला",
    },
    "amritvichar": {
        "name": "Amrit Vichar",
        "badge_bg": "#1D4ED8",
        "badge_fg": "#FFFFFF",
        "symbol": "AMRIT VICHAR",
        "tag": "अमृत विचार",
    },
    "inext": {
        "name": "Inext",
        "badge_bg": "#0F766E",
        "badge_fg": "#FFFFFF",
        "symbol": "INEXT",
        "tag": "आई नेक्स्ट",
    },
}


def draw_page_header(draw: Any, title_right: str = "", brand: dict[str, str] | None = None) -> None:
    brand = brand or branding()
    draw.rectangle([(0, 0), (1240, 68)], fill="#0A2540")
    draw.rectangle([(0, 68), (1240, 72)], fill="#D4AF37")
    font_head_left = load_pdf_font(18, bold=True)
    font_head_right = load_pdf_font(15, bold=False)
    draw_text(draw, (30, 24), f"{app_title(brand)}  |  " + brand.get("university", DEFAULT_BRANDING["university"]).upper(), font=font_head_left, fill="#D4AF37")
    if title_right:
        draw_text(draw, (900, 26), title_right, font=font_head_right, fill="#CBD5E1")


def draw_page_footer(draw: Any, current_page: int, total_pages: int, brand: dict[str, str] | None = None) -> None:
    brand = brand or branding()
    draw.rectangle([(0, 1690), (1240, 1693)], fill="#D4AF37")
    draw.rectangle([(0, 1693), (1240, 1754)], fill="#0A2540")
    font_foot = load_pdf_font(14, bold=False)
    font_bold = load_pdf_font(14, bold=True)
    draw_text(draw, (40, 1715), f"{app_title(brand)}  •  Prepared by {brand.get('organisation', DEFAULT_BRANDING['organisation'])}", font=font_foot, fill="#CBD5E1")
    draw_text(draw, (1060, 1715), f"Page {current_page} of {total_pages}", font=font_bold, fill="#D4AF37")


def export_results_pdf(
    date_ymd: str,
    results: list[dict[str, Any]],
    include_text: bool = False,
    paper_slug: str = "all",
    warning: str = "",
) -> str:
    if Image is None or ImageDraw is None or ImageFont is None:
        raise RuntimeError("Pillow is required for PDF export")
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    results = polish_results(results)
    brand = branding()

    paper_title = "All Newspapers (Consolidated)" if paper_slug == "all" else selected_paper(paper_slug)["name"]

    # 1. Group items by Newspaper in orderly sequence
    order_slugs = ["jagran", "hindustan", "amritvichar", "amarujala", "inext"] + [s for s in PAPERS if PAPERS[s].get("platform") in ("generic", "htmedia")]
    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in order_slugs}
    for item in results:
        r_paper = item.get("paper", {})
        slug = (r_paper.get("slug") if isinstance(r_paper, dict) else str(r_paper)) or "hindustan"
        slug = slug.strip().lower().replace("_", "").replace("-", "")
        if slug in grouped:
            grouped[slug].append(item)
        else:
            grouped.setdefault(slug, []).append(item)

    pages: list[Any] = []

    # 1. Build Cover Page
    cover = Image.new("RGB", (1240, 1754), "#F8FAFC")
    draw = ImageDraw.Draw(cover)

    # Top Header Banner
    draw.rectangle([(0, 0), (1240, 140)], fill="#0A2540")
    draw.rectangle([(0, 140), (1240, 146)], fill="#D4AF37")

    logo = get_csjmu_logo((104, 104))
    if logo:
        logo_bg = Image.new("RGBA", (116, 116), (255, 255, 255, 255))
        cover.paste(logo_bg, (50, 12), logo_bg)
        cover.paste(logo, (56, 18), logo)
        draw.rectangle([(50, 12), (166, 128)], outline="#D4AF37", width=2)
        text_x = 186
    else:
        text_x = 60

    draw_text(draw, (text_x, 32), brand.get("university", DEFAULT_BRANDING["university"]).upper(), font=load_pdf_font(22, bold=True), fill="#D4AF37")
    draw_text(draw, (text_x, 72), f"{app_title(brand)}  —  {brand.get('organisation', DEFAULT_BRANDING['organisation'])}", font=load_pdf_font(17, bold=False), fill="#FFFFFF")
    draw_text(draw, (text_x, 104), "Kanpur editions: Dainik Jagran • Hindustan • Amar Ujala • Amrit Vichar • Inext", font=load_pdf_font(14, bold=False), fill="#94A3B8")

    # Hero Title Box
    draw.rounded_rectangle([(80, 180), (1160, 420)], radius=16, fill="#FFFFFF", outline="#CBD5E1", width=2)
    draw.rectangle([(80, 180), (92, 420)], fill="#D4AF37")

    draw_text(draw, (120, 205), app_title(brand), font=load_pdf_font(40, bold=True), fill="#0A2540")
    draw_text(draw, (120, 262), brand.get("report_title", DEFAULT_BRANDING["report_title"]).upper() + "  •  Newspaper clippings about the University (Kanpur editions)", font=load_pdf_font(18, bold=False), fill="#475569")

    # Date badge pill
    draw.rounded_rectangle([(120, 325), (420, 385)], radius=10, fill="#0A2540")
    draw_text(draw, (140, 342), f"DATE: {date_ymd}", font=load_pdf_font(20, bold=True), fill="#D4AF37")

    # Scope badge pill
    draw.rounded_rectangle([(440, 325), (840, 385)], radius=10, fill="#FEF9E7", outline="#D4AF37", width=2)
    draw_text(draw, (460, 342), f"SCOPE: {paper_title}", font=load_pdf_font(17, bold=True), fill="#0A2540")

    # Summary Card
    draw.rounded_rectangle([(80, 450), (1160, 1060)], radius=16, fill="#FFFFFF", outline="#CBD5E1", width=2)
    draw.rounded_rectangle([(80, 450), (1160, 515)], radius=16, fill="#F1F5F9")
    draw.rectangle([(80, 485), (1160, 515)], fill="#F1F5F9")
    draw_text(draw, (110, 468), "SUMMARY", font=load_pdf_font(20, bold=True), fill="#0A2540")

    sy = 540
    meta_rows = [
        ("Target Date", date_ymd),
        ("Newspaper Coverage", f"{newspaper_config()['institution'].get('city') or 'Kanpur'} Morning Editions"),
        ("Total Clippings", f"{len(results)}"),
        ("Generation Timestamp", dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
        ("Report Status", warning if warning else "Complete (all pages processed)"),
    ]
    for label, val in meta_rows:
        draw_text(draw, (110, sy), f"{label}:", font=load_pdf_font(18, bold=True), fill="#334155")
        draw_text(draw, (400, sy), val, font=load_pdf_font(18, bold=False), fill="#0F172A")
        sy += 42

    draw.line([(110, 780), (1130, 780)], fill="#E2E8F0", width=1)
    draw_text(draw, (110, 800), "DISTRIBUTION BY NEWSPAPER:", font=load_pdf_font(17, bold=True), fill="#0A2540")

    bx = 110
    by = 840
    for p_slug in order_slugs:
        p_theme = PAPER_THEMES.get(p_slug, PAPER_THEMES["hindustan"])
        count = len(grouped.get(p_slug, []))
        draw.rounded_rectangle([(bx, by), (bx + 190, by + 68)], radius=8, fill=p_theme["badge_bg"])
        draw_text(draw, (bx + 12, by + 12), p_theme["name"], font=load_pdf_font(15, bold=True), fill="#FFFFFF")
        draw_text(draw, (bx + 12, by + 38), f"{count} clipping{'s' if count != 1 else ''}", font=load_pdf_font(13, bold=False), fill="#FEF9E7")
        bx += 204

    # Prepared-by card
    draw.rounded_rectangle([(80, 1100), (1160, 1380)], radius=16, fill="#FFFFFF", outline="#CBD5E1", width=2)
    draw.rounded_rectangle([(80, 1100), (1160, 1165)], radius=16, fill="#F1F5F9")
    draw.rectangle([(80, 1135), (1160, 1165)], fill="#F1F5F9")
    draw_text(draw, (110, 1118), "PREPARED BY", font=load_pdf_font(20, bold=True), fill="#0A2540")
    draw_text(draw, (110, 1200), brand.get("organisation", DEFAULT_BRANDING["organisation"]), font=load_pdf_font(26, bold=True), fill="#0A2540")
    draw_text(draw, (110, 1250), brand.get("university", DEFAULT_BRANDING["university"]), font=load_pdf_font(18, bold=False), fill="#475569")
    draw_text(draw, (110, 1300), "This report is compiled automatically every morning from the Kanpur editions of the", font=load_pdf_font(15, bold=False), fill="#64748B")
    draw_text(draw, (110, 1326), "listed newspapers. Clippings are reproduced for the University's internal record.", font=load_pdf_font(15, bold=False), fill="#64748B")

    draw.rectangle([(0, 1690), (1240, 1693)], fill="#D4AF37")
    draw.rectangle([(0, 1693), (1240, 1754)], fill="#0A2540")
    draw_text(draw, (40, 1715), f"{app_title(brand)}  •  Prepared by {brand.get('organisation', DEFAULT_BRANDING['organisation'])}", font=load_pdf_font(14, bold=False), fill="#CBD5E1")
    draw_text(draw, (1080, 1715), "Cover Page", font=load_pdf_font(14, bold=True), fill="#D4AF37")
    pages.append(cover)

    # 2. Build Article Sheets
    # Calculate total pages upfront for accurate footer pagination
    clipping_items_to_render = []
    for p_slug in order_slugs:
        items = grouped.get(p_slug, [])
        if not items:
            continue
        p_theme = PAPER_THEMES.get(p_slug, PAPER_THEMES["hindustan"])
        # Add a section divider for multi-paper view or clear separation
        clipping_items_to_render.append(("section", p_slug, p_theme, items))
        for index, result in enumerate(items, start=1):
            path = clipping_path_from_url(str(result.get("localImage") or ""))
            if path:
                clipping_items_to_render.append(("article", p_slug, p_theme, (index, len(items), result, path)))

    total_pages = 1 + len(clipping_items_to_render)
    page_num = 2

    for entry in clipping_items_to_render:
        if entry[0] == "section":
            p_slug, p_theme, items = entry[1], entry[2], entry[3]
            section_page = Image.new("RGB", (1240, 1754), "#F8FAFC")
            s_draw = ImageDraw.Draw(section_page)
            draw_page_header(s_draw, f"Section: {p_theme['name']}", brand)

            # Section Banner Card
            s_draw.rounded_rectangle([(100, 360), (1140, 920)], radius=20, fill="#FFFFFF", outline="#CBD5E1", width=2)
            s_draw.rounded_rectangle([(100, 360), (1140, 520)], radius=20, fill=p_theme["badge_bg"])
            s_draw.rectangle([(100, 480), (1140, 520)], fill=p_theme["badge_bg"])

            draw_text(s_draw, (140, 410), p_theme["symbol"], font=load_pdf_font(36, bold=True), fill="#FFFFFF")
            draw_text(s_draw, (140, 470), f"{newspaper_config()['institution'].get('city') or 'Kanpur'} Edition • {p_theme['tag']}", font=load_pdf_font(20, bold=False), fill="#FEF9E7")

            draw_text(s_draw, (140, 580), f"Publication Date: {date_ymd}", font=load_pdf_font(24, bold=True), fill="#0A2540")
            draw_text(s_draw, (140, 640), f"Clippings in this section: {len(items)}", font=load_pdf_font(22, bold=True), fill="#B89628")
            draw_text(s_draw, (140, 710), f"The clippings on the following pages were taken from the {newspaper_config()['institution'].get('city') or 'Kanpur'}", font=load_pdf_font(18, bold=False), fill="#475569")
            draw_text(s_draw, (140, 745), "morning edition of this newspaper.", font=load_pdf_font(18, bold=False), fill="#475569")

            draw_page_footer(s_draw, page_num, total_pages, brand)
            pages.append(section_page)
            page_num += 1

        elif entry[0] == "article":
            p_slug, p_theme, (index, total_items, result, path) = entry[1], entry[2], entry[3]
            try:
                with Image.open(path) as raw:
                    clipping = raw.convert("RGB")
            except Exception:
                continue

            sheet = Image.new("RGB", (1240, 1754), "#FFFFFF")
            draw = ImageDraw.Draw(sheet)

            draw_page_header(draw, f"{p_theme['name']} • {date_ymd}", brand)

            py = 88
            # Badge 1: Newspaper
            draw.rounded_rectangle([(50, py), (320, py + 38)], radius=8, fill=p_theme["badge_bg"])
            draw_text(draw, (65, py + 8), p_theme["symbol"], font=load_pdf_font(15, bold=True), fill="#FFFFFF")

            # Badge 2: Edition & Page
            page_no = result.get('page', {}).get('pageNo', '')
            ed_name = result.get('edition', {}).get('name', 'Kanpur')
            draw.rounded_rectangle([(335, py), (570, py + 38)], radius=8, fill="#F1F5F9", outline="#CBD5E1", width=1)
            draw_text(draw, (350, py + 8), f"{ed_name} • Page {page_no}", font=load_pdf_font(15, bold=True), fill="#1E293B")

            # Badge 3: Counter
            draw.rounded_rectangle([(585, py), (800, py + 38)], radius=8, fill="#FEF9E7", outline="#D4AF37", width=1)
            draw_text(draw, (600, py + 8), f"Article {index} of {total_items}", font=load_pdf_font(15, bold=True), fill="#0A2540")

            # The clipping itself is the content: no OCR text, image scaled to fill the page.
            image_top = py + 56
            max_w = 1140
            max_h = 1670 - image_top
            if max_h > 80 and clipping.width > 0 and clipping.height > 0:
                scale = min(max_w / clipping.width, max_h / clipping.height, 3.0)
                rw, rh = int(clipping.width * scale), int(clipping.height * scale)
                resample = getattr(Image, "Resampling", None)
                method = resample.LANCZOS if resample is not None else getattr(Image, "LANCZOS", Image.NEAREST)
                resized = clipping.resize((rw, rh), method)
                ix = (1240 - rw) // 2
                iy = image_top + (max_h - rh) // 2

                draw.rectangle([(ix - 4, iy - 4), (ix + rw + 4, iy + rh + 4)], fill="#FFFFFF", outline="#CBD5E1", width=2)
                sheet.paste(resized, (ix, iy))

            draw_page_footer(draw, page_num, total_pages, brand)
            pages.append(sheet)
            page_num += 1

    filename = sanitize_filename(f"csjmu_clippings_{date_ymd}_{int(time.time())}") + ".pdf"
    target = CLIP_DIR / filename
    pages[0].save(target, "PDF", save_all=True, append_images=pages[1:], resolution=150)

    # Archive the report in the SQLite database
    try:
        archive_report(date_ymd, filename, results)
    except Exception as exc:
        logger.warning("Failed to archive report: %s", exc)

    return f"/clippings/{filename}"



def generate_full_paper_pdf(arg1: Any, arg2: Any) -> str:
    """Generate full newspaper PDF supporting both (date_ymd, edition) and (edition, date_ymd)."""
    if isinstance(arg1, dict):
        edition = arg1
        date_ymd = str(arg2)
    elif isinstance(arg2, dict):
        date_ymd = str(arg1)
        edition = arg2
    else:
        date_ymd = str(arg1)
        edition = EDITIONS.get(str(arg2)) or next(iter(EDITIONS.values()))

    if Image is None:
        raise RuntimeError("Pillow is required for local full-paper PDF generation")
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    edition_slug = edition.get("slug", "kanpur")
    filename = sanitize_filename(f"hindustan_full_{date_ymd}_{edition_slug}") + ".pdf"
    target = CLIP_DIR / filename
    if target.exists() and target.stat().st_size > 0:
        return f"/clippings/{filename}"

    pages = CLIENT.list_pages(edition, date_ymd)
    images = []
    for page in pages:
        compact = compact_page(page, edition)
        url = page_image_url(compact)
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname not in SAFE_IMAGE_HOSTS:
            continue
        try:
            data = CLIENT.get_bytes(url)
            with Image.open(io.BytesIO(data)) as raw:
                image = raw.convert("RGB")
                max_width = 1500
                if image.width > max_width:
                    height = int(image.height * (max_width / image.width))
                    image = image.resize((max_width, height))
                images.append(image.copy())
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch or parse page image %s: %s", url, exc)

    if not images:
        raise RuntimeError("No page images were available for full-paper PDF generation")
    images[0].save(target, "PDF", save_all=True, append_images=images[1:], resolution=150)
    return f"/clippings/{filename}"


def selected_editions(raw: Any) -> list[dict[str, Any]]:
    if not raw or raw == "all":
        keys = list(EDITIONS.keys())
    elif isinstance(raw, str):
        keys = [item.strip() for item in raw.split(",") if item.strip()]
    else:
        keys = list(raw)
    return [EDITIONS[key] for key in keys if key in EDITIONS]


def compact_page(page: dict[str, Any], edition: dict[str, Any]) -> dict[str, Any]:
    return {
        "edition": edition["slug"],
        "editionName": edition["name"],
        "editionDisplay": edition["display"],
        "pageId": page.get("PageId"),
        "pageNo": page.get("PageNo"),
        "title": page.get("NewsProPageTitle"),
        "thumbnail": page.get("TnImageUrl") or page.get("thumbnailSrc"),
        "mediumImage": page.get("MrImageUrl") or page.get("viewerSrc"),
        "isJacket": bool(page.get("isJacket")),
        "pdfUrl": page.get("pdfUrl"),
        "source": page.get("_source") or "legacy-json",
        "nextEditionId": page.get("NextEditionId"),
        "paperSize": {
            "width": page.get("PageWidth"),
            "height": page.get("PageHeight"),
            "imageWidth": page.get("pageImageWidth"),
            "imageHeight": page.get("pageImageHeight"),
        },
    }


def api_pages(date_ymd: str, raw_editions: Any, paper_slug: str = "hindustan") -> dict[str, Any]:
    paper = selected_paper(paper_slug)
    if _login_required_but_missing(newspaper_config()["papers"].get(paper["slug"], {})):
        return {"date": date_ymd, "dateApi": date_ymd, "paper": paper, "groups": [], "diagnostics": [],
                "errors": [f"{paper['name']}: institution login failed - not scanned (check username/password on the Newspapers page)"]}
    if paper.get("platform") == "htmedia":
        hp = newspaper_config()["papers"].get("ht", {})
        ed = _ht_edition(hp)
        errors: list[str] = []
        try:
            raw_pages = HT_CLIENT.list_pages(ed, date_ymd)
            pages = [dict(compact_page(pg, ed), paper="ht") for pg in raw_pages]
        except Exception as exc:  # noqa: BLE001
            pages = []
            errors.append(f"{paper['name']}: {exc}")
        return {"date": date_ymd, "dateApi": parse_date_for_api(date_ymd), "paper": paper, "groups": [{"edition": ed, "count": len(pages), "pages": pages}],
                "errors": errors, "diagnostics": [{"edition": ed["slug"], "attempts": HT_CLIENT.diagnostics()}]}
    if paper.get("platform") == "generic":
        gp = newspaper_config()["papers"].get(paper["slug"], {})
        errors: list[str] = []
        try:
            pages = _gp_mod.list_pages(gp, date_ymd, NP.cookie_header_for(gp, gp.get("pattern", "")))
        except Exception as exc:  # noqa: BLE001
            pages = []
            errors.append(f"{paper['name']}: {exc}")
        ed = {"slug": gp.get("edition_slug") or "main", "name": f"{paper['name']} {gp.get('edition_name') or ''}".strip(), "display": gp.get("edition_name") or "Main"}
        return {"date": date_ymd, "dateApi": date_ymd, "paper": paper, "groups": [{"edition": ed, "count": len(pages), "pages": pages}], "errors": errors, "diagnostics": []}
    if paper["slug"] == "amarujala":
        date_api = amar_ujala_date_for_api(date_ymd)
        errors: list[str] = []
        try:
            pages = amar_ujala_list_pages(date_ymd, _au_cookie())
        except Exception as exc:  # noqa: BLE001
            pages = []
            errors.append(f"Amar Ujala: {exc}")
        return {
            "date": date_ymd,
            "dateApi": date_api,
            "paper": paper,
            "groups": [{"edition": AMAR_UJALA_EDITION, "count": len(pages), "pages": pages}],
            "errors": errors,
            "diagnostics": [],
        }

    if paper["slug"] == "amritvichar":
        date_api = amrit_vichar_date_for_api(date_ymd)
        errors: list[str] = []
        try:
            pages = amrit_vichar_list_pages(date_ymd)
        except Exception as exc:  # noqa: BLE001
            pages = []
            errors.append(f"Amrit Vichar: {exc}")
        return {
            "date": date_ymd,
            "dateApi": date_api,
            "paper": paper,
            "groups": [{"edition": AMRIT_VICHAR_EDITION, "count": len(pages), "pages": pages}],
            "errors": errors,
            "diagnostics": [],
        }

    if paper["slug"] in ("jagran", "inext"):
        site = jagran_site(paper["slug"])
        date_api = jagran_date_for_api(date_ymd, site)
        errors: list[str] = []
        try:
            pages = jagran_list_pages(date_ymd, paper["slug"])
        except Exception as exc:  # noqa: BLE001
            pages = []
            errors.append(f"{paper['name']}: {exc}")
        return {
            "date": date_ymd,
            "dateApi": date_api,
            "paper": paper,
            "groups": [{"edition": site["edition"], "count": len(pages), "pages": pages}],
            "errors": errors,
            "diagnostics": [],
        }

    date_api = parse_date_for_api(date_ymd)
    groups: list[dict[str, Any]] = []
    errors: list[str] = []
    diagnostics: list[dict[str, Any]] = []
    hp = newspaper_config()["papers"]["hindustan"]
    if hp.get("access") == "feed":
        try:
            items = _hindustan_feed_pages(date_ymd, hp)
        except Exception as exc:  # noqa: BLE001
            items, errors = [], [f"Hindustan feed: {exc}"]
        ed = {"slug": hp.get("edition_slug") or "kanpur", "name": f"Hindustan {hp.get('edition_name') or 'Kanpur'}", "display": hp.get("edition_name") or "Kanpur"}
        return {"date": date_ymd, "dateApi": date_api, "paper": paper, "groups": [{"edition": ed, "count": len(items), "pages": items}],
                "errors": errors, "diagnostics": []}
    for edition in selected_editions(raw_editions):
        try:
            pages = CLIENT.list_pages(edition, date_ymd)
        except Exception as exc:  # noqa: BLE001
            pages = []
            errors.append(f"{edition['name']}: {exc}")
        diagnostics.append({"edition": edition["slug"], "attempts": CLIENT.diagnostics()})
        groups.append(
            {
                "edition": edition,
                "count": len(pages),
                "pages": [compact_page(page, edition) for page in pages],
            }
        )
    return {
        "date": date_ymd,
        "dateApi": date_api,
        "paper": paper,
        "groups": groups,
        "errors": errors,
        "diagnostics": diagnostics,
    }


def api_stories(page_id: str) -> dict[str, Any]:
    stories = CLIENT.list_stories(page_id)
    return {
        "pageId": page_id,
        "count": len(stories),
        "diagnostics": CLIENT.diagnostics(),
        "stories": [
            {
                "storyid": item.get("storyid"),
                "orgId": item.get("OrgId"),
                "title": item.get("storyTitle"),
                "summary": item.get("Summary"),
                "content": strip_html(item.get("Content")),
                "image": normalize_image_url(item.get("LinkPicture")),
            }
            for item in stories
        ],
    }


def hindustan_page_pdf_url(page: dict[str, Any]) -> str | None:
    page_id = page.get("pageId") or page.get("PageId")
    if not page_id:
        return None
    try:
        payload = CLIENT.get_json("/downloadpageUrl", {"pageid": page_id}, bases=(CLIENT.modern_base,))
    except Exception:
        return None
    if isinstance(payload, dict):
        url = payload.get("url") or payload.get("Url") or payload.get("downloadUrl")
        if isinstance(url, str) and url.startswith("http"):
            return url
    return None


def render_hindustan_pdf_block_clip(
    pdf_page: Any,
    rect: Any,
    date_ymd: str,
    edition_slug: str,
    page_no: str,
    block_no: int,
) -> tuple[str | None, dict[str, int] | None]:
    if Image is None or fitz is None:
        return None, None
    # PDF text blocks on Hindustan pages are tightly packed; broad padding can
    # pull in the neighboring headline/image above or below the matched brief.
    pad_x = 4
    pad_top = 1
    pad_bottom = 2
    clip = fitz.Rect(rect.x0 - pad_x, rect.y0 - pad_top, rect.x1 + pad_x, rect.y1 + pad_bottom)
    clip &= pdf_page.rect
    if clip.is_empty or clip.width <= 1 or clip.height <= 1:
        return None, None
    zoom = 2.5
    pix = pdf_page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
    image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    bbox = {"left": int(clip.x0), "top": int(clip.y0), "right": int(clip.x1), "bottom": int(clip.y1)}
    filename = unique_file_stem(date_ymd, edition_slug, f"p{page_no}", f"pdfblock{block_no}", bbox, "pdftext") + ".jpg"
    target = CLIP_DIR / filename
    image.save(target, "JPEG", quality=94)
    return f"/clippings/{filename}", bbox


def scan_hindustan_page_pdf_fallback(
    page: dict[str, Any],
    date_ymd: str,
    edition: dict[str, Any],
    keywords: list[str],
) -> tuple[list[dict[str, Any]], list[str], int]:
    if fitz is None:
        return [], ["Hindustan PDF text fallback requires PyMuPDF (fitz)."], 0
    pdf_url = hindustan_page_pdf_url(page)
    if not pdf_url:
        return [], ["Hindustan story API returned no blocks and page PDF URL was unavailable."], 0
    try:
        pdf_data = CLIENT.get_bytes(pdf_url)
        doc = fitz.open(stream=pdf_data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        return [], [f"Hindustan page PDF fallback failed: {exc}"], 0
    if doc.page_count < 1:
        return [], ["Hindustan page PDF fallback returned an empty PDF."], 0

    pdf_page = doc[0]
    results: list[dict[str, Any]] = []
    seen_blocks: set[int] = set()
    blocks_seen = 0
    page_no = str(page.get("pageNo") or page.get("PageNo") or "")
    for block in pdf_page.get_text("blocks"):
        if len(block) < 6:
            continue
        x0, y0, x1, y1, block_text, block_no = block[:6]
        block_text = strip_html(str(block_text))
        if not block_text.strip():
            continue
        blocks_seen += 1
        matched = match_keywords(block_text, keywords)
        if not matched:
            continue
        relevance = assess_csjmu_relevance(block_text, matched)
        if not relevance["related"]:
            continue
        if int(block_no) in seen_blocks:
            continue
        seen_blocks.add(int(block_no))
        rect = fitz.Rect(float(x0), float(y0), float(x1), float(y1))
        local_image, bbox = render_hindustan_pdf_block_clip(pdf_page, rect, date_ymd, edition["slug"], page_no, int(block_no))
        title = first_sentence(block_text, 120) or f"Page {page_no} text block"
        results.append(
            {
                "paper": PAPERS["hindustan"],
                "edition": edition,
                "page": page,
                "storyid": f"pdf-block-{block_no}",
                "orgId": f"pdf-block-{block_no}",
                "title": title,
                "matchedKeywords": matched,
                "confidence": relevance["confidence"],
                "reason": f"{relevance['reason']} (PDF text fallback)",
                "snippet": snippet_for(block_text, matched),
                "clippingUrl": None,
                "clippingSource": "hindustan_page_pdf_text_block",
                "localImage": local_image,
                "bbox": bbox,
                "shareUrl": pdf_url,
                "text": block_text,
            }
        )
    return results, [], blocks_seen


def api_scan_page(payload: dict[str, Any]) -> dict[str, Any]:
    with _SCAN_LOCK:
        return _api_scan_page_locked(payload)


def _scan_with_capture(fn, payload: dict[str, Any], paper_slug: str) -> dict[str, Any]:
    """Run an Amar Ujala / Amrit Vichar page scan and store the page's OCR text + image."""
    date_ymd = payload.get("date") or today_ymd()
    page = payload.get("page") or {}
    bucket = _begin_page_capture()
    try:
        result = fn(payload)
    finally:
        _end_page_capture()
    try:
        if bucket.get("text") or bucket.get("image") is not None:
            search_index.store_page(ARCHIVE_DB, date_ymd, paper_slug, int(page.get("pageNo") or 0),
                                    bucket.get("text") or "", image=bucket.get("image"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("page index (%s p%s): %s", paper_slug, page.get("pageNo"), exc)
    return result


def _api_scan_page_locked(payload: dict[str, Any]) -> dict[str, Any]:
    paper = selected_paper(payload.get("paper") or "hindustan")
    if paper["slug"] == "amarujala":
        return _scan_with_capture(api_amar_ujala_scan_page, payload, "amarujala")
    if paper["slug"] == "amritvichar":
        return _scan_with_capture(api_amrit_vichar_scan_page, payload, "amritvichar")
    if paper["slug"] in ("jagran", "inext"):
        return api_jagran_scan_page(payload)
    if paper.get("platform") == "generic":
        return _scan_with_capture(api_generic_scan_page, payload, paper["slug"])
    if paper.get("platform") == "htmedia":
        return _scan_with_capture(api_generic_scan_page, payload, "ht")
    if paper["slug"] == "hindustan" and (payload.get("page") or {}).get("contentType") == "authorized_feed_item":
        results = _lh_mod.scan_live_hindustan_page(payload.get("page") or {}, clean_keywords(payload.get("keywords")), CLIP_DIR)
        for r in results:
            try:
                r["localImage"] = _feed_item_card(r, payload.get("date") or today_ymd())
            except Exception as exc:  # noqa: BLE001
                logger.warning("feed card: %s", exc)
        return {"date": payload.get("date") or today_ymd(), "paper": paper, "results": results, "errors": []}

    date_ymd = payload.get("date") or today_ymd()
    keywords = clean_keywords(payload.get("keywords"))
    page = payload.get("page") or {}
    edition_slug = payload.get("edition") or page.get("edition")
    if edition_slug not in EDITIONS:
        raise RuntimeError("Valid edition is required")
    if not page.get("pageId"):
        raise RuntimeError("Valid page is required")

    edition = EDITIONS[edition_slug]
    page_no = page.get("pageNo") or page.get("PageNo") or ""
    results: list[dict[str, Any]] = []
    rejected = 0
    errors: list[str] = []
    pdf_fallback_seen = 0

    # Fast bypass for advertisement jacket pages (Pages 1 & 2 in Kanpur edition)
    is_jacket = bool(page.get("isJacket")) or "JACKET" in str(page.get("pageId", "")).upper()
    if is_jacket:
        logger.info("Page %s is an advertisement jacket, skipping scanning.", page_no)
        return {
            "date": date_ymd,
            "page": page,
            "edition": edition,
            "paper": PAPERS["hindustan"],
            "status": "no_match",
            "summary": {
                "blocksSeen": 0,
                "storiesSeen": 0,
                "fetched": 0,
                "matches": 0,
                "rejected": 0,
                "failed": 0,
                "errors": 0,
                "fallback": None,
            },
            "results": [],
            "errors": [],
            "diagnostics": [],
        }

    stories = []
    try:
        stories = CLIENT.list_stories(str(page["pageId"]))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"Story blocks page {page_no}: {exc}")

    if not stories and not is_jacket:
        fallback_results, fallback_errors, pdf_fallback_seen = scan_hindustan_page_pdf_fallback(page, date_ymd, edition, keywords)
        results.extend(fallback_results)
        errors.extend(fallback_errors)

    # remember the whole page's text for the search index (all stories, not only matches)
    try:
        page_text_all = "\n\n".join(
            t for t in (text_from_story(st) + " " + text_from_detail(st.get("_detail") if isinstance(st.get("_detail"), dict) else None)
                        for st in stories) if t.strip())
        img_bytes = None
        img_url = normalize_image_url(page.get("mediumImage") or page.get("thumbnail") or "")
        if img_url and urlparse(img_url).hostname in SAFE_IMAGE_HOSTS:
            try:
                img_bytes = CLIENT.get_bytes(img_url)
            except Exception:
                img_bytes = None
        search_index.store_page(ARCHIVE_DB, date_ymd, "hindustan", int(page_no or 0), page_text_all,
                                image_bytes=img_bytes, edition=str(edition_slug))
    except Exception as exc:  # noqa: BLE001
        logger.warning("page index (hindustan p%s): %s", page_no, exc)

    for story in stories:
        story_text = text_from_story(story)
        detail = story.get("_detail") if isinstance(story.get("_detail"), dict) else None
        combined_text = " ".join(part for part in (story_text, text_from_detail(detail)) if part)
        matched = keyword_matches(combined_text, keywords)
        if not matched:
            continue

        analysis = analyze_csjmu_context(combined_text, matched)
        confidence = analysis.get("confidence", 0)
        is_related = RELAXED_RELEVANCE or analysis.get("status") in {"accepted", "review"} or confidence >= 50
        if not is_related:
            rejected += 1
            continue

        local_image, bbox, clipping_source = crop_story_from_page(page, story, date_ymd, edition_slug)
        clipping_url = None
        if not local_image:
            clipping_url, clipping_source = story_clipping_url(story, detail)
            if clipping_url:
                try:
                    local_image = download_clipping(
                        clipping_url,
                        date_ymd,
                        edition_slug,
                        str(page_no),
                        str(story.get("storyid") or ""),
                    )
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"Download {story.get('storyid')}: {exc}")

        if not local_image:
            # Fallback: create visual clipping card so the result always has a complete image representation
            card_image = render_story_news_card(story, detail, page, date_ymd, edition_slug, "Hindustan")
            if card_image:
                local_image = card_image
                clipping_source = "news_card"

        title = story.get("storyTitle") or first_headline(detail) or "Untitled story"
        results.append(
            {
                "paper": PAPERS["hindustan"],
                "edition": edition,
                "page": page,
                "storyid": story.get("storyid"),
                "orgId": story.get("OrgId") or story.get("storyid"),
                "title": title,
                "matchedKeywords": matched,
                "confidence": confidence,
                "reason": "; ".join(analysis.get("reasons", [])),
                "snippet": snippet_for(combined_text, matched),
                "clippingUrl": clipping_url,
                "clippingSource": clipping_source,
                "localImage": local_image,
                "bbox": bbox,
                "shareUrl": (
                    f"{EPAPER_BASE}/edition/{edition.get('next_slug') or edition_slug}?date={date_ymd}"
                    if story.get("storyid")
                    else None
                ),
                "text": strip_html(combined_text),
            }
        )

    return {
        "date": date_ymd,
        "page": page,
        "edition": edition,
        "paper": PAPERS["hindustan"],
        "status": "partial" if errors else ("detected" if results else "no_match"),
        "summary": {
            "blocksSeen": len(stories) or pdf_fallback_seen,
            "storiesSeen": len(stories) or pdf_fallback_seen,
            "fetched": len(stories) or pdf_fallback_seen,
            "matches": len(results),
            "rejected": rejected,
            "failed": len(errors),
            "errors": len(errors),
            "fallback": "pdf-text" if not stories and pdf_fallback_seen else None,
        },
        "results": results,
        "errors": errors,
        "diagnostics": CLIENT.diagnostics(),
    }


def api_scan(payload: dict[str, Any]) -> dict[str, Any]:
    date_ymd = payload.get("date") or today_ymd()
    keywords = clean_keywords(payload.get("keywords"))
    date_api = parse_date_for_api(date_ymd)
    save_images = bool(payload.get("saveImages", True))

    results: list[dict[str, Any]] = []
    pages_seen = 0
    stories_seen = 0
    rejected = 0
    errors: list[str] = []

    for edition in selected_editions(payload.get("editions")):
        try:
            pages = CLIENT.list_pages(edition, date_ymd)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{edition['name']}: {exc}")
            continue

        for page in pages:
            pages_seen += 1
            page_id = page.get("PageId")
            try:
                stories = CLIENT.list_stories(page_id)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Page {page.get('PageNo')} {edition['name']}: {exc}")
                continue

            for story in stories:
                stories_seen += 1
                story_text = text_from_story(story)
                matched = match_keywords(story_text, keywords)
                detail = None
                org_id = story.get("OrgId")
                should_fetch_detail = bool(org_id and (matched or payload.get("deepScan")))
                if should_fetch_detail:
                    try:
                        detail = CLIENT.article_detail(str(org_id))
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"Story {story.get('storyid')}: {exc}")

                combined_text = " ".join(
                    part for part in (story_text, text_from_detail(detail)) if part
                )
                matched = match_keywords(combined_text, keywords)
                if not matched:
                    continue
                relevance = assess_csjmu_relevance(combined_text, matched)
                if not relevance["related"]:
                    rejected += 1
                    continue

                clipping_url, clipping_source = story_clipping_url(story, detail)
                local_image = None
                if clipping_url and save_images:
                    try:
                        local_image = download_clipping(
                            clipping_url,
                            date_ymd,
                            str(edition["slug"]),
                            str(page.get("PageNo") or ""),
                            str(story.get("storyid") or ""),
                        )
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"Download {story.get('storyid')}: {exc}")

                results.append(
                    {
                        "edition": edition,
                        "page": compact_page(page, edition),
                        "storyid": story.get("storyid"),
                        "orgId": org_id,
                        "title": story.get("storyTitle") or (
                            detail.get("StoryContent", [{}])[0].get("Headlines", [""])[0]
                            if detail
                            else ""
                        ),
                        "matchedKeywords": matched,
                        "confidence": relevance["confidence"],
                        "reason": relevance["reason"],
                        "snippet": snippet_for(combined_text, matched),
                        "clippingUrl": clipping_url,
                        "clippingSource": clipping_source,
                        "localImage": local_image,
                        "shareUrl": (
                            f"{EPAPER_BASE}/Home/ShareArticle?OrgId={org_id}&imageview=1"
                            if org_id
                            else None
                        ),
                        "text": strip_html(combined_text),
                    }
                )

    return {
        "date": date_ymd,
        "keywords": keywords,
        "summary": {
            "pagesSeen": pages_seen,
            "storiesSeen": stories_seen,
            "matches": len(results),
            "rejected": rejected,
            "errors": len(errors),
        },
        "results": results,
        "errors": errors[:25],
        "cookies": COOKIE_STORE.info(),
    }


# --------------- Settings & Email helpers ---------------

SETTINGS_FILE = ROOT / "settings.json"


DEFAULT_BRANDING = {
    "app_name": "Nitya Soochna",
    "app_name_hi": "नित्य सूचना",
    "organisation": "Central Library, CSJM University, Kanpur",
    "university": "Chhatrapati Shahu Ji Maharaj University, Kanpur",
    "report_title": "Daily Media Report",
    "sender_name": "Nitya Soochna - Central Library, CSJMU",
}


def app_title(brand: dict[str, str] | None = None) -> str:
    """'नित्य सूचना · Nitya Soochna' (whatever is configured)."""
    brand = brand or DEFAULT_BRANDING
    hi = str(brand.get("app_name_hi") or "").strip()
    en = str(brand.get("app_name") or "").strip()
    return " · ".join(x for x in (hi, en) if x) or "Nitya Soochna"


def hash_password(password: str, salt: str | None = None) -> str:
    """Return 'pbkdf2$<salt>$<hex>' for the given password."""
    salt = salt or hashlib.sha256(os.urandom(16)).hexdigest()[:16]
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    if not password or not stored:
        return False
    if stored.startswith("pbkdf2$"):
        try:
            _, salt, _ = stored.split("$", 2)
        except ValueError:
            return False
        return hash_password(password, salt) == stored
    # Legacy plain-text value (older settings files): compare directly.
    return password == stored


def admin_password_is_set() -> bool:
    return bool(load_settings().get("admin_password"))


def check_admin_password(password: str) -> bool:
    settings = load_settings()
    stored = str(settings.get("admin_password") or "")
    if not stored:
        return False
    ok = verify_password(str(password or ""), stored)
    if ok and not stored.startswith("pbkdf2$"):
        # Upgrade legacy plain-text password to a hash on first successful use.
        settings["admin_password"] = hash_password(str(password))
        save_settings(settings)
    return ok


def load_settings() -> dict:
    """Load settings from settings.json (with .env as a fallback for SMTP values only)."""
    env_vars = load_env_file()
    settings: dict[str, Any] = {
        "email_recipients": [r.strip() for r in env_vars.get("EMAIL_RECIPIENTS", "").split(",") if r.strip()],
        "whatsapp_recipients": [w.strip() for w in env_vars.get("WHATSAPP_RECIPIENTS", "").split(",") if w.strip()],
        "smtp_server": env_vars.get("SMTP_SERVER", "smtp.gmail.com"),
        "smtp_port": int(env_vars.get("SMTP_PORT", 587) or 587),
        "smtp_user": env_vars.get("SMTP_USER", ""),
        "smtp_pass": env_vars.get("SMTP_PASS", ""),
        "whatsapp_provider": "none",
        "schedule_time": env_vars.get("SCHEDULE_TIME", "06:30"),
        "scan_editions": "all",
        "pages_keep_days": 365,
        "admin_password": "",
        "branding": dict(DEFAULT_BRANDING),
        "keywords": merged_keyword_groups(None),
    }
    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
                if isinstance(saved, dict):
                    branding = dict(DEFAULT_BRANDING)
                    if isinstance(saved.get("branding"), dict):
                        branding.update({k: str(v) for k, v in saved["branding"].items() if str(v).strip()})
                    keywords = merged_keyword_groups(saved.get("keywords"))
                    settings.update(saved)
                    settings["branding"] = branding
                    settings["keywords"] = keywords
        except Exception:
            pass
    return settings


def save_settings(data: dict) -> None:
    """Persist settings to settings.json (atomic write)."""
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, SETTINGS_FILE)
    try:
        apply_keyword_settings(data.get("keywords"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Keyword reload failed: %s", exc)
    try:
        apply_newspaper_settings()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Newspaper settings reload failed: %s", exc)


def branding() -> dict[str, str]:
    return load_settings().get("branding", dict(DEFAULT_BRANDING))


# ---------------------------------------------------------------------------
# Newspapers & access (see newspapers.py): editions, access modes, subscriptions
# ---------------------------------------------------------------------------
def newspaper_config() -> dict:
    return NP.load(load_settings())


def _login_required_but_missing(p: dict) -> bool:
    return p.get("access") == "login" and not NP.cookie_header_for(p, NP.home_url(p) or p.get("pattern", ""))


def _au_cookie() -> str:
    """Amar Ujala is a subscription e-paper: send the institution's own login cookies (never anonymous when a login is configured)."""
    p = newspaper_config()["papers"]["amarujala"]
    return NP.cookie_header_for(p, _au_mod.BASE_URL) if p.get("access") in ("login", "browser") else ""


def apply_newspaper_settings() -> None:
    """Push the configured editions into the scrapers (called at start-up and whenever settings are saved)."""
    global PAPERS_TO_SCAN
    cfg = newspaper_config()
    ps = cfg["papers"]
    for slug, p in ps.items():
        if slug in PAPERS:
            PAPERS[slug]["editionName"] = p.get("edition_name") or PAPERS[slug]["editionName"]
            PAPERS[slug]["name"] = p.get("name") or PAPERS[slug]["name"]
    for slug in ("jagran", "inext"):
        p = ps.get(slug, {})
        site = JAGRAN_SITES[slug]
        site["code"] = str(p.get("edition_code") or site.get("code", "64"))
        site["city"] = (p.get("edition_slug") or site.get("city", "kanpur")).lower()
        site["edition"] = {"slug": site["city"], "name": f"{PAPERS[slug]['name']} {p.get('edition_name') or 'Kanpur'}", "display": p.get("edition_name") or "Kanpur"}
    h = ps.get("hindustan", {})
    EDITIONS.clear()
    first = {"id": int(h.get("edition_id") or 21), "name": h.get("edition_name") or "Kanpur", "display": h.get("edition_name") or "Kanpur",
             "slug": (h.get("edition_slug") or "kanpur").lower(), "next_slug": (h.get("edition_slug") or "kanpur").lower(),
             "primaryEditionCode": h.get("edition_code") or "KNP_NGR"}
    EDITIONS[first["slug"]] = first
    if h.get("edition2_id") and h.get("edition2_slug"):
        EDITIONS[h["edition2_slug"].lower()] = {"id": int(h["edition2_id"]), "name": h.get("edition2_name") or h["edition2_slug"], "display": h.get("edition2_name") or h["edition2_slug"],
                                                "slug": h["edition2_slug"].lower(), "next_slug": h["edition2_slug"].lower(), "primaryEditionCode": h.get("edition2_code") or ""}
    a = ps.get("amarujala", {})
    _au_mod.configure(a.get("edition_slug"), a.get("edition_name"))
    v = ps.get("amritvichar", {})
    _av_mod.configure(v.get("category_id"), v.get("edition_slug"), v.get("edition_name"))
    ht = ps.get("ht")
    if not (ht and ht.get("enabled")):
        PAPERS.pop("ht", None)
    if ht and ht.get("enabled"):
        PAPERS["ht"] = {"slug": "ht", "name": ht.get("name") or "Hindustan Times", "editionName": ht.get("edition_name") or "Lucknow City", "platform": "htmedia"}
        PAPER_THEMES.setdefault("ht", {"name": "Hindustan Times", "badge_bg": "#1F3A5F", "badge_fg": "#FFFFFF", "symbol": "HINDUSTAN TIMES", "tag": ht.get("edition_name") or ""})
        HT_CLIENT.base = (ht.get("base") or "https://epaper.hindustantimes.com").rstrip("/")
    # custom (generic) newspapers added on the Newspapers page
    for slug in [k for k in PAPERS if PAPERS[k].get("platform") == "generic" and k not in ps]:
        PAPERS.pop(slug, None); PAPER_THEMES.pop(slug, None)
    for slug in NP.custom_papers(cfg):
        p = ps[slug]
        try:  # browser-session cookies for a custom paper's site
            host = urlparse(p.get("pattern") or "").hostname or ""
            root = ".".join(host.split(".")[-2:]) if host.count(".") >= 1 else host
            if root and root not in TARGET_COOKIE_HOSTS:
                TARGET_COOKIE_HOSTS.append(root)
                COOKIE_STORE.loaded = False
        except Exception:  # noqa: BLE001
            pass
        PAPERS[slug] = {"slug": slug, "name": p["name"], "editionName": p.get("edition_name") or "Main", "platform": "generic"}
        PAPER_THEMES.setdefault(slug, {"name": p["name"], "badge_bg": "#0B2545", "badge_fg": "#FFFFFF", "symbol": p["name"].upper()[:18], "tag": p.get("edition_name") or ""})
    PAPERS_TO_SCAN = NP.enabled_papers(cfg)
    logger.info("Newspapers configured: %s", ", ".join(f"{n} ({ps[s].get('edition_name')}, {ps[s].get('access')})" for n, s in PAPERS_TO_SCAN))


def _hindustan_feed_pages(date_ymd: str, p: dict) -> list[dict[str, Any]]:
    urls = [u.strip() for u in re.split(r"[\n;,]+", p.get("feeds", "")) if u.strip()]
    return _lh_mod.live_hindustan_list_pages(date_ymd, urls)


def _feed_item_card(r: dict[str, Any], date_ymd: str) -> str:
    """A feed item has no page image: draw a clean text card (headline, summary, source link) so it appears in the PDF."""
    import textwrap
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    name = sanitize_filename(f"hindustan_feed_{date_ymd}_{r.get('storyid') or secrets.token_hex(3)}") + ".png"
    W, pad = 1100, 40
    title_lines = textwrap.wrap(str(r.get("title") or ""), 42) or [""]
    body_lines = textwrap.wrap(str(r.get("snippet") or r.get("text") or ""), 70)[:14]
    H = pad * 2 + 50 * len(title_lines) + 34 * len(body_lines) + 140
    img = Image.new("RGB", (W, H), "#FFFFFF"); d = ImageDraw.Draw(img)
    d.rectangle([(0, 0), (W, 14)], fill="#0A2540")
    y = pad
    for ln in title_lines:
        draw_text(d, (pad, y), ln, font=load_pdf_font(34, bold=True), fill="#0A2540"); y += 50
    y += 10
    for ln in body_lines:
        draw_text(d, (pad, y), ln, font=load_pdf_font(24), fill="#1E293B"); y += 34
    y += 20
    draw_text(d, (pad, y), "Source: Hindustan (livehindustan.com) - headline and summary from the publisher's public feed.", font=load_pdf_font(18), fill="#475569"); y += 30
    draw_text(d, (pad, y), f"Read the full article: {r.get('sourceUrl') or ''}"[:120], font=load_pdf_font(18), fill="#0B4F9C")
    img.save(CLIP_DIR / name, "PNG")
    return f"/clippings/{name}"


def api_generic_scan_page(payload: dict[str, Any]) -> dict[str, Any]:
    """Scan one page of a custom newspaper: full-page OCR screen -> layout model clippings -> whole-page fallback."""
    paper = selected_paper(payload.get("paper"))
    slug = paper["slug"]
    gp = newspaper_config()["papers"].get(slug, {})
    date_ymd = payload.get("date") or today_ymd()
    keywords = clean_keywords(payload.get("keywords"))
    page = payload.get("page") or {}
    page_no = int(page.get("pageNo") or 0)
    errors: list[str] = []
    site_paper = {"name": paper["name"], "slug": slug}
    site_edition = {"name": gp.get("edition_name") or "Main", "slug": gp.get("edition_slug") or "main"}
    try:
        if paper.get("platform") == "htmedia":
            url = page_image_url(page) or page.get("mediumImage") or page.get("thumbnail")
            if not url:
                raise RuntimeError("no page image address in the page record")
            if url.startswith("/"):
                url = HT_CLIENT.base + url
            img = Image.open(io.BytesIO(HT_CLIENT.get_bytes(url, ajax=False))).convert("RGB")
            site_edition = _ht_edition(newspaper_config()["papers"].get("ht", {}))
        else:
            img = _gp_mod.fetch_page_image(page, NP.cookie_header_for(gp, page.get("imageUrl") or ""))
    except Exception as exc:  # noqa: BLE001
        return {"date": date_ymd, "paper": paper, "results": [], "errors": [f"{paper['name']} p{page_no}: {exc}"]}
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=85)
    text = jagran_ocr_image_bytes(buf.getvalue())
    matched = keyword_matches(text, keywords)
    if not matched:
        scan_logger.info("%s %s p%s: no keywords", slug, date_ymd, page_no)
        return {"date": date_ymd, "paper": paper, "results": [], "errors": errors}
    results: list[dict[str, Any]] = []
    try:
        results = layout_model_clippings(img, keywords, slug, site_paper, site_edition, page, date_ymd, page_no)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"layout model: {exc}")
    if not results:
        try:
            results = anchor_crop_clippings(img, keywords, slug, site_paper, site_edition, page, date_ymd, page_no)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"anchor crop: {exc}")
    if not results:
        ctx = analyze_csjmu_context(text, matched)
        if RELAXED_RELEVANCE or ctx.get("status") != "rejected":
            CLIP_DIR.mkdir(parents=True, exist_ok=True)
            filename = unique_file_stem(slug, date_ymd, f"p{page_no}", "fullpage", "page") + ".jpg"
            save_img = img if img.width <= 2000 else img.resize((2000, int(img.height * 2000 / img.width)))
            save_img.save(CLIP_DIR / filename, "JPEG", quality=85)
            results.append({"paper": site_paper, "edition": site_edition, "page": page, "storyid": f"{slug}-{page_no}-page", "orgId": f"{slug}-{page_no}-page",
                            "title": f"{paper['name']} page {page_no} (whole page)", "matchedKeywords": matched, "confidence": f"{ctx.get('confidence', 60)}%",
                            "reason": "page-level clipping: " + "; ".join(ctx.get("reasons", []))[:160], "snippet": text[:250], "clippingUrl": None,
                            "clippingSource": "page_level", "localImage": f"/clippings/{filename}", "bbox": None, "shareUrl": page.get("pageUrl"), "text": strip_html(text)})
    return {"date": date_ymd, "paper": paper, "results": results, "errors": errors}


def _ht_edition(hp: dict) -> dict[str, Any]:
    slug = (hp.get("edition_slug") or "lucknow-city").lower()
    name = hp.get("edition_name") or slug.replace("-", " ").title()
    return {"slug": slug, "next_slug": slug, "name": f"Hindustan Times {name}", "display": name, "id": 0, "primaryEditionCode": ""}


class _HTFullPaperAdapter:
    """Lets _full_paper_from_scraper build the complete HT issue from the page records."""
    BASE_URL = "https://epaper.hindustantimes.com"

    @staticmethod
    def fetch_binary(url: str, cookie_header: str = "") -> bytes:
        if url.startswith("/"):
            url = HT_CLIENT.base + url
        return HT_CLIENT.get_bytes(url, ajax=False)


def _probe_paper(p: dict) -> tuple[bool, str]:
    """Used by the Test button: can we list today's (or yesterday's) pages with the configured access?"""
    slug = p["slug"]
    for d in (today_ymd(), (dt.date.today() - dt.timedelta(days=1)).isoformat()):
        if slug == "hindustan" and p.get("access") == "feed":
            n = len(_hindustan_feed_pages(d, p))
        elif p.get("platform") == "generic":
            try:
                n = len(_gp_mod.list_pages(p, d, NP.cookie_header_for(p, p.get("pattern", ""))))
            except ValueError as exc:
                return False, str(exc)
        else:
            resp = api_pages(d, "all", paper_slug=slug)
            n = sum(len(g.get("pages") or []) for g in resp.get("groups") or [])
            if resp.get("errors") and not n:
                return False, "; ".join(resp["errors"])[:300]
        if n >= _gp_mod.MAX_PAGES:
            return False, f"{n} pages counted - the site returns the same thing for every page number, so the pattern is not a real page address. Copy the address of page 2 from the browser and replace only the date and the page number."
        if n:
            return True, f"{n} page(s)/item(s) found for {d}"
    return False, "No pages found for today or yesterday - check the edition fields and access settings"


def _probe_thumbnail(p: dict) -> str | None:
    """Small preview of page 1 for the Test button (custom papers)."""
    if p.get("platform") not in ("generic", "htmedia"):
        return None
    for d in (today_ymd(), (dt.date.today() - dt.timedelta(days=1)).isoformat()):
        if p.get("platform") == "htmedia":
            raw = HT_CLIENT.list_pages(_ht_edition(p), d)
            pages = [compact_page(pg, _ht_edition(p)) for pg in raw[:1]]
        else:
            pages = _gp_mod.list_pages(p, d, NP.cookie_header_for(p, p.get("pattern", "")), max_pages=1)
        if pages:
            try:
                if p.get("platform") == "htmedia":
                    url = page_image_url(pages[0]) or ""
                    img = Image.open(io.BytesIO(_HTFullPaperAdapter.fetch_binary(url))).convert("RGB")
                else:
                    img = _gp_mod.fetch_page_image(pages[0], NP.cookie_header_for(p, pages[0].get("imageUrl") or ""))
                img.thumbnail((440, 600)); CLIP_DIR.mkdir(parents=True, exist_ok=True)
                name = f"preview_{p['slug']}.jpg"; img.save(CLIP_DIR / name, "JPEG", quality=80)
                return f"/clippings/{name}"
            except Exception as exc:  # noqa: BLE001
                logger.info("preview failed: %s", exc)
    return None


def send_email_with_pdf(
    pdf_path: str | None,
    date_ymd: str,
    recipients_override: list[str] | str | None = None,
    paper: str = "all",
    count: int = 0,
    stats: dict[str, int] | None = None,
    headlines: list[dict[str, Any]] | None = None,
) -> dict:
    """Send the consolidated PDF to configured or specified email recipients."""
    settings = load_settings()

    if recipients_override:
        if isinstance(recipients_override, str):
            recipients = [e.strip() for e in recipients_override.replace(";", ",").split(",") if e.strip()]
        else:
            recipients = [e.strip() for e in recipients_override if isinstance(e, str) and e.strip()]
    else:
        recipients = [e.strip() for e in settings.get("email_recipients", []) if e.strip()]

    smtp_user = str(settings.get("smtp_user", "")).strip()
    smtp_pass = str(settings.get("smtp_pass", "")).strip()
    brand = settings.get("branding", DEFAULT_BRANDING)
    smtp_server = settings.get("smtp_server", "smtp.gmail.com").strip()
    smtp_port = int(settings.get("smtp_port", 587))

    if not recipients:
        return {"ok": False, "error": "No email recipients configured. Please specify a receiver email."}
    if not smtp_user or not smtp_pass:
        return {"ok": False, "error": "SMTP credentials not configured. Please set email & app password in Admin Portal."}

    pdf_bytes = None
    filename = f"Nitya_Soochna_{date_ymd}.pdf"
    if pdf_path:
        resolved = clipping_path_from_url(pdf_path)
        if resolved and resolved.exists():
            with open(resolved, "rb") as fh:
                pdf_bytes = fh.read()

    try:
        # Clean SMTP credentials
        smtp_user_clean = smtp_user.strip()
        smtp_pass_clean = smtp_pass.replace(" ", "").strip()

        msg = MIMEMultipart("mixed")
        msg["From"] = formataddr((str(Header(brand.get("sender_name", "Central Library, CSJMU"), "utf-8")), smtp_user_clean))
        msg["To"] = ", ".join(recipients)
        msg["Subject"] = Header(f"{app_title(brand)} | {brand.get('report_title', 'Daily Media Report')} - {date_ymd} ({count} clippings)", "utf-8")

        # Build newspaper badges HTML
        badges_html = ""
        if stats:
            badge_colors = {
                "Dainik Jagran": ("#dc2626", "#fee2e2"),
                "Hindustan": ("#0284c7", "#e0f2fe"),
                "Amar Ujala": ("#ea580c", "#ffedd5"),
                "Amrit Vichar": ("#16a34a", "#dcfce7"),
                "Inext": ("#0f766e", "#ccfbf1"),
            }
            for p_name, p_count in stats.items():
                fg, bg = badge_colors.get(p_name, ("#0a2540", "#f8fafc"))
                badges_html += f'<span style="display:inline-block; padding:5px 12px; margin:4px 6px 4px 0; background:{bg}; color:{fg}; border:1px solid {fg}40; border-radius:6px; font-size:12px; font-weight:700;">{p_name}: {p_count}</span>'
        else:
            badges_html = """
                <span class="badge">Dainik Jagran</span>
                <span class="badge">Hindustan</span>
                <span class="badge">Amar Ujala</span>
                <span class="badge">Amrit Vichar</span>
            """

        # Build annotated headlines HTML
        headlines_html = ""
        if headlines:
            headlines_items = ""
            for idx, h in enumerate(headlines[:8], start=1):
                h_title = html.escape(str(h.get("title") or "University News Item"))
                h_paper = html.escape(str(h.get("paper") or "Kanpur Edition"))
                h_page = h.get("page")
                page_str = f" • Page {h_page}" if h_page else ""
                headlines_items += f"""
                <li style="margin-bottom: 10px; line-height: 1.5;">
                  <strong style="color:#0a2540;">{idx}.</strong> {h_title}
                  <div style="font-size:12px; color:#64748b; margin-top:2px;">
                    <span style="font-weight:600; color:#b89628;">[{h_paper}{page_str}]</span>
                  </div>
                </li>
                """
            
            more_count = max(0, count - len(headlines[:8]))
            more_str = f'<p style="font-size:12px; color:#64748b; margin:10px 0 0 0; font-style:italic;">...and {more_count} more verified articles in the attached PDF report.</p>' if more_count > 0 else ""

            headlines_html = f"""
            <div style="margin:20px 0 16px 0; background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:16px 18px;">
              <div style="font-size:13px; font-weight:700; color:#0a2540; text-transform:uppercase; letter-spacing:0.5px; margin-bottom:12px;">
                📰 Key Extracted Coverage Annotations:
              </div>
              <ul style="margin:0; padding-left:18px; font-size:13px; color:#334155;">
                {headlines_items}
              </ul>
              {more_str}
            </div>
            """

        body_html = f"""
        <!DOCTYPE html>
        <html>
        <head>
          <meta charset="utf-8">
          <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f1f5f9; margin: 0; padding: 24px; color: #1e293b; }}
            .container {{ max-width: 620px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1); border: 1px solid #e2e8f0; }}
            .header {{ background: #0a2540; color: #ffffff; padding: 24px 28px; border-bottom: 4px solid #d4af37; }}
            .header h1 {{ margin: 0; font-size: 20px; font-weight: 700; letter-spacing: 0.5px; color: #ffffff; }}
            .header p {{ margin: 4px 0 0 0; font-size: 13px; color: #94a3b8; }}
            .body {{ padding: 24px 28px; }}
            .badge {{ display: inline-block; padding: 4px 10px; background-color: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; font-weight: 600; color: #0a2540; margin-right: 6px; }}
            .highlight-card {{ background: #f8fafc; border-left: 4px solid #0a2540; padding: 16px 18px; margin: 18px 0; border-radius: 4px; }}
            .footer {{ background: #f8fafc; padding: 18px 28px; text-align: center; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; }}
            .footer strong {{ color: #0a2540; }}
          </style>
        </head>
        <body>
          <div class="container">
            <div class="header">
              <h1>{html.escape(app_title(brand))}</h1>
              <p>{html.escape(brand.get('report_title', 'Daily Media Report'))} • {html.escape(brand.get('university', DEFAULT_BRANDING['university']))}</p>
            </div>
            <div class="body">
              <p style="font-size: 14px; line-height: 1.6; color: #334155;">Respected Sir/Madam,</p>
              <p style="font-size: 14px; line-height: 1.6; color: #334155;">
                Please find attached the consolidated PDF of news clippings about the University published on <strong>{date_ymd}</strong> ({count} clipping{'s' if count != 1 else ''}).
              </p>
              <div class="highlight-card">
                <div style="font-size: 13px; font-weight: 700; margin-bottom: 8px; color: #0a2540;">MONITORED NEWSPAPERS (Kanpur Editions):</div>
                {badges_html}
              </div>
              {headlines_html}
              <p style="font-size: 13px; color: #64748b; line-height: 1.5;">
                Each clipping in the attached PDF shows the newspaper, publication date and page number.
              </p>
            </div>
            <div class="footer">
              Prepared by <strong>{html.escape(brand.get('organisation', DEFAULT_BRANDING['organisation']))}</strong>
            </div>
          </div>
        </body>
        </html>
        """

        body_plain = (
            f"{app_title(brand)} - {brand.get('report_title', 'Daily Media Report')}\n"
            f"Date: {date_ymd}\n\n"
            f"Please find attached the consolidated news clippings about the University "
            f"from Dainik Jagran, Hindustan, Amar Ujala, Amrit Vichar and Inext (Kanpur editions).\n\n"
            f"-- {brand.get('organisation', DEFAULT_BRANDING['organisation'])}"
        )

        msg_body = MIMEMultipart("alternative")
        msg_body.attach(MIMEText(body_plain, "plain", "utf-8"))
        msg_body.attach(MIMEText(body_html, "html", "utf-8"))
        msg.attach(msg_body)

        if pdf_bytes:
            part = MIMEApplication(pdf_bytes, Name=filename)
            part["Content-Disposition"] = f'attachment; filename="{filename}"'
            msg.attach(part)

        # Connect using SSL (port 465) or STARTTLS (port 587) with generous 180s timeout and graceful fallback
        sent = False
        last_err = None

        def try_send_starttls(host: str, port: int) -> bool:
            srv = smtplib.SMTP(host, port, timeout=180)
            try:
                srv.ehlo()
                srv.starttls()
                srv.ehlo()
                srv.login(smtp_user_clean, smtp_pass_clean)
                srv.send_message(msg)
                return True
            finally:
                try:
                    srv.quit()
                except Exception:
                    pass

        def try_send_ssl(host: str, port: int) -> bool:
            srv = smtplib.SMTP_SSL(host, port, timeout=180)
            try:
                srv.login(smtp_user_clean, smtp_pass_clean)
                srv.send_message(msg)
                return True
            finally:
                try:
                    srv.quit()
                except Exception:
                    pass

        if smtp_port == 465:
            try:
                sent = try_send_ssl(smtp_server, 465)
            except Exception as e:
                last_err = e
                # Fallback to STARTTLS on 587
                try:
                    sent = try_send_starttls(smtp_server, 587)
                except Exception as fallback_e:
                    last_err = fallback_e
        else:
            try:
                sent = try_send_starttls(smtp_server, smtp_port)
            except Exception as e:
                last_err = e
                # Fallback to SSL on 465 if STARTTLS on 587 dropped or timed out
                try:
                    sent = try_send_ssl("smtp.gmail.com" if "gmail" in smtp_server else smtp_server, 465)
                except Exception as fallback_e:
                    last_err = fallback_e

        if not sent and last_err:
            raise last_err

        return {"ok": True, "sent_to": recipients, "pdf_attached": pdf_bytes is not None}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


class AppHandler(SimpleHTTPRequestHandler):
    server_version = "HindustanCSJMUClipper/1.0"

    def translate_path(self, path: str) -> str:
        parsed = urlparse(path)
        route = unquote(parsed.path)
        if route.startswith("/static/"):
            return str(STATIC_DIR / route.removeprefix("/static/"))
        if route.startswith("/clippings/"):
            return str(CLIP_DIR / route.removeprefix("/clippings/"))
        if route.startswith("/pages/"):
            return str(search_index.PAGES_DIR / route.removeprefix("/pages/"))
        if route == "/":
            return str(STATIC_DIR / "index.html")
        return str(STATIC_DIR / route.lstrip("/"))

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path
        query = parse_qs(parsed.query)

        try:
            if route == "/admin/newspapers":
                cfg = newspaper_config()
                if not NP.page_token_ok(self.headers.get("Cookie", "")):
                    self.send_page(NP.render_admin_page(cfg, login_required=True)); return
                self.send_page(NP.render_admin_page(cfg, message=query.get("msg", [""])[0]))
            elif route == "/api/newspapers/status":
                self.send_json({"papers": NP.status_summary(newspaper_config()), "institution": newspaper_config()["institution"]})
            elif route == "/api/config":
                self.send_json(
                    {
                        "today": today_ymd(),
                        "papers": PAPERS,
                        "editions": EDITIONS,
                        "keywords": list(DEFAULT_KEYWORDS),
                        "branding": branding(),
                        "cookies": COOKIE_STORE.info(),
                        "backend": {
                            "appRoot": str(ROOT),
                            "clippingsDir": str(CLIP_DIR),
                        },
                    }
                )
            elif route == "/api/pages":
                date_ymd = query.get("date", [today_ymd()])[0]
                editions = query.get("editions", ["all"])[0]
                paper = query.get("paper", ["hindustan"])[0]
                self.send_json(api_pages(date_ymd, editions, paper))
            elif route == "/api/stories":
                page_id = query.get("pageId", [""])[0]
                if not page_id:
                    self.send_error_json(HTTPStatus.BAD_REQUEST, "pageId is required")
                else:
                    self.send_json(api_stories(page_id))
            elif route == "/api/epaper-link":
                # Resolve today's live e-paper address for a newspaper (Amrit Vichar's changes daily: /view/<id>/...)
                date_ymd = query.get("date", [today_ymd()])[0]
                paper = selected_paper(query.get("paper", ["amritvichar"])[0])
                try:
                    if paper["slug"] == "amritvichar":
                        url = _av_mod.discover_issue_url(date_ymd)
                    elif paper["slug"] in ("jagran", "inext"):
                        site = jagran_site(paper["slug"])
                        url = jagran_page_url(jagran_date_for_api(date_ymd, site), 1, site)
                    elif paper["slug"] == "amarujala":
                        url = f"{_au_mod.BASE_URL}/{_au_mod.CITY_CODE}/{_au_mod.SECTION}/{_au_mod.date_to_slug(date_ymd)}/01.html?format=img&ed_code={_au_mod.CITY_CODE}"
                    elif paper.get("platform") == "generic":
                        gp = newspaper_config()["papers"].get(paper["slug"], {})
                        url = _gp_mod.expand(gp.get("pattern", ""), date_ymd, 1, gp.get("edition_slug") or "")
                    elif paper.get("platform") == "htmedia":
                        url = f"{HT_CLIENT.base}/edition/{_ht_edition(newspaper_config()['papers'].get('ht', {}))['slug']}?date={date_ymd}"
                    else:
                        ed = next(iter(EDITIONS.values()), {}).get("slug", "kanpur")
                        url = f"https://epaper.livehindustan.com/edition/{ed}?date={date_ymd}"
                except Exception as exc:  # noqa: BLE001
                    self.send_error_json(HTTPStatus.BAD_GATEWAY, f"Could not resolve e-paper link: {exc}")
                    return
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", url)
                self.end_headers()
            elif route == "/api/full-paper":
                date_ymd = query.get("date", [today_ymd()])[0]
                paper = selected_paper(query.get("paper", ["hindustan"])[0])
                url = None
                live_error = ""
                if date_ymd != today_ymd():
                    # The newspaper websites only serve today's edition at these addresses (a past date either
                    # fails or silently returns a different edition), so past dates come from the stored pages.
                    url = build_full_paper_from_archive(date_ymd, paper["slug"])
                    if not url:
                        self.send_html_message(HTTPStatus.NOT_FOUND, "Full newspaper not available for " + date_ymd,
                            f"The e-paper websites provide only today's edition online. For earlier dates the complete "
                            f"<b>{paper.get('name', paper['slug'])}</b> is built from the pages stored during that day's morning scan, "
                            f"and no stored pages exist for {date_ymd} (the scan did not run, had no internet, or this was before "
                            f"version 2.1). Use the <b>Archive</b> tab → <i>Full paper</i> for dates that were scanned.")
                        return
                else:
                    try:
                        if paper["slug"] in ("jagran", "inext"):
                            url = generate_jagran_full_paper_pdf(date_ymd, paper["slug"])
                        elif paper["slug"] == "amarujala":
                            url = generate_amar_ujala_full_paper_pdf(date_ymd)
                        elif paper["slug"] == "amritvichar":
                            url = generate_amrit_vichar_full_paper_pdf(date_ymd)
                        elif paper.get("platform") == "htmedia":
                            hp = newspaper_config()["papers"].get("ht", {})
                            url = _full_paper_from_scraper(_HTFullPaperAdapter, lambda d: [dict(compact_page(pg, _ht_edition(hp)), imageUrl=page_image_url(compact_page(pg, _ht_edition(hp)))) for pg in HT_CLIENT.list_pages(_ht_edition(hp), d)],
                                                           "Hindustan Times", f"ht_full_{date_ymd}", date_ymd)
                        elif paper.get("platform") == "generic":
                            gp = newspaper_config()["papers"].get(paper["slug"], {})
                            _gp_mod.DEFAULT_COOKIE = NP.cookie_header_for(gp, gp.get("pattern", ""))
                            url = _full_paper_from_scraper(_gp_mod, lambda d: _gp_mod.list_pages(gp, d, _gp_mod.DEFAULT_COOKIE), paper["name"],
                                                           f"{paper['slug']}_full_{date_ymd}", date_ymd)
                        else:
                            edition_slug = query.get("edition", ["kanpur"])[0]
                            edition = EDITIONS.get(edition_slug) or next(iter(EDITIONS.values()), None)
                            if not edition:
                                self.send_error_json(HTTPStatus.BAD_REQUEST, "Unsupported edition")
                                return
                            url = generate_full_paper_pdf(date_ymd, edition)
                    except Exception as exc:  # noqa: BLE001
                        live_error = str(exc)
                        url = build_full_paper_from_archive(date_ymd, paper["slug"])
                    if not url:
                        self.send_html_message(HTTPStatus.BAD_GATEWAY, "Could not download today's full newspaper",
                            f"<b>{paper.get('name', paper['slug'])}</b> could not be fetched from its website just now, and no pages "
                            f"from today's scan are stored yet. Try again in a few minutes, or run today's scan first.<br><br>"
                            f"<small style='color:#777'>Details: {html.escape(live_error[:400])}</small>")
                        return
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", url)
                self.end_headers()
            elif route == "/api/proxy-image":
                self.proxy_image(query.get("url", [""])[0])
            elif route == "/api/reports/history":
                limit = int(query.get("limit", ["60"])[0])
                self.send_json(get_report_history(limit))
            elif route == "/api/reports/download":
                date_ymd = query.get("date", [""])[0]
                req_filename = query.get("filename", [""])[0]
                if not date_ymd and not req_filename:
                    self.send_error_json(HTTPStatus.BAD_REQUEST, "date or filename is required")
                    return
                
                pdf_filename = req_filename
                if not pdf_filename:
                    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
                        conn.row_factory = sqlite3.Row
                        row = conn.execute("SELECT pdf_filename FROM reports WHERE report_date = ? ORDER BY id DESC LIMIT 1", (date_ymd,)).fetchone()
                    
                    if not row:
                        self.send_error_json(HTTPStatus.NOT_FOUND, "Report not found")
                        return
                    pdf_filename = row["pdf_filename"]
                reports_dir = ROOT / "reports"
                clippings_dir = ROOT / "clippings"
                
                pdf_path = reports_dir / pdf_filename
                if not pdf_path.exists():
                    pdf_path = clippings_dir / pdf_filename
                    
                if not pdf_path.exists():
                    self.send_error_json(HTTPStatus.NOT_FOUND, "Report PDF file missing")
                    return
                
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'attachment; filename="{pdf_filename}"')
                self.send_header("Content-Length", str(pdf_path.stat().st_size))
                self.end_headers()
                with open(pdf_path, "rb") as f:
                    self.wfile.write(f.read())
            elif route == "/api/settings":
                settings = load_settings()
                safe = {k: v for k, v in settings.items() if k != "admin_password"}
                safe["smtp_pass"] = "••••••••" if settings.get("smtp_pass") else ""
                safe["admin_password_set"] = bool(settings.get("admin_password"))
                self.send_json(safe)
            elif route == "/api/keywords":
                self.send_json({"keywords": load_settings().get("keywords"), "defaults": DEFAULT_KEYWORD_GROUPS,
                                "active_triggers": list(DEFAULT_KEYWORDS)})
            elif route == "/api/branding":
                self.send_json(branding())
            elif route == "/api/scheduler/status":
                self.send_json(scheduler_status())
            elif route == "/api/search":
                q = query.get("q", [""])[0]
                res = search_index.search(ARCHIVE_DB, q, query.get("from", [None])[0], query.get("to", [None])[0],
                                          query.get("paper", ["all"])[0], int(query.get("limit", ["200"])[0]))
                self.send_json(res)
            elif route == "/api/search/coverage":
                self.send_json(search_index.coverage(ARCHIVE_DB))
            elif route == "/api/archive/days":
                self.send_json(search_index.dates_with_pages(ARCHIVE_DB, int(query.get("limit", ["120"])[0])))
            elif route == "/api/archive/pages":
                self.send_json(search_index.pages_for(ARCHIVE_DB, query.get("date", [today_ymd()])[0], query.get("paper", ["all"])[0]))
            elif route == "/api/archive/full-paper":
                date_ymd = query.get("date", [today_ymd()])[0]
                paper_slug = query.get("paper", ["jagran"])[0]
                url = build_full_paper_from_archive(date_ymd, paper_slug)
                if not url:
                    self.send_error_json(HTTPStatus.NOT_FOUND, "No stored pages for that date and newspaper")
                    return
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", url)
                self.end_headers()
            elif route.startswith("/api/"):
                self.send_error_json(HTTPStatus.NOT_FOUND, "Unknown API route")
            else:
                super().do_GET()
        except Exception as exc:  # noqa: BLE001
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            if parsed.path in ("/admin/newspapers", "/admin/newspapers/test", "/admin/newspapers/add"):
                self.handle_newspapers_form(parsed.path); return
            if parsed.path == "/api/scan-page":
                payload = self.read_json_body()
                self.send_json(api_scan_page(payload))
            elif parsed.path == "/api/scan":
                payload = self.read_json_body()
                self.send_json(api_scan(payload))
            elif parsed.path == "/api/export-pdf":
                payload = self.read_json_body()
                pdf_url = export_results_pdf(
                    payload.get("date") or today_ymd(),
                    list(payload.get("results") or []),
                    bool(payload.get("includeText")),
                    payload.get("paper") or "hindustan",
                    str(payload.get("warning") or ""),
                )
                self.send_json({"pdf": pdf_url})
            elif parsed.path == "/api/settings":
                payload = self.read_json_body()
                password = payload.pop("admin_password", "")
                if not check_admin_password(password):
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Invalid admin password")
                    return
                settings = load_settings()
                for key in ["email_recipients", "whatsapp_recipients", "smtp_server",
                            "smtp_port", "smtp_user", "whatsapp_provider",
                            "schedule_time", "scan_editions", "pages_keep_days"]:
                    if key in payload:
                        settings[key] = payload[key]
                if "smtp_pass" in payload and payload["smtp_pass"] and "•" not in payload["smtp_pass"]:
                    settings["smtp_pass"] = payload["smtp_pass"].replace(" ", "").strip()
                if isinstance(payload.get("branding"), dict):
                    brand = dict(settings.get("branding", DEFAULT_BRANDING))
                    for k in DEFAULT_BRANDING:
                        if str(payload["branding"].get(k, "")).strip():
                            brand[k] = str(payload["branding"][k]).strip()
                    settings["branding"] = brand
                if isinstance(payload.get("keywords"), dict):
                    settings["keywords"] = merged_keyword_groups(payload["keywords"])
                if "new_admin_password" in payload and payload["new_admin_password"]:
                    settings["admin_password"] = hash_password(str(payload["new_admin_password"]).strip())
                save_settings(settings)
                self.send_json({"ok": True, "keywords": settings["keywords"], "branding": settings["branding"]})
            elif parsed.path == "/api/keywords":
                payload = self.read_json_body()
                if not check_admin_password(payload.get("admin_password", "")):
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Invalid admin password")
                    return
                settings = load_settings()
                settings["keywords"] = merged_keyword_groups(payload.get("keywords"))
                save_settings(settings)
                self.send_json({"ok": True, "keywords": settings["keywords"], "active_triggers": list(DEFAULT_KEYWORDS)})
            elif parsed.path == "/api/keywords/reset":
                payload = self.read_json_body()
                if not check_admin_password(payload.get("admin_password", "")):
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Invalid admin password")
                    return
                settings = load_settings()
                settings["keywords"] = merged_keyword_groups(None)
                save_settings(settings)
                self.send_json({"ok": True, "keywords": settings["keywords"]})
            elif parsed.path == "/api/admin-setup":
                # First-time password creation. Allowed only while no password exists
                # and only from the server machine itself (installer / local browser).
                payload = self.read_json_body()
                if admin_password_is_set():
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Admin password is already set")
                    return
                if self.client_address[0] not in ("127.0.0.1", "::1"):
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Initial setup is only allowed on the server itself")
                    return
                new_pwd = str(payload.get("password", "")).strip()
                if len(new_pwd) < 8:
                    self.send_error_json(HTTPStatus.BAD_REQUEST, "Password must be at least 8 characters")
                    return
                settings = load_settings()
                settings["admin_password"] = hash_password(new_pwd)
                save_settings(settings)
                self.send_json({"ok": True})
            elif parsed.path == "/api/search/clip":
                payload = self.read_json_body()
                self.send_json(api_search_clip(payload))
            elif parsed.path == "/api/test-email":
                payload = self.read_json_body()
                if not check_admin_password(payload.get("admin_password", "")):
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Invalid admin password")
                    return
                settings = load_settings()
                to = payload.get("to") or settings.get("smtp_user")
                result = send_email_with_pdf(None, today_ymd(), recipients_override=[to] if to else None,
                                             count=0, stats={}, headlines=[])
                if result.get("ok"):
                    result["message"] = f"Test e-mail sent to {to}"
                else:
                    err = str(result.get("error") or "")
                    hint = ""
                    if "Authentication" in err or "535" in err or "Username and Password" in err:
                        hint = "The app password is wrong or expired, or 2-Step Verification is off for this account."
                    elif "unexpectedly closed" in err or "timed out" in err or "refused" in err.lower() or "10060" in err or "10061" in err:
                        hint = "The server cannot reach smtp.gmail.com on port 587/465: run FixEmail.bat as administrator; if it still fails ask IT to allow outbound SMTP."
                    elif "No email recipients" in err or "not configured" in err:
                        hint = "Enter the sender e-mail and app password below and save first."
                    result["hint"] = hint
                self.send_json(result, status=HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST)
            elif parsed.path == "/api/scheduler/run-now":
                payload = self.read_json_body()
                if not check_admin_password(payload.get("admin_password", "")):
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Invalid admin password")
                    return
                started = start_manual_run(payload.get("date") or today_ymd(), bool(payload.get("send_email", True)))
                self.send_json({"ok": started, "status": scheduler_status(),
                                "message": "Scan started" if started else "A scan is already running"})
            elif parsed.path == "/api/change-admin-password":
                payload = self.read_json_body()
                current_pwd = payload.get("current_password", "")
                new_pwd = str(payload.get("new_password", "")).strip()
                if not check_admin_password(current_pwd):
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Current admin password is incorrect")
                    return
                if len(new_pwd) < 8:
                    self.send_error_json(HTTPStatus.BAD_REQUEST, "New password must be at least 8 characters")
                    return
                settings = load_settings()
                settings["admin_password"] = hash_password(new_pwd)
                save_settings(settings)
                self.send_json({"ok": True, "message": "Admin password updated successfully"})
            elif parsed.path == "/api/send-email":
                payload = self.read_json_body()
                date_ymd = payload.get("date") or today_ymd()
                pdf_url = payload.get("pdf")
                results_list = list(payload.get("results") or [])
                if not pdf_url and results_list:
                    pdf_url = export_results_pdf(
                        date_ymd,
                        results_list,
                        bool(payload.get("includeText")),
                        payload.get("paper") or "all",
                    )
                recipients = payload.get("recipients") or payload.get("email") or payload.get("to")
                result = send_email_with_pdf(
                    pdf_url,
                    date_ymd,
                    recipients_override=recipients,
                    paper=payload.get("paper") or "all",
                    count=len(results_list),
                )
                status_code = HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST
                self.send_json(result, status=status_code)
            elif parsed.path == "/api/admin-login":
                payload = self.read_json_body()
                if not admin_password_is_set():
                    self.send_error_json(HTTPStatus.CONFLICT, "No admin password has been set yet. Run Setup on the server.")
                elif check_admin_password(payload.get("password")):
                    self.send_json({"ok": True})
                else:
                    time.sleep(1.0)  # slow down password guessing
                    self.send_error_json(HTTPStatus.FORBIDDEN, "Invalid password")
            else:
                self.send_error_json(HTTPStatus.NOT_FOUND, "Unknown API route")
        except Exception as exc:  # noqa: BLE001
            self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))

    def read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def send_page(self, html_text: str, status: HTTPStatus = HTTPStatus.OK, extra_headers: dict[str, str] | None = None) -> None:
        raw = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def handle_newspapers_form(self, path: str) -> None:
        """Server-rendered Newspapers & access page (no UI rebuild needed)."""
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8") if length else ""
        form = parse_qs(body, keep_blank_values=True)
        settings = load_settings()
        cfg = NP.load(settings)
        if not NP.page_token_ok(self.headers.get("Cookie", "")):
            pwd = (form.get("admin_password") or [""])[0]
            if not admin_password_is_set() or check_admin_password(pwd):
                token = NP.new_page_token()
                self.send_response(HTTPStatus.SEE_OTHER)
                self.send_header("Set-Cookie", f"nsadmin={token}; Path=/admin; HttpOnly; SameSite=Strict")
                self.send_header("Location", "/admin/newspapers"); self.end_headers(); return
            self.send_page(NP.render_admin_page(cfg, message="Wrong admin password", login_required=True)); return
        if path.endswith("/add"):
            try:
                slug = NP.add_custom_paper(cfg, form)
            except ValueError as exc:
                self.send_page(NP.render_admin_page(cfg, message=str(exc))); return
            settings["newspapers"] = cfg; save_settings(settings)
            p = cfg["papers"][slug]
            res = NP.test_access(p, _probe_paper); res["thumb"] = _probe_thumbnail(p) if res.get("ok") else None
            self.send_page(NP.render_admin_page(cfg, message=f"Added {p['name']}.", test_results={slug: res})); return
        cfg = NP.parse_form(cfg, form)
        settings["newspapers"] = cfg
        save_settings(settings)
        if path.endswith("/test"):
            slug = (form.get("test") or [""])[0]
            p = cfg["papers"].get(slug)
            res = NP.test_access(p, _probe_paper) if p else {"ok": False, "detail": "unknown paper"}
            if res.get("ok"):
                res["thumb"] = _probe_thumbnail(p)
            self.send_page(NP.render_admin_page(cfg, message="Settings saved.", test_results={slug: res})); return
        self.send_page(NP.render_admin_page(cfg, message="Settings saved. They apply to the next scan."))

    def send_json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def send_html_message(self, status: HTTPStatus, title: str, body_html: str) -> None:
        page = (f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title></head>"
                f"<body style='font-family:Segoe UI,Arial,sans-serif;max-width:720px;margin:60px auto;padding:0 20px;color:#223'>"
                f"<h2 style='color:#0E3A5F'>{html.escape(title)}</h2><p style='font-size:16px;line-height:1.6'>{body_html}</p>"
                f"<p><a href='javascript:history.back()'>&larr; Back</a></p></body></html>").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def send_error_json(self, status: HTTPStatus, message: str) -> None:
        self.send_json({"error": message}, status=status)

    def proxy_image(self, url: str) -> None:
        fixed = normalize_image_url(url)
        parsed = urlparse(fixed or "")
        if not fixed or parsed.scheme != "https" or parsed.hostname not in SAFE_IMAGE_HOSTS:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "Unsupported image URL")
            return
        data = CLIENT.get_bytes(fixed)
        content_type = mimetypes.guess_type(parsed.path)[0] or "image/jpeg"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)



# =============================================================================
# Report quality: title cleanup and near-duplicate removal
# =============================================================================

_DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")
_DATELINE_RE = re.compile(
    r"^\s*(कानपुर|लखनऊ|नई दिल्ली)?\s*[,।]?\s*(सोमवार|मंगलवार|बुधवार|गुरुवार|बृहस्पतिवार|शुक्रवार|शनिवार|रविवार)?\s*[,।]?\s*"
    r"\d{1,2}\s*(जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|सितम्बर|अक्टूबर|अक्तूबर|नवंबर|नवम्बर|दिसंबर|दिसम्बर)"
    r"\s*[,।]?\s*\d{4}\s*[,।:\-]*\s*"
)


def _text_quality(text: str) -> float:
    """Share of characters that are Devanagari letters, digits or spaces (1.0 = clean)."""
    if not text:
        return 0.0
    good = sum(1 for ch in text if _DEVANAGARI_RE.match(ch) or ch.isdigit() or ch.isspace())
    return good / max(1, len(text))


def clean_title(title: str, body_text: str = "", limit: int = 110) -> str:
    """Remove OCR garbage, date-lines and page furniture from a headline; fall back to the body."""
    raw = strip_html(title or "")
    raw = _DATELINE_RE.sub("", raw)
    # drop isolated Latin junk tokens (e.g. 'AY i', 'aia fei') inside Hindi text
    tokens = []
    for tok in raw.split():
        if _DEVANAGARI_RE.search(tok):
            tokens.append(tok)
        elif re.fullmatch(r"[A-Za-z]{3,}|[A-Za-z]{2,}\d*|\d+|CSJMU|CSJM|[A-Za-z]+\.", tok) and (tok.isupper() or len(tok) >= 4):
            tokens.append(tok)
        elif re.fullmatch(r"[\d\-–:/]+", tok):
            tokens.append(tok)
    cleaned = " ".join(tokens).strip(" -–—:,।.|")
    # drop leading punctuation and orphan vowel signs / nasal marks left over from a cut headline
    cleaned = re.sub(r"^(?:[^\wऀ-ॿ]|[ऀ-ःऺ-ॏ॑-ॗॢॣ])+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    hindi_letters = len(_DEVANAGARI_RE.findall(cleaned))
    if hindi_letters < 6 or _text_quality(cleaned) < 0.55:
        body = _DATELINE_RE.sub("", strip_html(body_text or ""))
        body = re.sub(r"^\s*(कानपुर|लखनऊ|नई दिल्ली)\s*[।,.:\-]\s*", "", body)
        alt = re.split(r"[।\.!?]\s", body, maxsplit=1)[0].strip()
        if len(_DEVANAGARI_RE.findall(alt)) >= 6:
            cleaned = alt.strip(" -–—:,।.|")
    if not cleaned:
        cleaned = "University news clipping"
    return cleaned[:limit]


def _item_paper_slug(item: dict[str, Any]) -> str:
    r_paper = item.get("paper", {})
    slug = (r_paper.get("slug") if isinstance(r_paper, dict) else str(r_paper)) or ""
    return slug.strip().lower().replace("_", "").replace("-", "")


def _item_page_no(item: dict[str, Any]) -> str:
    page = item.get("page")
    if isinstance(page, dict):
        return str(page.get("pageNo") or page.get("PageNo") or "")
    return str(item.get("pageNo") or "")


def _bbox_overlap(a: Any, b: Any) -> float:
    try:
        if isinstance(a, dict):
            ax0, ay0, ax1, ay1 = a["left"], a["top"], a["right"], a["bottom"]
        else:
            ax0, ay0, ax1, ay1 = a[:4]
        if isinstance(b, dict):
            bx0, by0, bx1, by1 = b["left"], b["top"], b["right"], b["bottom"]
        else:
            bx0, by0, bx1, by1 = b[:4]
    except Exception:
        return 0.0
    iw = max(0, min(ax1, bx1) - max(ax0, bx0))
    ih = max(0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1, (ax1 - ax0) * (ay1 - ay0))
    area_b = max(1, (bx1 - bx0) * (by1 - by0))
    return inter / min(area_a, area_b)


def _word_set(text: str) -> set[str]:
    return {w for w in normalize_text(text).split() if len(w) > 1}


def dedupe_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove near-duplicate clippings (same story found twice on the same page/paper)."""
    from difflib import SequenceMatcher

    kept: list[dict[str, Any]] = []
    for item in results:
        item_text = strip_html(item.get("text") or item.get("snippet") or "")
        item_title = strip_html(item.get("title") or "")
        item_words = _word_set(item_text) if len(item_text) > 40 else _word_set(item_title + " " + item_text)
        duplicate_of = None
        for k in kept:
            if _item_paper_slug(k) != _item_paper_slug(item):
                continue
            if _item_page_no(k) and _item_page_no(item) and _item_page_no(k) != _item_page_no(item):
                continue
            # 1) same crop area on the page
            if item.get("bbox") and k.get("bbox") and _bbox_overlap(item["bbox"], k["bbox"]) > 0.6:
                duplicate_of = k
                break
            # 2) same text
            k_text = strip_html(k.get("text") or k.get("snippet") or "")
            k_title = strip_html(k.get("title") or "")
            k_words = _word_set(k_text) if len(k_text) > 40 else _word_set(k_title + " " + k_text)
            if item_words and k_words:
                jaccard = len(item_words & k_words) / max(1, len(item_words | k_words))
                if jaccard >= 0.6:
                    duplicate_of = k
                    break
            if item_title and k_title:
                if SequenceMatcher(None, normalize_text(item_title), normalize_text(k_title)).ratio() >= 0.85:
                    duplicate_of = k
                    break
        if duplicate_of is None:
            kept.append(item)
        else:
            # keep the richer of the two
            if len(item_text) > len(strip_html(duplicate_of.get("text") or duplicate_of.get("snippet") or "")) + 40:
                kept[kept.index(duplicate_of)] = item
    return kept


def polish_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply title cleanup + duplicate removal. Safe to call more than once."""
    out = []
    for item in results:
        if not isinstance(item, dict):
            continue
        item = dict(item)
        item["title"] = clean_title(item.get("title") or "", item.get("text") or item.get("snippet") or "")
        out.append(item)
    return dedupe_results(out)


# =============================================================================
# Search: clip any story, full paper from stored pages
# =============================================================================

def api_search_clip(payload: dict[str, Any]) -> dict[str, Any]:
    """Clip the story/stories on one page that contain the search text (any topic)."""
    date_ymd = str(payload.get("date") or today_ymd())
    paper_slug = selected_paper(payload.get("paper") or "hindustan")["slug"]
    page_no = int(payload.get("page_no") or 0)
    query = str(payload.get("query") or "").strip()
    if not query or not page_no:
        return {"ok": False, "error": "query and page_no are required"}
    # find the page descriptor the scanners expect
    pages_resp = api_pages(date_ymd, "all", paper_slug=paper_slug)
    target_page = None
    target_edition = None
    for group in pages_resp.get("groups") or []:
        for pg in group.get("pages") or []:
            if int(pg.get("pageNo") or 0) == page_no and (not payload.get("edition") or (group.get("edition") or {}).get("slug") == payload.get("edition")):
                target_page = pg
                target_edition = (group.get("edition") or {}).get("slug", "kanpur")
                break
        if target_page:
            break
    if not target_page:
        return {"ok": False, "error": f"Page {page_no} of {paper_slug} for {date_ymd} is no longer available on the newspaper's website"}
    with relaxed_relevance():
        res = _api_scan_page_locked({"paper": paper_slug, "date": date_ymd, "edition": target_edition,
                                     "page": target_page, "keywords": [query]})
    results = polish_results(res.get("results") or [])
    for item in results:
        item["searchQuery"] = query
    return {"ok": True, "count": len(results), "results": results, "errors": res.get("errors") or []}


def build_full_paper_from_archive(date_ymd: str, paper_slug: str) -> str | None:
    """Assemble a PDF of one newspaper from the page images stored by the scan (offline, permanent)."""
    if Image is None:
        return None
    rows = search_index.pages_for(ARCHIVE_DB, date_ymd, paper_slug)
    images = []
    for r in rows:
        rel = r.get("image_path")
        if not rel:
            continue
        path = search_index.PAGES_DIR / rel.removeprefix("/pages/")
        if path.exists():
            try:
                with Image.open(path) as raw:
                    images.append(raw.convert("RGB"))
            except Exception:
                continue
    if not images:
        return None
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    filename = sanitize_filename(f"{paper_slug}_full_{date_ymd}_archive") + ".pdf"
    target = CLIP_DIR / filename
    images[0].save(target, "PDF", save_all=True, append_images=images[1:], resolution=120)
    return f"/clippings/{filename}"


def retention_cleanup() -> None:
    keep = int(load_settings().get("pages_keep_days") or 365)
    try:
        removed = search_index.purge_older_than(ARCHIVE_DB, keep)
        if removed:
            sched_logger.info("Retention: removed %d stored page image(s) older than %d days", removed, keep)
    except Exception as exc:  # noqa: BLE001
        sched_logger.warning("Retention cleanup failed: %s", exc)


# =============================================================================
# Built-in daily scheduler (single instance, lives inside the server process)
# =============================================================================

IST_TZ = dt.timezone(dt.timedelta(hours=5, minutes=30))
LOGS_DIR = ROOT.parent / "logs" if (ROOT.parent / "logs").exists() or (ROOT.parent / "package.json").exists() else ROOT / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)
sched_logger = logging.getLogger("csjmu_scheduler")
if not sched_logger.handlers:
    _fh = logging.FileHandler(str(LOGS_DIR / "scheduler.log"), encoding="utf-8")
    _fmt = logging.Formatter("%(asctime)s IST [%(levelname)s] %(message)s")
    _fmt.converter = lambda ts: dt.datetime.fromtimestamp(ts, IST_TZ).timetuple()  # log in IST whatever the OS clock zone
    _fh.setFormatter(_fmt)
    sched_logger.addHandler(_fh)
    sched_logger.addHandler(logging.StreamHandler(sys.stdout))
    sched_logger.setLevel(logging.INFO)
    sched_logger.propagate = False

scan_logger = logging.getLogger("csjmu_scan")       # logs/scan.log: per-page diagnostics of the Jagran/Inext extraction
if not scan_logger.handlers:
    _sfh = logging.FileHandler(str(LOGS_DIR / "scan.log"), encoding="utf-8")
    _sfmt = logging.Formatter("%(asctime)s IST [%(levelname)s] %(message)s")
    _sfmt.converter = lambda ts: dt.datetime.fromtimestamp(ts, IST_TZ).timetuple()
    _sfh.setFormatter(_sfmt)
    scan_logger.addHandler(_sfh)
    scan_logger.setLevel(logging.INFO)
    scan_logger.propagate = False

_RUN_LOCK = threading.Lock()
_SCHED_STATE: dict[str, Any] = {"running": False, "current_date": None, "started_at": None,
                                "last_result": None, "thread_started": False,
                                "email_retries": {}, "email_retry_at": {}, "offline_logged": None}
PAPERS_TO_SCAN = [("Dainik Jagran", "jagran"), ("Hindustan", "hindustan"),
                  ("Amar Ujala", "amarujala"), ("Amrit Vichar", "amritvichar"), ("Inext", "inext")]


def now_ist() -> dt.datetime:
    return dt.datetime.now(IST_TZ)


def init_scheduler_db() -> None:
    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scheduler_runs (
                report_date TEXT PRIMARY KEY,
                trigger     TEXT,
                status      TEXT,
                started_at  TEXT,
                finished_at TEXT,
                total       INTEGER DEFAULT 0,
                email_sent  INTEGER DEFAULT 0,
                error       TEXT
            )
        """)
        conn.commit()


def claim_run(date_ymd: str, trigger: str, force: bool = False) -> bool:
    """Atomically claim the daily run for a date. Returns False if already claimed.

    A stale 'running' claim (older than 3 hours, e.g. after a crash) can be re-claimed.
    force=True (manual run from the dashboard) re-claims unless a run is in progress now.
    """
    init_scheduler_db()
    started = now_ist().isoformat(timespec="seconds")
    stale_cutoff = (now_ist() - dt.timedelta(hours=3)).isoformat(timespec="seconds")
    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT status, started_at FROM scheduler_runs WHERE report_date = ?", (date_ymd,)).fetchone()
            if row is None:
                conn.execute("INSERT INTO scheduler_runs(report_date, trigger, status, started_at) VALUES (?,?,?,?)",
                             (date_ymd, trigger, "running", started))
                conn.execute("COMMIT")
                return True
            status, started_at = row
            if status == "running" and started_at and started_at > stale_cutoff:
                conn.execute("ROLLBACK")
                return False
            if status != "running" and not force:
                conn.execute("ROLLBACK")
                return False
            conn.execute("UPDATE scheduler_runs SET trigger=?, status='running', started_at=?, finished_at=NULL, error=NULL WHERE report_date=?",
                         (trigger, started, date_ymd))
            conn.execute("COMMIT")
            return True
        except Exception:
            conn.execute("ROLLBACK")
            raise


def finish_run(date_ymd: str, status: str, total: int = 0, email_sent: bool = False, error: str = "") -> None:
    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.execute("UPDATE scheduler_runs SET status=?, finished_at=?, total=?, email_sent=?, error=? WHERE report_date=?",
                     (status, now_ist().isoformat(timespec="seconds"), total, 1 if email_sent else 0, error[:500], date_ymd))
        conn.commit()


def legacy_report_exists(date_ymd: str) -> bool:
    try:
        with sqlite3.connect(str(ARCHIVE_DB)) as conn:
            return conn.execute("SELECT 1 FROM reports WHERE report_date = ? LIMIT 1", (date_ymd,)).fetchone() is not None
    except Exception:
        return False


def run_status_for(date_ymd: str) -> dict[str, Any] | None:
    init_scheduler_db()
    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM scheduler_runs WHERE report_date=?", (date_ymd,)).fetchone()
        return dict(row) if row else None


def scan_all_papers_for_date(date_ymd: str) -> dict[str, Any]:
    """Scan every configured newspaper for the date and build the consolidated PDF."""
    sched_logger.info("========== Full scan for %s ==========", date_ymd)
    settings = load_settings()
    editions = settings.get("scan_editions") or "all"
    all_results: list[dict[str, Any]] = []
    stats: dict[str, int] = {}
    errors: list[str] = []
    np_cfg = newspaper_config()
    papers_to_scan = NP.enabled_papers(np_cfg)
    for idx, (paper_name, paper_slug) in enumerate(papers_to_scan, start=1):
        sched_logger.info("[%d/%d] Scanning %s ...", idx, len(papers_to_scan), paper_name)
        paper_items: list[dict[str, Any]] = []
        pages_seen = 0
        try:
            pages_resp = api_pages(date_ymd, editions if paper_slug == "hindustan" else "all", paper_slug=paper_slug)
            pages_seen = sum(len(g.get("pages") or []) for g in pages_resp.get("groups") or [])
            if pages_resp.get("errors") and not pages_seen:
                errors.append(f"{paper_name}: " + "; ".join(str(e) for e in pages_resp["errors"]))
            for group in pages_resp.get("groups") or []:
                edition_slug = (group.get("edition") or {}).get("slug", "kanpur")
                for page in group.get("pages") or []:
                    try:
                        scan_res = api_scan_page({"paper": paper_slug, "date": date_ymd, "edition": edition_slug,
                                                  "keywords": list(DEFAULT_KEYWORDS), "page": page})
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{paper_name} p{page.get('pageNo')}: {exc}")
                        continue
                    for item in scan_res.get("results") or []:
                        item["paper_name"] = item["paper"].get("name", paper_name) if isinstance(item.get("paper"), dict) else paper_name
                        paper_items.append(item)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{paper_name}: {exc}")
            sched_logger.error("Error scanning %s: %s", paper_name, exc)
        paper_items = polish_results(paper_items)
        stats[paper_name] = len(paper_items)
        all_results.extend(paper_items)
        sched_logger.info(" - %s: %d clipping(s)", paper_name, len(paper_items))
        # subscription / access bookkeeping: a paper that returned no pages at all is "not accessible" today
        pcfg = np_cfg["papers"].get(paper_slug, {})
        just_lapsed = NP.record_run(date_ymd, paper_slug, pages_seen > 0, "" if pages_seen else "no pages returned")
        if just_lapsed and pcfg.get("access") in ("login", "browser"):
            inst = np_cfg["institution"].get("name", "Library")
            NP.send_mail(settings, f"[Nitya Soochna] {paper_name}: not accessible today",
                         f"Dear {inst},\n\n{paper_name} ({pcfg.get('edition_name')}) returned no pages on {date_ymd}.\n"
                         f"Access mode: {NP.ACCESS_MODES.get(pcfg.get('access'), pcfg.get('access'))}.\n"
                         f"Subscription expiry on record: {pcfg.get('expires') or 'not set'}.\n\n"
                         "Please check the subscription / sign-in on the Newspapers page of the Admin Portal (/admin/newspapers).\n"
                         "The missed days will be scanned automatically once access is restored.\n")

    pdf_url = None
    report_file = None
    if all_results:
        pdf_url = export_results_pdf(date_ymd, all_results, include_text=False, paper_slug="all",
                                     warning=f"{len(errors)} page(s) had fetch warnings" if errors else "")
        src = clipping_path_from_url(pdf_url)
        if src and src.exists():
            reports_dir = ROOT / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            report_file = reports_dir / f"Nitya_Soochna_{date_ymd}.pdf"
            report_file.write_bytes(src.read_bytes())
            archive_report(date_ymd, report_file.name, all_results)
    return {"stats": stats, "items": all_results, "pdf_url": pdf_url, "report_file": report_file, "errors": errors}


def send_subscription_reminders() -> None:
    settings = load_settings()
    cfg = NP.load(settings)
    for p, dl in NP.expiry_reminders_due(cfg):
        when = "today" if dl == 0 else f"in {dl} day(s)"
        NP.send_mail(settings, f"[Nitya Soochna] {p['name']} subscription expires {when}",
                     f"The {p['name']} ({p.get('edition_name')}) e-paper subscription on record expires on {p['expires']} ({when}).\n"
                     "Please renew it in time so the daily clippings continue without a gap.\n"
                     "After renewal, update the expiry date on the Newspapers page (/admin/newspapers).\n")
        sched_logger.info("Reminder sent: %s expires %s", p["name"], when)


def catch_up_missed_days(back_days: int = 3) -> list[str]:
    """Re-scan recent dates where a paper was not accessible, now that it may be again (reports are rebuilt, not re-mailed)."""
    cfg = newspaper_config(); redo: set[str] = set()
    for name, slug in NP.enabled_papers(cfg):
        for d in NP.failed_dates(slug, back_days):
            redo.add(d)
    done = []
    for d in sorted(redo):
        try:
            res = scan_all_papers_for_date(d)
            if res["items"]:
                done.append(d)
                sched_logger.info("Catch-up rebuilt report for %s: %d clipping(s)", d, len(res["items"]))
        except Exception as exc:  # noqa: BLE001
            sched_logger.warning("Catch-up for %s failed: %s", d, exc)
    return done


def run_daily_dispatch(date_ymd: str, send_email: bool = True) -> dict[str, Any]:
    """Scan, build the PDF and email it. Never sends twice for the same date."""
    try:
        send_subscription_reminders()
    except Exception as exc:  # noqa: BLE001
        sched_logger.warning("reminders: %s", exc)
    data = scan_all_papers_for_date(date_ymd)
    try:
        data["catch_up"] = catch_up_missed_days()
    except Exception as exc:  # noqa: BLE001
        sched_logger.warning("catch-up: %s", exc)
    total = len(data["items"])
    settings = load_settings()
    recipients = [e.strip() for e in settings.get("email_recipients", []) if str(e).strip()]
    email_sent = False
    email_error = ""
    if send_email and recipients:
        headlines = []
        for it in data["items"][:8]:
            pg = it.get("page", {}).get("pageNo") if isinstance(it.get("page"), dict) else ""
            headlines.append({"title": it.get("title", ""), "paper": it.get("paper_name", ""), "page": pg})
        sched_logger.info("Sending email to %d recipient(s) (%d clippings) ...", len(recipients), total)
        res = send_email_with_pdf(pdf_path=data["pdf_url"], date_ymd=date_ymd, recipients_override=recipients,
                                  count=total, stats=data["stats"], headlines=headlines)
        email_sent = bool(res.get("ok"))
        email_error = str(res.get("error") or "")
        if email_sent:
            sched_logger.info("Email sent to %s", recipients)
        else:
            sched_logger.error("Email failed: %s", email_error)
    elif send_email:
        sched_logger.warning("No email recipients configured; report saved but not emailed.")
    return {"total": total, "stats": data["stats"], "email_sent": email_sent, "email_error": email_error,
            "errors": data["errors"], "pdf_url": data["pdf_url"]}


def _execute_run(date_ymd: str, trigger: str, send_email: bool = True) -> None:
    with _RUN_LOCK:
        _SCHED_STATE.update(running=True, current_date=date_ymd, started_at=now_ist().isoformat(timespec="seconds"))
        try:
            result = run_daily_dispatch(date_ymd, send_email=send_email)
            status = "done" if (result["email_sent"] or not send_email) else "done_no_email"
            finish_run(date_ymd, status, result["total"], result["email_sent"], result["email_error"])
            _SCHED_STATE["last_result"] = {"date": date_ymd, "trigger": trigger, **result}
            sched_logger.info("Completed run for %s (%s): %d clipping(s), email_sent=%s",
                              date_ymd, trigger, result["total"], result["email_sent"])
            retention_cleanup()
        except Exception as exc:  # noqa: BLE001
            finish_run(date_ymd, "failed", 0, False, str(exc))
            _SCHED_STATE["last_result"] = {"date": date_ymd, "trigger": trigger, "error": str(exc)}
            sched_logger.exception("Run for %s failed: %s", date_ymd, exc)
        finally:
            _SCHED_STATE.update(running=False, current_date=None)


def start_manual_run(date_ymd: str, send_email: bool = True) -> bool:
    """Start a scan from the dashboard in the background. Re-runs are allowed, double runs are not."""
    if _SCHED_STATE["running"]:
        return False
    if not claim_run(date_ymd, "manual", force=True):
        return False
    threading.Thread(target=_execute_run, args=(date_ymd, "manual", send_email), daemon=True, name="manual-run").start()
    return True


def scheduler_status() -> dict[str, Any]:
    settings = load_settings()
    today = now_ist().strftime("%Y-%m-%d")
    return {
        "now_ist": now_ist().isoformat(timespec="seconds"),
        "schedule_time": settings.get("schedule_time", "06:30"),
        "running": _SCHED_STATE["running"],
        "current_date": _SCHED_STATE["current_date"],
        "started_at": _SCHED_STATE["started_at"] if _SCHED_STATE["running"] else None,
        "today": run_status_for(today),
        "last_result": _SCHED_STATE["last_result"],
        "scheduler_thread": _SCHED_STATE["thread_started"],
    }


def internet_available(timeout: float = 4.0) -> bool:
    """True when DNS + TCP to the mail server or an e-paper site works (cheap, no login)."""
    import socket
    for host, port in (("smtp.gmail.com", 465), ("epaper.jagran.com", 443), ("www.google.com", 443)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def _scheduler_loop() -> None:
    sched_logger.info("Built-in scheduler started (IST). One run per day, claimed in the database.")
    while True:
        try:
            settings = load_settings()
            schedule_time = str(settings.get("schedule_time") or "06:30")
            try:
                target_h, target_m = [int(x) for x in schedule_time.split(":", 1)]
            except Exception:
                target_h, target_m = 6, 30
            current = now_ist()
            due = (current.hour, current.minute) >= (target_h, target_m)
            today = current.strftime("%Y-%m-%d")
            if due and not _SCHED_STATE["running"]:
                existing = run_status_for(today)
                if existing is None and legacy_report_exists(today):
                    # Report for today was already produced by an older version (e.g. just before
                    # an upgrade) - record it so we do not e-mail the recipients a second time.
                    with sqlite3.connect(str(ARCHIVE_DB)) as conn:
                        conn.execute("INSERT OR IGNORE INTO scheduler_runs(report_date, trigger, status, started_at, finished_at) VALUES (?,?,?,?,?)",
                                     (today, "legacy", "done", now_ist().isoformat(timespec="seconds"), now_ist().isoformat(timespec="seconds")))
                        conn.commit()
                    sched_logger.info("Report for %s already exists from a previous version; not running again today.", today)
                    existing = run_status_for(today)
                needs_run = existing is None or (existing.get("status") == "running")
                # E-mail failed earlier today (e.g. no network right after boot): retry a few times, 15 min apart.
                retry_email = False
                if not needs_run and existing.get("status") in ("done_no_email", "failed"):
                    tries = _SCHED_STATE["email_retries"].get(today, 0)
                    last_try = _SCHED_STATE["email_retry_at"].get(today) or existing.get("finished_at") or ""
                    try:
                        waited = (now_ist() - dt.datetime.fromisoformat(last_try)).total_seconds() if last_try else 1e9
                    except ValueError:
                        waited = 1e9
                    retry_email = tries < 8 and waited >= 15 * 60
                if needs_run or retry_email:
                    if not internet_available():
                        if _SCHED_STATE["offline_logged"] != today:
                            sched_logger.warning("No internet connection yet - will keep checking every 30 s and run as soon as it is back.")
                            _SCHED_STATE["offline_logged"] = today
                        time.sleep(30)
                        continue
                    if retry_email:
                        _SCHED_STATE["email_retries"][today] = _SCHED_STATE["email_retries"].get(today, 0) + 1
                        _SCHED_STATE["email_retry_at"][today] = now_ist().isoformat(timespec="seconds")
                        if claim_run(today, "retry", force=True):
                            sched_logger.info("Retrying today's run/e-mail (attempt %d) for %s", _SCHED_STATE["email_retries"][today], today)
                            _execute_run(today, "retry")
                    elif claim_run(today, "scheduled"):
                        sched_logger.info("Scheduled trigger at %s IST (target %s) for %s", current.strftime("%H:%M:%S"), schedule_time, today)
                        _execute_run(today, "scheduled")
        except Exception as exc:  # noqa: BLE001
            sched_logger.error("Scheduler loop error: %s", exc)
        time.sleep(30)


def start_scheduler_thread() -> None:
    if _SCHED_STATE["thread_started"]:
        return
    init_scheduler_db()
    threading.Thread(target=_scheduler_loop, daemon=True, name="daily-scheduler").start()
    _SCHED_STATE["thread_started"] = True


def main() -> None:
    parser = argparse.ArgumentParser(description="Hindustan e-paper CSJMU clipping finder")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--cookies", help="Firefox cookies.sqlite path or profile directory")
    parser.add_argument("--debug", action="store_true", help="Print detailed upstream fetch diagnostics")
    parser.add_argument("--no-scheduler", action="store_true", help="Do not run the built-in daily scheduler")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO if args.debug else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    global COOKIE_STORE, CLIENT, HT_CLIENT
    COOKIE_STORE = FirefoxCookieStore(args.cookies)
    NP.set_browser_cookie_source(COOKIE_STORE.header_for_fresh); NP.set_browser_cookie_info(COOKIE_STORE.info)
    CLIENT = HindustanClient(COOKIE_STORE)
    HT_CLIENT = HindustanClient(COOKIE_STORE, base="https://epaper.hindustantimes.com", paper_slug="ht")
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    init_archive_db()
    init_scheduler_db()
    search_index.init_db(ARCHIVE_DB)
    load_settings()  # applies keyword settings
    apply_newspaper_settings()  # editions + access modes from the Newspapers page
    if not args.no_scheduler:
        start_scheduler_thread()

    server = ThreadingHTTPServer((args.host, args.port), AppHandler)
    print(f"Hindustan CSJMU Clipper running at http://{args.host}:{args.port}")
    print(f"Clippings folder: {CLIP_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()













