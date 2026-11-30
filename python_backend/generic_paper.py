# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Generic image e-paper reader: any newspaper whose pages can be reached by a URL pattern.

The admin writes the pattern once, e.g.
    https://epaper.example.com/{city}/{dd}-{mm}-{yyyy}/page-{page}.jpg
    https://epaper.example.com/edition/{city}/{yyyy}-{mm}-{dd}/{page}            (an HTML page: the page image is found inside)
Placeholders: {page} {page2} (01, 02 ...) {d} {dd} {m} {mm} {yyyy} {yy} {mon} (nov) {Mon} (Nov) {MON} (NOV) {month} (november) {Month} {city}
Pages are requested 1, 2, 3 ... until two in a row are missing (max 80).
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import re
from typing import Any
from urllib.parse import urljoin, urlparse

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

logger = logging.getLogger("generic_paper")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
MAX_PAGES = 80
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def expand(pattern: str, date_ymd: str, page: int, city: str = "") -> str:
    d = dt.datetime.strptime(date_ymd, "%Y-%m-%d")
    mon = MONTHS[d.month - 1]
    rep = {"page": str(page), "page2": f"{page:02d}", "page3": f"{page:03d}", "d": str(d.day), "dd": f"{d.day:02d}", "m": str(d.month), "mm": f"{d.month:02d}",
           "yyyy": str(d.year), "yy": f"{d.year % 100:02d}", "mon": mon[:3], "Mon": mon[:3].title(), "MON": mon[:3].upper(), "month": mon, "Month": mon.title(), "city": city}
    out = pattern
    for k, v in rep.items():
        out = out.replace("{" + k + "}", v)
    return out


def _get(url: str, cookie: str = "", timeout: int = 25) -> tuple[int, bytes, str]:
    headers = {"User-Agent": UA, "Referer": f"{urlparse(url).scheme}://{urlparse(url).netloc}/"}
    if cookie:
        headers["Cookie"] = cookie
    if requests is None:
        import urllib.request
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "")
        except Exception as exc:  # noqa: BLE001
            return getattr(exc, "code", 0) or 0, b"", ""
    try:
        r = requests.get(url, headers=headers, timeout=timeout)
        return r.status_code, r.content, r.headers.get("Content-Type", "")
    except Exception as exc:  # noqa: BLE001
        logger.info("GET %s failed: %s", url, exc)
        return 0, b"", ""


def _is_image(ctype: str, body: bytes) -> bool:
    return ctype.startswith("image/") or body[:4] in (b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"\x89PNG") or body[:3] == b"\xff\xd8\xff"


def _image_from_html(html: str, base_url: str) -> str | None:
    """Pick the page image out of an e-paper HTML page: og:image, then the largest-looking <img> that mentions page/epaper."""
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html, re.I)
    if m:
        return urljoin(base_url, m.group(1))
    cands = re.findall(r'<img[^>]+(?:src|data-src)=["\']([^"\']+\.(?:jpg|jpeg|png|webp)[^"\']*)', html, re.I)
    if not cands:
        return None
    def score(u: str) -> int:
        s = 0
        l = u.lower()
        for w, pts in (("page", 3), ("epaper", 2), ("large", 2), ("big", 2), ("full", 2), ("thumb", -4), ("icon", -5), ("logo", -5), ("ad", -1)):
            if w in l:
                s += pts
        return s
    return urljoin(base_url, sorted(cands, key=score, reverse=True)[0])


def list_pages(p: dict[str, Any], date_ymd: str, cookie: str = "", max_pages: int = MAX_PAGES) -> list[dict[str, Any]]:
    pattern = (p.get("pattern") or "").strip()
    if not pattern:
        return []
    city = p.get("edition_slug") or ""
    ed = {"slug": city or "main", "name": f"{p['name']} {p.get('edition_name') or ''}".strip(), "display": p.get("edition_name") or "Main"}
    if "{page" not in pattern:
        raise ValueError("The page URL pattern must contain {page} (or {page2}) where the page number goes.")
    import hashlib
    pages, misses, seen = [], 0, set()
    for n in range(1, max_pages + 1):
        url = expand(pattern, date_ymd, n, city)
        status, body, ctype = _get(url, cookie)
        if status != 200 or not body:
            misses += 1
            if misses >= 2:
                break
            continue
        img_url = url if _is_image(ctype, body) else _image_from_html(body.decode("utf-8", "replace"), url)
        key = hashlib.md5(body).hexdigest() if _is_image(ctype, body) else (img_url or "")
        if not img_url or key in seen:          # same image again = the site ignores the page number -> end of paper (or wrong pattern)
            misses += 1
            if misses >= 2:
                break
            continue
        seen.add(key); misses = 0
        pages.append({"paper": p["slug"], "edition": ed["slug"], "editionName": ed["name"], "editionDisplay": ed["display"],
                      "pageId": f"{p['slug']}-{date_ymd}-p{n}", "pageNo": n, "title": f"Page {n}", "pageUrl": url, "imageUrl": img_url,
                      "thumbnail": img_url, "mediumImage": img_url, "source": "generic"})
    return pages


def fetch_page_image(page: dict[str, Any], cookie: str = ""):
    from PIL import Image
    status, body, ctype = _get(page.get("imageUrl") or page.get("pageUrl"), cookie, timeout=60)
    if status != 200 or not body:
        raise RuntimeError(f"page image not available (HTTP {status})")
    return Image.open(io.BytesIO(body)).convert("RGB")


DEFAULT_COOKIE = ""   # set by the server before a full-paper build (institution login / browser session)


def fetch_binary(url: str, cookie_header: str = "") -> bytes:
    status, body, _ = _get(url, cookie_header or DEFAULT_COOKIE, timeout=60)
    if status != 200 or not body:
        raise RuntimeError(f"HTTP {status} for {url}")
    return body
