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
_SCHOOL_INDEX_HREF_RE = re.compile(
    r"""(href\s*=\s*["'])([^"']*?/schools/s-[0-9a-f]+(?:/d-[0-9a-f]+)?)/index\.html(["'])""",
    re.I,
)
_REL_SCHOOL_INDEX_HREF_RE = re.compile(
    r"""(href\s*=\s*["'])((?:\.\./)*s-[0-9a-f]+(?:/d-[0-9a-f]+)?)/index\.html(["'])""",
    re.I,
)
_REL_DEPT_INDEX_HREF_RE = re.compile(
    r"""(href\s*=\s*["'])((?:\.\./)*d-[0-9a-f]+)/index\.html(["'])""",
    re.I,
)
_TWITTER_CARD_RE = re.compile(
    r"""<meta\s+name\s*=\s*["']twitter:card["']\s+content\s*=\s*["'][^"']*["']\s*/?>""",
    re.I,
)
OG_IMAGE_URL = f"{SITE_ORIGIN}/og-image.png?v=2"
_SHARE_IMAGE_META_RE = re.compile(
    r"""(<meta\b[^>]*\b(?:property|name)\s*=\s*["'](?:og:image|twitter:image)["'][^>]*\bcontent\s*=\s*["'])([^"']+)(["'][^>]*>)"""
    r"""|(<meta\b[^>]*\bcontent\s*=\s*["'])([^"']+)(["'][^>]*\b(?:property|name)\s*=\s*["'](?:og:image|twitter:image)["'][^>]*>)""",
    re.I,
)
_UNVERSIONED_OG_IMAGE_RE = re.compile(
    r"""^(?:https://thesis\.tmfdesk\.com)?/og-image\.png(?:\?.*)?$""",
    re.I,
)
_SHARE_HEAD_TAGS = (
    ("og:image:width", '<meta property="og:image:width" content="1200">'),
    ("og:image:height", '<meta property="og:image:height" content="630">'),
    ("og:image", f'<meta property="og:image" content="{OG_IMAGE_URL}">'),
    ("twitter:image", f'<meta name="twitter:image" content="{OG_IMAGE_URL}">'),
    ("twitter:card", '<meta name="twitter:card" content="summary_large_image">'),
    ("apple-touch-icon", '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">'),
    ("site.webmanifest", '<link rel="manifest" href="/site.webmanifest">'),
    ("favicon.ico", '<link rel="icon" href="/favicon.ico">'),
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


def _rewrite_school_index_hrefs(html: str) -> str:
    html = _SCHOOL_INDEX_HREF_RE.sub(r"\1\2/\3", html)
    html = _REL_SCHOOL_INDEX_HREF_RE.sub(r"\1\2/\3", html)
    html = _REL_DEPT_INDEX_HREF_RE.sub(r"\1\2/\3", html)
    return html


def _version_share_image_url(url: str) -> str:
    if _UNVERSIONED_OG_IMAGE_RE.fullmatch(url.strip()) and url.strip() != OG_IMAGE_URL:
        return OG_IMAGE_URL
    return url


def _rewrite_share_image_urls(html: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if match.group(1) is not None:
            return match.group(1) + _version_share_image_url(match.group(2)) + match.group(3)
        return match.group(4) + _version_share_image_url(match.group(5)) + match.group(6)

    return _SHARE_IMAGE_META_RE.sub(replace, html)


def _ensure_share_head_tags(html: str) -> str:
    if _TWITTER_CARD_RE.search(html):
        html = _TWITTER_CARD_RE.sub('<meta name="twitter:card" content="summary_large_image">', html, count=1)
    missing: list[str] = []
    lowered = html.lower()
    for needle, tag in _SHARE_HEAD_TAGS:
        if needle == "twitter:card":
            if "twitter:card" not in lowered:
                missing.append(tag)
            continue
        if needle == "og:image":
            if 'property="og:image"' not in lowered and "property='og:image'" not in lowered:
                missing.append(tag)
            continue
        if needle not in lowered:
            missing.append(tag)
    if not missing:
        return html
    snippet = "".join(missing)
    if "</head>" in html:
        return html.replace("</head>", snippet + "</head>", 1)
    if "</HEAD>" in html:
        return html.replace("</HEAD>", snippet + "</HEAD>", 1)
    return html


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
    html = html.replace("topics/index.html", "topics/")
    html = _rewrite_school_index_hrefs(html)
    html = _TRENDS_HREF_RE.sub(lambda match: f"href={match.group(1)}{_rewrite_trends_href(match.group(2))}{match.group(1)}", html)
    html = _rewrite_share_image_urls(html)
    html = _ensure_share_head_tags(html)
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
    def school_index_html(sid: str) -> RedirectResponse:
        if not SCHOOL_RE.fullmatch(sid):
            raise _not_found()
        _require_page("schools", sid, "index.html")
        return RedirectResponse(url=f"/schools/{sid}/", status_code=301)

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
    def dept_index_html(sid: str, did: str) -> RedirectResponse:
        if not SCHOOL_RE.fullmatch(sid) or not DEPT_RE.fullmatch(did):
            raise _not_found()
        _require_page("schools", sid, did, "index.html")
        return RedirectResponse(url=f"/schools/{sid}/{did}/", status_code=301)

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
        xml = path.read_text(encoding="utf-8").replace("topics/index.html", "topics/")
        return Response(content=xml.encode("utf-8"), media_type=XML_TYPE)
