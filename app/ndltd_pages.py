from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from app.config import ROOT

SEO_PAGES = (ROOT / "seo_pages").resolve()


def _safe_file(relative: str) -> Path:
    candidate = (SEO_PAGES / relative).resolve()
    if SEO_PAGES not in candidate.parents and candidate != SEO_PAGES:
        raise HTTPException(status_code=404, detail="找不到頁面")
    return candidate


def _rewrite_schools_index(html: str) -> str:
    rewritten = html.replace('href="assets/', 'href="/schools/assets/')
    rewritten = rewritten.replace('href="schools/', 'href="/schools/')
    rewritten = rewritten.replace('href="index.html"', 'href="/schools/"')
    return rewritten


def _html_file(path: Path, *, schools_index: bool = False) -> HTMLResponse:
    if not path.is_file():
        raise HTTPException(status_code=404, detail="找不到頁面")
    html = path.read_text(encoding="utf-8")
    if schools_index:
        html = _rewrite_schools_index(html)
    return HTMLResponse(html, media_type="text/html; charset=utf-8")


def sitemap_response(name: str) -> Response:
    path = _safe_file(name)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="找不到頁面")
    return Response(path.read_text(encoding="utf-8"), media_type="application/xml; charset=utf-8")


def schools_index() -> HTMLResponse:
    return _html_file(_safe_file("index.html"), schools_index=True)


def schools_redirect() -> RedirectResponse:
    return RedirectResponse(url="/schools/", status_code=307)


def schools_asset(asset_path: str) -> FileResponse:
    path = _safe_file(f"assets/{asset_path}")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="找不到頁面")
    media = "text/css; charset=utf-8" if path.suffix == ".css" else "application/octet-stream"
    return FileResponse(path, media_type=media)


def schools_file(full_path: str) -> Response:
    cleaned = (full_path or "").strip("/")
    if not cleaned or cleaned == "index.html":
        return schools_index()
    if cleaned.startswith("assets/"):
        return schools_asset(cleaned[len("assets/") :])
    if cleaned.endswith("/"):
        cleaned = cleaned[:-1]
    direct = _safe_file(f"schools/{cleaned}")
    if direct.is_file():
        if direct.suffix.lower() in {".html", ".htm"}:
            return _html_file(direct)
        return FileResponse(direct)
    index = _safe_file(f"schools/{cleaned}/index.html")
    if index.is_file():
        return _html_file(index)
    raise HTTPException(status_code=404, detail="找不到頁面")


def topics_file(full_path: str) -> Response:
    cleaned = (full_path or "").strip("/") or "index.html"
    if cleaned.endswith("/"):
        cleaned = cleaned[:-1]
    direct = _safe_file(f"topics/{cleaned}")
    if direct.is_file():
        if direct.suffix.lower() in {".html", ".htm"}:
            return _html_file(direct)
        return FileResponse(direct)
    index = _safe_file(f"topics/{cleaned}/index.html")
    if index.is_file():
        return _html_file(index)
    raise HTTPException(status_code=404, detail="找不到頁面")
