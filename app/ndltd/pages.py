from __future__ import annotations

import html as html_lib
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response

from app.config import ROOT
from app.school_preset import PRESET_CSS, PRESET_SECTION_ID, PRESET_STYLE_ID, render_school_preset
from app.seo import conditional_public_response

SCHOOL_RE = re.compile(r"^s-[0-9a-f]+$")
DEPT_RE = re.compile(r"^d-[0-9a-f]+$")
TOPIC_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TOPIC_REDIRECTS: dict[str, str] = {
    "sheng-cheng-shi": "/topics/sheng-cheng-shi-ren-gong-zhi-hui.html",
    "da-xing-yu-yan-mo-xing": "/topics/yu-yan-mo-xing.html",
    "gou-mai-yi-tu": "/topics/gou-mai-yi-yuan.html",
    "hu-li-ren-yuan": "/topics/hu-li.html",
    "tai-yang-neng-dian-chi": "/topics/tai-yang-neng.html",
}
TOPIC_DISPLAY_CASING = {"esg": "ESG", "transformer": "Transformer"}
_DEPRECATED_SLUGS_LONGEST = tuple(sorted(TOPIC_REDIRECTS, key=len, reverse=True))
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
_PUBLIC_HTML_CACHE = "public, max-age=60, s-maxage=300, stale-while-revalidate=60"
_PUBLIC_CSS_CACHE = "public, max-age=3600"
_PUBLIC_SITEMAP_CACHE = "public, max-age=300, s-maxage=3600"
_PRODUCT_INTERNAL_LINKS = (
    '<nav id="product-internal-links" aria-label="產品導覽">'
    '<a href="/guide">使用說明</a>'
    '<a href="/pricing">價格與訂單</a>'
    '<a href="/oral">口試練習</a>'
    '<a href="/schools/">論文資料庫</a>'
    '<a href="/topics/">論文主題</a>'
    '<a href="/#upload">免費健檢</a>'
    "</nav>"
)
_RELATED_STYLE_ID = "gsc-b2-related-style"
_RELATED_CSS = (
    f'<style id="{_RELATED_STYLE_ID}">'
    "#product-internal-links,#spa-internal-links{display:flex;flex-wrap:wrap;gap:8px 14px;"
    "max-width:100%;margin:12px 0}"
    "#related-topics,#related-schools,#related-topic-neighbors{max-width:100%;margin:16px 0}"
    "#related-topics ul,#related-schools ul,#related-topic-neighbors ul{display:flex;flex-wrap:wrap;"
    "gap:8px 14px;list-style:none;padding:0;margin:8px 0 0;max-width:100%}"
    "#related-topics a,#related-schools a,#related-topic-neighbors a,#product-internal-links a,"
    "#related-topics .related-more,#related-schools .related-more{"
    "overflow-wrap:anywhere;word-break:break-word}"
    "#related-topics h2,#related-schools h2,#related-topic-neighbors h2{"
    "margin:0 0 4px;font-size:1.15rem;overflow-wrap:anywhere}"
    "</style>"
)
_HOT_SCHOOL_TABLE_RE = re.compile(
    r"(<h3>\s*熱門學校\s*</h3>.*?<tbody>)(.*?)(</tbody>)",
    re.I | re.S,
)
_HOT_SCHOOL_NAME_RE = re.compile(
    r"(<td\b[^>]*>)(\s*)([^<]+?)(\s*)(</td>)",
    re.I,
)
_FOOTER_CLOSE_RE = re.compile(r"</footer\s*>", re.I)
_BODY_CLOSE_RE = re.compile(r"</body\s*>", re.I)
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
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.I | re.S)
_H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.I | re.S)
_CTA_ASIDE_RE = re.compile(
    r'(<aside\b[^>]*\bclass\s*=\s*["\'][^"\']*\bcta\b[^"\']*["\'][^>]*>)(.*?)(</aside>)',
    re.I | re.S,
)
_CTA_BTN_RE = re.compile(
    r"<a\b([^>]*\bclass\s*=\s*[\"'][^\"']*\bbtn\b[^\"']*[\"'][^>]*)>(.*?)</a>",
    re.I | re.S,
)
_HREF_ATTR_RE = re.compile(r"""(\bhref\s*=\s*["'])([^"']*)(["'])""", re.I)
_BREADCRUMB_SCHOOL_RE = re.compile(
    r"""<a\s+href=["'](?:https://thesis\.tmfdesk\.com)?/schools/(s-[0-9a-f]+)/["']>([^<]+)</a>""",
    re.I,
)
_TAG_RE = re.compile(r"<[^>]+>")
_SCHOOL_HEADING_CUTOFFS = (
    "博碩士論文統計與系所一覽",
    "博碩士論文統計",
    "歷屆博碩士論文",
    "博碩士論文",
)
_school_name_cache: tuple[str, float, dict[str, str]] | None = None
_school_name_to_sid_cache: tuple[str, float, dict[str, str]] | None = None
_topic_catalog_cache: tuple[str, float, list[tuple[str, str]]] | None = None
_topic_rank_cache: tuple[str, float, dict[str, int], int] | None = None
_sitemap_cache: dict[str, bytes] = {}
_sitemap_lock = threading.Lock()
_page_cache_lock = threading.Lock()
_topic_catalog_lock = _page_cache_lock
_TOPIC_CATALOG_PREFIX = 8000
_SCHOOL_NAME_PREFIX = 12000
_SITEMAP_FALLBACK_URLSET = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    "  <url><loc>https://thesis.tmfdesk.com/</loc></url>\n"
    "</urlset>\n"
).encode("utf-8")
_SITEMAP_FALLBACK_INDEX = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    "  <sitemap><loc>https://thesis.tmfdesk.com/sitemap.xml</loc></sitemap>\n"
    "</sitemapindex>\n"
).encode("utf-8")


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


def _read_text_prefix(path: Path, limit: int) -> str:
    with path.open(encoding="utf-8") as handle:
        return handle.read(limit)


def _rewrite_trends_href(url: str) -> str:
    parsed = urlparse(url)
    slug = (parse_qs(parsed.query).get("topic") or [""])[0].strip()
    if slug in TOPIC_REDIRECTS:
        target = TOPIC_REDIRECTS[slug]
    elif slug and _topic_html_exists(slug):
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


def _plain_text(value: str) -> str:
    text = html_lib.unescape(_TAG_RE.sub("", value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _name_from_heading(text: str) -> str:
    cleaned = _plain_text(text)
    if not cleaned:
        return ""
    cleaned = cleaned.split("｜", 1)[0].strip()
    for marker in _SCHOOL_HEADING_CUTOFFS:
        if marker in cleaned:
            prefix = cleaned.split(marker, 1)[0].strip()
            if prefix:
                return prefix
    if cleaned.endswith("論文格式健檢"):
        cleaned = cleaned[: -len("論文格式健檢")].strip(" ｜")
    return cleaned


def parse_school_name_from_html(html: str) -> str:
    try:
        title_match = _TITLE_RE.search(html or "")
        if title_match:
            name = _name_from_heading(title_match.group(1))
            if name:
                return name
        h1_match = _H1_RE.search(html or "")
        if h1_match:
            return _name_from_heading(h1_match.group(1))
    except Exception:
        return ""
    return ""


def school_name_map() -> dict[str, str]:
    global _school_name_cache
    root = _resolved_root()
    if root is None:
        return {}
    schools_dir = root / "schools"
    try:
        stamp = schools_dir.stat().st_mtime if schools_dir.is_dir() else root.stat().st_mtime
    except OSError:
        stamp = 0.0
    key = str(root)
    cached = _school_name_cache
    if cached and cached[0] == key and cached[1] == stamp:
        return cached[2]
    with _page_cache_lock:
        cached = _school_name_cache
        if cached and cached[0] == key and cached[1] == stamp:
            return cached[2]
        mapping: dict[str, str] = {}
        if schools_dir.is_dir():
            try:
                children = list(schools_dir.iterdir())
            except OSError:
                children = []
            for child in children:
                try:
                    if not child.is_dir() or not SCHOOL_RE.fullmatch(child.name):
                        continue
                    index = child / "index.html"
                    if not index.is_file():
                        continue
                    snippet = _read_text_prefix(index, _SCHOOL_NAME_PREFIX)
                    name = parse_school_name_from_html(snippet)
                    if name:
                        mapping[child.name] = name
                except Exception:
                    continue
        _school_name_cache = (key, stamp, mapping)
        return mapping


def _normalize_school_name(name: str) -> str:
    return re.sub(r"\s+", "", (name or "").replace("臺", "台")).strip()


def school_name_to_sid() -> dict[str, str]:
    global _school_name_to_sid_cache
    mapping = school_name_map()
    root = _resolved_root()
    key = str(root) if root is not None else ""
    cached_names = _school_name_cache
    stamp = cached_names[1] if cached_names and cached_names[0] == key else 0.0
    cached = _school_name_to_sid_cache
    if cached and cached[0] == key and cached[1] == stamp:
        return cached[2]
    with _page_cache_lock:
        cached_names = _school_name_cache
        stamp = cached_names[1] if cached_names and cached_names[0] == key else 0.0
        cached = _school_name_to_sid_cache
        if cached and cached[0] == key and cached[1] == stamp:
            return cached[2]
        reverse: dict[str, str] = {}
        for sid, name in mapping.items():
            if not name:
                continue
            reverse[name] = sid
            reverse[_normalize_school_name(name)] = sid
            reverse[name.replace("臺", "台")] = sid
            reverse[name.replace("台", "臺")] = sid
        _school_name_to_sid_cache = (key, stamp, reverse)
        return reverse


def _canonical_topic_is_public(slug: str) -> bool:
    return bool(slug) and slug not in TOPIC_REDIRECTS and _topic_html_exists(slug)


def canonical_topic_catalog() -> list[tuple[str, str]]:
    global _topic_catalog_cache
    root = _resolved_root()
    if root is None:
        return []
    topics_dir = root / "topics"
    manifest_path = topics_dir / "manifest-topics.json"
    try:
        stamp = topics_dir.stat().st_mtime if topics_dir.is_dir() else 0.0
        if manifest_path.is_file():
            stamp = max(stamp, manifest_path.stat().st_mtime)
    except OSError:
        stamp = 0.0
    key = str(root)
    cached = _topic_catalog_cache
    if cached and cached[0] == key and cached[1] == stamp:
        return cached[2]
    with _topic_catalog_lock:
        cached = _topic_catalog_cache
        if cached and cached[0] == key and cached[1] == stamp:
            return cached[2]
        slugs: list[str] = []
        if manifest_path.is_file():
            try:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                raw_pages = payload.get("topic_pages") if isinstance(payload, dict) else None
                if isinstance(raw_pages, list):
                    slugs = [str(item).strip() for item in raw_pages if str(item).strip()]
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
                slugs = []
        if not slugs and topics_dir.is_dir():
            try:
                slugs = sorted(
                    path.stem
                    for path in topics_dir.glob("*.html")
                    if path.name != "index.html" and TOPIC_RE.fullmatch(path.stem)
                )
            except OSError:
                slugs = []
        catalog: list[tuple[str, str]] = []
        seen: set[str] = set()
        for slug in slugs:
            if slug in seen or not _canonical_topic_is_public(slug):
                continue
            seen.add(slug)
            keyword = TOPIC_DISPLAY_CASING.get(slug, slug)
            path = safe_file(root, "topics", f"{slug}.html")
            if path is not None:
                try:
                    snippet = _read_text_prefix(path, _TOPIC_CATALOG_PREFIX)
                    extracted = _topic_keyword_from_html(snippet)
                    if extracted:
                        keyword = extracted
                except (OSError, UnicodeDecodeError):
                    pass
            catalog.append((slug, keyword))
        _topic_catalog_cache = (key, stamp, catalog)
        return catalog


def _inject_related_style(html: str) -> str:
    if _RELATED_STYLE_ID in html:
        return html
    if "</head>" in html:
        return html.replace("</head>", _RELATED_CSS + "</head>", 1)
    if "</HEAD>" in html:
        return html.replace("</HEAD>", _RELATED_CSS + "</HEAD>", 1)
    return html


def _insert_before_main_end(html: str, snippet: str) -> str:
    if "</main>" in html:
        return html.replace("</main>", snippet + "</main>", 1)
    if _FOOTER_CLOSE_RE.search(html):
        return _FOOTER_CLOSE_RE.sub(snippet + "</footer>", html, count=1)
    if _BODY_CLOSE_RE.search(html):
        return _BODY_CLOSE_RE.sub(snippet + "</body>", html, count=1)
    return html + snippet


def _topic_display_name(slug: str, keyword: str) -> str:
    return TOPIC_DISPLAY_CASING.get(slug, keyword or slug)


def _keyword_appears_in_text(keyword: str, text: str, lowered: str) -> bool:
    needle = (keyword or "").strip()
    if len(needle) < 2:
        return False
    if needle.isascii():
        return needle.lower() in lowered
    return needle in text


def _related_topics_for_school_html(html: str) -> tuple[list[tuple[str, str]], bool]:
    catalog = canonical_topic_catalog()
    if not catalog:
        return [], True
    text = _plain_text(html)
    lowered = text.lower()
    matched: list[tuple[str, str]] = []
    seen: set[str] = set()
    ranked = sorted(catalog, key=lambda item: len(item[1] or ""), reverse=True)
    for slug, keyword in ranked:
        if slug in seen:
            continue
        if _keyword_appears_in_text(keyword, text, lowered):
            matched.append((slug, keyword))
            seen.add(slug)
        if len(matched) >= 8:
            break
    if matched:
        return matched[:8], False
    return catalog[:6], True


def _school_name_variants(name: str) -> tuple[str, ...]:
    raw = (name or "").strip()
    if not raw:
        return ()
    variants = [raw, raw.replace("臺", "台"), raw.replace("台", "臺"), _normalize_school_name(raw)]
    unique: list[str] = []
    seen: set[str] = set()
    for item in variants:
        if item and item not in seen and len(item) >= 2:
            unique.append(item)
            seen.add(item)
    return tuple(unique)


def _related_schools_for_topic_html(html: str) -> tuple[list[tuple[str, str]], bool]:
    name_to_sid = school_name_to_sid()
    sid_to_name = school_name_map()
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    blob = html or ""
    text = _plain_text(blob)

    def add_sid(sid: str, fallback_name: str = "") -> None:
        if not sid or sid in seen or not SCHOOL_RE.fullmatch(sid):
            return
        seen.add(sid)
        found.append((sid, sid_to_name.get(sid) or fallback_name or sid))

    def add_name(raw_name: str) -> None:
        name = _plain_text(raw_name)
        if not name:
            return
        sid = (
            name_to_sid.get(name)
            or name_to_sid.get(_normalize_school_name(name))
            or name_to_sid.get(name.replace("臺", "台"))
            or name_to_sid.get(name.replace("台", "臺"))
        )
        if sid:
            add_sid(sid, name)

    table = _HOT_SCHOOL_TABLE_RE.search(blob)
    if table:
        for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", table.group(2), flags=re.I | re.S):
            add_name(cell)
            if len(found) >= 10:
                break
    if len(found) < 10:
        names = sorted({name for name in sid_to_name.values() if name}, key=len, reverse=True)
        for name in names:
            if len(found) >= 10:
                break
            if any(variant in blob or variant in text for variant in _school_name_variants(name)):
                add_name(name)
    if found:
        return found[:10], False
    fallback = [(sid, name) for sid, name in sorted(sid_to_name.items()) if SCHOOL_RE.fullmatch(sid)][:6]
    return fallback, True


def _link_hot_school_names(html: str) -> str:
    name_to_sid = school_name_to_sid()
    if not name_to_sid:
        return html

    def replace_table(match: re.Match[str]) -> str:
        body = match.group(2)

        def replace_cell(cell_match: re.Match[str]) -> str:
            inner = cell_match.group(3)
            if "<a " in inner.lower() or "<a>" in inner.lower():
                return cell_match.group(0)
            name = _plain_text(inner)
            sid = name_to_sid.get(name) or name_to_sid.get(_normalize_school_name(name))
            if not sid:
                return cell_match.group(0)
            href = f"/schools/{sid}/"
            linked = f'<a href="{href}">{html_lib.escape(name)}</a>'
            return f"{cell_match.group(1)}{cell_match.group(2)}{linked}{cell_match.group(4)}{cell_match.group(5)}"

        updated = _HOT_SCHOOL_NAME_RE.sub(replace_cell, body)
        return match.group(1) + updated + match.group(3)

    return _HOT_SCHOOL_TABLE_RE.sub(replace_table, html, count=1)


def _related_topics_block(items: list[tuple[str, str]], heading: str = "相關主題") -> str:
    links = "".join(
        f'<li><a href="/topics/{html_lib.escape(slug, quote=True)}.html">'
        f"{html_lib.escape(_topic_display_name(slug, keyword))}</a></li>"
        for slug, keyword in items
        if _canonical_topic_is_public(slug)
    )
    if not links:
        links = '<li><a href="/topics/">論文主題總覽</a></li>'
    return (
        f'<section id="related-topics" aria-label="{html_lib.escape(heading, quote=True)}">'
        f"<h2>{html_lib.escape(heading)}</h2>"
        f"<ul>{links}</ul>"
        '<p class="related-more"><a href="/topics/">查看全部論文主題</a></p>'
        "</section>"
    )


def _related_schools_block(items: list[tuple[str, str]], heading: str = "相關學校") -> str:
    links = "".join(
        f'<li><a href="/schools/{html_lib.escape(sid, quote=True)}/">{html_lib.escape(name)}</a></li>'
        for sid, name in items
        if SCHOOL_RE.fullmatch(sid)
    )
    if not links:
        links = '<li><a href="/schools/">論文資料庫</a></li>'
    return (
        f'<section id="related-schools" aria-label="{html_lib.escape(heading, quote=True)}">'
        f"<h2>{html_lib.escape(heading)}</h2>"
        f"<ul>{links}</ul>"
        '<p class="related-more"><a href="/schools/">查看全臺學校論文資料庫</a></p>'
        "</section>"
    )


def _topic_keyword_similarity(left: str, right: str) -> int:
    a = (left or "").strip()
    b = (right or "").strip()
    if not a or not b:
        return 0
    a_cmp = a.lower() if a.isascii() else a
    b_cmp = b.lower() if b.isascii() else b
    if a_cmp == b_cmp:
        return 0
    score = 0
    if len(a_cmp) >= 2 and len(b_cmp) >= 2 and (a_cmp in b_cmp or b_cmp in a_cmp):
        score += 100 + min(len(a_cmp), len(b_cmp))
    if len(a_cmp) >= 2 and len(b_cmp) >= 2:
        grams_a = {a_cmp[i : i + 2] for i in range(len(a_cmp) - 1)}
        grams_b = {b_cmp[i : i + 2] for i in range(len(b_cmp) - 1)}
        score += len(grams_a & grams_b)
    return score


def _neighbor_topics_block(slug: str) -> str:
    catalog = canonical_topic_catalog()
    current_keyword = ""
    for item_slug, keyword in catalog:
        if item_slug == slug:
            current_keyword = keyword
            break
    scored: list[tuple[int, str, str]] = []
    others: list[tuple[str, str]] = []
    for item_slug, keyword in catalog:
        if item_slug == slug or not _canonical_topic_is_public(item_slug):
            continue
        others.append((item_slug, keyword))
        score = _topic_keyword_similarity(current_keyword, keyword)
        if score > 0:
            scored.append((score, item_slug, keyword))
    scored.sort(key=lambda item: (-item[0], item[1]))
    items = [(item_slug, keyword) for _score, item_slug, keyword in scored[:6]]
    if len(items) < 6:
        seen = {item_slug for item_slug, _keyword in items}
        for item_slug, keyword in others:
            if item_slug in seen:
                continue
            items.append((item_slug, keyword))
            seen.add(item_slug)
            if len(items) >= 6:
                break
    if not items:
        return ""
    links = "".join(
        f'<li><a href="/topics/{html_lib.escape(item_slug, quote=True)}.html">'
        f"{html_lib.escape(_topic_display_name(item_slug, keyword))}</a></li>"
        for item_slug, keyword in items
        if _canonical_topic_is_public(item_slug)
    )
    if not links:
        return ""
    return (
        '<section id="related-topic-neighbors" aria-label="更多論文主題">'
        "<h2>更多論文主題</h2>"
        f"<ul>{links}</ul>"
        "</section>"
    )


def _inject_school_related_topics(html: str) -> str:
    html = _inject_related_style(html)
    if 'id="related-topics"' in html:
        return html
    items, fallback = _related_topics_for_school_html(html)
    heading = "熱門主題" if fallback else "相關主題"
    return _insert_before_main_end(html, _related_topics_block(items, heading=heading))


def _inject_topic_related_schools(html: str) -> str:
    html = _inject_related_style(html)
    html = _link_hot_school_names(html)
    snippet = ""
    if 'id="related-schools"' not in html:
        items, fallback = _related_schools_for_topic_html(html)
        heading = "學校論文資料庫" if fallback else "相關學校"
        snippet += _related_schools_block(items, heading=heading)
    if 'id="related-topic-neighbors"' not in html:
        slug = _canonical_topic_slug(html)
        snippet += _neighbor_topics_block(slug)
    if snippet:
        html = _insert_before_main_end(html, snippet)
    return html


def _school_name_for_page(html: str, kind: str, school_id: str | None) -> str:
    try:
        if school_id:
            mapped = school_name_map().get(school_id) or ""
            if mapped:
                return mapped
        crumb = _BREADCRUMB_SCHOOL_RE.search(html or "")
        if crumb:
            name = _plain_text(crumb.group(2))
            if name:
                return name
        if kind == "school":
            return parse_school_name_from_html(html)
        if kind == "department":
            title_name = parse_school_name_from_html(html)
            if title_name:
                return title_name
    except Exception:
        return school_id or ""
    return school_id or ""


def _cta_href(kind: str, school_id: str | None) -> str:
    if kind in {"school", "department"} and school_id and SCHOOL_RE.fullmatch(school_id):
        return f"{SITE_ORIGIN}/?school={school_id}#upload"
    return f"{SITE_ORIGIN}/#upload"


def _cta_label(kind: str, school_name: str, school_id: str | None) -> str:
    if kind in {"school", "department"}:
        if school_name:
            return f"用{school_name}格式預設免費健檢"
        if school_id:
            return f"前往免費論文格式健檢（{school_id}）"
    return "前往免費論文格式健檢"


def _rewrite_cta_aside(html: str, kind: str, school_id: str | None) -> str:
    school_name = ""
    if kind in {"school", "department"}:
        school_name = _school_name_for_page(html, kind, school_id)
    href = _cta_href(kind, school_id)
    label = html_lib.escape(_cta_label(kind, school_name, school_id), quote=False)

    def replace_aside(match: re.Match[str]) -> str:
        inner = match.group(2)

        def replace_btn(btn_match: re.Match[str]) -> str:
            attrs = btn_match.group(1)
            if _HREF_ATTR_RE.search(attrs):
                attrs = _HREF_ATTR_RE.sub(rf"\1{href}\3", attrs, count=1)
            else:
                attrs = f'{attrs} href="{href}"'
            return f"<a{attrs}>{label}</a>"

        updated, count = _CTA_BTN_RE.subn(replace_btn, inner, count=1)
        if count == 0:
            updated = f'{inner}<a class="btn" href="{html_lib.escape(href, quote=True)}">{label}</a>'
        return match.group(1) + updated + match.group(3)

    return _CTA_ASIDE_RE.sub(replace_aside, html, count=1)


def _normalize_json_ld_script_close(html: str) -> str:
    if not html or "<\\/script>" not in html:
        return html
    parts: list[str] = []
    pos = 0
    escaped_close = "<\\/script>"
    real_close = "</script>"
    for match in _JSON_LD_OPEN_RE.finditer(html):
        if match.start() < pos:
            continue
        parts.append(html[pos : match.end()])
        start = match.end()
        real_at = html.lower().find(real_close, start)
        escaped_at = html.find(escaped_close, start)
        if escaped_at != -1 and (real_at == -1 or escaped_at < real_at):
            parts.append(html[start:escaped_at])
            parts.append(real_close)
            pos = escaped_at + len(escaped_close)
            continue
        if real_at != -1:
            end = real_at + len(real_close)
            parts.append(html[start:end])
            pos = end
            continue
        parts.append(html[start:])
        pos = len(html)
        break
    parts.append(html[pos:])
    return "".join(parts)


def _ensure_site_header(html: str) -> str:
    if _SITE_HEADER_RE.search(html or ""):
        return html
    if _BODY_OPEN_RE.search(html or ""):
        return _BODY_OPEN_RE.sub(lambda match: match.group(0) + _SITE_HEADER_HTML, html, count=1)
    return _SITE_HEADER_HTML + html


def _deprecated_topic_href_re() -> re.Pattern[str]:
    slugs = "|".join(re.escape(slug) for slug in _DEPRECATED_SLUGS_LONGEST)
    return re.compile(
        rf"""(href\s*=\s*["'])((?:https://thesis\.tmfdesk\.com)?(?:/topics/|\./)?)({slugs})\.html(["'])""",
        re.I,
    )


_DEPRECATED_TOPIC_HREF_RE = _deprecated_topic_href_re()
_TOPIC_SLUG_FROM_HREF_RE = re.compile(
    r"(?:https://thesis\.tmfdesk\.com)?(?:/topics/)?([a-z0-9]+(?:-[a-z0-9]+)*)\.html",
    re.I,
)
_TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.I | re.S)
_TR_RE = re.compile(r"<tr\b[^>]*>.*?</tr>", re.I | re.S)
_TH_RE = re.compile(r"<th\b[^>]*>(.*?)</th>", re.I | re.S)
_TD_OPEN_RE = re.compile(r"<td\b([^>]*)>", re.I)
_THESES_UL_RE = re.compile(r'<ul class="theses">(.*?)</ul>', re.I | re.S)
_THESES_HEADING_RE = re.compile(
    r"(<h2\b[^>]*>)([^<]*(?:代表性論文|代表論文|最新代表論文|代表性博碩士論文（碩博混合）|"
    r"代表性博士論文|代表性碩士論文)[^<]*)(</h2>)(\s*)(<p class=\"note\">.*?</p>)?",
    re.I | re.S,
)
_CANONICAL_TOPIC_RE = re.compile(
    r"""rel=["']canonical["']\s+href=["']https://thesis\.tmfdesk\.com/topics/([a-z0-9-]+)\.html["']""",
    re.I,
)
_STATS_BLOCK_END = "<h2>112–114 學年三年篇數趨勢</h2>"
_SITEMAP_URL_RE = re.compile(r"[ \t]*<url>.*?</url>\s*", re.S)
_OVERVIEW_STYLE_ID = "p2-overview-style"
_SCHOOL_FILTER_SCRIPT_RE = re.compile(
    r"<script>\(function\(\)\{var q=document\.getElementById\('school-filter'\);.*?</script>",
    re.S,
)


def _rewrite_deprecated_topic_hrefs(html: str) -> str:
    def replace(match: re.Match[str]) -> str:
        slug = match.group(3)
        target = TOPIC_REDIRECTS.get(slug)
        if not target:
            return match.group(0)
        original = match.group(2)
        href = f"{SITE_ORIGIN}{target}" if original.startswith("https://") else target
        return f"{match.group(1)}{href}{match.group(4)}"

    return _DEPRECATED_TOPIC_HREF_RE.sub(replace, html)


def _slug_from_href(href: str) -> str:
    match = _TOPIC_SLUG_FROM_HREF_RE.search(href or "")
    return match.group(1) if match else ""


def _row_has_deprecated_topic(row_html: str) -> bool:
    for href in re.findall(r"""href\s*=\s*["']([^"']+)["']""", row_html, flags=re.I):
        if _slug_from_href(href) in TOPIC_REDIRECTS:
            return True
    return False


def _filter_deprecated_topic_rows(html: str) -> str:
    def filter_table(match: re.Match[str]) -> str:
        table = match.group(0)

        def keep_row(row_match: re.Match[str]) -> str:
            row = row_match.group(0)
            if "<th" in row.lower():
                return row
            return "" if _row_has_deprecated_topic(row) else row

        return _TR_RE.sub(keep_row, table)

    html = _TABLE_RE.sub(filter_table, html)

    def keep_li(match: re.Match[str]) -> str:
        item = match.group(0)
        return "" if _row_has_deprecated_topic(item) else item

    html = re.sub(r"<li\b[^>]*>.*?</li>", keep_li, html, flags=re.I | re.S)
    return html


def clear_page_caches() -> None:
    global _school_name_cache, _school_name_to_sid_cache, _topic_catalog_cache, _topic_rank_cache
    with _page_cache_lock:
        _school_name_cache = None
        _school_name_to_sid_cache = None
        _topic_catalog_cache = None
        _topic_rank_cache = None


def clear_sitemap_cache() -> None:
    with _sitemap_lock:
        _sitemap_cache.clear()


def _fallback_sitemap_bytes(name: str) -> bytes:
    if name == "sitemap-ndltd-index.xml":
        return _SITEMAP_FALLBACK_INDEX
    return _SITEMAP_FALLBACK_URLSET


def _cached_or_fallback_sitemap(name: str) -> bytes:
    with _sitemap_lock:
        cached = _sitemap_cache.get(name)
    if cached:
        return cached
    return _fallback_sitemap_bytes(name)


_SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_SITEMAP_ROOT_TAGS = {
    "sitemap-ndltd-index.xml": f"{_SITEMAP_NS}sitemapindex",
    "sitemap-schools.xml": f"{_SITEMAP_NS}urlset",
    "sitemap-topics.xml": f"{_SITEMAP_NS}urlset",
}


_SITEMAP_PARSE_ERRORS = (ElementTree.ParseError, ValueError, LookupError)


def _sitemap_payload_is_valid(name: str, payload: bytes) -> bool:
    try:
        root = ElementTree.fromstring(payload)
    except _SITEMAP_PARSE_ERRORS:
        return False
    expected = _SITEMAP_ROOT_TAGS.get(name)
    return bool(expected) and root.tag == expected


def _load_sitemap_bytes(name: str) -> bytes:
    try:
        root = _resolved_root()
        if root is None:
            return _cached_or_fallback_sitemap(name)
        path = safe_file(root, name)
        if path is None:
            return _cached_or_fallback_sitemap(name)
        xml = path.read_text(encoding="utf-8").replace("topics/index.html", "topics/")
        if name == "sitemap-topics.xml":
            xml = _filter_topics_sitemap(xml)
        payload = xml.encode("utf-8")
        if not _sitemap_payload_is_valid(name, payload):
            return _cached_or_fallback_sitemap(name)
    except (OSError, UnicodeDecodeError, *_SITEMAP_PARSE_ERRORS):
        return _cached_or_fallback_sitemap(name)
    with _sitemap_lock:
        _sitemap_cache[name] = payload
    return payload


def _filter_topics_sitemap(xml: str) -> str:
    def keep(match: re.Match[str]) -> str:
        block = match.group(0)
        for slug in TOPIC_REDIRECTS:
            if f"/topics/{slug}.html" in block:
                return ""
        return block

    return _SITEMAP_URL_RE.sub(keep, xml)


def _topic_keyword_from_html(html: str) -> str:
    match = _H1_RE.search(html or "")
    if not match:
        return ""
    text = _plain_text(match.group(1))
    suffix = "相關博碩士論文與研究趨勢"
    if text.endswith(suffix):
        text = text[: -len(suffix)].strip()
    return text


def _canonical_topic_slug(html: str) -> str:
    match = _CANONICAL_TOPIC_RE.search(html or "")
    return match.group(1) if match else ""


def _apply_display_casing_topic(html: str, slug: str) -> str:
    display = TOPIC_DISPLAY_CASING.get(slug)
    if not display:
        return html
    raw = slug
    replacements = (
        (f"<title>{raw}", f"<title>{display}"),
        (f"<h1>{raw}", f"<h1>{display}"),
        (f'aria-current="page">{raw}</li>', f'aria-current="page">{display}</li>'),
        (f"「{raw}」", f"「{display}」"),
        (f'aria-label="{raw} ', f'aria-label="{display} '),
        (f"<title>{raw} ", f"<title>{display} "),
    )
    for old, new in replacements:
        html = html.replace(old, new)
    return html


def _apply_display_casing_topics_index(html: str) -> str:
    html = html.replace(">esg</a>", ">ESG</a>")
    html = html.replace(">transformer</a>", ">Transformer</a>")
    return html


def canonical_topic_rank_map() -> tuple[dict[str, int], int]:
    global _topic_rank_cache
    root = _resolved_root()
    if root is None:
        return {}, 0
    index_path = root / "topics" / "index.html"
    try:
        stamp = index_path.stat().st_mtime if index_path.is_file() else 0.0
    except OSError:
        stamp = 0.0
    key = str(root)
    cached = _topic_rank_cache
    if cached and cached[0] == key and cached[1] == stamp:
        return cached[2], cached[3]
    ranks: dict[str, int] = {}
    if index_path.is_file():
        try:
            index_html = _filter_deprecated_topic_rows(index_path.read_text(encoding="utf-8"))
        except OSError:
            index_html = ""
        tables = _TABLE_RE.findall(index_html)
        if len(tables) >= 2:
            rank = 0
            for row in _TR_RE.findall(tables[1]):
                if "<th" in row.lower() or "<td" not in row.lower():
                    continue
                slug = ""
                for href in re.findall(r"""href\s*=\s*["']([^"']+)["']""", row, flags=re.I):
                    slug = _slug_from_href(href)
                    if slug:
                        break
                if not slug or slug in TOPIC_REDIRECTS:
                    continue
                rank += 1
                ranks[slug] = rank
    total = len(ranks)
    _topic_rank_cache = (key, stamp, ranks, total)
    return ranks, total


def _apply_canonical_topic_rank(html: str, slug: str) -> str:
    ranks, total = canonical_topic_rank_map()
    rank = ranks.get(slug)
    if rank and total:
        html = re.sub(
            r"<b>#\d+</b><span>熱門主題排名（共 \d+）</span>",
            f"<b>#{rank}</b><span>熱門主題排名（共 {total}）</span>",
            html,
            count=1,
        )
        html = re.sub(r"三年總量第 \d+ 名", f"三年總量第 {rank} 名", html, count=1)
        return html
    if total:
        html = html.replace("熱門主題排名（共 100）", f"熱門主題排名（共 {total}）")
    return html


def _rewrite_topic_page(html: str) -> str:
    slug = _canonical_topic_slug(html)
    html = _apply_display_casing_topic(html, slug)
    html = html.replace("<span>三年合計篇數</span>", "<span>三年合計（題名包含）</span>")
    html = _apply_canonical_topic_rank(html, slug)
    keyword = _topic_keyword_from_html(html) or TOPIC_DISPLAY_CASING.get(slug, slug)
    note = (
        '<p class="note topic-methodology">統計口徑說明：本頁所稱「相關論文」與「題名包含」採同一定義，'
        f"均以 112–114 學年國家圖書館開放資料中論文題名包含「{html_lib.escape(keyword)}」之篇數計算。</p>"
    )
    if "topic-methodology" not in html and _STATS_BLOCK_END in html:
        html = html.replace(_STATS_BLOCK_END, note + _STATS_BLOCK_END, 1)
    return _upgrade_topic_detail_visual(html)


_TOPIC_DETAIL_STYLE_ID = "r13-topic-detail-visual"
_TOPIC_HERO_LEAD_RE = re.compile(
    r"(<h1\b[^>]*>.*?</h1>\s*)<p(?:\s[^>]*)?>在國家圖書館.*?題名包含「([^」]+)」"
    r"的論文共 <b>([^<]+)</b> 篇，為三年總量第 (\d+) 名.*?</p>",
    re.I | re.S,
)
_TOPIC_RAW_GROWTH_STAT_RE = re.compile(
    r'<div class="stat">(?:<svg\b[^>]*>.*?</svg>)?<b class="(?:up|down)">[^<]*</b>'
    r"<span>原始篇數成長率（112→114）</span></div>",
    re.I | re.S,
)
_TOPIC_DETAIL_STAT_RE = re.compile(
    r'<div class="stat">(<b\b[^>]*>.*?</b><span>(.*?)</span>)</div>',
    re.I | re.S,
)
_TOPIC_FORMULA_NOTE_RE = re.compile(
    r'<p class="note">原始篇數成長率＝.*?</p>',
    re.I | re.S,
)
_TOPIC_LONG_CTA_RE = re.compile(
    r'(<aside class="cta"[^>]*>.*?<p>)找到研究方向與參考文獻後，上傳自己的論文檔案，即可使用免費論文格式健檢，'
    r"檢查頁碼、目錄、章節層級等常見格式問題。(</p>)",
    re.I | re.S,
)
_TOPIC_DETAIL_KPI_ICONS = (
    (
        "三年合計",
        '<svg class="lucide lucide-file-text kpi-icon" xmlns="http://www.w3.org/2000/svg" '
        'width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>'
        "</svg>",
    ),
    (
        "排名",
        '<svg class="lucide lucide-trophy kpi-icon" xmlns="http://www.w3.org/2000/svg" '
        'width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6"/><path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18"/>'
        '<path d="M4 22h16"/><path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22"/>'
        '<path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22"/>'
        '<path d="M18 2H6v7a6 6 0 0 0 12 0V2Z"/>'
        "</svg>",
    ),
    (
        "占比成長率",
        '<svg class="lucide lucide-chart-column kpi-icon" xmlns="http://www.w3.org/2000/svg" '
        'width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M3 3v18h18"/><path d="M7 16v-5"/><path d="M12 16V8"/><path d="M17 16v-3"/>'
        "</svg>",
    ),
)
_TOPIC_DETAIL_CSS = """
<style id="r13-topic-detail-visual">
html,body{max-width:100%;overflow-x:hidden}
body.topic-detail .wrap{padding:0 16px}
body.topic-detail header.site{padding:6px 0}
body.topic-detail nav.bc{margin:4px 0 0}
body.topic-detail h1{font-size:1.15rem;line-height:1.28;margin:4px 0 2px;overflow-wrap:anywhere}
body.topic-detail .lead,body.topic-detail main>p{margin:0 0 8px;color:#3e4c59;font-size:.9rem;line-height:1.45}
body.topic-detail .stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:8px 0}
body.topic-detail .stat:nth-child(2){grid-column:1 / -1;grid-row:2}
body.topic-detail .stat:nth-child(3){grid-column:2;grid-row:1}
body.topic-detail .stat{display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto auto;column-gap:8px;align-items:center;padding:8px 10px;min-width:0;text-align:left}
body.topic-detail .stat .kpi-icon{grid-row:1 / span 2;color:#1d4e89;flex-shrink:0}
body.topic-detail .stat b{font-size:1.15rem;line-height:1.15;color:#1d4e89}
body.topic-detail .stat span{font-size:.8rem;color:#3e4c59;line-height:1.25}
body.topic-detail .note{color:#3e4c59}
body.topic-detail svg.chart{max-width:100%;height:auto}
body.topic-detail .cta{background:#fff7ed;border-color:#fed7aa}
body.topic-detail .cta h2,body.topic-detail .cta p{color:#7c2d12}
body.topic-detail .cta .btn{display:inline-flex;align-items:center;justify-content:center;min-height:44px;background:#b83b08;color:#fff;padding:10px 16px;box-sizing:border-box}
@media (max-width:640px){
body.topic-detail .two{grid-template-columns:minmax(0,1fr)}
body.topic-detail .cta .btn{width:100%}
body.topic-detail .overview-cards-table{width:100%;border:0}
body.topic-detail .overview-cards-table thead{display:none}
body.topic-detail .overview-cards-table tbody{display:grid;gap:10px}
body.topic-detail .overview-cards-table tr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 10px;align-items:center;background:#fff;border:1px solid #e1e6eb;border-radius:10px;padding:12px 14px}
body.topic-detail .overview-cards-table td{border:0;padding:0;text-align:left}
body.topic-detail .overview-cards-table td:first-child{font-weight:700}
body.topic-detail .overview-cards-table td:not(:first-child){text-align:right;font-weight:700;color:#1d4e89}
body.topic-detail .overview-cards-table td:not(:first-child)::before{content:attr(data-label);display:inline;margin-right:8px;font-weight:600;color:#3e4c59}
body.topic-detail .topic-year-table tr{grid-template-columns:minmax(0,1fr) auto}
body.topic-detail .topic-year-table td:first-child{grid-column:1 / -1;border-bottom:1px solid #eef3f8;padding:0 0 6px}
body.topic-detail .topic-year-table td:not(:first-child){grid-column:1 / -1;display:flex;justify-content:space-between;align-items:baseline;gap:12px;text-align:right;font-weight:700;color:#1d4e89}
body.topic-detail .topic-year-table td:not(:first-child)::before{display:block;text-align:left;font-weight:600;color:#3e4c59}
body.topic-detail .tablewrap{overflow-x:hidden}
}
@media (min-width:641px){
body.topic-detail h1{font-size:1.65rem;margin:12px 0 8px}
body.topic-detail .stats{grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:16px 0}
body.topic-detail .stat:nth-child(2),body.topic-detail .stat:nth-child(3){grid-column:auto;grid-row:auto}
body.topic-detail .stat b{font-size:1.35rem}
}
</style>
""".strip()


def _ensure_topic_detail_body_class(html: str) -> str:
    body_match = _BODY_CLASS_RE.search(html)
    if body_match and re.search(r"\btopic-detail\b", body_match.group(0)):
        return html

    def add_class(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        class_match = re.search(r'\bclass\s*=\s*["\']([^"\']*)["\']', attrs, flags=re.I)
        if class_match:
            classes = (class_match.group(1) + " topic-detail").strip()
            attrs = attrs[: class_match.start()] + f'class="{classes}"' + attrs[class_match.end() :]
            return f"<body{attrs}>"
        return f'<body class="topic-detail"{attrs}>'

    if _BODY_CLASS_RE.search(html):
        return _BODY_CLASS_RE.sub(add_class, html, count=1)
    return html


def _tighten_topic_detail_hero(html: str) -> str:
    def replace(match: re.Match[str]) -> str:
        keyword, total, rank = match.group(2), match.group(3), match.group(4)
        lead = (
            f'<p class="lead">題名包含「{keyword}」，'
            f"112–114 學年共 {html_lib.escape(total)} 篇，三年總量第 {rank} 名。</p>"
        )
        return match.group(1) + lead

    return _TOPIC_HERO_LEAD_RE.sub(replace, html, count=1)


def _upgrade_topic_detail_kpis(html: str) -> str:
    html = _TOPIC_RAW_GROWTH_STAT_RE.sub("", html, count=1)
    html = html.replace(
        "<span>占比標準化成長率（112→114）</span>",
        "<span>占比成長率（112→114）</span>",
    )

    def add_icon(match: re.Match[str]) -> str:
        inner, label = match.group(1), match.group(2)
        icon = ""
        for key, svg in _TOPIC_DETAIL_KPI_ICONS:
            if key in label:
                icon = svg
                break
        return f'<div class="stat">{icon}{inner}</div>'

    stats_at = html.find('class="stats"')
    if stats_at == -1:
        return html
    block_end = html.find(_STATS_BLOCK_END, stats_at)
    if block_end == -1:
        block_end = html.find("</main>", stats_at)
    if block_end == -1:
        return html
    block = html[stats_at:block_end]
    if "kpi-icon" in block:
        return html
    updated = _TOPIC_DETAIL_STAT_RE.sub(add_icon, block)
    return html[:stats_at] + updated + html[block_end:]


def _shorten_topic_detail_notes(html: str) -> str:
    html = _TOPIC_FORMULA_NOTE_RE.sub(
        '<p class="note topic-growth-note">占比成長率依各學年占比計算。</p>',
        html,
        count=1,
    )
    return _TOPIC_LONG_CTA_RE.sub(r"\1上傳論文，即可免費檢查格式。\2", html, count=1)


def _annotate_topic_detail_tables(html: str) -> str:
    seen = {"n": 0}

    def replace(match: re.Match[str]) -> str:
        table = _annotate_table_labels(match.group(0))
        seen["n"] += 1
        if seen["n"] == 1 and "topic-year-table" not in table:
            table = table.replace(
                'class="overview-cards-table"',
                'class="overview-cards-table topic-year-table"',
                1,
            )
        return table

    return _TABLE_RE.sub(replace, html)


def _inject_topic_detail_style(html: str) -> str:
    if _TOPIC_DETAIL_STYLE_ID in html:
        return html
    if "</head>" in html:
        return html.replace("</head>", _TOPIC_DETAIL_CSS + "</head>", 1)
    if "</HEAD>" in html:
        return html.replace("</HEAD>", _TOPIC_DETAIL_CSS + "</HEAD>", 1)
    return _TOPIC_DETAIL_CSS + html


def _upgrade_topic_detail_visual(html: str) -> str:
    html = _ensure_topic_detail_body_class(html)
    html = _tighten_topic_detail_hero(html)
    html = _upgrade_topic_detail_kpis(html)
    html = _shorten_topic_detail_notes(html)
    html = _annotate_topic_detail_tables(html)
    html = _inject_topic_detail_style(html)
    return html


def _count_thesis_degrees(ul_inner: str) -> tuple[int, int]:
    phd = len(re.findall(r"・博士・", ul_inner or ""))
    master = len(re.findall(r"・碩士・", ul_inner or ""))
    return phd, master


def _honest_theses_copy(phd: int, master: int) -> tuple[str, str] | None:
    if phd > 0 and master > 0:
        return (
            "代表性博碩士論文（碩博混合）",
            f"本清單為碩博混合精選（博士 {phd} 篇、碩士 {master} 篇），優先列出最新學年論文，點題名可前往國家圖書館原始論文頁面。",
        )
    if phd > 0:
        return (
            "代表性博士論文",
            f"本清單依最新學年列出博士論文（共 {phd} 篇），點題名可前往國家圖書館原始論文頁面。",
        )
    if master > 0:
        return (
            "代表性碩士論文",
            f"本清單依最新學年列出碩士論文（共 {master} 篇），點題名可前往國家圖書館原始論文頁面。",
        )
    return None


def _rewrite_honest_theses_headings(html: str) -> str:
    ul_match = _THESES_UL_RE.search(html)
    if not ul_match:
        return html
    copy = _honest_theses_copy(*_count_thesis_degrees(ul_match.group(1)))
    if copy is None:
        return html
    heading, note = copy

    def replace(match: re.Match[str]) -> str:
        updated = f"{match.group(1)}{heading}{match.group(3)}"
        spacer = match.group(4) or ""
        existing_note = match.group(5)
        if existing_note:
            return f'{updated}{spacer}<p class="note">{note}</p>'
        return f"{updated}{spacer}"

    html = _THESES_HEADING_RE.sub(replace, html, count=1)
    html = re.sub(
        r'(<ul class="theses">.*?</ul>\s*)<p class="note">.*?</p>',
        rf'\1<p class="note">{note}</p>',
        html,
        count=1,
        flags=re.I | re.S,
    )
    return html


def _parse_growth(value: str) -> str:
    text = _plain_text(value)
    return text


def _annotate_table_labels(table_html: str, labels: list[str] | None = None) -> str:
    if 'class="overview-cards-table"' not in table_html and "overview-cards-table" not in table_html:
        table_html = re.sub(r"<table\b", '<table class="overview-cards-table"', table_html, count=1, flags=re.I)
    header_labels = labels
    if header_labels is None:
        header_labels = [_plain_text(item) for item in _TH_RE.findall(table_html)]

    def annotate_row(match: re.Match[str]) -> str:
        row = match.group(0)
        if "<th" in row.lower() or "data-label=" in row:
            return row
        index = {"i": 0}

        def add_label(td_match: re.Match[str]) -> str:
            attrs = td_match.group(1) or ""
            label = header_labels[index["i"]] if index["i"] < len(header_labels) else ""
            index["i"] += 1
            if "data-label=" in attrs:
                return td_match.group(0)
            return f'<td{attrs} data-label="{html_lib.escape(label, quote=True)}">'

        return _TD_OPEN_RE.sub(add_label, row)

    return _TR_RE.sub(annotate_row, table_html)


def _main_topic_row_attrs(row: str, rank: int) -> str:
    if "data-rank=" in row:
        if rank > 20 and "is-collapsed" not in row:
            return re.sub(r"<tr\b", '<tr class="topic-extra-row is-collapsed"', row, count=1, flags=re.I)
        return row
    hrefs = re.findall(r"""href\s*=\s*["']([^"']+)["']""", row, flags=re.I)
    topic = ""
    link = re.search(r"<a\b[^>]*>(.*?)</a>", row, re.I | re.S)
    if link:
        topic = _plain_text(link.group(1))
    cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)
    growth = _parse_growth(cells[-1]) if cells else ""
    classes = []
    if rank > 20:
        classes.append("topic-extra-row")
        classes.append("is-collapsed")
    class_attr = f' class="{" ".join(classes)}"' if classes else ""
    attrs = (
        f'{class_attr} data-topic="{html_lib.escape(topic, quote=True)}"'
        f' data-growth="{html_lib.escape(growth, quote=True)}"'
        f' data-rank="{rank}"'
    )
    return re.sub(r"<tr\b", f"<tr{attrs}", row, count=1, flags=re.I)


def _enhance_topics_tables(html: str) -> str:
    tables = list(_TABLE_RE.finditer(html))
    if len(tables) < 2:
        return html
    rising = _annotate_table_labels(tables[0].group(0))
    main = tables[1].group(0)
    rank = {"n": 0}

    def rewrite_main_row(match: re.Match[str]) -> str:
        row = match.group(0)
        if "<th" in row.lower():
            return row
        rank["n"] += 1
        return _main_topic_row_attrs(row, rank["n"])

    main = _TR_RE.sub(rewrite_main_row, main)
    main = _annotate_table_labels(main)
    rising = _clarify_topics_year_labels(rising)
    main = _clarify_topics_year_labels(main)
    html = html[: tables[0].start()] + rising + html[tables[0].end() : tables[1].start()] + main + html[tables[1].end() :]
    return html


def _clarify_topics_year_labels(table_html: str) -> str:
    for year in ("112", "113", "114"):
        table_html = table_html.replace(f"<th>{year}</th>", f"<th>{year} 學年</th>")
        table_html = table_html.replace(f'data-label="{year}"', f'data-label="{year} 學年"')
    return table_html


def _count_main_topic_rows(html: str) -> int:
    tables = _TABLE_RE.findall(html)
    if len(tables) < 2:
        return 0
    return sum(1 for row in _TR_RE.findall(tables[1]) if "<td" in row.lower())


_JSON_LD_SCRIPT_RE = re.compile(
    r'(<script\b[^>]*\btype\s*=\s*["\']application/ld\+json["\'][^>]*>)(.*?)(</script>)',
    re.I | re.S,
)
_JSON_LD_OPEN_RE = re.compile(
    r'<script\b[^>]*\btype\s*=\s*["\']application/ld\+json["\'][^>]*>',
    re.I,
)
_SITE_HEADER_RE = re.compile(
    r'<header\b[^>]*\bclass\s*=\s*["\'][^"\']*\bsite\b',
    re.I,
)
_SITE_HEADER_HTML = (
    '<header class="site"><div class="wrap">'
    '<a href="https://thesis.tmfdesk.com/">論文格式健檢</a>'
    "</div></header>"
)
_BODY_OPEN_RE = re.compile(r"<body\b[^>]*>", re.I)


def _json_ld_target_slug(entry: object) -> str:
    if not isinstance(entry, dict):
        return ""
    for key in ("url", "item"):
        value = entry.get(key)
        if isinstance(value, dict):
            value = value.get("url") or value.get("@id") or ""
        slug = _slug_from_href(str(value or ""))
        if slug:
            return slug
    return ""


def _normalize_json_ld_item_name(entry: dict, slug: str) -> None:
    name = entry.get("name")
    display = TOPIC_DISPLAY_CASING.get(slug)
    if display:
        entry["name"] = display
        return
    if isinstance(name, str):
        mapped = TOPIC_DISPLAY_CASING.get(name) or TOPIC_DISPLAY_CASING.get(name.lower())
        if mapped:
            entry["name"] = mapped


def _rewrite_topics_item_list(node: object) -> None:
    if isinstance(node, dict):
        elements = node.get("itemListElement")
        if node.get("@type") == "ItemList" and isinstance(elements, list):
            filtered: list[object] = []
            for entry in elements:
                slug = _json_ld_target_slug(entry)
                if slug in TOPIC_REDIRECTS:
                    continue
                if isinstance(entry, dict):
                    _normalize_json_ld_item_name(entry, slug)
                filtered.append(entry)
            for index, entry in enumerate(filtered, start=1):
                if isinstance(entry, dict):
                    entry["position"] = index
            node["itemListElement"] = filtered
            node["numberOfItems"] = len(filtered)
        for value in node.values():
            _rewrite_topics_item_list(value)
        return
    if isinstance(node, list):
        for item in node:
            _rewrite_topics_item_list(item)


def _rewrite_topics_json_ld(html: str) -> str:
    def replace(match: re.Match[str]) -> str:
        raw = match.group(2)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return match.group(0)
        _rewrite_topics_item_list(data)
        serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return f"{match.group(1)}{serialized}{match.group(3)}"

    return _JSON_LD_SCRIPT_RE.sub(replace, html)


def _update_topics_index_counts(html: str, count: int) -> str:
    html = html.replace("前 100 大熱門研究主題", f"共 {count} 個熱門研究主題")
    html = html.replace("前 100 大", f"共 {count} 個")
    html = html.replace("熱門主題排名（共 100）", f"熱門主題排名（共 {count}）")
    html = _rewrite_topics_json_ld(html)
    return html


def _topics_filter_bar(count: int) -> str:
    shown = min(20, count)
    return (
        '<div class="topic-filter-bar" id="topic-filter-bar">'
        '<input type="search" id="topic-search" placeholder="搜尋研究主題關鍵字…" aria-label="搜尋研究主題">'
        '<div class="topic-trend-filters" role="group" aria-label="趨勢篩選">'
        '<button type="button" class="trend-pill is-active" data-trend="all">全部</button>'
        '<button type="button" class="trend-pill" data-trend="up">成長中 (+)</button>'
        '<button type="button" class="trend-pill" data-trend="fast">快速上升 (≥+20%)</button>'
        '<button type="button" class="trend-pill" data-trend="down">下降 (-)</button>'
        "</div>"
        f'<p id="topic-filter-status" class="note">顯示前 {shown} / 共 {count} 個熱門主題</p>'
        "</div>"
    )


def _topics_toggle_button(count: int) -> str:
    return (
        f'<p class="topic-toggle-wrap"><button type="button" id="topic-toggle-all" class="btn-secondary">'
        f"顯示全部（共 {count} 個主題）</button></p>"
    )


def _inject_topics_controls(html: str, count: int) -> str:
    if 'id="topic-search"' in html:
        return html
    tables = list(_TABLE_RE.finditer(html))
    if len(tables) < 2:
        return html
    main_start = tables[1].start()
    wrap_start = html.rfind('<div class="tablewrap">', 0, main_start)
    insert_at = wrap_start if wrap_start != -1 else main_start
    html = html[:insert_at] + _topics_filter_bar(count) + html[insert_at:]
    tables = list(_TABLE_RE.finditer(html))
    main_end = tables[1].end()
    wrap_end = html.find("</div>", main_end)
    after = wrap_end + len("</div>") if wrap_end != -1 else main_end
    html = html[:after] + _topics_toggle_button(count) + html[after:]
    return html


_OVERVIEW_CSS = """
<style id="p2-overview-style">
*{box-sizing:border-box}
.topic-filter-bar,.school-toggle-wrap,.topic-toggle-wrap{margin:12px 0}
#topic-search,#school-filter{width:100%;max-width:100%;padding:10px 12px;border:1px solid #cbd5e1;border-radius:8px;font-size:1rem}
.topic-trend-filters{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}
.trend-pill,.btn-secondary{border:1px solid #cbd5e1;background:#fff;color:#1f2933;border-radius:999px;padding:6px 12px;cursor:pointer}
.trend-pill.is-active,.btn-secondary:hover{background:#e8f0fa;border-color:#0b5cad}
.is-collapsed{display:none !important}
@media (max-width: 640px){
html,body{overflow-x:hidden}
.overview-cards-table{width:100%;border:0}
.overview-cards-table thead{display:none}
.overview-cards-table tbody{display:grid;gap:10px}
.overview-cards-table tr{display:grid;grid-template-columns:1fr 1fr;gap:6px 12px;background:#fff;border:1px solid #e1e6eb;border-radius:10px;padding:12px 14px}
.overview-cards-table td{border:0;padding:0;text-align:left}
.overview-cards-table td:first-child{grid-column:1 / -1;text-align:left;font-size:1.02rem;font-weight:700;border-bottom:1px solid #eef3f8;padding:0 0 6px}
.overview-cards-table td:not(:first-child)::before{content:attr(data-label);display:block;font-size:.75rem;color:#52606d;font-weight:500}
.tablewrap{overflow-x:hidden}
.overview-cards-table a,.schools a,table a{display:inline-flex;align-items:center;min-height:44px}
}
</style>
""".strip()


_TOPICS_JS = """
<script id="p2-topics-js">
(function(){
  var search=document.getElementById('topic-search');
  var status=document.getElementById('topic-filter-status');
  var toggle=document.getElementById('topic-toggle-all');
  var tables=document.querySelectorAll('table.overview-cards-table');
  var table=tables.length>1?tables[1]:null;
  if(!search||!table)return;
  var rows=[].slice.call(table.querySelectorAll('tbody tr'));
  var pills=[].slice.call(document.querySelectorAll('[data-trend]'));
  var trend='all';
  var expanded=false;
  var total=rows.length;
  function growthValue(tr){
    var raw=(tr.getAttribute('data-growth')||'').replace('%','');
    var n=parseFloat(raw);
    return isNaN(n)?0:n;
  }
  function matchesTrend(tr){
    var g=tr.getAttribute('data-growth')||'';
    if(trend==='up') return g.charAt(0)==='+';
    if(trend==='down') return g.charAt(0)==='-';
    if(trend==='fast') return g.charAt(0)==='+' && growthValue(tr)>=20;
    return true;
  }
  function apply(){
    var q=(search.value||'').trim().toLowerCase();
    var filtering=!!q || trend!=='all';
    var shown=0;
    rows.forEach(function(tr){
      var rank=parseInt(tr.getAttribute('data-rank')||'0',10);
      var topic=(tr.getAttribute('data-topic')||'').toLowerCase();
      var ok=matchesTrend(tr) && (!q || topic.indexOf(q)!==-1);
      if(!filtering){
        ok = expanded || rank<=20;
      }
      tr.classList.toggle('is-collapsed', !ok);
      if(ok) shown++;
    });
    if(status){
      if(filtering) status.textContent='顯示 '+shown+' / 共 '+total+' 個熱門主題';
      else if(expanded) status.textContent='顯示全部 / 共 '+total+' 個熱門主題';
      else status.textContent='顯示前 '+Math.min(20,total)+' / 共 '+total+' 個熱門主題';
    }
    if(toggle){
      toggle.textContent=(expanded && !filtering)?'只顯示前 20 個主題':('顯示全部（共 '+total+' 個主題）');
      toggle.hidden=filtering;
    }
    pills.forEach(function(btn){btn.classList.toggle('is-active', btn.getAttribute('data-trend')===trend);});
  }
  search.addEventListener('input', apply);
  pills.forEach(function(btn){btn.addEventListener('click', function(){trend=btn.getAttribute('data-trend')||'all'; apply();});});
  if(toggle){
    toggle.addEventListener('click', function(){
      if((search.value||'').trim() || trend!=='all') return;
      expanded=!expanded;
      apply();
    });
  }
  apply();
})();
</script>
""".strip()


_SCHOOLS_JS = """
<script id="p2-schools-js">
(function(){
  var q=document.getElementById('school-filter');
  var list=document.getElementById('school-list');
  var rankQ=document.getElementById('school-rank-filter');
  var rankTable=document.querySelector('table.school-rank-table');
  var rankRows=rankTable?[].slice.call(rankTable.querySelectorAll('tbody tr')):[];
  var rankCnt=document.getElementById('school-rank-count');
  function norm(s){return (s||'').toLowerCase().replace(/台/g,'臺').replace(/\\s+/g,'');}
  var ALIAS={'臺大':'國立臺灣大學','清大':'國立清華大學','成大':'國立成功大學','政大':'國立政治大學','交大':'國立陽明交通大學','陽明交大':'國立陽明交通大學','師大':'國立臺灣師範大學','臺科大':'國立臺灣科技大學','北科大':'國立臺北科技大學'};
  function queryOf(v){return ALIAS[v]||v;}
  function nameOk(name,v,qn){return !v || name.indexOf(v)!==-1 || name.indexOf(qn)!==-1;}
  function applyRank(){
    if(!rankQ||!rankRows.length)return;
    var v=norm(rankQ.value);
    var qn=queryOf(v);
    var n=0;
    rankRows.forEach(function(tr){
      var name=norm(tr.getAttribute('data-name')||tr.textContent);
      var ok=nameOk(name,v,qn);
      tr.hidden=!ok;
      tr.classList.toggle('is-collapsed', !ok);
      if(ok) n++;
    });
    if(rankCnt) rankCnt.textContent=v?(n?('符合 '+n+' 所學校'):'在「論文數較多的學校」中找不到符合的學校，請改輸入完整校名，或改用下方全部學校搜尋，例如：國立臺灣大學'):'';
  }
  if(rankQ) rankQ.addEventListener('input', applyRank);
  applyRank();
  if(!list)return;
  var items=[].slice.call(list.querySelectorAll('li'));
  var cnt=document.getElementById('filter-count');
  var expanded=false;
  function countOf(li){
    var text=((li.querySelector('.c')||{}).textContent)||'';
    var n=parseInt(text.replace(/[^\\d]/g,''),10);
    return isNaN(n)?0:n;
  }
  var ranked=items.slice().sort(function(a,b){return countOf(b)-countOf(a);});
  var top=ranked.slice(0,20);
  function isTop(li){return top.indexOf(li)!==-1;}
  var toggle=document.getElementById('school-toggle-all');
  if(!toggle){
    toggle=document.createElement('button');
    toggle.type='button';
    toggle.id='school-toggle-all';
    toggle.className='btn-secondary';
    toggle.textContent='顯示全部（共 '+items.length+' 所）';
    var wrap=document.createElement('p');
    wrap.className='school-toggle-wrap';
    wrap.appendChild(toggle);
    list.parentNode.insertBefore(wrap, list.nextSibling);
  }
  function apply(){
    var v=norm(q?q.value:'');
    var qn=queryOf(v);
    var searching=!!v;
    var n=0;
    items.forEach(function(li){
      var name=norm(li.getAttribute('data-name'));
      var visible=searching ? nameOk(name,v,qn) : (expanded || isTop(li));
      li.classList.toggle('is-collapsed', !visible);
      li.hidden=!visible;
      if(visible) n++;
    });
    if(cnt) cnt.textContent=searching?(n?('符合 '+n+' 所學校'):'在「全部學校」中找不到符合的學校，請改輸入完整校名，例如：國立臺灣大學'):'';
    if(toggle){
      toggle.hidden=searching;
      toggle.textContent=(expanded && !searching)?'只顯示論文數前 20 所':('顯示全部（共 '+items.length+' 所）');
    }
  }
  if(q) q.addEventListener('input', apply);
  toggle.addEventListener('click', function(){
    if(q && norm(q.value)) return;
    expanded=!expanded;
    apply();
  });
  apply();
})();
</script>
""".strip()


def _inject_head_style(html: str) -> str:
    if _OVERVIEW_STYLE_ID in html:
        return html
    if "</head>" in html:
        return html.replace("</head>", _OVERVIEW_CSS + "</head>", 1)
    if "</HEAD>" in html:
        return html.replace("</HEAD>", _OVERVIEW_CSS + "</HEAD>", 1)
    return _OVERVIEW_CSS + html


def _inject_body_script(html: str, script: str, marker: str) -> str:
    if marker in html:
        return html
    if "</body>" in html:
        return html.replace("</body>", script + "</body>", 1)
    if "</BODY>" in html:
        return html.replace("</BODY>", script + "</BODY>", 1)
    return html + script


_TOPICS_ALL_LIST_RE = re.compile(
    r'(<h2\b[^>]*>\s*主題專頁一覽\s*</h2>\s*)'
    r'(<(?:ul|ol)\b[^>]*\bclass\s*=\s*["\'][^"\']*\btopics\b[^"\']*["\'][^>]*>.*?</(?:ul|ol)>)',
    re.I | re.S,
)


def _collapse_topics_quick_index(html: str, count: int) -> str:
    if "topics-all-details" in html:
        return html

    def keep_canonical_item(match: re.Match[str]) -> str:
        item = match.group(0)
        return "" if _row_has_deprecated_topic(item) else item

    def wrap(match: re.Match[str]) -> str:
        listing = re.sub(r"<li\b[^>]*>.*?</li>", keep_canonical_item, match.group(2), flags=re.I | re.S)
        return (
            f"{match.group(1)}"
            f'<details class="topics-all-details">'
            f"<summary>展開全部 {count} 個主題專頁快速索引</summary>"
            f"{listing}</details>"
        )

    return _TOPICS_ALL_LIST_RE.sub(wrap, html, count=1)


_OVERVIEW_SELF_TOPIC_LINK_RE = re.compile(
    r'<a\b[^>]*href=["\'](?:https://thesis\.tmfdesk\.com)?/topics/?["\'][^>]*>(.*?)</a>',
    re.I | re.S,
)
_RANK_THRESHOLD_RE = re.compile(
    r"c112\s*(?:&gt;=|&gt;|>=|>)\s*20\s*且\s*total\s*(?:&gt;=|&gt;|>=|>)\s*50",
    re.I,
)
_TREND_INTRO_RE = re.compile(
    r'互動式趨勢分析請見<a\b[^>]*>研究趨勢分析頁</a>',
    re.I,
)
_TREND_FOOTER_LINK_RE = re.compile(
    r'(<a\b[^>]*href=["\'])([^"\']*)(["\'][^>]*>\s*研究趨勢分析\s*</a>)',
    re.I,
)


def _unlink_rising_topics_without_pages(html: str) -> str:
    tables = list(_TABLE_RE.finditer(html))
    if not tables:
        return html
    rising = tables[0].group(0)

    def replace(match: re.Match[str]) -> str:
        name = _plain_text(match.group(1))
        if not name:
            return match.group(0)
        return f"{html_lib.escape(name)}（尚無專頁）"

    updated = _OVERVIEW_SELF_TOPIC_LINK_RE.sub(replace, rising)
    return html[: tables[0].start()] + updated + html[tables[0].end() :]


def _rewrite_readable_rank_thresholds(html: str) -> str:
    html = html.replace(
        "僅納入 c112 &gt;= 20 且 total &gt;= 50 的主題",
        "僅納入 112 學年至少 20 篇、三學年合計至少 50 篇的主題",
    )
    html = html.replace(
        "僅納入 c112 >= 20 且 total >= 50 的主題",
        "僅納入 112 學年至少 20 篇、三學年合計至少 50 篇的主題",
    )
    html = html.replace(
        "上升分數＝占比標準化成長率 × min(1, 112 學年篇數 ÷ 50)",
        "112 學年篇數未滿 50 篇時，上升分數會按比例打折",
    )
    html = html.replace(
        "上升分數＝占比標準化成長率 × min(1, 112 學年篇數 ÷ 50)。",
        "112 學年篇數未滿 50 篇時，上升分數會按比例打折。",
    )
    return _RANK_THRESHOLD_RE.sub("112 學年至少 20 篇、三學年合計至少 50 篇", html)


def _rewrite_trend_analysis_links(html: str, kind: str) -> str:
    if kind == "topics":
        html = _TREND_INTRO_RE.sub('互動式趨勢分析請<a href="#topic-filter-bar">跳至趨勢篩選</a>', html, count=1)
    return _TREND_FOOTER_LINK_RE.sub(r"\1/topics/#topic-filter-bar\3", html)


_REDUNDANT_TREND_BLOCK_RE = re.compile(
    r"(?:<p>\s*)?<a\b[^>]*>\s*(?:在互動趨勢頁查看「[^<]*」|本主題趨勢)\s*</a>(?:\s*</p>)?",
    re.I,
)
_HREF_IN_TAG_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)


def _drop_redundant_topic_trend_links(html: str) -> str:
    slug = _canonical_topic_slug(html)
    if not slug:
        return html
    current = f"/topics/{slug}.html"

    def repl(match: re.Match[str]) -> str:
        block = match.group(0)
        href_match = _HREF_IN_TAG_RE.search(block)
        if not href_match:
            return block
        path = urlparse(href_match.group(1)).path or href_match.group(1)
        if path.rstrip("/") == current:
            return ""
        return block

    return _REDUNDANT_TREND_BLOCK_RE.sub(repl, html)


_TOPICS_OVERVIEW_STYLE_ID = "r10-topics-style"
_TOPICS_OVERVIEW_CSS = """
<style id="r10-topics-style">
@media (max-width: 640px){
body.topics-overview .overview-cards-table tr{grid-template-columns:repeat(3,1fr);gap:8px 10px}
body.topics-overview .overview-cards-table td:first-child{grid-column:1 / -1}
body.topics-overview .overview-cards-table td:not(:first-child)::before{font-size:.8rem;color:#3d4a57;font-weight:600}
body.topics-overview .overview-cards-table td[data-label="合計"]{grid-column:1 / 2}
body.topics-overview .overview-cards-table td[data-label="占比成長率"]{grid-column:2 / -1}
body.topics-overview .overview-cards-table td[data-label="上升分數"]{display:none}
}
</style>
""".strip()


def _ensure_topics_overview_body_class(html: str) -> str:
    body_match = _BODY_CLASS_RE.search(html)
    if body_match and re.search(r"\btopics-overview\b", body_match.group(0)):
        return html

    def add_class(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        class_match = re.search(r'\bclass\s*=\s*["\']([^"\']*)["\']', attrs, flags=re.I)
        if class_match:
            classes = (class_match.group(1) + " topics-overview").strip()
            attrs = attrs[: class_match.start()] + f'class="{classes}"' + attrs[class_match.end() :]
            return f"<body{attrs}>"
        return f'<body class="topics-overview"{attrs}>'

    if _BODY_CLASS_RE.search(html):
        return _BODY_CLASS_RE.sub(add_class, html, count=1)
    return html


def _inject_topics_overview_style(html: str) -> str:
    if _TOPICS_OVERVIEW_STYLE_ID in html:
        return html
    if "</head>" in html:
        return html.replace("</head>", _TOPICS_OVERVIEW_CSS + "</head>", 1)
    if "</HEAD>" in html:
        return html.replace("</HEAD>", _TOPICS_OVERVIEW_CSS + "</HEAD>", 1)
    return _TOPICS_OVERVIEW_CSS + html


def _rewrite_topics_overview(html: str) -> str:
    html = _filter_deprecated_topic_rows(html)
    html = _apply_display_casing_topics_index(html)
    html = _unlink_rising_topics_without_pages(html)
    count = _count_main_topic_rows(html)
    html = _update_topics_index_counts(html, count)
    html = _enhance_topics_tables(html)
    html = _inject_topics_controls(html, count)
    html = _collapse_topics_quick_index(html, count)
    html = _ensure_topics_overview_body_class(html)
    html = _inject_head_style(html)
    html = _inject_topics_overview_style(html)
    html = _inject_body_script(html, _TOPICS_JS, "p2-topics-js")
    return html


_LUCIDE_SVG_ATTRS = (
    'xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" '
    'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true"'
)
_KPI_ICONS = (
    (
        "學校數",
        f'<svg class="lucide lucide-building-2 kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z"/>'
        '<path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/>'
        '<path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/>'
        '<path d="M10 6h4"/><path d="M10 10h4"/><path d="M10 14h4"/><path d="M10 18h4"/>'
        "</svg>",
    ),
    (
        "系所數",
        f'<svg class="lucide lucide-library kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="m16 6 4 14"/><path d="M12 6v14"/><path d="M8 8v12"/><path d="M4 4v16"/>'
        "</svg>",
    ),
    (
        "論文總數",
        f'<svg class="lucide lucide-file-text kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>'
        "</svg>",
    ),
    (
        "熱門系所專頁數",
        f'<svg class="lucide lucide-flame kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 '
        '.5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"/>'
        "</svg>",
    ),
)
_RANK_CHEVRON = (
    '<svg class="lucide lucide-chevron-right rank-chevron" xmlns="http://www.w3.org/2000/svg" '
    'width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="m9 18 6-6-6-6"/>'
    "</svg>"
)
_OVERVIEW_HEADER_HTML = (
    '<header class="site"><div class="wrap site-header-bar">'
    '<a class="site-brand" href="https://thesis.tmfdesk.com/">論文格式健檢</a>'
    '<nav class="site-header-nav" aria-label="網站導覽">'
    '<a href="/">免費論文健檢</a>'
    '<a href="/guide">使用指南</a>'
    "</nav></div></header>"
)
_SCHOOLS_VISUAL_STYLE_ID = "r4-schools-visual"
_SCHOOLS_VISUAL_CSS = """
<style id="r4-schools-visual">
html,body{max-width:100%;overflow-x:hidden}
body.schools-overview header.site{padding:8px 0}
body.schools-overview .site-header-bar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px}
body.schools-overview .site-brand,body.schools-overview .site-header-nav a{display:inline-flex;align-items:center;min-height:44px;min-width:44px;color:#fff}
body.schools-overview .site-header-nav{display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px}
body.schools-overview .site-header-nav a{font-weight:600;font-size:.95rem;padding:0 4px}
body.schools-overview nav.bc{margin:6px 0 0}
body.schools-overview h1{font-size:1.22rem;line-height:1.28;margin:6px 0 4px}
body.schools-overview .lead{margin:0 0 8px;color:#3e4c59;font-size:.9rem;line-height:1.45}
body.schools-overview .stats{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:8px 0}
body.schools-overview .stat{display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto auto;column-gap:8px;align-items:center;padding:8px 10px;min-width:0}
body.schools-overview .stat .kpi-icon{grid-row:1 / span 2;color:#1d4e89;flex-shrink:0}
body.schools-overview .stat .n{font-size:1.15rem;line-height:1.15}
body.schools-overview .stat .l{font-size:.8rem;color:#3e4c59;line-height:1.25}
body.schools-overview section{padding:12px 12px;margin:10px 0}
body.schools-overview .school-rank-search{margin:0 0 8px}
body.schools-overview .school-rank-search label{display:block;font-weight:600;margin:0 0 6px;color:#1f2933}
body.schools-overview #school-rank-filter{width:100%;max-width:100%;min-height:44px;padding:10px 12px;border:1px solid #64748b;border-radius:8px;font-size:1rem;background:#fff;color:#1f2933}
tr[hidden], .schools li[hidden] { display: none !important; }
body.schools-overview .school-rank-table tbody tr{position:relative}
body.schools-overview .school-rank-table td:nth-child(2) a::after{content:"";position:absolute;inset:0;z-index:1}
body.schools-overview .school-rank-table .rank-chevron{pointer-events:none}
body.schools-overview #school-rank-count{min-height:1.2em;margin:6px 0 0;color:#3e4c59}
body.schools-overview .school-rank-table .rank-badge{display:inline-flex;align-items:center;justify-content:center;min-width:28px;height:28px;padding:0 6px;border-radius:999px;background:#e8f0fa;color:#1d4e89;font-weight:700;font-size:.85rem}
body.schools-overview .school-rank-table .rank-chevron{color:#1d4e89;flex-shrink:0}
@media (min-width:641px){body.schools-overview .school-rank-table .rank-chevron{display:none}}
@media (max-width:640px){
body.schools-overview .school-rank-table,body.schools-overview .school-rank-table tbody{display:block;width:100%;border:0}
body.schools-overview .school-rank-table thead{display:none}
body.schools-overview .school-rank-table tr{display:flex;align-items:center;gap:8px;width:100%;min-height:44px;background:#fff;border:1px solid #e1e6eb;border-radius:10px;padding:0 10px;margin:0 0 6px;grid-template-columns:none;position:relative}
body.schools-overview .school-rank-table td{display:flex;align-items:center;border:0;padding:0;text-align:left;min-width:0}
body.schools-overview .school-rank-table td:first-child{grid-column:auto;font-weight:700;border:0;padding:0;flex:0 0 auto}
body.schools-overview .school-rank-table td:nth-child(2){flex:1 1 auto;min-width:0}
body.schools-overview .school-rank-table td:nth-child(2) a{display:inline-flex;align-items:center;min-height:44px;overflow-wrap:anywhere}
body.schools-overview .school-rank-table td.num{margin-left:auto;flex:0 0 auto;text-align:right;white-space:nowrap;color:#1f2933;font-weight:600}
body.schools-overview .school-rank-table td:not(:first-child)::before{content:none;display:none}
body.schools-overview .school-rank-table .rank-chevron{margin-left:2px}
body.schools-overview .schools li{display:flex;align-items:center;min-height:44px;padding:4px 10px}
body.schools-overview .schools a{min-height:44px}
}
@media (min-width:641px){
body.schools-overview h1{font-size:1.7rem;margin:12px 0 8px}
body.schools-overview .stats{grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0}
body.schools-overview .stat .n{font-size:1.6rem}
}
</style>
""".strip()
_RANK_SEARCH_HTML = (
    '<div class="school-rank-search">'
    '<label for="school-rank-filter">搜尋學校名稱</label>'
    '<input class="search" id="school-rank-filter" type="search" '
    'placeholder="輸入學校名稱，例如：臺灣大學" autocomplete="off">'
    '<p class="lead" id="school-rank-count" aria-live="polite"></p>'
    "</div>"
)
_RANK_ROW_RE = re.compile(
    r"<tr\b([^>]*)>\s*<td\b([^>]*)>(.*?)</td>\s*<td\b([^>]*)>(.*?)</td>\s*<td\b([^>]*)>(.*?)</td>\s*</tr>",
    re.I | re.S,
)
_STAT_CARD_RE = re.compile(
    r'<div class="stat"><div class="n">(.*?)</div><div class="l">(.*?)</div></div>',
    re.I | re.S,
)
_SITE_HEADER_BLOCK_RE = re.compile(
    r'<header\b[^>]*\bclass\s*=\s*["\'][^"\']*\bsite\b[^"\']*["\'][^>]*>.*?</header>',
    re.I | re.S,
)
_BODY_CLASS_RE = re.compile(r"<body\b([^>]*)>", re.I)


def _annotate_school_table(html: str) -> str:
    match = _TABLE_RE.search(html)
    if not match:
        return html
    table = _annotate_table_labels(match.group(0), labels=["排名", "學校", "論文數"])
    return html[: match.start()] + table + html[match.end() :]


def _ensure_overview_body_class(html: str) -> str:
    if "schools-overview" in html:
        return html

    def add_class(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        class_match = re.search(r'\bclass\s*=\s*["\']([^"\']*)["\']', attrs, flags=re.I)
        if class_match:
            classes = (class_match.group(1) + " schools-overview").strip()
            attrs = attrs[: class_match.start()] + f'class="{classes}"' + attrs[class_match.end() :]
            return f"<body{attrs}>"
        return f'<body class="schools-overview"{attrs}>'

    if _BODY_CLASS_RE.search(html):
        return _BODY_CLASS_RE.sub(add_class, html, count=1)
    return html


def _upgrade_overview_header(html: str) -> str:
    if "免費論文健檢" in html and 'href="/guide"' in html and "site-header-nav" in html:
        return html
    if _SITE_HEADER_BLOCK_RE.search(html):
        return _SITE_HEADER_BLOCK_RE.sub(_OVERVIEW_HEADER_HTML, html, count=1)
    return html


def _upgrade_overview_kpis(html: str) -> str:
    html = html.replace("系所數（以學校＋系所計）", "系所數")
    html = html.replace("112–114 學年度論文總數", "論文總數")
    if "kpi-icon" in html:
        return html

    def add_icon(match: re.Match[str]) -> str:
        number, label = match.group(1), match.group(2)
        icon = ""
        for key, svg in _KPI_ICONS:
            if key in label:
                icon = svg
                break
        return f'<div class="stat">{icon}<div class="n">{number}</div><div class="l">{label}</div></div>'

    return _STAT_CARD_RE.sub(add_icon, html)


def _inject_rank_search(html: str) -> str:
    if 'id="school-rank-filter"' in html:
        return html
    marker = "<h2>論文數較多的學校</h2>"
    if marker not in html:
        return html
    return html.replace(marker, marker + _RANK_SEARCH_HTML, 1)


def _upgrade_rank_rows(html: str) -> str:
    match = _TABLE_RE.search(html)
    if not match:
        return html
    table = match.group(0)
    if "school-rank-table" not in table:
        table = table.replace(
            'class="overview-cards-table"',
            'class="overview-cards-table school-rank-table"',
            1,
        )
        if "school-rank-table" not in table:
            table = re.sub(r"<table\b", '<table class="school-rank-table"', table, count=1, flags=re.I)

    def upgrade_row(row_match: re.Match[str]) -> str:
        row = row_match.group(0)
        if "<th" in row.lower() or "rank-badge" in row:
            return row
        tr_attrs, rank_attrs, rank_html, school_attrs, school_html, count_attrs, count_html = row_match.groups()
        rank_text = _plain_text(rank_html)
        school_name = _plain_text(school_html)
        if "data-name=" not in tr_attrs:
            tr_attrs = f'{tr_attrs} data-name="{html_lib.escape(school_name, quote=True)}"'
        if "rank-badge" not in rank_html:
            rank_html = f'<span class="rank-badge">{html_lib.escape(rank_text)}</span>'
        if "rank-chevron" not in count_html:
            count_html = f"{count_html}{_RANK_CHEVRON}"
        return (
            f"<tr{tr_attrs}><td{rank_attrs}>{rank_html}</td>"
            f"<td{school_attrs}>{school_html}</td>"
            f"<td{count_attrs}>{count_html}</td></tr>"
        )

    table = _RANK_ROW_RE.sub(upgrade_row, table)
    return html[: match.start()] + table + html[match.end() :]


def _inject_schools_visual_style(html: str) -> str:
    if _SCHOOLS_VISUAL_STYLE_ID in html:
        return html
    if "</head>" in html:
        return html.replace("</head>", _SCHOOLS_VISUAL_CSS + "</head>", 1)
    if "</HEAD>" in html:
        return html.replace("</HEAD>", _SCHOOLS_VISUAL_CSS + "</HEAD>", 1)
    return _SCHOOLS_VISUAL_CSS + html


def _rewrite_schools_overview(html: str) -> str:
    html = _annotate_school_table(html)
    html = _inject_head_style(html)
    html = _ensure_overview_body_class(html)
    html = _upgrade_overview_header(html)
    html = _upgrade_overview_kpis(html)
    html = _inject_rank_search(html)
    html = _upgrade_rank_rows(html)
    html = _inject_schools_visual_style(html)
    if 'id="school-toggle-all"' not in html:
        button = (
            '<p class="school-toggle-wrap"><button type="button" id="school-toggle-all" class="btn-secondary">'
            "顯示全部（共 143 所）</button></p>"
        )
        html = html.replace("</ul></section>", "</ul>" + button + "</section>", 1)
        # 只顯示論文數前 20 所由前端切換文字；靜態 HTML 仍保留全部 143 所連結。
        if "只顯示論文數前 20 所" not in html:
            html = html.replace(
                "顯示全部（共 143 所）</button>",
                "顯示全部（共 143 所）</button><!-- 只顯示論文數前 20 所 -->",
                1,
            )
    html = _SCHOOL_FILTER_SCRIPT_RE.sub(lambda _match: _SCHOOLS_JS, html, count=1)
    html = _inject_body_script(html, _SCHOOLS_JS, "p2-schools-js")
    return html


def _inject_product_internal_links(html: str) -> str:
    if 'id="product-internal-links"' in html:
        return html
    if _FOOTER_CLOSE_RE.search(html):
        return _FOOTER_CLOSE_RE.sub(_PRODUCT_INTERNAL_LINKS + "</footer>", html, count=1)
    if _BODY_CLOSE_RE.search(html):
        return _BODY_CLOSE_RE.sub(_PRODUCT_INTERNAL_LINKS + "</body>", html, count=1)
    return html + _PRODUCT_INTERNAL_LINKS


_MAIN_OPEN_RE = re.compile(r"<main\b[^>]*>", re.I)
_SECTION_OPEN_RE = re.compile(r"<section\b", re.I)
_SCHOOL_DETAIL_STYLE_ID = "r5-school-detail-visual"
_SCHOOL_HERO_LEAD_RE = re.compile(r"(<h1\b[^>]*>.*?</h1>\s*)<p class=\"lead(?:\s[^\"]*)?\">.*?</p>", re.I | re.S)
_SCHOOL_DETAIL_STAT_RE = re.compile(
    r'<div class="stat">(?:<svg\b[^>]*>.*?</svg>)?<div class="n">(.*?)</div><div class="l">(.*?)</div></div>',
    re.I | re.S,
)
_SCHOOL_DETAIL_KPI_ICONS = (
    (
        "論文總數",
        f'<svg class="lucide lucide-file-text kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>'
        "</svg>",
    ),
    (
        "碩士",
        f'<svg class="lucide lucide-graduation-cap kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="M21.42 10.922a1 1 0 0 0-.019-1.838L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 0 0 1.832l8.57 3.908a2 2 0 0 0 1.66 0z"/>'
        '<path d="M22 10v6"/><path d="M6 12.5V16a6 3 0 0 0 12 0v-3.5"/>'
        "</svg>",
    ),
    (
        "博士",
        f'<svg class="lucide lucide-award kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="m15.477 12.89 1.515 8.526a.5.5 0 0 1-.81.47l-3.58-2.687a1 1 0 0 0-1.197 0l-3.586 2.686a.5.5 0 0 1-.81-.469l1.514-8.526"/>'
        '<circle cx="12" cy="8" r="6"/>'
        "</svg>",
    ),
    (
        "系所",
        f'<svg class="lucide lucide-library kpi-icon" {_LUCIDE_SVG_ATTRS}>'
        '<path d="m16 6 4 14"/><path d="M12 6v14"/><path d="M8 8v12"/><path d="M4 4v16"/>'
        "</svg>",
    ),
)
_SCHOOL_DETAIL_CSS = """
<style id="r5-school-detail-visual">
html,body{max-width:100%;overflow-x:hidden}
body.school-detail .wrap{padding:0 16px}
body.school-detail header.site{padding:6px 0}
body.school-detail nav.bc{margin:4px 0 0}
body.school-detail h1{font-size:1.15rem;line-height:1.28;margin:4px 0 2px;overflow-wrap:anywhere}
body.school-detail .lead{margin:0 0 8px;color:#3e4c59;font-size:.9rem;line-height:1.45}
body.school-detail .stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:8px 0}
body.school-detail .stat{display:grid;grid-template-columns:auto minmax(0,1fr);grid-template-rows:auto auto;column-gap:8px;align-items:center;padding:8px 10px;min-width:0}
body.school-detail .stat .kpi-icon{grid-row:1 / span 2;color:#1d4e89;flex-shrink:0}
body.school-detail .stat .n{font-size:1.15rem;line-height:1.15}
body.school-detail .stat .l{font-size:.8rem;color:#3e4c59;line-height:1.25}
body.school-detail section{padding:12px;margin:10px 0;min-width:0}
body.school-detail .cols{grid-template-columns:minmax(0,1fr);gap:10px}
body.school-detail table{max-width:100%}
@media (min-width:641px){
body.school-detail h1{font-size:1.7rem;margin:12px 0 8px}
body.school-detail .stats{grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:16px 0}
body.school-detail .stat .n{font-size:1.6rem}
body.school-detail .cols{grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
}
</style>
""".strip()


def _ensure_school_detail_body_class(html: str) -> str:
    body_match = _BODY_CLASS_RE.search(html)
    if body_match and re.search(r'\bschool-detail\b', body_match.group(0)):
        return html

    def add_class(match: re.Match[str]) -> str:
        attrs = match.group(1) or ""
        class_match = re.search(r'\bclass\s*=\s*["\']([^"\']*)["\']', attrs, flags=re.I)
        if class_match:
            classes = (class_match.group(1) + " school-detail").strip()
            attrs = attrs[: class_match.start()] + f'class="{classes}"' + attrs[class_match.end() :]
            return f"<body{attrs}>"
        return f'<body class="school-detail"{attrs}>'

    if _BODY_CLASS_RE.search(html):
        return _BODY_CLASS_RE.sub(add_class, html, count=1)
    return html


def _tighten_school_detail_hero(html: str) -> str:
    return _SCHOOL_HERO_LEAD_RE.sub(r'\1<p class="lead school-detail-sub">112–114 學年度</p>', html, count=1)


_SCHOOL_DETAIL_PCT_RE = re.compile(r"（(\d+(?:\.\d+)?%)）")


def _school_detail_kpi_label(label: str) -> str:
    text = label or ""
    pct_match = _SCHOOL_DETAIL_PCT_RE.search(text)
    pct_suffix = f"（{pct_match.group(1)}）" if pct_match else ""
    if "論文總數" in text:
        return "論文總數"
    if "碩士" in text:
        return f"碩士{pct_suffix}"
    if "博士" in text:
        return f"博士{pct_suffix}"
    if "系所" in text:
        return "系所"
    return text


def _upgrade_school_detail_kpis(html: str) -> str:
    stats_at = html.find('class="stats"')
    if stats_at == -1:
        return html
    # Rewrite only the first stats block on the school detail page.
    block_end = html.find("<section", stats_at)
    if block_end == -1:
        block_end = html.find("</main>", stats_at)
    if block_end == -1:
        return html
    block = html[stats_at:block_end]

    def add_icon(match: re.Match[str]) -> str:
        number, raw_label = match.group(1), match.group(2)
        label = _school_detail_kpi_label(raw_label)
        icon = ""
        for key, svg in _SCHOOL_DETAIL_KPI_ICONS:
            if key in label:
                icon = svg
                break
        return f'<div class="stat">{icon}<div class="n">{number}</div><div class="l">{label}</div></div>'

    updated = _SCHOOL_DETAIL_STAT_RE.sub(add_icon, block)
    return html[:stats_at] + updated + html[block_end:]


def _inject_school_detail_style(html: str) -> str:
    if _SCHOOL_DETAIL_STYLE_ID in html:
        return html
    if "</head>" in html:
        return html.replace("</head>", _SCHOOL_DETAIL_CSS + "</head>", 1)
    if "</HEAD>" in html:
        return html.replace("</HEAD>", _SCHOOL_DETAIL_CSS + "</HEAD>", 1)
    return _SCHOOL_DETAIL_CSS + html


def _rewrite_school_detail(html: str) -> str:
    html = _ensure_school_detail_body_class(html)
    html = _tighten_school_detail_hero(html)
    html = _upgrade_school_detail_kpis(html)
    html = _inject_school_detail_style(html)
    return html


def _inject_school_preset(html: str) -> str:
    if f'id="{PRESET_SECTION_ID}"' in html:
        return html
    snippet = render_school_preset(parse_school_name_from_html(html))
    if not snippet:
        return html
    main_open = _MAIN_OPEN_RE.search(html)
    if main_open is None:
        return html
    main_end = html.find("</main>", main_open.end())
    if main_end == -1:
        return html
    first_section = _SECTION_OPEN_RE.search(html, main_open.end(), main_end)
    at = first_section.start() if first_section else main_end
    html = html[:at] + snippet + "\n" + html[at:]
    if f'id="{PRESET_STYLE_ID}"' not in html and "</head>" in html:
        html = html.replace("</head>", PRESET_CSS + "</head>", 1)
    return html


_SKIP_LINK_HTML = '<a class="skip-link" href="#main-content">跳至主要內容</a>'
_TOUCH_STYLE = (
    '<style id="r3-mobile-touch">'
    ".skip-link{position:absolute;left:12px;top:-48px;z-index:40;display:inline-flex;"
    "align-items:center;min-height:44px;padding:8px 14px;background:#fff;color:#0a0a0a;"
    "border:1px solid #e5e5e5;border-radius:8px;text-decoration:none}"
    ".skip-link:focus,.skip-link:focus-visible{top:12px}"
    "@media (max-width:640px){"
    "header.site a,nav.bc a,.schools a,table a,ol.rank a,.tags a,.topics a,"
    "ul.theses a,footer.site a,nav a,.fmt-grid a,.fmt-links a,.fmt-cta a,.fmt-secondary,"
    "#product-internal-links a,#spa-internal-links a,#related-topics a,"
    "#related-schools a,#related-topic-neighbors a,#topic-filter-bar a,"
    "a[href='#topic-filter-bar']"
    "{display:inline-flex;align-items:center;justify-content:center;"
    "min-height:44px;min-width:44px}"
    "input.search,#school-filter,#topic-search,.trend-pill,.btn-secondary,"
    "button,summary{min-height:44px}"
    "}"
    "</style>"
)
_MAIN_OPEN_TAG_RE = re.compile(r"<main\b([^>]*)>", re.I)


def _inject_skip_and_touch(html: str) -> str:
    if 'id="r3-mobile-touch"' not in html and "id='r3-mobile-touch'" not in html:
        if "</head>" in html:
            html = html.replace("</head>", _TOUCH_STYLE + "</head>", 1)
        elif "</HEAD>" in html:
            html = html.replace("</HEAD>", _TOUCH_STYLE + "</HEAD>", 1)
        else:
            html = _TOUCH_STYLE + html
    if 'id="main-content"' not in html and "id='main-content'" not in html:
        match = _MAIN_OPEN_TAG_RE.search(html)
        if match:
            attrs = match.group(1)
            html = html[: match.start()] + f'<main id="main-content"{attrs}>' + html[match.end() :]
        elif "<main>" in html:
            html = html.replace("<main>", '<main id="main-content">', 1)
    if "跳至主要內容" not in html:
        if _BODY_OPEN_RE.search(html):
            html = _BODY_OPEN_RE.sub(lambda match: match.group(0) + _SKIP_LINK_HTML, html, count=1)
        else:
            html = _SKIP_LINK_HTML + html
    return html


def rewrite_html(html: str, kind: str, school_id: str | None = None) -> str:
    html = _normalize_json_ld_script_close(html)
    html = _ensure_site_header(html)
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
    if kind == "topics":
        html = _filter_deprecated_topic_rows(html)
    html = _rewrite_deprecated_topic_hrefs(html)
    html = _rewrite_readable_rank_thresholds(html)
    html = _rewrite_share_image_urls(html)
    html = _ensure_share_head_tags(html)
    if kind == "topic":
        html = _rewrite_topic_page(html)
    elif kind == "topics":
        html = _rewrite_topics_overview(html)
    elif kind == "overview":
        html = _rewrite_schools_overview(html)
    elif kind == "school":
        html = _rewrite_school_detail(html)
    html = _rewrite_trend_analysis_links(html, kind)
    if kind == "topic":
        html = _drop_redundant_topic_trend_links(html)
    if kind in {"topic", "school", "department"}:
        html = _rewrite_honest_theses_headings(html)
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
    try:
        html = _rewrite_cta_aside(html, kind, school_id)
    except Exception:
        pass
    try:
        if kind == "school":
            html = _inject_school_preset(html)
            html = _inject_school_related_topics(html)
        elif kind == "topic":
            html = _inject_topic_related_schools(html)
        elif kind in {"overview", "topics", "department"}:
            html = _inject_related_style(html)
    except Exception:
        pass
    try:
        html = _inject_product_internal_links(html)
    except Exception:
        pass
    return _inject_skip_and_touch(html)


def _html_response(request: Request, path: Path, kind: str, school_id: str | None = None) -> Response:
    html = path.read_text(encoding="utf-8")
    body = rewrite_html(html, kind, school_id=school_id)
    return conditional_public_response(request, body, HTML_TYPE, _PUBLIC_HTML_CACHE)


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="找不到頁面")


def _serve_html(request: Request, kind: str, *parts: str, school_id: str | None = None) -> Response:
    root = _resolved_root()
    if root is None:
        raise _not_found()
    path = safe_file(root, *parts)
    if path is None:
        raise _not_found()
    return _html_response(request, path, kind, school_id=school_id)


def _require_page(*parts: str) -> None:
    root = _resolved_root()
    if root is None or safe_file(root, *parts) is None:
        raise _not_found()


def register_page_routes(app: FastAPI) -> None:
    @app.get("/api/ndltd/school-names")
    def ndltd_school_names() -> dict[str, dict[str, str]]:
        return {"schools": school_name_map()}

    @app.api_route("/schools", methods=["GET", "HEAD"])
    def schools_redirect() -> RedirectResponse:
        return RedirectResponse(url="/schools/", status_code=301)

    @app.api_route("/schools/", methods=["GET", "HEAD"])
    def schools_index(request: Request) -> Response:
        return _serve_html(request, "overview", "index.html")

    @app.api_route("/schools/assets/style.css", methods=["GET", "HEAD"])
    def schools_css(request: Request) -> Response:
        root = _resolved_root()
        if root is None:
            raise _not_found()
        path = safe_file(root, "assets", "style.css")
        if path is None:
            raise _not_found()
        css = path.read_bytes()
        extra = (
            b"\n/* r3-mobile-touch */\n"
            b".skip-link{position:absolute;left:12px;top:-48px;z-index:40;display:inline-flex;"
            b"align-items:center;min-height:44px;padding:8px 14px;background:#fff;color:#0a0a0a;"
            b"border:1px solid #e5e5e5;border-radius:8px;text-decoration:none}"
            b".skip-link:focus,.skip-link:focus-visible{top:12px}"
            b"@media (max-width:640px){"
            b"header.site a,nav.bc a,.schools a,table a,ol.rank a,.tags a,.topics a,"
            b"ul.theses a,footer.site a,nav a,.fmt-grid a,.fmt-links a,.fmt-cta a,.fmt-secondary,"
            b"#product-internal-links a,#spa-internal-links a,#related-topics a,"
            b"#related-schools a,#related-topic-neighbors a,#topic-filter-bar a,"
            b"a[href='#topic-filter-bar']"
            b"{display:inline-flex;align-items:center;justify-content:center;"
            b"min-height:44px;min-width:44px}"
            b"input.search,#school-filter,#topic-search,.trend-pill,.btn-secondary,"
            b"button,summary{min-height:44px}"
            b"}\n"
        )
        if b"r3-mobile-touch" not in css:
            css = css + extra
        return conditional_public_response(request, css, CSS_TYPE, _PUBLIC_CSS_CACHE)

    @app.api_route("/schools/{sid}", methods=["GET", "HEAD"])
    def school_redirect(sid: str) -> RedirectResponse:
        if not SCHOOL_RE.fullmatch(sid):
            raise _not_found()
        _require_page("schools", sid, "index.html")
        return RedirectResponse(url=f"/schools/{sid}/", status_code=301)

    @app.api_route("/schools/{sid}/", methods=["GET", "HEAD"])
    def school_page(request: Request, sid: str) -> Response:
        if not SCHOOL_RE.fullmatch(sid):
            raise _not_found()
        return _serve_html(request, "school", "schools", sid, "index.html", school_id=sid)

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
    def dept_page(request: Request, sid: str, did: str) -> Response:
        if not SCHOOL_RE.fullmatch(sid) or not DEPT_RE.fullmatch(did):
            raise _not_found()
        return _serve_html(request, "department", "schools", sid, did, "index.html", school_id=sid)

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
    def topics_index(request: Request) -> Response:
        return _serve_html(request, "topics", "topics", "index.html")

    @app.api_route("/topics/index.html", methods=["GET", "HEAD"])
    def topics_index_html() -> RedirectResponse:
        return RedirectResponse(url="/topics/", status_code=301)

    def _redirect_keep_query(request: Request, url: str) -> RedirectResponse:
        query = request.url.query
        if query:
            url = f"{url}&{query}" if "?" in url else f"{url}?{query}"
        return RedirectResponse(url=url, status_code=301)

    @app.api_route("/topics/index.html/", methods=["GET", "HEAD"])
    def topics_index_html_slash(request: Request) -> RedirectResponse:
        return _redirect_keep_query(request, "/topics/")

    @app.api_route("/topics/{slug}.html", methods=["GET", "HEAD"])
    def topic_page(request: Request, slug: str) -> Response:
        if slug == "index" or not TOPIC_RE.fullmatch(slug) or len(slug) > 80:
            raise _not_found()
        if slug in TOPIC_REDIRECTS:
            return RedirectResponse(url=TOPIC_REDIRECTS[slug], status_code=301)
        return _serve_html(request, "topic", "topics", f"{slug}.html")

    @app.api_route("/topics/{slug}.html/", methods=["GET", "HEAD"])
    def topic_page_slash(request: Request, slug: str) -> RedirectResponse:
        if slug == "index":
            return _redirect_keep_query(request, "/topics/")
        if not TOPIC_RE.fullmatch(slug) or len(slug) > 80:
            raise _not_found()
        if slug in TOPIC_REDIRECTS:
            return _redirect_keep_query(request, TOPIC_REDIRECTS[slug])
        if not _topic_html_exists(slug):
            raise _not_found()
        return _redirect_keep_query(request, f"/topics/{slug}.html")

    @app.api_route("/sitemap-schools.xml", methods=["GET", "HEAD"])
    @app.api_route("/sitemap-topics.xml", methods=["GET", "HEAD"])
    @app.api_route("/sitemap-ndltd-index.xml", methods=["GET", "HEAD"])
    def ndltd_sitemap(request: Request) -> Response:
        name = request.url.path.lstrip("/")
        if name not in SITEMAP_NAMES:
            raise _not_found()
        return conditional_public_response(
            request,
            _load_sitemap_bytes(name),
            XML_TYPE,
            _PUBLIC_SITEMAP_CACHE,
        )
