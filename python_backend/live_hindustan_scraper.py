# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""
Live Hindustan academic-news adapter.

This module is designed to plug into an existing newspaper-search application.
It discovers news from publisher-authorized RSS/Atom feeds or other feeds for
which the institution has permission. It does NOT bypass subscriptions,
download protected e-paper page images, defeat access controls, or scrape
subscription-only content.

Configuration:
    Set LIVE_HINDUSTAN_FEEDS to one or more authorized RSS/Atom feed URLs,
    separated by semicolons.

Example (PowerShell):
    $env:LIVE_HINDUSTAN_FEEDS = "https://publisher.example/authorized-feed.xml"

Expected reusable project helpers (optional):
    unified_keywords.keyword_matches(text, keywords)
    unified_keywords.analyze_csjmu_context(text, matched_keywords)

The functions below use the same general calling pattern as the Amar Ujala
module, so the main application can import this file without changing its
other newspaper modules.
"""

from __future__ import annotations

import datetime as dt
import html
import logging
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    import requests
except ImportError:
    requests = None

try:
    from unified_keywords import analyze_csjmu_context, keyword_matches
except ImportError:
    analyze_csjmu_context = None
    keyword_matches = None

logger = logging.getLogger("live_hindustan_scraper")

EPAPER_BASE = "https://epaper.livehindustan.com"
EPBETA_BASE = "https://epbeta.livehindustan.com"
EPAPER_INHOUSE_BASE = "https://epaperinhouse.livehindustan.com"

NEWSPAPER_NAME = "Hindustan"
PAPER_SLUG = "livehindustan"
EDITION_CODE = "kanpur"
EDITION_NAME = "Hindustan Kanpur"

USER_AGENT = "CSJMU-Academic-News-Discovery/1.0 (institutional research; contact library)"
REQUEST_TIMEOUT = 20


def _configured_feed_urls() -> list[str]:
    raw = os.getenv("LIVE_HINDUSTAN_FEEDS", "").strip()
    return [item.strip() for item in raw.split(";") if item.strip()]


def _is_http_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except Exception:
        return False


def live_hindustan_date_for_api(date_str: str) -> str:
    """Validate and return YYYY-MM-DD."""
    return dt.datetime.strptime(date_str, "%Y-%m-%d").strftime("%Y-%m-%d")


def build_page_url(date_str: str, page_no: int = 1) -> str:
    """
    Return the public edition landing-page URL for reference only.
    This URL is not used to evade a subscription or fetch protected page art.
    """
    date_value = live_hindustan_date_for_api(date_str)
    return f"{EPAPER_BASE}/edition/{EDITION_CODE}?date={date_value}&page={int(page_no)}"


def _fetch_feed(feed_url: str) -> bytes:
    if not _is_http_url(feed_url):
        raise ValueError(f"Invalid feed URL: {feed_url!r}")

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
    }

    if requests is not None:
        response = requests.get(feed_url, headers=headers, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return response.content

    request = urllib.request.Request(feed_url, headers=headers)
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
        return response.read()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, names: set[str]) -> str:
    for child in element.iter():
        if _local_name(child.tag) in names and child.text:
            value = child.text.strip()
            if value:
                return value
    return ""


def _entry_link(element: ET.Element) -> str:
    # RSS <link> or Atom <link href="...">.
    for child in list(element):
        if _local_name(child.tag) == "link":
            href = child.attrib.get("href", "").strip()
            if href:
                return href
            if child.text and child.text.strip():
                return child.text.strip()
    return ""


def _parse_date(value: str) -> dt.date | None:
    if not value:
        return None

    value = value.strip()
    try:
        parsed = parsedate_to_datetime(value)
        return parsed.date()
    except Exception:
        pass

    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except Exception:
        pass

    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(value[:10], fmt).date()
        except Exception:
            continue

    return None


def _clean_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _parse_feed(xml_bytes: bytes, feed_url: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_bytes)
    entries = [
        element for element in root.iter()
        if _local_name(element.tag) in {"item", "entry"}
    ]

    records: list[dict[str, Any]] = []
    for entry in entries:
        title = _clean_text(_child_text(entry, {"title"}))
        description = _clean_text(
            _child_text(entry, {"description", "summary", "content", "encoded"})
        )
        link = _entry_link(entry)
        published_raw = _child_text(
            entry, {"pubdate", "published", "updated", "date", "issued"}
        )
        published_date = _parse_date(published_raw)

        if not title or not _is_http_url(link):
            continue

        records.append({
            "title": title,
            "description": description,
            "articleUrl": link,
            "publishedRaw": published_raw,
            "publishedDate": published_date.isoformat() if published_date else "",
            "feedUrl": feed_url,
        })

    return records


def live_hindustan_list_pages(
    date_ymd: str,
    feed_urls: list[str] | None = None,
    cookie_header: str = "",
) -> list[dict[str, Any]]:
    """
    Discover items published on date_ymd from configured, authorized feeds.

    `cookie_header` is accepted only for call-signature compatibility and is
    deliberately not used. Do not supply login cookies or subscription tokens.
    """
    target_date = dt.date.fromisoformat(live_hindustan_date_for_api(date_ymd))
    urls = feed_urls if feed_urls is not None else _configured_feed_urls()

    if not urls:
        logger.warning(
            "No authorized Live Hindustan RSS/Atom feed configured. "
            "Set LIVE_HINDUSTAN_FEEDS or pass feed_urls."
        )
        return []

    pages: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for feed_url in urls:
        try:
            for item in _parse_feed(_fetch_feed(feed_url), feed_url):
                if item["publishedDate"] != target_date.isoformat():
                    continue
                if item["articleUrl"] in seen_urls:
                    continue

                seen_urls.add(item["articleUrl"])
                pages.append({
                    "paper": PAPER_SLUG,
                    "edition": EDITION_CODE,
                    "editionName": EDITION_NAME,
                    "pageId": f"livehindustan-{target_date:%Y%m%d}-{len(pages) + 1:03d}",
                    "pageNo": len(pages) + 1,
                    "title": item["title"],
                    "pageUrl": item["articleUrl"],
                    "articleUrl": item["articleUrl"],
                    "publishedDate": item["publishedDate"],
                    "description": item["description"],
                    "feedUrl": item["feedUrl"],
                    "contentType": "authorized_feed_item",
                    "totalPages": None,
                })
        except Exception as exc:
            logger.warning("Could not read configured feed %s: %s", feed_url, exc)

    return pages


def _match_keywords(text: str, keywords: list[str]) -> list[str]:
    if keyword_matches is not None:
        try:
            return keyword_matches(text, keywords)
        except Exception:
            logger.exception("unified_keywords.keyword_matches failed")

    normalized = (text or "").casefold()
    return [word for word in keywords if word and word.casefold() in normalized]


def scan_live_hindustan_page(
    page_info: dict[str, Any],
    keywords: list[str],
    clip_dir: Path | str | None = None,
    cookie_header: str = "",
) -> list[dict[str, Any]]:
    """
    Convert one authorized feed item into the common news-result structure.

    This intentionally processes feed title/description only. It does not
    fetch the linked article body or e-paper page image. The original publisher
    URL is supplied so the reader can visit the source.
    """
    title = _clean_text(str(page_info.get("title", "")))
    description = _clean_text(str(page_info.get("description", "")))
    article_url = str(page_info.get("articleUrl") or page_info.get("pageUrl") or "")
    searchable_text = " ".join(part for part in (title, description) if part)

    if not title or not _is_http_url(article_url):
        return []

    matched = _match_keywords(searchable_text, keywords)
    if not matched:
        return []

    context = {
        "status": "accepted",
        "confidence": 60,
        "reasons": ["Matched permitted RSS/Atom headline or description."],
    }

    if analyze_csjmu_context is not None:
        try:
            candidate = analyze_csjmu_context(searchable_text, matched)
            if isinstance(candidate, dict):
                context.update(candidate)
        except Exception:
            logger.exception("unified_keywords.analyze_csjmu_context failed")

    if context.get("status") == "rejected":
        return []

    date_value = page_info.get("publishedDate", "")
    page_no = page_info.get("pageNo", 1)
    story_id = page_info.get("pageId") or f"livehindustan-{date_value}-{page_no}"

    return [{
        "paper": {"name": NEWSPAPER_NAME, "slug": PAPER_SLUG},
        "edition": {"name": "Kanpur", "slug": EDITION_CODE},
        "page": {
            "edition": EDITION_CODE,
            "editionName": EDITION_NAME,
            "pageId": page_info.get("pageId", story_id),
            "pageNo": page_no,
            "title": title,
        },
        "storyid": story_id,
        "title": title,
        "snippet": description[:400],
        "text": searchable_text,
        "matchedKeywords": matched,
        "localImage": None,
        "clippingUrl": article_url,
        "sourceUrl": article_url,
        "publishedDate": date_value,
        "contentType": "authorized_feed_item",
        "bbox": None,
        "confidence": f"{context.get('confidence', 60)}%",
        "reason": "; ".join(context.get("reasons", [])[:3]),
    }]


# Compatibility aliases for applications that use a generic newspaper API.
list_live_hindustan_pages = live_hindustan_list_pages
scan_live_hindustan_article = scan_live_hindustan_page
