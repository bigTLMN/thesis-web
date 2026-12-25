#!/usr/bin/env python3
"""Refresh representative theses on canonical topic pages from the read-only index."""
from __future__ import annotations

import argparse
import html
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ndltd.pages import TOPIC_REDIRECTS  # noqa: E402

H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")
THESES_UL_RE = re.compile(r'<ul class="theses">.*?</ul>', re.S)
HDL_PREFIX = "https://hdl.handle.net/"
H1_SUFFIX = "相關博碩士論文與研究趨勢"
DEGREE_PHD = "博士"
DEGREE_MASTER = "碩士"
SELECT_LIMIT = 5


def _plain_text(value: str) -> str:
    text = html.unescape(TAG_RE.sub("", value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _sqlite_ro_uri(path: Path) -> str:
    resolved = path.resolve()
    return f"file:{quote(str(resolved), safe='/')}?mode=ro"


def connect_ro(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(_sqlite_ro_uri(db_path), uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def extract_keyword(page_html: str) -> str:
    match = H1_RE.search(page_html or "")
    if not match:
        return ""
    text = _plain_text(match.group(1))
    if text.endswith(H1_SUFFIX):
        text = text[: -len(H1_SUFFIX)].strip()
    return text


def _like_pattern(keyword: str) -> str:
    escaped = keyword.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def fetch_matches(conn: sqlite3.Connection, keyword: str) -> list[sqlite3.Row]:
    like = _like_pattern(keyword)
    if keyword.isascii():
        rows = conn.execute(
            """
            SELECT id, title_zh, title_en, school, department, year, degree, author, advisor, url
            FROM theses
            WHERE url LIKE 'https://hdl.handle.net/%'
              AND (lower(title_zh) LIKE ? ESCAPE '\\' OR lower(title_en) LIKE ? ESCAPE '\\')
            ORDER BY year DESC, id DESC
            """,
            (like, like),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, title_zh, title_en, school, department, year, degree, author, advisor, url
            FROM theses
            WHERE url LIKE 'https://hdl.handle.net/%'
              AND lower(title_zh) LIKE ? ESCAPE '\\'
            ORDER BY year DESC, id DESC
            """,
            (like,),
        ).fetchall()
    return [row for row in rows if str(row["url"] or "").startswith(HDL_PREFIX)]


def _year_value(row: sqlite3.Row) -> int:
    try:
        return int(row["year"] or 0)
    except (TypeError, ValueError):
        return 0


def _pick_degree(rows: list[sqlite3.Row], limit: int) -> list[sqlite3.Row]:
    picked: list[sqlite3.Row] = []
    if limit <= 0:
        return picked
    ordered = sorted(rows, key=lambda row: (_year_value(row), int(row["id"])), reverse=True)
    years: list[int] = []
    grouped: dict[int, list[sqlite3.Row]] = {}
    for row in ordered:
        year = _year_value(row)
        if year not in grouped:
            grouped[year] = []
            years.append(year)
        grouped[year].append(row)
    for year in years:
        if len(picked) >= limit:
            break
        year_rows = grouped[year]
        seen_schools: set[str] = set()
        leftover: list[sqlite3.Row] = []
        for row in year_rows:
            if len(picked) >= limit:
                break
            school = str(row["school"] or "")
            if school in seen_schools:
                leftover.append(row)
                continue
            picked.append(row)
            seen_schools.add(school)
        if len(picked) >= limit:
            break
        for row in leftover:
            if len(picked) >= limit:
                break
            picked.append(row)
    return picked


def select_representative(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    phd_rows = [row for row in rows if str(row["degree"] or "") == DEGREE_PHD]
    master_rows = [row for row in rows if str(row["degree"] or "") == DEGREE_MASTER]
    phd = _pick_degree(phd_rows, SELECT_LIMIT)
    master = _pick_degree(master_rows, SELECT_LIMIT)
    combined = phd + master
    combined.sort(
        key=lambda row: (
            -_year_value(row),
            0 if str(row["degree"] or "") == DEGREE_PHD else 1,
            -int(row["id"]),
        )
    )
    return combined


def render_theses_ul(rows: list[sqlite3.Row]) -> str:
    items: list[str] = []
    for row in rows:
        title = str(row["title_zh"] or row["title_en"] or "")
        school = str(row["school"] or "").strip()
        department = str(row["department"] or "").strip()
        school_dept = f"{school} {department}".strip()
        meta = (
            f"{row['year']} 學年・{row['degree']}・{school_dept}"
            f"・作者：{row['author'] or ''}・指導教授：{row['advisor'] or ''}"
        )
        href = html.escape(str(row["url"] or ""), quote=True)
        items.append(
            "<li>"
            f'<a href="{href}" rel="noopener noreferrer" target="_blank">{html.escape(title)}</a>'
            f'<span class="meta">{html.escape(meta)}</span>'
            "</li>"
        )
    return '<ul class="theses">' + "".join(items) + "</ul>"


def iter_canonical_topic_files(seo_dir: Path) -> list[Path]:
    topics_dir = seo_dir / "topics"
    files: list[Path] = []
    for path in sorted(topics_dir.glob("*.html")):
        if path.name == "index.html":
            continue
        if path.stem in TOPIC_REDIRECTS:
            continue
        files.append(path)
    return files


def refresh_file(path: Path, conn: sqlite3.Connection) -> bool:
    original = path.read_text(encoding="utf-8")
    keyword = extract_keyword(original)
    if not keyword:
        return False
    rows = select_representative(fetch_matches(conn, keyword))
    rendered = render_theses_ul(rows)
    if THESES_UL_RE.search(original):
        updated = THESES_UL_RE.sub(lambda _m: rendered, original, count=1)
    else:
        return False
    if updated == original:
        return False
    path.write_text(updated, encoding="utf-8")
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh canonical topic representative theses")
    parser.add_argument("--db", default="/mnt/usb/thesis-ndltd/data/thesis_index.sqlite")
    parser.add_argument("--seo-dir", default="seo_pages")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    db_path = Path(args.db)
    seo_dir = Path(args.seo_dir)
    if not seo_dir.is_absolute():
        seo_dir = (Path.cwd() / seo_dir).resolve()
    if not db_path.is_file():
        print(f"找不到資料庫：{db_path}", file=sys.stderr)
        return 1
    if not (seo_dir / "topics").is_dir():
        print(f"找不到主題頁目錄：{seo_dir / 'topics'}", file=sys.stderr)
        return 1
    changed = 0
    scanned = 0
    with connect_ro(db_path) as conn:
        for path in iter_canonical_topic_files(seo_dir):
            scanned += 1
            if refresh_file(path, conn):
                changed += 1
    print(f"scanned={scanned} changed={changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
