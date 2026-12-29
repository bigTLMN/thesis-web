from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request

from app.anon import client_ip
from app.limits import begin_ndltd_query, check_ndltd_rate, end_ndltd_query
from app.ndltd.pages import default_data_dir

MAX_LIMIT = 100
MAX_PARAM = 100
MAX_OFFSET = 10_000
SEARCH_COUNT_CAP = 10_000
QUERY_TIMEOUT_SEC = 5.0
QUERY_PROGRESS_OPS = 1000
SHORT_QUERY_DETAIL = "關鍵字僅 1～2 字時，請同時提供學校、系所或指導教授"
NUL_DETAIL = "查詢參數不可包含無效字元"
QUERY_TIMEOUT_DETAIL = "查詢逾時，請稍後再試或縮小查詢範圍。"
ATTRIBUTION = (
    "資料來源：國家圖書館臺灣博碩士論文知識加值系統（政府資料開放平臺資料集 14024）"
    "／授權條款：政府資料開放授權條款第 1 版"
)
RESULT_COLUMNS = ("id", "title_zh", "title_en", "school", "department", "year", "degree", "author", "advisor", "url")
LIKE_COLUMNS = ("title_zh", "title_en", "school", "department", "advisor", "author")
DB_MISSING_DETAIL = "論文索引資料庫尚未就緒，請稍後再試。"
TRENDS_MISSING_DETAIL = "研究趨勢快取尚未就緒，請稍後再試。"
NDLTD_POOL_WORKERS = 4
_NDLTD_EXECUTOR = ThreadPoolExecutor(max_workers=NDLTD_POOL_WORKERS, thread_name_prefix="ndltd-query")
_READY_LOCK = threading.Lock()
_READY_CACHE: dict[str, object] = {"key": None, "ready": False}
_REQUIRED_TABLES = ("theses", "thesis_advisors", "theses_fts")
_REQUIRED_COLUMNS = {
    "theses": (
        "id",
        "title_zh",
        "title_en",
        "school",
        "department",
        "year",
        "degree",
        "author",
        "advisor",
        "url",
    ),
    "thesis_advisors": ("thesis_id", "advisor"),
    "theses_fts": ("title_zh", "title_en", "school", "department", "advisor", "author"),
}


def resolve_db_path() -> Path:
    raw = (os.environ.get("NDLTD_DB_PATH") or "").strip()
    if raw:
        return Path(raw)
    return default_data_dir() / "thesis_index.sqlite"


def resolve_trends_cache() -> Path:
    raw = (os.environ.get("NDLTD_TRENDS_CACHE") or "").strip()
    if raw:
        return Path(raw)
    return default_data_dir() / "trends_cache.json"


def clear_ndltd_ready_cache() -> None:
    with _READY_LOCK:
        _READY_CACHE["key"] = None
        _READY_CACHE["ready"] = False


def _db_identity(path: Path) -> tuple:
    stat = path.stat()
    return (
        str(path.resolve()),
        int(getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))),
        int(stat.st_size),
        int(getattr(stat, "st_ino", 0) or 0),
        int(getattr(stat, "st_dev", 0) or 0),
    )


def _validate_index_schema(path: Path) -> bool:
    try:
        conn = sqlite3.connect(_sqlite_ro_uri(path), uri=True)
    except sqlite3.Error:
        return False
    try:
        names = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
        }
        if any(name not in names for name in _REQUIRED_TABLES):
            return False
        for table, columns in _REQUIRED_COLUMNS.items():
            present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if any(column not in present for column in columns):
                return False
            conn.execute(f"SELECT {', '.join(columns)} FROM {table} LIMIT 1").fetchone()
        conn.execute("SELECT rowid FROM theses_fts LIMIT 1").fetchone()
        conn.execute(
            "SELECT rowid FROM theses_fts WHERE theses_fts MATCH ? LIMIT 1",
            (fts_phrase("abc"),),
        ).fetchone()
        return True
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def ndltd_index_ready() -> bool:
    db_path = resolve_db_path()
    try:
        if not db_path.exists() or not db_path.is_file():
            return False
        key = _db_identity(db_path)
    except OSError:
        return False
    with _READY_LOCK:
        if _READY_CACHE["key"] == key:
            return bool(_READY_CACHE["ready"])
    ready = _validate_index_schema(db_path)
    with _READY_LOCK:
        _READY_CACHE["key"] = key
        _READY_CACHE["ready"] = ready
    return ready


def _sqlite_ro_uri(path: Path) -> str:
    resolved = path.resolve()
    return f"file:{quote(str(resolved), safe='/')}?mode=ro"


def connect_ro(path: Path | None = None) -> sqlite3.Connection:
    db_path = path or resolve_db_path()
    if path is None:
        if not ndltd_index_ready():
            raise HTTPException(status_code=503, detail=DB_MISSING_DETAIL)
    elif not db_path.exists() or not db_path.is_file() or not _validate_index_schema(db_path):
        raise HTTPException(status_code=503, detail=DB_MISSING_DETAIL)
    if not db_path.exists() or not db_path.is_file():
        raise HTTPException(status_code=503, detail=DB_MISSING_DETAIL)
    try:
        conn = sqlite3.connect(_sqlite_ro_uri(db_path), uri=True, check_same_thread=False)
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail=DB_MISSING_DETAIL) from exc
    conn.row_factory = sqlite3.Row
    _arm_query_timeout(conn)
    return conn


def _arm_query_timeout(conn: sqlite3.Connection) -> None:
    deadline = time.monotonic() + float(QUERY_TIMEOUT_SEC)

    def _progress() -> int:
        return 1 if time.monotonic() >= deadline else 0

    conn.set_progress_handler(_progress, max(int(QUERY_PROGRESS_OPS), 1))


def _raise_if_interrupted(exc: sqlite3.Error) -> None:
    message = str(exc).lower()
    if "interrupt" in message:
        raise HTTPException(status_code=504, detail=QUERY_TIMEOUT_DETAIL) from exc


def _reject_nul(*values: str | None) -> None:
    for value in values:
        if value is not None and "\x00" in value:
            raise HTTPException(status_code=400, detail=NUL_DETAIL)


def norm(value: str | None) -> str:
    return unicodedata.normalize("NFKC", value or "").strip()


def fts_phrase(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def like_pattern(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def build_search_sql(
    q: str | None,
    school: str | None,
    department: str | None,
    advisor: str | None,
    year: int | None,
    degree: str | None,
) -> tuple[str, str, list, str]:
    where: list[str] = []
    params: list = []
    mode = "filter"
    from_sql = "theses t"
    qn = norm(q)
    if qn:
        if len(qn) >= 3:
            mode = "fts5_trigram"
            from_sql = "theses_fts f JOIN theses t ON t.id = f.rowid"
            where.append("theses_fts MATCH ?")
            params.append(fts_phrase(qn))
        else:
            mode = "like_short_query"
            pat = like_pattern(qn)
            where.append("(" + " OR ".join(f"t.{c} LIKE ? ESCAPE '\\'" for c in LIKE_COLUMNS) + ")")
            params.extend([pat] * len(LIKE_COLUMNS))
    if school:
        where.append("t.school = ?")
        params.append(norm(school))
    if department:
        where.append("t.department = ?")
        params.append(norm(department))
    if advisor:
        where.append("t.id IN (SELECT thesis_id FROM thesis_advisors WHERE advisor = ?)")
        params.append(norm(advisor))
    if year is not None:
        where.append("t.year = ?")
        params.append(year)
    if degree:
        where.append("t.degree = ?")
        params.append(norm(degree))
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    return from_sql, where_sql, params, mode


def _guard_short_query(q: str | None, school: str | None, department: str | None, advisor: str | None) -> None:
    qn = norm(q)
    if qn and len(qn) <= 2 and not any([norm(school), norm(department), norm(advisor)]):
        raise HTTPException(status_code=400, detail=SHORT_QUERY_DETAIL)


def _capped_count(conn: sqlite3.Connection, from_sql: str, where_sql: str, params: list) -> tuple[int, bool]:
    cap = SEARCH_COUNT_CAP
    total = conn.execute(
        f"SELECT COUNT(*) FROM (SELECT 1 FROM {from_sql}{where_sql} LIMIT ?)",
        [*params, cap + 1],
    ).fetchone()[0]
    if total > cap:
        return cap, True
    return int(total), False


async def _run_ndltd(request: Request, fn, **kwargs):
    ip = client_ip(request)
    check_ndltd_rate(ip)
    begin_ndltd_query(ip)
    try:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_NDLTD_EXECUTOR, partial(fn, **kwargs))
    finally:
        end_ndltd_query(ip)


def _search_sync(
    q: str | None,
    school: str | None,
    department: str | None,
    advisor: str | None,
    year: int | None,
    degree: str | None,
    limit: int,
    offset: int,
) -> dict:
    from_sql, where_sql, params, mode = build_search_sql(q, school, department, advisor, year, degree)
    conn = connect_ro()
    try:
        total, total_capped = _capped_count(conn, from_sql, where_sql, params)
        cols = ", ".join(f"t.{c}" for c in RESULT_COLUMNS)
        rows = conn.execute(
            f"SELECT {cols} FROM {from_sql}{where_sql} ORDER BY t.year DESC, t.id LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    except sqlite3.OperationalError as exc:
        _raise_if_interrupted(exc)
        raise HTTPException(status_code=400, detail="查詢失敗，請調整關鍵字後再試") from exc
    finally:
        conn.close()
    return {
        "total": total,
        "total_capped": total_capped,
        "limit": limit,
        "offset": offset,
        "mode": mode,
        "results": [dict(r) for r in rows],
        "attribution": ATTRIBUTION,
    }


def _schools_sync(school: str | None, include_departments: bool) -> dict:
    conn = connect_ro()
    try:
        if school:
            s = norm(school)
            row = conn.execute("SELECT COUNT(*) FROM theses WHERE school = ?", (s,)).fetchone()
            if not row[0]:
                raise HTTPException(status_code=404, detail=f"找不到學校：{s}")
            depts = conn.execute(
                "SELECT department, COUNT(*) AS c, MIN(year) AS y0, MAX(year) AS y1 FROM theses WHERE school = ? "
                "GROUP BY department ORDER BY c DESC, department",
                (s,),
            ).fetchall()
            return {
                "school": s,
                "count": row[0],
                "departments": [
                    {"department": d["department"], "count": d["c"], "year_min": d["y0"], "year_max": d["y1"]}
                    for d in depts
                ],
                "attribution": ATTRIBUTION,
            }
        rows = conn.execute(
            "SELECT school, COUNT(*) AS c, COUNT(DISTINCT department) AS d FROM theses GROUP BY school ORDER BY c DESC, school"
        ).fetchall()
        dept_map: dict[str, list] = {}
        if include_departments:
            for d in conn.execute(
                "SELECT school, department, COUNT(*) AS c FROM theses GROUP BY school, department ORDER BY school, c DESC, department"
            ):
                dept_map.setdefault(d["school"], []).append({"department": d["department"], "count": d["c"]})
        years = [r[0] for r in conn.execute("SELECT DISTINCT year FROM theses ORDER BY year")]
        total = conn.execute("SELECT COUNT(*) FROM theses").fetchone()[0]
    except sqlite3.OperationalError as exc:
        _raise_if_interrupted(exc)
        raise HTTPException(status_code=400, detail="查詢失敗，請調整關鍵字後再試") from exc
    finally:
        conn.close()
    out = []
    for r in rows:
        item = {"school": r["school"], "count": r["c"], "department_count": r["d"]}
        if include_departments:
            item["departments"] = dept_map.get(r["school"], [])
        out.append(item)
    return {
        "total_schools": len(out),
        "total_records": total,
        "academic_years": years,
        "schools": out,
        "attribution": ATTRIBUTION,
    }


def _advisors_sync(
    q: str | None,
    advisor: str | None,
    school: str | None,
    department: str | None,
    year: int | None,
    limit: int,
    offset: int,
) -> dict:
    name = norm(advisor) or norm(q)
    where = ["1=1"]
    params: list = []
    join = "FROM thesis_advisors a JOIN theses t ON t.id = a.thesis_id"
    if name:
        where.append("a.advisor LIKE ? ESCAPE '\\'")
        params.append(like_pattern(name))
    if school:
        where.append("t.school = ?")
        params.append(norm(school))
    if department:
        where.append("t.department = ?")
        params.append(norm(department))
    if year is not None:
        where.append("t.year = ?")
        params.append(year)
    where_sql = " WHERE " + " AND ".join(where)
    conn = connect_ro()
    try:
        total, total_capped = _capped_count_advisors(conn, join, where_sql, params)
        rows = conn.execute(
            f"SELECT a.advisor AS advisor, COUNT(*) AS thesis_count {join}{where_sql} "
            "GROUP BY a.advisor ORDER BY thesis_count DESC, a.advisor LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    except sqlite3.OperationalError as exc:
        _raise_if_interrupted(exc)
        raise HTTPException(status_code=400, detail="查詢失敗，請調整關鍵字後再試") from exc
    finally:
        conn.close()
    return {
        "total": total,
        "total_capped": total_capped,
        "limit": limit,
        "offset": offset,
        "results": [dict(r) for r in rows],
        "attribution": ATTRIBUTION,
    }


def _capped_count_advisors(conn: sqlite3.Connection, join: str, where_sql: str, params: list) -> tuple[int, bool]:
    cap = SEARCH_COUNT_CAP
    total = conn.execute(
        f"SELECT COUNT(*) FROM (SELECT DISTINCT a.advisor {join}{where_sql} LIMIT ?)",
        [*params, cap + 1],
    ).fetchone()[0]
    if total > cap:
        return cap, True
    return int(total), False


def _trends_sync(sort: str, limit: int) -> dict:
    cache = resolve_trends_cache()
    if not cache.exists() or not cache.is_file():
        raise HTTPException(status_code=503, detail=TRENDS_MISSING_DETAIL)
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail=TRENDS_MISSING_DETAIL) from exc
    topics = data.get("topics") or data.get("items") or []
    key = (sort or "total").strip().lower()
    if key not in {"total", "growth", "rising"}:
        raise HTTPException(status_code=400, detail="sort 只接受 total、growth 或 rising")
    sort_field = {"total": "total", "growth": "share_growth_pct", "rising": "rising_score"}[key]
    ranked = sorted(topics, key=lambda item: (item.get(sort_field) is None, -(item.get(sort_field) or 0)))
    items = ranked[:limit]
    return {
        "sort": key,
        "limit": limit,
        "total": len(topics),
        "items": items,
        "attribution": ATTRIBUTION,
    }


def create_query_router() -> APIRouter:
    router = APIRouter(prefix="/api/ndltd", tags=["ndltd"])

    @router.get("/status")
    async def status():
        ready = ndltd_index_ready()
        return {
            "ready": ready,
            "detail": None if ready else DB_MISSING_DETAIL,
        }

    @router.get("/search")
    async def search(
        request: Request,
        q: str | None = Query(None, max_length=MAX_PARAM),
        school: str | None = Query(None, max_length=MAX_PARAM),
        department: str | None = Query(None, max_length=MAX_PARAM),
        advisor: str | None = Query(None, max_length=MAX_PARAM),
        year: int | None = Query(None, ge=1, le=999),
        degree: str | None = Query(None, max_length=20),
        limit: int = Query(20, ge=1, le=MAX_LIMIT),
        offset: int = Query(0, ge=0, le=MAX_OFFSET),
    ):
        _reject_nul(q, school, department, advisor, degree)
        if not any([norm(q), norm(school), norm(department), norm(advisor), year is not None, norm(degree)]):
            raise HTTPException(status_code=400, detail="至少需要一個查詢條件：q、school、department、advisor、year、degree")
        _guard_short_query(q, school, department, advisor)
        return await _run_ndltd(
            request,
            _search_sync,
            q=q,
            school=school,
            department=department,
            advisor=advisor,
            year=year,
            degree=degree,
            limit=limit,
            offset=offset,
        )

    @router.get("/schools")
    async def schools(
        request: Request,
        school: str | None = Query(None, max_length=MAX_PARAM),
        include_departments: bool = Query(True),
    ):
        _reject_nul(school)
        return await _run_ndltd(request, _schools_sync, school=school, include_departments=include_departments)

    @router.get("/advisors")
    async def advisors(
        request: Request,
        q: str | None = Query(None, max_length=MAX_PARAM),
        advisor: str | None = Query(None, max_length=MAX_PARAM),
        school: str | None = Query(None, max_length=MAX_PARAM),
        department: str | None = Query(None, max_length=MAX_PARAM),
        year: int | None = Query(None, ge=1, le=999),
        limit: int = Query(20, ge=1, le=50),
        offset: int = Query(0, ge=0, le=MAX_OFFSET),
    ):
        _reject_nul(q, advisor, school, department)
        name = norm(advisor) or norm(q)
        if not name and not norm(school) and not norm(department) and year is None:
            raise HTTPException(status_code=400, detail="至少需要一個查詢條件：q、advisor、school、department、year")
        return await _run_ndltd(
            request,
            _advisors_sync,
            q=q,
            advisor=advisor,
            school=school,
            department=department,
            year=year,
            limit=limit,
            offset=offset,
        )

    @router.get("/trends")
    async def trends(
        request: Request,
        sort: str = Query("total", max_length=20),
        limit: int = Query(30, ge=1, le=200),
    ):
        _reject_nul(sort)
        return await _run_ndltd(request, _trends_sync, sort=sort, limit=limit)

    return router
