# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Keyword-anchored article cropping - the fallback when no article map / layout model region fits.

How it works (no training data needed, works on any newspaper):
  1. OCR the page with word boxes and find the lines that mention a keyword (the "anchors").
  2. Starting from the anchor line, grow a rectangle outward until it meets white space that runs along the
     whole side (a column gutter, the gap between two stories) or a printed rule line.
  3. OCR the grown rectangle, confirm the keyword is still inside, and save it as the clipping.
This gives a story-sized cut instead of the whole page.
"""
from __future__ import annotations

import logging
import re
from typing import Any

import numpy as np

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None

logger = logging.getLogger("anchor_crop")

MAX_W_FRAC, MAX_H_FRAC = 0.62, 0.58       # a story is never wider/taller than this share of the page
H_GAP, V_GAP = 7, 18                      # px of blank space that count as a column gutter / story gap (at ~1400px width)


def _binarize(img) -> np.ndarray:
    g = np.asarray(img.convert("L"), dtype=np.uint8)
    # adaptive-ish threshold: ink = clearly darker than the local page tone
    white = int(np.percentile(g, 90))
    thr = max(90, min(170, white - 90))
    return (g < thr)


def _scale(img) -> float:
    return img.width / 1400.0


def ocr_lines(img, lang: str = "hin+eng") -> list[dict[str, Any]]:
    """Text lines with boxes: [{'text','x0','y0','x1','y1'}]."""
    if pytesseract is None:
        return []
    data = pytesseract.image_to_data(img.convert("L"), lang=lang, output_type=pytesseract.Output.DICT)
    lines: dict[tuple, dict[str, Any]] = {}
    for i, word in enumerate(data["text"]):
        if not str(word).strip():
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        lines.setdefault(key, {"boxes": []})["boxes"].append((x, y, w, h, str(word)))
    out = []
    for ln in lines.values():
        # Tesseract sometimes joins one headline across neighbouring columns: split at wide horizontal gaps
        ws = sorted(ln["boxes"], key=lambda b: b[0])
        h = max(1, int(np.median([b[3] for b in ws])))
        groups, cur = [], [ws[0]]
        for b in ws[1:]:
            if b[0] - (cur[-1][0] + cur[-1][2]) > max(2.5 * h, 30):
                groups.append(cur); cur = [b]
            else:
                cur.append(b)
        groups.append(cur)
        for g in groups:
            out.append({"text": " ".join(w[4] for w in g), "x0": min(w[0] for w in g), "y0": min(w[1] for w in g),
                        "x1": max(w[0] + w[2] for w in g), "y1": max(w[1] + w[3] for w in g)})
    out.sort(key=lambda l: (l["y0"], l["x0"]))
    return out


def find_anchors(lines: list[dict[str, Any]], keywords: list[str], matcher) -> list[dict[str, Any]]:
    """Lines (or pairs of consecutive lines, for a keyword split over a line break) that mention a keyword."""
    anchors = []
    for i, ln in enumerate(lines):
        m = matcher(ln["text"], keywords)
        box = dict(ln)
        if not m and i + 1 < len(lines):
            nxt = lines[i + 1]
            if abs(nxt["x0"] - ln["x0"]) < 40 and 0 <= nxt["y0"] - ln["y1"] < 30:
                m = matcher(ln["text"] + " " + nxt["text"], keywords)
                if m:
                    box = {"x0": min(ln["x0"], nxt["x0"]), "y0": ln["y0"], "x1": max(ln["x1"], nxt["x1"]), "y1": nxt["y1"]}
        if m:
            anchors.append({"x0": box["x0"], "y0": box["y0"], "x1": box["x1"], "y1": box["y1"], "matched": m, "text": ln["text"]})
    return anchors


def _grow(ink: np.ndarray, box: list[int], s: float) -> list[int]:
    H, W = ink.shape
    max_w, max_h = int(W * MAX_W_FRAC), int(H * MAX_H_FRAC)
    hgap, vgap = max(4, int(H_GAP * s)), max(10, int(V_GAP * s))
    x0, y0, x1, y1 = box

    def blank_cols(a, b, ya, yb):   # fraction of ink in columns a..b over rows ya..yb
        seg = ink[ya:yb, a:b]
        return seg.mean(axis=0) if seg.size else np.array([])

    def blank_rows(a, b, xa, xb):
        seg = ink[a:b, xa:xb]
        return seg.mean(axis=1) if seg.size else np.array([])

    for _ in range(3):                     # alternate directions; each pass may open the other axis further
        # left
        while x0 > 0 and (x1 - x0) < max_w:
            prof = blank_cols(max(0, x0 - hgap), x0, y0, y1)
            if prof.size and (prof < 0.01).all():
                break
            x0 = max(0, x0 - 2)
        # right
        while x1 < W and (x1 - x0) < max_w:
            prof = blank_cols(x1, min(W, x1 + hgap), y0, y1)
            if prof.size and (prof < 0.01).all():
                break
            x1 = min(W, x1 + 2)
        # up
        while y0 > 0 and (y1 - y0) < max_h:
            prof = blank_rows(max(0, y0 - vgap), y0, x0, x1)
            if prof.size and (prof < 0.005).all():
                break
            if prof.size and (prof[-3:] > 0.75).any():   # a printed rule line (nearly solid across the span)
                break
            y0 = max(0, y0 - 2)
        # down
        while y1 < H and (y1 - y0) < max_h:
            prof = blank_rows(y1, min(H, y1 + vgap), x0, x1)
            if prof.size and (prof < 0.005).all():
                break
            if prof.size and (prof[:3] > 0.75).any():
                break
            y1 = min(H, y1 + 2)
    return [x0, y0, x1, y1]


def _trim(ink: np.ndarray, box: list[int], pad: int) -> list[int]:
    """Shrink to the ink actually inside, then pad a little."""
    x0, y0, x1, y1 = box
    seg = ink[y0:y1, x0:x1]
    if not seg.any():
        return box
    rows = np.where(seg.any(axis=1))[0]
    cols = np.where(seg.any(axis=0))[0]
    H, W = ink.shape
    return [max(0, x0 + int(cols[0]) - pad), max(0, y0 + int(rows[0]) - pad), min(W, x0 + int(cols[-1]) + pad + 1), min(H, y0 + int(rows[-1]) + pad + 1)]


def _merge(boxes: list[list[int]]) -> list[list[int]]:
    boxes = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
                inter = ix * iy
                small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
                if small and inter / small > 0.4:
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    boxes.pop(j); changed = True
                    break
            if changed:
                break
    return boxes


def keyword_anchor_crops(page_img, keywords: list[str], matcher, lang: str = "hin+eng") -> list[dict[str, Any]]:
    """[{'bbox': (x0,y0,x1,y1), 'crop': PIL.Image, 'matched': [...], 'anchor_text': str}] - story-sized cuts around keyword hits."""
    lines = ocr_lines(page_img, lang)
    anchors = find_anchors(lines, keywords, matcher)
    if not anchors:
        return []
    ink = _binarize(page_img)
    s = _scale(page_img)
    pad = int(6 * s)
    grown = []
    for a in anchors:
        box = _grow(ink, [a["x0"], a["y0"], a["x1"], a["y1"]], s)
        box = _trim(ink, box, pad)
        grown.append(box)
    out = []
    for box in _merge(grown):
        x0, y0, x1, y1 = box
        if (x1 - x0) < 80 * s or (y1 - y0) < 60 * s:
            continue
        hits = [a for a in anchors if a["x0"] >= x0 - 2 and a["x1"] <= x1 + 2 and a["y0"] >= y0 - 2 and a["y1"] <= y1 + 2]
        matched = sorted({m for a in hits for m in a["matched"]})
        out.append({"bbox": (x0, y0, x1, y1), "crop": page_img.crop((x0, y0, x1, y1)), "matched": matched,
                    "anchor_text": (hits[0]["text"] if hits else "")})
    return out
