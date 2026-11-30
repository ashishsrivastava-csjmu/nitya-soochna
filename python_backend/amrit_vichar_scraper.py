# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Scraper & OCR pipeline for Amrit Vichar Kanpur Edition."""

from __future__ import annotations

# Import ONNX Runtime first before other C-extensions
try:
    import onnxruntime
except ImportError:
    pass

import datetime as dt
import io
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:
    requests = None

try:
    from PIL import Image
except ImportError:
    Image = None

try:
    import pytesseract
except ImportError:
    pytesseract = None

# Configure Tesseract OCR
LOCAL_TESSERACT = Path(__file__).resolve().parent / "Tesseract-OCR" / "tesseract.exe"
GLOBAL_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")

if LOCAL_TESSERACT.exists():
    pytesseract.pytesseract.tesseract_cmd = str(LOCAL_TESSERACT)
elif GLOBAL_TESSERACT.exists():
    pytesseract.pytesseract.tesseract_cmd = str(GLOBAL_TESSERACT)# Set tessdata directory to the project cache
BASE_DIR = Path(__file__).resolve().parent
TESSDATA_DIR = BASE_DIR.parent / ".cache" / "tesseract"
if not TESSDATA_DIR.exists():
    TESSDATA_DIR = BASE_DIR / ".cache" / "tesseract"
if TESSDATA_DIR.exists():
    os.environ["TESSDATA_PREFIX"] = str(TESSDATA_DIR)

import socket
try:
    import urllib3.util.connection as urllib_conn
    urllib_conn.allowed_gai_family = lambda: socket.AF_INET
except ImportError:
    pass

from layout_detector import AMRIT_VICHAR_CLASSES, detect_layout
from unified_keywords import analyze_csjmu_context, keyword_matches, normalize_text

logger = logging.getLogger("amrit_vichar_scraper")

# Create a shared requests Session with retries & connection pooling
session = None
if requests is not None:
    session = requests.Session()
    adapter = requests.adapters.HTTPAdapter(
        max_retries=2,
        pool_connections=10,
        pool_maxsize=20,
    )
    session.mount("https://", adapter)
    session.mount("http://", adapter)

BASE_URL = "https://epaper.amritvichar.com"
CATEGORY_ID = "18"
CITY_SLUG = "kanpur-city"
CITY_WORD = "kanpur"
KANPUR_ARCHIVE = f"{BASE_URL}/category/{CATEGORY_ID}/{CITY_SLUG}"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:139.0) Gecko/20100101 Firefox/139.0"

MODEL_PATH = Path(__file__).resolve().parent / "models" / "amrit-vichar-layout" / "best.onnx"
OCR_TARGET_WIDTH = 1400
MONTHS = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december"
]

AMRIT_VICHAR_EDITION = {
    "slug": "kanpur-city",
    "name": "Amrit Vichar Kanpur",
    "display": "Amrit Vichar (Kanpur City)",
}


def configure(category_id: str, edition_slug: str, edition_name: str) -> None:
    """Set the city edition from the Newspapers settings page (default: Kanpur City, category 18)."""
    global CATEGORY_ID, CITY_SLUG, CITY_WORD, KANPUR_ARCHIVE
    CATEGORY_ID = (category_id or "18").strip()
    CITY_SLUG = (edition_slug or "kanpur-city").strip().lower()
    CITY_WORD = CITY_SLUG.split("-")[0]
    KANPUR_ARCHIVE = f"{BASE_URL}/category/{CATEGORY_ID}/{CITY_SLUG}"
    AMRIT_VICHAR_EDITION.update({"slug": CITY_SLUG, "name": f"Amrit Vichar {edition_name or 'Kanpur'}", "display": f"Amrit Vichar ({edition_name or 'Kanpur City'})"})


def amrit_vichar_date_for_api(date_str: str) -> str:
    return date_to_slug(date_str)


def amrit_vichar_list_pages(date_ymd: str, cookie_header: str = "") -> list[dict[str, Any]]:
    return list_amrit_vichar_pages(date_ymd, cookie_header)



def date_to_slug(date_str: str) -> str:
    parsed = dt.datetime.strptime(date_str, "%Y-%m-%d")
    month_name = MONTHS[parsed.month - 1]
    return f"{parsed.day:02d}-{month_name}-{parsed.year}"


def get_headers(cookie_header: str = "") -> dict[str, str]:
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "hi-IN,hi;q=0.9,en-US;q=0.7,en;q=0.6",
        "User-Agent": USER_AGENT,
    }
    if cookie_header:
        headers["Cookie"] = cookie_header
    return headers


def fetch_text(url: str, cookie_header: str = "") -> str:
    headers = get_headers(cookie_header)
    if session is not None:
        resp = session.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        return resp.text
    if requests is not None:
        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        return resp.text
    import urllib.request
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch_binary(url: str, cookie_header: str = "") -> bytes:
    headers = get_headers(cookie_header)
    headers["Origin"] = BASE_URL
    headers["Referer"] = f"{BASE_URL}/"
    if session is not None:
        resp = session.get(url, headers=headers, timeout=45)
        resp.raise_for_status()
        return resp.content
    if requests is not None:
        resp = requests.get(url, headers=headers, timeout=45)
        resp.raise_for_status()
        return resp.content
    import urllib.request
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.read()


def extract_epaper_data(html_text: str) -> dict[str, Any]:
    marker = "const EpaperData ="
    idx = html_text.find(marker)
    if idx < 0:
        return {}

    start = html_text.find("{", idx)
    depth = 0
    in_string = False
    escaped = False

    for i in range(start, len(html_text)):
        char = html_text[i]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                raw_json = html_text[start : i + 1]
                try:
                    return json.loads(raw_json)
                except Exception:
                    return {}
    return {}


def _date_variants(date_ymd: str) -> list[str]:
    """Every spelling of the date that has been seen in Amrit Vichar links/titles."""
    parsed = dt.datetime.strptime(date_ymd, "%Y-%m-%d")
    mon = MONTHS[parsed.month - 1]
    d2, d1 = f"{parsed.day:02d}", str(parsed.day)
    return [
        f"{d2}-{mon}-{parsed.year}", f"{d1}-{mon}-{parsed.year}",            # 03-november-2026
        f"{d2}-{mon[:3]}-{parsed.year}", f"{d1}-{mon[:3]}-{parsed.year}",    # 03-nov-2026
        f"{d2}-{mon}-edition", f"{d1}-{mon}-edition",                        # 03-november-edition (no year, as in the PDF names)
        f"{d2}-{mon[:3]}-edition", f"{d1}-{mon[:3]}-edition",
        parsed.strftime("%Y-%m-%d"), parsed.strftime("%d-%m-%Y"), parsed.strftime("%d/%m/%Y"),
        f"{d2} {mon} {parsed.year}", f"{d1} {mon} {parsed.year}", f"{d2} {mon[:3]} {parsed.year}", f"{d1} {mon[:3]} {parsed.year}",
    ]


def _archive_urls() -> list[str]:
    return [KANPUR_ARCHIVE, f"{KANPUR_ARCHIVE}?page=2", f"{KANPUR_ARCHIVE}?page=3",
            f"{BASE_URL}/{CITY_SLUG}", f"{BASE_URL}/category/{CITY_SLUG}", f"{BASE_URL}/", f"{BASE_URL}/archive"]


def _candidate_links(archive_html: str) -> list[tuple[str, str]]:
    """(href, context) for every anchor; context = href + anchor text + title/alt attributes, lower-cased."""
    out: list[tuple[str, str]] = []
    for m in re.finditer(r'<a\b([^>]*)href=["\']([^"\']+)["\']([^>]*)>(.*?)</a>', archive_html, flags=re.I | re.S):
        href = m.group(2).strip()
        if href.startswith("javascript") or href.startswith("#"):
            continue
        text = re.sub(r"<[^>]+>", " ", m.group(4))
        ctx = " ".join([href, text, m.group(1), m.group(3)]).lower()
        ctx = re.sub(r"\s+", " ", ctx)
        ctx = re.sub(r"-{2,}", "-", ctx)          # site slugs sometimes carry "03-november--2026"
        out.append((href if href.startswith("http") else f"{BASE_URL}{href if href.startswith('/') else '/' + href}", ctx))
    # bare PDF links inside scripts / data attributes
    for m in re.finditer(r'["\']([^"\']*?/media/\d{4}-\d{2}/[^"\']+?\.pdf)["\']', archive_html, flags=re.I):
        href = m.group(1)
        out.append((href if href.startswith("http") else f"{BASE_URL}{href}", re.sub(r"-{2,}", "-", href.lower())))
    return out


def discover_issue_url(date_ymd: str, cookie_header: str = "") -> str:
    """Find the Kanpur City issue for the date. Returns a /view/… (or /edition/…) page URL,
    or a direct .pdf URL when only the full-edition PDF is linked."""
    variants = [v.lower() for v in _date_variants(date_ymd)]
    best_page, best_pdf = "", ""
    for archive_url in _archive_urls():
        try:
            archive_html = fetch_text(archive_url, cookie_header)
        except Exception as exc:
            logger.info("Amrit Vichar archive %s not readable: %s", archive_url, exc)
            continue
        for href, ctx in _candidate_links(archive_html):
            if CITY_WORD in ctx and ("dak" in ctx and "city" not in ctx) and CITY_SLUG.endswith("city"):
                continue                      # e.g. Kanpur Dak (rural) edition - not ours
            if not any(v in ctx for v in variants):
                continue
            if CITY_WORD not in ctx and CITY_WORD not in archive_url:
                continue
            if href.lower().endswith(".pdf"):
                best_pdf = best_pdf or href
            elif re.search(r"/(view|edition|epaper)/", href, flags=re.I):
                best_page = best_page or href
        if best_page or best_pdf:
            break
    if best_page:
        return best_page
    if best_pdf:
        return best_pdf
    # Last resort: historical direct URL
    parsed = dt.datetime.strptime(date_ymd, "%Y-%m-%d")
    return f"{BASE_URL}/edition/{parsed.day:02d}-{MONTHS[parsed.month - 1]}-{parsed.year}/18/kanpur-city"


PDF_CACHE = Path(__file__).resolve().parent / "pages" / "_amritvichar_pdf"


def _pages_from_pdf(pdf_url: str, date_ymd: str, cookie_header: str = "") -> list[dict[str, Any]]:
    """Download the full-edition PDF and render each page to a JPEG (needs PyMuPDF)."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        logger.error("Amrit Vichar: only a PDF is available for %s but PyMuPDF (pymupdf) is not installed", date_ymd)
        return []
    data = fetch_binary(pdf_url, cookie_header)
    day_dir = PDF_CACHE / date_ymd
    day_dir.mkdir(parents=True, exist_ok=True)
    pages: list[dict[str, Any]] = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        for i, pg in enumerate(doc, start=1):
            target = day_dir / f"p{i:02d}.jpg"
            if not target.exists():
                pix = pg.get_pixmap(matrix=fitz.Matrix(2.2, 2.2), alpha=False)   # ~160 dpi: enough for Hindi OCR
                pix.save(str(target))
            pages.append({
                "paper": "amritvichar", "edition": AMRIT_VICHAR_EDITION["slug"], "editionName": AMRIT_VICHAR_EDITION["name"],
                "pageId": f"av-pdf-{date_ymd}-{i}", "pageNo": i, "title": f"Page {i}",
                "pageUrl": pdf_url, "imageUrl": None, "imageFile": str(target), "totalPages": len(doc),
            })
    logger.info("Amrit Vichar %s: %d page(s) rendered from PDF %s", date_ymd, len(pages), pdf_url)
    return pages


def list_amrit_vichar_pages(date_ymd: str, cookie_header: str = "") -> list[dict[str, Any]]:
    issue_url = discover_issue_url(date_ymd, cookie_header)

    if issue_url.lower().endswith(".pdf"):
        return _pages_from_pdf(issue_url, date_ymd, cookie_header)

    try:
        html = fetch_text(issue_url, cookie_header)
    except Exception as exc:
        logger.warning("Failed to fetch Amrit Vichar issue (%s): %s", issue_url, exc)
        return []

    data = extract_epaper_data(html)
    pg_models = data.get("pgModels") or {}
    pages: list[dict[str, Any]] = []

    for key, pinfo in sorted(pg_models.items(), key=lambda x: int(x[1].get("pg_order") or x[0])):
        order = int(pinfo.get("pg_order") or key)
        att = pinfo.get("attachment") or {}
        filename = att.get("f_filename", "")
        folder = att.get("f_folder", "").strip("/")
        if folder.startswith("media/"):
            folder = folder.removeprefix("media/").strip("/")
        image_url = f"{BASE_URL}/media/{folder}/{filename}" if filename and folder else None

        pages.append({
            "paper": "amritvichar",
            "edition": AMRIT_VICHAR_EDITION["slug"],
            "editionName": "Amrit Vichar Kanpur",
            "pageId": str(pinfo.get("pg_id", f"av-{order}")),
            "pageNo": order,
            "title": str(pinfo.get("pg_title", f"Page {order}")),
            "pageUrl": issue_url,
            "imageUrl": image_url,
            "totalPages": len(pg_models),
        })

    if not pages:
        # The issue page may itself link the full-edition PDF instead of page images
        pdf_links = [h for h, _ in _candidate_links(html) if h.lower().endswith(".pdf")]
        if pdf_links:
            logger.info("Amrit Vichar %s: no page images in %s, using PDF %s", date_ymd, issue_url, pdf_links[0])
            return _pages_from_pdf(pdf_links[0], date_ymd, cookie_header)
        logger.warning("Amrit Vichar %s: issue page %s has no EpaperData/pages (site layout changed?)", date_ymd, issue_url)
    return pages


def ocr_image_crop(crop_img: Image.Image) -> str:
    if pytesseract is None:
        return ""
    try:
        w, h = crop_img.size
        if w < 600:
            scale = 600 / max(1, w)
            crop_img = crop_img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        gray = crop_img.convert("L")
        text = pytesseract.image_to_string(gray, lang="hin+eng")
        return text
    except Exception as exc:
        logger.warning("OCR crop error: %s", exc)
        return ""


def scan_amrit_vichar_page(
    page_info: dict[str, Any],
    keywords: list[str],
    clip_dir: Path,
    cookie_header: str = "",
) -> list[dict[str, Any]]:
    if Image is None:
        return []

    page_no = page_info["pageNo"]
    img_url = page_info.get("imageUrl")
    img_file = page_info.get("imageFile")
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] Processing Page {page_no}...", flush=True)

    if not img_url and not img_file:
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] No image URL for page {page_no}", flush=True)
        return []

    try:
        img_bytes = Path(img_file).read_bytes() if img_file else fetch_binary(img_url, cookie_header)
        page_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    except Exception as exc:
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] Error fetching image for page {page_no}: {exc}", flush=True)
        logger.error("Failed to fetch Amrit Vichar image for page %d: %s", page_no, exc)
        return []

    width, height = page_img.size

    # Stage 1: Quick full-page broadsheet OCR check
    screen_scale = min(1.0, OCR_TARGET_WIDTH / max(1, width))
    screen_w = int(width * screen_scale)
    screen_h = int(height * screen_scale)
    screen_img = page_img.resize((screen_w, screen_h), Image.Resampling.BILINEAR).convert("L")

    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] Page {page_no}: Running fast full-page OCR...", flush=True)
    page_ocr_text = ""
    if pytesseract is not None:
        try:
            page_ocr_text = pytesseract.image_to_string(screen_img, lang="hin+eng")
        except Exception as exc:
            logger.warning("Full page OCR error on page %d: %s", page_no, exc)

    page_matches = keyword_matches(page_ocr_text, keywords)
    if not page_matches:
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] Page {page_no}: No CSJMU keywords found on page (Fast Pass).", flush=True)
        return []

    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] Page {page_no}: Found potential matches {page_matches}! Running YOLO layout detection...", flush=True)

    # Stage 2: YOLO Layout Detection
    if MODEL_PATH.exists():
        try:
            detections = detect_layout(page_img, MODEL_PATH, AMRIT_VICHAR_CLASSES)
            print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] Page {page_no}: Detected {len(detections)} layout regions via YOLO.", flush=True)
        except Exception as exc:
            logger.error("ONNX detection failed for Amrit Vichar page %d: %s", page_no, exc)
            detections = []
    else:
        logger.warning("Amrit Vichar layout model not found at %s", MODEL_PATH)
        detections = []

    # Valid candidate classes: article, brief, notice
    target_classes = {"article", "brief", "notice"}
    article_boxes = [d["bbox"] for d in detections if d.get("className") in target_classes]
    if not article_boxes:
        article_boxes = [{"x0": 0, "y0": 0, "x1": width, "y1": height}]

    results: list[dict[str, Any]] = []
    clip_dir.mkdir(parents=True, exist_ok=True)

    for idx, box in enumerate(article_boxes):
        x0 = max(0, int(box["x0"]))
        y0 = max(0, int(box["y0"]))
        x1 = min(width, int(box["x1"]))
        y1 = min(height, int(box["y1"]))
        if (x1 - x0) < 50 or (y1 - y0) < 50:
            continue

        crop = page_img.crop((x0, y0, x1, y1))
        ocr_text = ocr_image_crop(crop)
        matched = keyword_matches(ocr_text, keywords)
        if not matched:
            continue

        ctx = analyze_csjmu_context(ocr_text, matched)
        if ctx["status"] == "rejected":
            continue

        # Save clipping image
        clip_filename = f"amritvichar_p{page_no}_{idx}_{int(dt.datetime.now().timestamp())}.jpg"
        clip_path = clip_dir / clip_filename
        crop.save(clip_path, "JPEG", quality=90)

        title_line = (ocr_text.strip().split("\n")[0] if ocr_text.strip() else f"Amrit Vichar Article Page {page_no}")[:100]
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amrit Vichar] Page {page_no}: Extracted article '{title_line}' (Confidence: {ctx['confidence']}%)", flush=True)

        results.append({
            "paper": {"name": "Amrit Vichar", "slug": "amritvichar"},
            "edition": {"name": AMRIT_VICHAR_EDITION["name"].replace("Amrit Vichar ", ""), "slug": AMRIT_VICHAR_EDITION["slug"]},
            "page": {
                "edition": AMRIT_VICHAR_EDITION["slug"],
                "editionName": AMRIT_VICHAR_EDITION["name"],
                "pageId": page_info.get("pageId", f"amritvichar-{page_no}"),
                "pageNo": page_no,
                "title": f"Page {page_no}",
            },
            "storyid": f"amritvichar-{page_no}-{idx}",
            "title": title_line,
            "snippet": (ocr_text[:250] + "...") if len(ocr_text) > 250 else ocr_text,
            "text": ocr_text,
            "matchedKeywords": matched,
            "localImage": f"/clippings/{clip_filename}",
            "clippingUrl": None,
            "bbox": {"left": x0, "top": y0, "right": x1, "bottom": y1},
            "confidence": f"{ctx['confidence']}%",
            "reason": "; ".join(ctx["reasons"][:3]),
        })

    return results


def diagnose(date_ymd: str) -> None:
    """python amrit_vichar_scraper.py --diagnose 2026-11-03  -> prints what the site offers (send this output for support)."""
    print("Amrit Vichar diagnosis for", date_ymd)
    print("date variants:", _date_variants(date_ymd))
    for url in _archive_urls():
        try:
            html = fetch_text(url)
        except Exception as exc:
            print(f"\n[{url}] ERROR {exc}")
            continue
        links = _candidate_links(html)
        kan = [(h, c[:90]) for h, c in links if CITY_WORD in c]
        print(f"\n[{url}] {len(html)} bytes, {len(links)} links, {len(kan)} mention kanpur; EpaperData={'yes' if 'const EpaperData' in html else 'no'}")
        for h, c in kan[:12]:
            print("   ", h, "|", c)
    issue = discover_issue_url(date_ymd)
    print("\nchosen issue URL:", issue)
    pages = list_amrit_vichar_pages(date_ymd)
    print("pages found:", len(pages), [p.get("imageUrl") or p.get("imageFile") for p in pages[:3]])


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if len(sys.argv) >= 2 and sys.argv[1] == "--diagnose":
        diagnose(sys.argv[2] if len(sys.argv) > 2 else dt.date.today().isoformat())
