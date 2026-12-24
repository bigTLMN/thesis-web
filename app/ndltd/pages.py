from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from app.config import ROOT

SCHOOL_RE = re.compile(r"^s-[0-9a-f]+$")
DEPT_RE = re.compile(r"^d-[0-9a-f]+$")
TOPIC_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SITEMAP_NAMES = {
    "sitemap-schools.xml",
    "sitemap-topics.xml",
    "sitemap-ndltd-index.xml",
}
CSS_HREF = "/schools/assets/style.css"
SITE_ORIGIN = "https://thesis.tmfdesk.com"
HTML_TYPE = "text/html; charset=utf-8"
XML_TYPE = "application/xml; charset=utf-8"
CSS_TYPE = "text/css; charset=utf-8"
_TRENDS_HREF_RE = re.compile(
    r"""href=(["'])((?:https?://thesis\.tmfdesk\.com)?/trends(?:/)?(?:\?[^"']*)?)\1""",
    re.I,
)

_CSS_HREFS = (
    'href="assets/style.css"',
    "href='assets/style.css'",
    'href="../../assets/style.css"',
    "href='../../assets/style.css'",
    'href="../../../assets/style.css"',
    "href='../../../assets/style.css'",
)


def default_data_dir() -> Path:
    raw = (os.environ.get("NDLTD_DATA_DIR") or "").strip()
    if raw:
        return Path(raw)
    return Path("/mnt/usb/thesis-ndltd/data")


def pages_root() -> Path:
    raw = (os.environ.get("NDLTD_PAGES_DIR") or "").strip()
    if raw:
        return Path(raw)
    data = (os.environ.get("NDLTD_DATA_DIR") or "").strip()
    if data:
        return Path(data) / "seo_pages"
    # 正式站的 SEO 頁放在 USB 持久目錄；存在時沿用正式站來源，否則退回 repo 內的 seo_pages。
    persistent = default_data_dir() / "seo_pages"
    if persistent.is_dir():
        return persistent
    return (ROOT / "seo_pages").resolve()


def _resolved_root() -> Path | None:
    root = pages_root()
    try:
        if not root.exists() or not root.is_dir():
            return None
        return root.resolve()
    except OSError:
        return None


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def safe_file(root: Path, *parts: str) -> Path | None:
    if any((not part) or part in {".", ".."} or "/" in part or "\\" in part or "\x00" in part for part in parts):
        return None
    try:
        resolved_root = root.resolve()
        candidate = resolved_root.joinpath(*parts).resolve()
    except OSError:
        return None
    if not _is_within(candidate, resolved_root):
        return None
    if not candidate.is_file():
        return None
    return candidate


def _topic_html_exists(slug: str) -> bool:
    if slug == "index" or not TOPIC_RE.fullmatch(slug) or len(slug) > 80:
        return False
    root = _resolved_root()
    if root is None:
        return False
    return safe_file(root, "topics", f"{slug}.html") is not None


def _rewrite_trends_href(url: str) -> str:
    parsed = urlparse(url)
    slug = (parse_qs(parsed.query).get("topic") or [""])[0].strip()
    if slug and _topic_html_exists(slug):
        target = f"/topics/{slug}.html"
    else:
        target = "/topics/"
    if parsed.scheme or parsed.netloc:
        origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else SITE_ORIGIN
        return origin + target
    return target


def rewrite_html(html: str, kind: str, school_id: str | None = None) -> str:
    for old in _CSS_HREFS:
        html = html.replace(old, f'href="{CSS_HREF}"')
    html = html.replace('href="schools/', 'href="/schools/')
    html = html.replace("href='schools/", "href='/schools/")
    html = html.replace('href="../../index.html"', 'href="/schools/"')
    html = html.replace('href="../../../index.html"', 'href="/schools/"')
    html = html.replace('href="index.html"', 'href="/schools/"' if kind == "overview" else 'href="/topics/"')
    if kind == "department" and school_id:
        html = html.replace('href="../index.html"', f'href="/schools/{school_id}/"')
    html = _TRENDS_HREF_RE.sub(lambda match: f"href={match.group(1)}{_rewrite_trends_href(match.group(2))}{match.group(1)}", html)
    if "免費" not in html or "格式健檢" not in html:
        cta = (
            '<aside class="cta" aria-label="免費論文格式健檢">'
            "<div><h2>論文格式準備好了嗎？</h2>"
            "<p>上傳論文檔案，即可使用免費論文格式健檢。</p></div>"
            '<a class="btn" href="https://thesis.tmfdesk.com/">前往免費論文格式健檢</a>'
            "</aside>"
        )
        if "</main>" in html:
            html = html.replace("</main>", cta + "</main>", 1)
        else:
            html += cta
    return html


def _html_response(path: Path, kind: str, school_id: str | None = None) -> Response:
    html = path.read_text(encoding="utf-8")
    body = rewrite_html(html, kind, school_id=school_id)
    return Response(content=body, media_type=HTML_TYPE)


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="找不到頁面")


def _serve_html(kind: str, *parts: str, school_id: str | None = None) -> Response:
    root = _resolved_root()
    if root is None:
        raise _not_found()
    path = safe_file(root, *parts)
    if path is None:
        raise _not_found()
    return _html_response(path, kind, school_id=school_id)


def _require_page(*parts: str) -> None:
    root = _resolved_root()
    if root is None or safe_file(root, *parts) is None:
        raise _not_found()


def register_page_routes(app: FastAPI) -> None:
    @app.api_route("/schools", methods=["GET", "HEAD"])
    def schools_redirect() -> RedirectResponse:
        return RedirectResponse(url="/schools/", status_code=301)

    @app.api_route("/schools/", methods=["GET", "HEAD"])
    def schools_index() -> Response:
        return _serve_html("overview", "index.html")

    @app.api_route("/schools/assets/style.css", methods=["GET", "HEAD"])
    def schools_css() -> Response:
        root = _resolved_root()
        if root is None:
            raise _not_found()
        path = safe_file(root, "assets", "style.css")
        if path is None:
            raise _not_found()
        return Response(content=path.read_bytes(), media_type=CSS_TYPE)

    @app.api_route("/schools/{sid}", methods=["GET", "HEAD"])
    def school_redirect(sid: str) -> RedirectResponse:
        if not SCHOOL_RE.fullmatch(sid):
            raise _not_found()
        _require_page("schools", sid, "index.html")
        return RedirectResponse(url=f"/schools/{sid}/", status_code=301)

    @app.api_route("/schools/{sid}/", methods=["GET", "HEAD"])
    def school_page(sid: str) -> Response:
        if not SCHOOL_RE.fullmatch(sid):
            raise _not_found()
        return _serve_html("school", "schools", sid, "index.html", school_id=sid)

    @app.api_route("/schools/{sid}/index.html", methods=["GET", "HEAD"])
    def school_index_html(sid: str) -> Response:
        if not SCHOOL_RE.fullmatch(sid):
            raise _not_found()
        return _serve_html("school", "schools", sid, "index.html", school_id=sid)

    @app.api_route("/schools/{sid}/{did}", methods=["GET", "HEAD"])
    def dept_redirect(sid: str, did: str) -> RedirectResponse:
        if not SCHOOL_RE.fullmatch(sid) or not DEPT_RE.fullmatch(did):
            raise _not_found()
        _require_page("schools", sid, did, "index.html")
        return RedirectResponse(url=f"/schools/{sid}/{did}/", status_code=301)

    @app.api_route("/schools/{sid}/{did}/", methods=["GET", "HEAD"])
    def dept_page(sid: str, did: str) -> Response:
        if not SCHOOL_RE.fullmatch(sid) or not DEPT_RE.fullmatch(did):
            raise _not_found()
        return _serve_html("department", "schools", sid, did, "index.html", school_id=sid)

    @app.api_route("/schools/{sid}/{did}/index.html", methods=["GET", "HEAD"])
    def dept_index_html(sid: str, did: str) -> Response:
        if not SCHOOL_RE.fullmatch(sid) or not DEPT_RE.fullmatch(did):
            raise _not_found()
        return _serve_html("department", "schools", sid, did, "index.html", school_id=sid)

    @app.api_route("/topics", methods=["GET", "HEAD"])
    def topics_redirect() -> RedirectResponse:
        return RedirectResponse(url="/topics/", status_code=301)

    @app.api_route("/topics/", methods=["GET", "HEAD"])
    def topics_index() -> Response:
        return _serve_html("topics", "topics", "index.html")

    @app.api_route("/topics/index.html", methods=["GET", "HEAD"])
    def topics_index_html() -> RedirectResponse:
        return RedirectResponse(url="/topics/", status_code=301)

    @app.api_route("/topics/{slug}.html", methods=["GET", "HEAD"])
    def topic_page(slug: str) -> Response:
        if slug == "index" or not TOPIC_RE.fullmatch(slug) or len(slug) > 80:
            raise _not_found()
        return _serve_html("topic", "topics", f"{slug}.html")

    @app.api_route("/sitemap-schools.xml", methods=["GET", "HEAD"])
    @app.api_route("/sitemap-topics.xml", methods=["GET", "HEAD"])
    @app.api_route("/sitemap-ndltd-index.xml", methods=["GET", "HEAD"])
    def ndltd_sitemap(request: Request) -> Response:
        name = request.url.path.lstrip("/")
        if name not in SITEMAP_NAMES:
            raise _not_found()
        root = _resolved_root()
        if root is None:
            raise _not_found()
        path = safe_file(root, name)
        if path is None:
            raise _not_found()
        return Response(content=path.read_bytes(), media_type=XML_TYPE)
