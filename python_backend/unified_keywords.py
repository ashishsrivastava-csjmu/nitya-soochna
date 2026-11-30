# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Unified context scoring, Devanagari text normalization, and fuzzy keyword matching."""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any

try:
    from rapidfuzz import fuzz
except ImportError:
    fuzz = None

import json
import threading
from pathlib import Path

# ---------------------------------------------------------------------------
# Editable keyword groups.
#
# All four groups below can be changed from the dashboard (Admin -> Keyword
# Manager). They are stored in settings.json under "keywords" and loaded with
# apply_keyword_settings(). The module-level lists further down are mutated IN
# PLACE so that every module that imported them keeps seeing the live values.
# ---------------------------------------------------------------------------

DEFAULT_KEYWORD_GROUPS: dict[str, Any] = {
    # Names of the university itself (any spelling, any script). A story must
    # contain one of these or a person below to be accepted.
    "university_names": [
        "CSJMU",
        "CSJM University",
        "सीएसजेएमयू",
        "सीएसजेएम",
        "छत्रपति शाहू जी महाराज विश्वविद्यालय",
        "छत्रपति शाहूजी महाराज विश्वविद्यालय",
        "छत्रपति शाहू जी महाराज",
        "छत्रपति शाहूजी महाराज",
        "शाहू जी महाराज विश्वविद्यालय",
        "कानपुर विश्वविद्यालय",
        "कानपुर विवि",
        "कानपुर यूनिवर्सिटी",
        "छशिमवि",
    ],
    # Office holders. Change these when a person changes.
    "people": [
        "प्रो. विनय कुमार पाठक",
        "प्रो विनय कुमार पाठक",
        "विनय कुमार पाठक",
        "विनय पाठक",
        "Vinay Pathak",
    ],
    # Generic words that only ADD confidence when a name above is present.
    "context_words": [
        "विश्वविद्यालय",
        "विवि",
        "यूनिवर्सिटी",
        "कुलपति",
        "प्रति कुलपति",
        "कुलसचिव",
        "रजिस्ट्रार",
        "महाविद्यालय",
        "कॉलेज",
    ],
    # Other institutions whose news must NOT be mistaken for ours.
    "ignore_institutions": [
        "एचबीटीयू",
        "एच बी टी यू",
        "HBTU",
        "हरकोर्ट बटलर",
        "हर्कोर्ट बटलर",
        "Harcourt Butler",
        "तकनीकी विश्वविद्यालय",
        "सीएसए विवि",
        "सीएसएविवि",
        "सीएसए",
        "चंद्रशेखर आजाद",
        "चन्द्रशेखर आजाद",
        "कृषि विश्वविद्यालय",
        "कृषि एवं प्रौद्योगिकी विश्वविद्यालय",
        "आईआईटी कानपुर",
        "IIT Kanpur",
        "आगरा विश्वविद्यालय",
        "लखनऊ विश्वविद्यालय",
    ],
    # When true, pages/stories that contain only context words (no name) are
    # also examined. Slower and produces more false hits; off by default.
    "context_words_trigger": False,
}

# Live lists (mutated in place by apply_keyword_settings)
DEFAULT_KEYWORDS: list[str] = []          # trigger keywords used for matching
STRONG_IDENTITY: list[str] = []           # names + people
GENERIC_TARGET_KEYWORDS: list[str] = []   # context words (never sufficient alone)
UNIVERSITY_CONTEXT: list[str] = []        # context words + a few fixed extras
COMPETING_UNIVERSITY_CONTEXT: list[str] = []
KEYWORD_GROUPS: dict[str, Any] = {}
_KEYWORD_LOCK = threading.Lock()
SETTINGS_PATH = Path(__file__).resolve().parent / "settings.json"


def _clean_list(values: Any) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values or []:
        text = str(v).strip()
        if not text:
            continue
        key = normalize_text(text)
        if key and key not in seen:
            seen.add(key)
            out.append(text)
    return out


def merged_keyword_groups(saved: dict[str, Any] | None) -> dict[str, Any]:
    """Return the saved groups with defaults filled in for anything missing."""
    groups: dict[str, Any] = {}
    saved = saved if isinstance(saved, dict) else {}
    for key, default in DEFAULT_KEYWORD_GROUPS.items():
        if isinstance(default, bool):
            groups[key] = bool(saved.get(key, default))
        else:
            value = saved.get(key)
            groups[key] = _clean_list(value) if isinstance(value, list) else list(default)
    return groups


def apply_keyword_settings(saved: dict[str, Any] | None) -> dict[str, Any]:
    """Rebuild the live keyword lists from a settings 'keywords' object."""
    groups = merged_keyword_groups(saved)
    names = groups["university_names"]
    people = groups["people"]
    context = groups["context_words"]
    ignore = groups["ignore_institutions"]
    triggers = _clean_list(names + people + (context if groups["context_words_trigger"] else []))
    with _KEYWORD_LOCK:
        KEYWORD_GROUPS.clear()
        KEYWORD_GROUPS.update(groups)
        DEFAULT_KEYWORDS[:] = triggers
        STRONG_IDENTITY[:] = _clean_list(names + people)
        GENERIC_TARGET_KEYWORDS[:] = list(context)
        UNIVERSITY_CONTEXT[:] = _clean_list(context + ["महाविद्यालय", "कॉलेज", "रजिस्ट्रार"])
        COMPETING_UNIVERSITY_CONTEXT[:] = list(ignore)
    return groups


def load_keyword_settings_from_disk() -> dict[str, Any]:
    saved = None
    try:
        if SETTINGS_PATH.exists():
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            saved = data.get("keywords") if isinstance(data, dict) else None
    except Exception:
        saved = None
    return apply_keyword_settings(saved)


ACADEMIC_ACTIVITY = [
    "रिजल्ट",
    "परिणाम",
    "प्रवेश",
    "परीक्षा",
    "सेमेस्टर",
    "डिग्री",
    "छात्र",
    "छात्रा",
    "छात्रों",
    "छात्राओं",
    "शिक्षक",
    "शिक्षिका",
    "दीक्षांत",
    "पाठ्यक्रम",
    "प्रवेश पत्र",
    "एडमिशन",
    "शोध",
    "कॉन्फ्रेंस",
    "समारोह",
    "प्रतियोगिता",
    "विजेता",
    "जीता",
    "जीत",
    "अव्वल",
    "पुरस्कार",
    "खिताब",
    "हैकथॉन",
    "प्रतिभाग",
    "टीम",
]

REFERENCE_ONLY_HINTS = [
    "पता",
    "संपर्क",
    "मोबाइल",
    "निवेदक",
    "विज्ञापन",
    "कार्यालय",
    "निवास",
    "आमंत्रण",
    "शुभकामना",
]


def repair_hindi_mojibake(value: str) -> str:
    if not re.search(r"[àâÂ][\s\S]*[¤¥€]", value):
        return value
    try:
        raw_bytes = bytes([ord(c) & 0xFF for c in value])
        repaired = raw_bytes.decode("utf-8")
        orig_signals = len(re.findall(r"[\u0900-\u097F]", value))
        rep_signals = len(re.findall(r"[\u0900-\u097F]", repaired))
        return repaired if rep_signals > orig_signals else value
    except Exception:
        return value


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    text = repair_hindi_mojibake(text)
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\u200c", "").replace("\u200d", "")
    text = text.lower()
    text = re.sub(r"[|।,.;:!?()[\]{}\"'\-_/\\]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def keyword_matches(text: str, keywords: list[str] | None = None) -> list[str]:
    target_keywords = keywords or DEFAULT_KEYWORDS
    normalized = normalize_text(text)
    matches: set[str] = set()

    for keyword in target_keywords:
        needle = normalize_text(keyword)
        if not needle:
            continue
        is_short = len(needle) <= 4 and bool(re.search(r"[\u0900-\u097F]", needle))
        if is_short:
            pattern = rf"(?:^|\s){re.escape(needle)}(?:\s|$)"
            if re.search(pattern, normalized):
                matches.add(keyword)
        else:
            if needle in normalized:
                matches.add(keyword)
            elif fuzz is not None and len(needle) >= 6:
                # Fuzzy ratio check for OCR typos in Hindi/English
                ratio = fuzz.partial_ratio(needle, normalized)
                if ratio >= 88:
                    matches.add(keyword)

    if re.search(r"\bcsjmu\b", text, re.IGNORECASE):
        matches.add("CSJMU")

    return sorted(matches)


def count_matches(text: str, values: list[str]) -> list[str]:
    normalized = normalize_text(text)
    found = []
    for val in values:
        norm_val = normalize_text(val)
        if norm_val and norm_val in normalized:
            found.append(val)
    return found


def analyze_csjmu_context(text: str, matched_keywords: list[str]) -> dict[str, Any]:
    strong = count_matches(text, STRONG_IDENTITY)
    university = count_matches(text, UNIVERSITY_CONTEXT)
    competing = count_matches(text, COMPETING_UNIVERSITY_CONTEXT)
    activity = count_matches(text, ACADEMIC_ACTIVITY)
    reference_hints = count_matches(text, REFERENCE_ONLY_HINTS)

    generic_keyword_matches = [
        kw for kw in matched_keywords
        if any(normalize_text(gen) == normalize_text(kw) for gen in GENERIC_TARGET_KEYWORDS)
    ]
    only_generic = bool(matched_keywords and len(generic_keyword_matches) == len(matched_keywords))
    reasons: list[str] = []
    score = 0

    if strong:
        score += len(strong) * 4
        reasons.append(f"strong CSJMU identity: {', '.join(strong)}")

    if competing:
        score -= len(competing) * 5
        reasons.append(f"competing university context: {', '.join(competing[:4])}")

    if university:
        score += len(university) * 2
        reasons.append(f"university context: {', '.join(university[:4])}")

    if activity:
        score += len(activity)
        reasons.append(f"academic/news activity: {', '.join(activity[:4])}")

    if reference_hints:
        score -= len(reference_hints)
        reasons.append(f"reference-only hints: {', '.join(reference_hints[:3])}")

    if matched_keywords:
        reasons.append(f"matched target keywords: {', '.join(matched_keywords)}")

    if only_generic and not strong:
        score -= 4
        reasons.append("generic university keyword without specific CSJMU identity")

    has_identity = len(strong) > 0
    looks_like_ref = len(reference_hints) >= 2 and len(activity) == 0
    looks_like_competing = len(competing) > 0 and not has_identity

    # If CSJMU identity is present, check whether competing mentions are merely venue/competitor context
    # (e.g. CSJMU team won competition organized at HBTU)
    has_csjmu_activity = has_identity and (len(activity) >= 1 or len(university) >= 1)
    
    if has_identity and not looks_like_ref:
        if looks_like_competing:
            status = "rejected"
            confidence_val = max(0, 30 + score * 5)
        elif competing and has_csjmu_activity:
            # CSJMU team/students participating or winning at another campus/university
            status = "accepted"
            reasons.append("accepted as multi-institution event/competition with CSJMU participation")
            confidence_val = min(100, max(65, 55 + score * 5))
        elif competing and not has_csjmu_activity and len(strong) < 2:
            status = "rejected"
            confidence_val = max(0, 30 + score * 5)
        elif score >= 4:
            status = "accepted"
            confidence_val = min(100, 50 + score * 7)
        else:
            status = "accepted"
            confidence_val = min(90, 50 + score * 6)
    elif matched_keywords and score >= 4 and not looks_like_competing and not only_generic:
        status = "review"
        confidence_val = min(85, 40 + score * 6)
    else:
        status = "rejected"
        confidence_val = max(0, 30 + score * 5)

    if not has_identity:
        # Without the university's own name (or a listed person) a story is never
        # confident enough to be reported automatically.
        confidence_val = min(confidence_val, 45)

    return {
        "status": status,
        "confidence": confidence_val,
        "reasons": reasons,
        "hasStrongIdentity": has_identity,
        "hasCompetingUniversity": bool(competing),
        "onlyGenericKeywords": only_generic,
        "score": score,
    }


# Build the live lists as soon as the module is imported.
load_keyword_settings_from_disk()
