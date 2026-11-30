# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Scraper & OCR pipeline for Amar Ujala Kanpur Edition."""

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
from urllib.parse import urlparse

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

from layout_detector import AMAR_UJALA_CLASSES, detect_layout
from unified_keywords import analyze_csjmu_context, keyword_matches, normalize_text

logger = logging.getLogger("amar_ujala_scraper")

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

BASE_URL = "https://epaper.amarujala.com"
CITY_CODE = "kanpur-city"
SECTION = "my-city"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:139.0) Gecko/20100101 Firefox/139.0"

MODEL_PATH = Path(__file__).resolve().parent / "models" / "amar-ujala-layout" / "best.onnx"
OCR_TARGET_WIDTH = 1400

AMAR_UJALA_EDITION = {
    "slug": "kanpur-city",
    "name": "Amar Ujala Kanpur",
    "display": "Amar Ujala (Kanpur City)",
}


def configure(edition_slug: str, edition_name: str) -> None:
    """Set the city edition from the Newspapers settings page (default: Kanpur City)."""
    global CITY_CODE
    CITY_CODE = (edition_slug or "kanpur-city").strip().lower()
    AMAR_UJALA_EDITION.update({"slug": CITY_CODE, "name": f"Amar Ujala {edition_name or 'Kanpur'}", "display": f"Amar Ujala ({edition_name or 'Kanpur City'})"})


def amar_ujala_date_for_api(date_str: str) -> str:
    return date_to_slug(date_str)


def amar_ujala_list_pages(date_ymd: str, cookie_header: str = "") -> list[dict[str, Any]]:
    return list_amar_ujala_pages(date_ymd, cookie_header)



def date_to_slug(date_str: str) -> str:
    clean = date_str.replace("-", "")
    if len(clean) == 8:
        return clean
    parsed = dt.datetime.strptime(date_str, "%Y-%m-%d")
    return parsed.strftime("%Y%m%d")


def get_headers(cookie_header: str = "") -> dict[str, str]:
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*,*/*;q=0.8",
        "Accept-Language": "hi-IN,hi;q=0.9,en-US;q=0.7,en;q=0.6",
        "User-Agent": USER_AGENT,
    }
    if cookie_header:
        headers["Cookie"] = cookie_header
    return headers


def fetch_text(url: str, cookie_header: str = "") -> str:
    headers = get_headers(cookie_header)
    if session is not None:
        resp = session.get(url, headers=headers, timeout=(6, 20))
        resp.raise_for_status()
        return resp.text
    if requests is not None:
        resp = requests.get(url, headers=headers, timeout=(6, 20))
        resp.raise_for_status()
        return resp.text
    import urllib.request
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch_binary(url: str, cookie_header: str = "") -> bytes:
    headers = get_headers(cookie_header)
    headers["Origin"] = BASE_URL
    headers["Referer"] = f"{BASE_URL}/"
    if session is not None:
        resp = session.get(url, headers=headers, timeout=(6, 30))
        resp.raise_for_status()
        return resp.content
    if requests is not None:
        resp = requests.get(url, headers=headers, timeout=(6, 30))
        resp.raise_for_status()
        return resp.content
    import urllib.request
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def decode_html(input_str: str) -> str:
    return (
        input_str.replace("&quot;", '"')
        .replace("&#039;", "'")
        .replace("&amp;", "&")
        .replace("\\/", "/")
    )


def parse_page_html(html_text: str, page_num: int) -> tuple[str, int]:
    image_match = (
        re.search(r'id=["\']_image_link["\'][^>]*data-value=["\']([^"\']+)["\']', html_text, re.I)
        or re.search(r'<img[^>]+id=["\']cropbox["\'][^>]+src=["\']([^"\']+)["\']', html_text, re.I)
        or re.search(r'data-src=["\']([^"\']+\.(?:jpg|jpeg|png|webp)[^"\']*)["\']', html_text, re.I)
    )
    total_match = (
        re.search(r'id=["\']_total-page-no["\']>\s*([^<]+)', html_text, re.I)
        or re.search(r'id=["\']_total_page["\']>\s*([^<]+)', html_text, re.I)
        or re.search(r'totalPage\s*=\s*["\'](\d+)["\']', html_text, re.I)
    )
    if not image_match:
        raise ValueError(f"Could not find image link for Amar Ujala page {page_num}")
    img_url = decode_html(image_match.group(1))
    total_pages = int(total_match.group(1).strip()) if total_match else 1
    return img_url, total_pages


def list_amar_ujala_pages(date_ymd: str, cookie_header: str = "") -> list[dict[str, Any]]:
    date_slug = date_to_slug(date_ymd)
    first_url = f"{BASE_URL}/{CITY_CODE}/{SECTION}/{date_slug}/01.html?format=img&ed_code={CITY_CODE}"
    try:
        html = fetch_text(first_url, cookie_header)
        img_url, total_pages = parse_page_html(html, 1)
    except Exception as exc:
        logger.warning("Failed to fetch Amar Ujala issue metadata for %s: %s", date_ymd, exc)
        # Early-morning graceful fallback: if requested date hasn't been uploaded yet, check yesterday
        try:
            yesterday_ymd = (dt.datetime.strptime(date_ymd, "%Y-%m-%d") - dt.timedelta(days=1)).strftime("%Y-%m-%d")
            y_slug = date_to_slug(yesterday_ymd)
            y_url = f"{BASE_URL}/{CITY_CODE}/{SECTION}/{y_slug}/01.html?format=img&ed_code={CITY_CODE}"
            logger.info("Falling back to yesterday's Amar Ujala edition: %s", yesterday_ymd)
            html = fetch_text(y_url, cookie_header)
            img_url, total_pages = parse_page_html(html, 1)
            date_slug = y_slug
        except Exception:
            return []

    pages = []
    for p in range(1, total_pages + 1):
        p_str = f"{p:02d}"
        page_url = f"{BASE_URL}/{CITY_CODE}/{SECTION}/{date_slug}/{p_str}.html?format=img&ed_code={CITY_CODE}"
        pages.append({
            "paper": "amarujala",
            "edition": AMAR_UJALA_EDITION["slug"],
            "editionName": AMAR_UJALA_EDITION["name"],
            "pageId": f"amarujala-{date_slug}-{p_str}",
            "pageNo": p,
            "title": f"Page {p}",
            "pageUrl": page_url,
            "imageUrl": img_url if p == 1 else None,
            "totalPages": total_pages,
        })
    return pages


def ocr_image_crop(crop_img: Image.Image) -> str:
    if pytesseract is None:
        return ""
    try:
        # Preprocess crop: convert to grayscale, upscale slightly if small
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


def scan_amar_ujala_page(
    page_info: dict[str, Any],
    keywords: list[str],
    clip_dir: Path,
    cookie_header: str = "",
) -> list[dict[str, Any]]:
    if Image is None:
        return []

    page_no = page_info["pageNo"]
    page_url = page_info.get("pageUrl")
    img_url = page_info.get("imageUrl")
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Processing Page {page_no}...", flush=True)

    if not img_url and page_url:
        try:
            html = fetch_text(page_url, cookie_header)
            img_url, _ = parse_page_html(html, page_no)
        except Exception as exc:
            print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Error loading page {page_no} HTML: {exc}", flush=True)
            logger.error("Failed to load Amar Ujala page %d: %s", page_no, exc)
            return []

    if not img_url:
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] No image URL for page {page_no}", flush=True)
        return []

    try:
        img_bytes = fetch_binary(img_url, cookie_header)
        page_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    except Exception as exc:
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Error fetching image for page {page_no}: {exc}", flush=True)
        logger.error("Failed to fetch Amar Ujala image for page %d: %s", page_no, exc)
        return []

    width, height = page_img.size

    # Stage 1: Quick full-page broadsheet OCR check
    # Downscale for high-speed page-level screening
    screen_scale = min(1.0, OCR_TARGET_WIDTH / max(1, width))
    screen_w = int(width * screen_scale)
    screen_h = int(height * screen_scale)
    screen_img = page_img.resize((screen_w, screen_h), Image.Resampling.BILINEAR).convert("L")
    
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Page {page_no}: Running fast full-page OCR...", flush=True)
    page_ocr_text = ""
    if pytesseract is not None:
        try:
            page_ocr_text = pytesseract.image_to_string(screen_img, lang="hin+eng")
        except Exception as exc:
            logger.warning("Full page OCR error on page %d: %s", page_no, exc)

    page_matches = keyword_matches(page_ocr_text, keywords)
    if not page_matches:
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Page {page_no}: No CSJMU keywords found on page (Fast Pass).", flush=True)
        return []

    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Page {page_no}: Found potential matches {page_matches}! Running YOLO layout detection...", flush=True)

    # Stage 2: YOLO Layout Detection
    if MODEL_PATH.exists():
        try:
            detections = detect_layout(page_img, MODEL_PATH, AMAR_UJALA_CLASSES)
            print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Page {page_no}: Detected {len(detections)} layout regions via YOLO.", flush=True)
        except Exception as exc:
            logger.error("ONNX detection failed for Amar Ujala page %d: %s", page_no, exc)
            detections = []
    else:
        logger.warning("Amar Ujala layout model not found at %s", MODEL_PATH)
        detections = []

    article_boxes = [d["bbox"] for d in detections if d.get("className") == "article"]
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
        date_slug = date_to_slug(page_info.get("pageId", "20260911").split("-")[1] if "-" in page_info.get("pageId", "") else "run")
        clip_filename = f"amarujala_p{page_no}_{idx}_{int(dt.datetime.now().timestamp())}.jpg"
        clip_path = clip_dir / clip_filename
        crop.save(clip_path, "JPEG", quality=90)

        title_line = (ocr_text.strip().split("\n")[0] if ocr_text.strip() else f"Amar Ujala Article Page {page_no}")[:100]
        print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] [Amar Ujala] Page {page_no}: Extracted article '{title_line}' (Confidence: {ctx['confidence']}%)", flush=True)

        results.append({
            "paper": {"name": "Amar Ujala", "slug": "amarujala"},
            "edition": {"name": AMAR_UJALA_EDITION["name"].replace("Amar Ujala ", ""), "slug": AMAR_UJALA_EDITION["slug"]},
            "page": {
                "edition": AMAR_UJALA_EDITION["slug"],
                "editionName": AMAR_UJALA_EDITION["name"],
                "pageId": page_info.get("pageId", f"amarujala-{page_no}"),
                "pageNo": page_no,
                "title": f"Page {page_no}",
            },
            "storyid": f"amarujala-{page_no}-{idx}",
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
