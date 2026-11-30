# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""Full-text index of every scanned newspaper page (Phase 2: search any news).

Every page that the daily scan OCRs is stored here together with a JPEG of the
page, so the librarian can later search for ANY topic - not only the University -
by date range and newspaper, open the page, and clip the matching story.

Storage: table page_text in archive.db (+ an FTS5 trigram index when the SQLite
build supports it; otherwise a normalised LIKE search is used).
"""
from __future__ import annotations

import datetime as dt
import html
import re
import sqlite3
import threading
import unicodedata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
PAGES_DIR = ROOT / "pages"
_LOCK = threading.Lock()
_FTS_STATE = {"checked": False, "available": False}

PAPER_NAMES = {
    "jagran": "Dainik Jagran",
    "hindustan": "Hindustan",
    "amarujala": "Amar Ujala",
    "amritvichar": "Amrit Vichar",
    "inext": "Inext",
}


def norm(text: str) -> str:
    """Loose normalisation for matching: NFC, lowercase, no nukta/bindu/ZWJ, single spaces."""
    text = unicodedata.normalize("NFC", str(text or ""))
    text = text.replace("‌", "").replace("‍", "").lower()
    for a, b in (("़", ""), ("ं", ""), ("ँ", ""), ("ू", "ु"), ("ी", "ि")):
        text = text.replace(a, b)
    text = re.sub(r"[\s।॥|,.;:!?()\[\]{}\"'\-_/\\]+", " ", text)
    return text.strip()


def init_db(db_path: Path) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS page_text (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                report_date TEXT NOT NULL,
                paper       TEXT NOT NULL,
                edition     TEXT DEFAULT 'kanpur',
                page_no     INTEGER NOT NULL,
                image_path  TEXT,
                text        TEXT,
                text_norm   TEXT,
                page_json   TEXT,
                created_at  TEXT DEFAULT (datetime('now', 'localtime')),
                UNIQUE(report_date, paper, edition, page_no)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_page_text_date ON page_text(report_date)")
        if _fts_available(conn):
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS page_fts USING fts5(
                    text_norm, content='page_text', content_rowid='id', tokenize='trigram'
                )
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS page_text_ai AFTER INSERT ON page_text BEGIN
                    INSERT INTO page_fts(rowid, text_norm) VALUES (new.id, new.text_norm);
                END""")
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS page_text_ad AFTER DELETE ON page_text BEGIN
                    INSERT INTO page_fts(page_fts, rowid, text_norm) VALUES ('delete', old.id, old.text_norm);
                END""")
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS page_text_au AFTER UPDATE ON page_text BEGIN
                    INSERT INTO page_fts(page_fts, rowid, text_norm) VALUES ('delete', old.id, old.text_norm);
                    INSERT INTO page_fts(rowid, text_norm) VALUES (new.id, new.text_norm);
                END""")
        conn.commit()


def _fts_available(conn: sqlite3.Connection) -> bool:
    if _FTS_STATE["checked"]:
        return _FTS_STATE["available"]
    ok = False
    try:
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _fts_probe USING fts5(x, tokenize='trigram')")
        conn.execute("DROP TABLE IF EXISTS _fts_probe")
        ok = True
    except sqlite3.OperationalError:
        ok = False
    _FTS_STATE.update(checked=True, available=ok)
    return ok


def store_page(db_path: Path, date_ymd: str, paper: str, page_no: int, text: str,
               image: Any = None, image_bytes: bytes | None = None, edition: str = "kanpur",
               page_json: str = "") -> str | None:
    """Save the page image (if given) and upsert the OCR text. Returns the image URL."""
    if not text or len(text.strip()) < 20:
        text = text or ""
    image_url = None
    try:
        day_dir = PAGES_DIR / date_ymd
        day_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{paper}_{edition}_p{int(page_no):02d}.jpg"
        target = day_dir / fname
        if image is not None:
            img = image
            if getattr(img, "mode", "RGB") not in ("RGB", "L"):
                img = img.convert("RGB")
            if img.width > 1600:
                ratio = 1600 / img.width
                img = img.resize((1600, int(img.height * ratio)))
            img.save(target, "JPEG", quality=78, optimize=True)
            image_url = f"/pages/{date_ymd}/{fname}"
        elif image_bytes:
            try:
                from PIL import Image
                import io
                with Image.open(io.BytesIO(image_bytes)) as raw:
                    img = raw.convert("RGB")
                    if img.width > 1600:
                        ratio = 1600 / img.width
                        img = img.resize((1600, int(img.height * ratio)))
                    img.save(target, "JPEG", quality=78, optimize=True)
                image_url = f"/pages/{date_ymd}/{fname}"
            except Exception:
                target.write_bytes(image_bytes)
                image_url = f"/pages/{date_ymd}/{fname}"
        elif target.exists():
            image_url = f"/pages/{date_ymd}/{fname}"
    except Exception:
        image_url = None

    with _LOCK, sqlite3.connect(str(db_path)) as conn:
        init_db(db_path)
        existing = conn.execute(
            "SELECT id, image_path, length(text) FROM page_text WHERE report_date=? AND paper=? AND edition=? AND page_no=?",
            (date_ymd, paper, edition, int(page_no))).fetchone()
        if existing:
            keep_img = image_url or existing[1]
            if (existing[2] or 0) > len(text):
                text_to_store = None  # keep the longer text already stored
            else:
                text_to_store = text
            if text_to_store is not None:
                conn.execute("UPDATE page_text SET image_path=?, text=?, text_norm=?, page_json=? WHERE id=?",
                             (keep_img, text_to_store, norm(text_to_store), page_json or None, existing[0]))
            else:
                conn.execute("UPDATE page_text SET image_path=? WHERE id=?", (keep_img, existing[0]))
        else:
            conn.execute("INSERT INTO page_text(report_date, paper, edition, page_no, image_path, text, text_norm, page_json) VALUES (?,?,?,?,?,?,?,?)",
                         (date_ymd, paper, edition, int(page_no), image_url, text, norm(text), page_json or None))
        conn.commit()
    return image_url


def _snippet(text: str, query_norm: str, width: int = 160) -> str:
    """Return an HTML snippet of the raw text around the first match, with <mark>."""
    raw = text or ""
    # map normalised query back onto raw text by scanning with a tolerant regex
    pattern = _tolerant_regex(query_norm)
    m = pattern.search(raw) if pattern else None
    if not m:
        start = 0
        return html.escape(raw[:width]) + ("…" if len(raw) > width else "")
    s = max(0, m.start() - width // 2)
    e = min(len(raw), m.end() + width // 2)
    before = html.escape(raw[s:m.start()])
    hit = html.escape(raw[m.start():m.end()])
    after = html.escape(raw[m.end():e])
    return ("…" if s > 0 else "") + before + "<mark>" + hit + "</mark>" + after + ("…" if e < len(raw) else "")


def _tolerant_regex(query_norm: str) -> re.Pattern | None:
    if not query_norm:
        return None
    parts = []
    for ch in query_norm:
        if ch == " ":
            parts.append(r"[\s।|,.;:\-]*")
        elif ch == "ु":      # short u may appear as long u
            parts.append("[ुू]")
        elif ch == "ि":      # short i may appear as long i
            parts.append("[िी]")
        else:
            parts.append(re.escape(ch) + "[़ँं‌‍]*")
    try:
        return re.compile("".join(parts), re.IGNORECASE)
    except re.error:
        return None


def search(db_path: Path, query: str, date_from: str | None = None, date_to: str | None = None,
           paper: str | None = None, limit: int = 200) -> dict[str, Any]:
    q = norm(query)
    if len(q) < 2:
        return {"query": query, "count": 0, "results": [], "engine": "none"}
    where = []
    params: list[Any] = []
    if date_from:
        where.append("p.report_date >= ?"); params.append(date_from)
    if date_to:
        where.append("p.report_date <= ?"); params.append(date_to)
    if paper and paper != "all":
        where.append("p.paper = ?"); params.append(paper)
    with sqlite3.connect(str(db_path)) as conn:
        init_db(db_path)
        conn.row_factory = sqlite3.Row
        rows: list[sqlite3.Row] = []
        engine = "like"
        if _fts_available(conn) and len(q) >= 3:
            try:
                sql = ("SELECT p.id, p.report_date, p.paper, p.edition, p.page_no, p.image_path, p.text "
                       "FROM page_fts f JOIN page_text p ON p.id = f.rowid WHERE page_fts MATCH ? "
                       + (" AND " + " AND ".join(where) if where else "")
                       + " ORDER BY p.report_date DESC, p.paper, p.page_no LIMIT ?")
                fts_q = '"' + q.replace('"', '""') + '"'
                rows = conn.execute(sql, [fts_q] + params + [limit]).fetchall()
                engine = "fts5-trigram"
            except sqlite3.OperationalError:
                rows = []
        if not rows and engine != "fts5-trigram":
            sql = ("SELECT p.id, p.report_date, p.paper, p.edition, p.page_no, p.image_path, p.text FROM page_text p "
                   "WHERE p.text_norm LIKE ? " + (" AND " + " AND ".join(where) if where else "")
                   + " ORDER BY p.report_date DESC, p.paper, p.page_no LIMIT ?")
            rows = conn.execute(sql, ["%" + q + "%"] + params + [limit]).fetchall()
            engine = "like"
    results = []
    for r in rows:
        txt = r["text"] or ""
        hits = len(re.findall(re.escape(q), norm(txt))) or 1
        results.append({
            "id": r["id"],
            "date": r["report_date"],
            "paper": r["paper"],
            "paper_name": PAPER_NAMES.get(r["paper"], r["paper"]),
            "edition": r["edition"],
            "page_no": r["page_no"],
            "image": r["image_path"],
            "hits": hits,
            "snippet": _snippet(txt, q),
        })
    return {"query": query, "count": len(results), "results": results, "engine": engine}


def coverage(db_path: Path) -> dict[str, Any]:
    with sqlite3.connect(str(db_path)) as conn:
        init_db(db_path)
        row = conn.execute("SELECT MIN(report_date), MAX(report_date), COUNT(*) FROM page_text").fetchone()
        per_paper = conn.execute("SELECT paper, COUNT(*) FROM page_text GROUP BY paper").fetchall()
    return {"first_date": row[0], "last_date": row[1], "pages": row[2],
            "per_paper": {p: c for p, c in per_paper},
            "fts": _FTS_STATE["available"]}


def pages_for(db_path: Path, date_ymd: str, paper: str | None = None) -> list[dict[str, Any]]:
    with sqlite3.connect(str(db_path)) as conn:
        init_db(db_path)
        conn.row_factory = sqlite3.Row
        if paper and paper != "all":
            rows = conn.execute("SELECT paper, edition, page_no, image_path FROM page_text WHERE report_date=? AND paper=? ORDER BY edition, page_no", (date_ymd, paper)).fetchall()
        else:
            rows = conn.execute("SELECT paper, edition, page_no, image_path FROM page_text WHERE report_date=? ORDER BY paper, edition, page_no", (date_ymd,)).fetchall()
    return [dict(r) for r in rows]


def dates_with_pages(db_path: Path, limit: int = 90) -> list[dict[str, Any]]:
    with sqlite3.connect(str(db_path)) as conn:
        init_db(db_path)
        rows = conn.execute("SELECT report_date, paper, COUNT(*) FROM page_text GROUP BY report_date, paper ORDER BY report_date DESC").fetchall()
    out: dict[str, dict[str, int]] = {}
    for d, p, c in rows:
        out.setdefault(d, {})[p] = c
    return [{"date": d, "papers": v} for d, v in list(out.items())[:limit]]


def purge_older_than(db_path: Path, keep_days: int) -> int:
    """Delete page images (not the text) older than keep_days. Returns number of files removed."""
    if keep_days <= 0:
        return 0
    cutoff = (dt.date.today() - dt.timedelta(days=keep_days)).isoformat()
    removed = 0
    if PAGES_DIR.exists():
        for day_dir in PAGES_DIR.iterdir():
            if day_dir.is_dir() and day_dir.name < cutoff:
                for f in day_dir.glob("*"):
                    try:
                        f.unlink(); removed += 1
                    except Exception:
                        pass
                try:
                    day_dir.rmdir()
                except Exception:
                    pass
    with _LOCK, sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE page_text SET image_path=NULL WHERE report_date < ? AND image_path IS NOT NULL", (cutoff,))
        conn.commit()
    return removed
