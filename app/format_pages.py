from __future__ import annotations

import html as html_lib
import json
from typing import Any

from app.engine.profile import load_builtin
from app.school_preset import (
    SCHOOL_PRESET_BY_NAME,
    preset_href,
    preset_spec_rows,
    school_preset_display_rows,
)

SITE_ORIGIN = "https://thesis.tmfdesk.com"
SITE_NAME = "論文格式健檢"
FORMATS_INDEX_PATH = "/formats/"

# slug -> (預設 id, 學校正式名稱, 既有學校資料庫頁 id)。只使用 repo 內既有的 12 個學校參考預設。
FORMAT_SCHOOLS: tuple[tuple[str, str, str, str], ...] = (
    ("ntu", "ntu-thesis", "國立臺灣大學", "s-0ae53f54ab"),
    ("nthu", "nthu-thesis", "國立清華大學", "s-bcbb1baeb5"),
    ("nycu", "nycu-thesis", "國立陽明交通大學", "s-49e723ff7d"),
    ("ncku", "ncku-thesis", "國立成功大學", "s-3e8543a46f"),
    ("nccu", "nccu-thesis", "國立政治大學", "s-cfc3a11013"),
    ("nchu", "nchu-thesis", "國立中興大學", "s-d5682a8e7a"),
    ("nsysu", "nsysu-thesis", "國立中山大學", "s-469ca9522e"),
    ("ncu", "ncu-thesis", "國立中央大學", "s-4839488f8f"),
    ("ccu", "ccu-thesis", "國立中正大學", "s-303332e232"),
    ("ntnu", "ntnu-thesis", "國立臺灣師範大學", "s-4ff7672c96"),
    ("ntust", "ntust-thesis", "國立臺灣科技大學", "s-8913280648"),
    ("ntut", "ntut-thesis", "國立臺北科技大學", "s-3ab6d1b578"),
)

FORMAT_SLUGS = frozenset(item[0] for item in FORMAT_SCHOOLS)
_BY_SLUG = {item[0]: item for item in FORMAT_SCHOOLS}
SLUG_BY_PRESET = {item[1]: item[0] for item in FORMAT_SCHOOLS}

assert {item[1] for item in FORMAT_SCHOOLS} == set(SCHOOL_PRESET_BY_NAME.values())
assert {item[2] for item in FORMAT_SCHOOLS} == set(SCHOOL_PRESET_BY_NAME)

REFERENCE_NOTE = (
    "本頁為本站參考預設，並非系所正式規定；送交前以系所最新公告為準。"
)
INDEX_NOTE = "本頁為本站參考預設，並非系所正式規定；送交前以系所公告為準。"
DETAIL_LEAD = "查看參考預設，一鍵帶入後開始健檢。"
_INDEX_SVG_ATTRS = (
    'xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" '
    'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true"'
)
_INDEX_ICONS = {
    "margins": (
        f'<svg class="lucide lucide-scan fmt-chip-icon" {_INDEX_SVG_ATTRS}>'
        '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/>'
        '<path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>'
        "</svg>"
    ),
    "fonts": (
        f'<svg class="lucide lucide-type fmt-chip-icon" {_INDEX_SVG_ATTRS}>'
        '<polyline points="4 7 4 4 20 4 20 7"/><line x1="9" x2="15" y1="20" y2="20"/>'
        '<line x1="12" x2="12" y1="4" y2="20"/>'
        "</svg>"
    ),
    "line-spacing": (
        f'<svg class="lucide lucide-align-justify fmt-chip-icon" {_INDEX_SVG_ATTRS}>'
        '<path d="M3 12h18"/><path d="M3 18h18"/><path d="M3 6h18"/>'
        "</svg>"
    ),
}
_DETAIL_ICONS = {
    "paper": (
        f'<svg class="lucide lucide-file fmt-spec-icon" {_INDEX_SVG_ATTRS}>'
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
        "</svg>"
    ),
    "margins": (
        f'<svg class="lucide lucide-scan fmt-spec-icon" {_INDEX_SVG_ATTRS}>'
        '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/>'
        '<path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>'
        "</svg>"
    ),
    "fonts": (
        f'<svg class="lucide lucide-type fmt-spec-icon" {_INDEX_SVG_ATTRS}>'
        '<polyline points="4 7 4 4 20 4 20 7"/><line x1="9" x2="15" y1="20" y2="20"/>'
        '<line x1="12" x2="12" y1="4" y2="20"/>'
        "</svg>"
    ),
    "body-size": (
        f'<svg class="lucide lucide-a-large-small fmt-spec-icon" {_INDEX_SVG_ATTRS}>'
        '<path d="M21 14h-5"/><path d="M16 16v-3.5a2.5 2.5 0 0 1 5 0V16"/>'
        '<path d="M4.5 13h6"/><path d="m3 16 4.5-9 4.5 9"/>'
        "</svg>"
    ),
    "line-spacing": (
        f'<svg class="lucide lucide-align-justify fmt-spec-icon" {_INDEX_SVG_ATTRS}>'
        '<path d="M3 12h18"/><path d="M3 18h18"/><path d="M3 6h18"/>'
        "</svg>"
    ),
    "headings": (
        f'<svg class="lucide lucide-heading fmt-spec-icon" {_INDEX_SVG_ATTRS}>'
        '<path d="M6 12h12"/><path d="M6 20V4"/><path d="M18 20V4"/>'
        "</svg>"
    ),
    "page-numbers": (
        f'<svg class="lucide lucide-hash fmt-spec-icon" {_INDEX_SVG_ATTRS}>'
        '<line x1="4" x2="20" y1="9" y2="9"/><line x1="4" x2="20" y1="15" y2="15"/>'
        '<line x1="10" x2="8" y1="3" y2="21"/><line x1="16" x2="14" y1="3" y2="21"/>'
        "</svg>"
    ),
}

esc = html_lib.escape


def format_path(slug: str) -> str:
    return f"/formats/{slug}/"


def _profile(preset_id: str) -> dict[str, Any] | None:
    try:
        profile = load_builtin(preset_id)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if profile.get("id") != preset_id:
        return None
    return profile


def _json_ld(data: Any) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


_STYLE = (
    "<style>"
    ".fmt-cta{display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center;margin:16px 0}"
    ".fmt-cta .btn{display:inline-flex;align-items:center;justify-content:center;"
    "min-height:44px;font-size:1.05rem;box-sizing:border-box}"
    ".fmt-cta .fmt-secondary{font-weight:600;min-height:44px}"
    ".fmt-note{background:#fff7ed;border:1px solid #fed7aa;border-radius:10px;padding:8px 12px;"
    "margin:0 0 12px;color:#7c2d12;font-size:.92rem;line-height:1.45}"
    ".fmt-desc{overflow-wrap:anywhere;margin:0 0 10px;color:#3e4c59;font-size:.9rem;line-height:1.4}"
    ".fmt-spec{width:100%;border-collapse:collapse}"
    ".fmt-spec th,.fmt-spec td{padding:10px 8px;border-bottom:1px solid var(--line);"
    "text-align:left;vertical-align:middle;overflow-wrap:anywhere}"
    ".fmt-spec thead th{background:#e8f0fa;color:#1f2933}"
    ".fmt-spec tbody th{display:flex;align-items:center;gap:8px;background:transparent;"
    "color:#1f2933;font-weight:600}"
    ".fmt-spec td{color:#1f2933;font-weight:600}"
    ".fmt-spec-icon{flex-shrink:0;color:#1d4e89}"
    ".fmt-links{list-style:none;padding:0;margin:8px 0 0;display:flex;flex-wrap:wrap;gap:8px 14px}"
    ".fmt-links a{overflow-wrap:anywhere}"
    ".fmt-faq dt{font-weight:700;margin-top:10px}.fmt-faq dd{margin:4px 0 0}"
    ".fmt-grid{list-style:none;padding:0;margin:12px 0;display:grid;"
    "grid-template-columns:minmax(0,1fr);gap:10px}"
    ".fmt-grid li{min-width:0;padding:0;background:transparent;border:0}"
    ".fmt-card{display:flex;flex-direction:column;align-items:stretch;justify-content:flex-start;"
    "gap:8px;min-height:44px;padding:12px 14px;background:#fff;border:1px solid var(--line);"
    "border-radius:12px;color:#1f2933;text-decoration:none;box-sizing:border-box}"
    ".fmt-card:hover,.fmt-card:focus-visible{text-decoration:none;border-color:#1d4e89}"
    ".fmt-card:focus-visible{outline:2px solid #1d4e89;outline-offset:2px}"
    ".fmt-card h2{margin:0;font-size:1.05rem;line-height:1.35;color:#1f2933;overflow-wrap:anywhere}"
    ".fmt-chips{display:flex;flex-wrap:wrap;gap:6px}"
    ".fmt-chip{display:inline-flex;align-items:center;gap:4px;max-width:100%;padding:4px 8px;"
    "background:#e8f0fa;color:#1d4e89;border-radius:999px;font-size:.82rem;font-weight:600;"
    "line-height:1.3;overflow-wrap:anywhere}"
    ".fmt-chip-icon{flex-shrink:0}"
    ".fmt-sr{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}"
    ".tablewrap{max-width:100%;overflow-x:auto}"
    ".skip-link{position:absolute;left:12px;top:-48px;z-index:40;display:inline-flex;"
    "align-items:center;min-height:44px;padding:8px 14px;background:#fff;color:#0a0a0a;"
    "border:1px solid #e5e5e5;border-radius:8px;text-decoration:none}"
    ".skip-link:focus,.skip-link:focus-visible{top:12px}"
    "@media (min-width:641px){"
    ".fmt-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}"
    "}"
    "@media (min-width:960px){"
    ".fmt-grid{grid-template-columns:repeat(3,minmax(0,1fr))}"
    "}"
    "@media (max-width:640px){"
    "header.site a,nav.bc a,footer.site a,nav a,.fmt-grid a,.fmt-links a,.fmt-cta a,.fmt-secondary"
    "{display:inline-flex;align-items:center;justify-content:center;min-height:44px;min-width:44px}"
    ".fmt-grid a.fmt-card{display:flex;flex-direction:column;align-items:stretch;"
    "justify-content:flex-start;width:100%;min-height:44px;min-width:44px}"
    ".fmt-cta .btn{width:100%}"
    ".fmt-spec thead{position:absolute;width:1px;height:1px;padding:0;margin:-1px;"
    "overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}"
    ".fmt-spec,.fmt-spec tbody,.fmt-spec tr,.fmt-spec td{display:block;width:100%}"
    ".fmt-spec tr{padding:10px 0;border-bottom:1px solid var(--line)}"
    ".fmt-spec th,.fmt-spec td{border:0;padding:2px 0}"
    ".fmt-spec tbody th{display:flex;align-items:center;gap:8px}"
    ".fmt-spec td{padding-left:28px;font-weight:700;box-sizing:border-box}"
    "}"
    "</style>"
)

_TRACK_SCRIPT = (
    "<script>(function(){try{"
    "var links=document.querySelectorAll('a[data-track-cta]');"
    "for(var i=0;i<links.length;i++){(function(a){a.addEventListener('click',function(){try{"
    "var qa=false;try{qa=!!navigator.webdriver||new URLSearchParams(location.search).get('qa')==='1';}catch(e){}"
    "var body=JSON.stringify({event:'format_landing_cta_click',slug:a.getAttribute('data-track-cta')||'',"
    "preset:a.getAttribute('data-preset')||'',is_qa:qa});"
    "if(navigator.sendBeacon){navigator.sendBeacon('/api/events',new Blob([body],{type:'application/json'}));}"
    "else{fetch('/api/events',{method:'POST',headers:{'Content-Type':'application/json'},body:body,keepalive:true})"
    ".catch(function(){});}}catch(e){}});})(links[i]);}"
    "}catch(e){}})();</script>"
)


def _head(
    *,
    title: str,
    description: str,
    canonical: str,
    json_ld: Any,
) -> str:
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-Hant-TW">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f'<meta name="description" content="{esc(description)}">\n'
        f'<link rel="canonical" href="{esc(canonical)}">\n'
        f'<meta property="og:title" content="{esc(title)}">\n'
        f'<meta property="og:description" content="{esc(description)}">\n'
        f'<meta property="og:url" content="{esc(canonical)}">\n'
        '<meta property="og:type" content="website">\n'
        '<meta property="og:locale" content="zh_TW">\n'
        f'<meta property="og:site_name" content="{SITE_NAME}">\n'
        f'<meta property="og:image" content="{SITE_ORIGIN}/og-image.png?v=2">\n'
        '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
        f'<meta name="twitter:title" content="{esc(title)}">\n'
        f'<meta name="twitter:description" content="{esc(description)}">\n'
        f'<meta name="twitter:image" content="{SITE_ORIGIN}/og-image.png?v=2">\n'
        '<link rel="stylesheet" href="/schools/assets/style.css">\n'
        f'<script type="application/ld+json">{_json_ld(json_ld)}</script>\n'
        '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">'
        '<link rel="manifest" href="/site.webmanifest"><link rel="icon" href="/favicon.ico">\n'
        f"{_STYLE}\n"
        "</head>\n"
    )


def _header() -> str:
    return (
        '<body>\n<a class="skip-link" href="#main-content">跳至主要內容</a>\n'
        '<header class="site"><div class="wrap">'
        f'<a href="{SITE_ORIGIN}/">{SITE_NAME}</a></div></header>\n<div class="wrap">\n'
    )


def _footer() -> str:
    return (
        "</div>\n"
        '<footer class="site"><div class="wrap">'
        "<p>本站各校格式內容皆為參考預設，請以各系所最新公告的論文格式規範為準。</p>"
        '<nav aria-label="頁尾導覽"><a href="/formats/">各校論文格式檢查</a> · '
        '<a href="/schools/">論文資料庫</a> · <a href="/topics/">論文主題</a> · '
        '<a href="/guide">使用說明</a> · <a href="/#upload">免費健檢</a></nav>'
        "</div></footer>\n"
        f"{_TRACK_SCRIPT}\n</body>\n</html>\n"
    )


def _breadcrumb_html(items: list[tuple[str, str | None]]) -> str:
    parts = []
    for name, href in items:
        if href:
            parts.append(f'<li><a href="{esc(href)}">{esc(name)}</a></li>')
        else:
            parts.append(f'<li aria-current="page">{esc(name)}</li>')
    return '<nav class="bc" aria-label="麵包屑"><ol>' + "".join(parts) + "</ol></nav>\n"


def _breadcrumb_ld(items: list[tuple[str, str]]) -> dict[str, Any]:
    return {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": name, "item": url}
            for i, (name, url) in enumerate(items)
        ],
    }


def _other_school_links(current: str | None) -> str:
    items = "".join(
        f'<li><a href="{format_path(slug)}">{esc(name)}論文格式檢查</a></li>'
        for slug, _pid, name, _sid in FORMAT_SCHOOLS
        if slug != current
    )
    return f'<ul class="fmt-links">{items}</ul>'


def _faq_items(school: str, label: str, rows: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    spec = "；".join(f"{name}：{value}" for _key, name, value in rows)
    return [
        (
            f"{school}論文格式檢查會看哪些項目？",
            f"本站「{label}」目前的檢查設定包括：{spec}。{REFERENCE_NOTE}",
        ),
        (
            f"如何用{school}參考預設檢查我的論文？",
            f"按下本頁的「用{school}參考預設開始健檢」，會開啟免費論文格式健檢並預先選好「{label}」，"
            "再上傳 Word .docx 論文檔即可取得格式健檢結果。",
        ),
        (
            "檢查結果可以直接當作正式格式證明嗎？",
            "不行。健檢結果是依參考預設自動比對的自我檢查，正式送交前仍請對照系所最新公告的論文格式規範。",
        ),
    ]


def render_format_page(slug: str) -> str | None:
    item = _BY_SLUG.get(slug)
    if item is None:
        return None
    _slug, preset_id, school, school_sid = item
    profile = _profile(preset_id)
    if profile is None:
        return None
    try:
        rows = preset_spec_rows(profile)
        label = str(profile["name"])
        description_text = str(profile.get("description") or "")
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return None

    path = format_path(slug)
    canonical = f"{SITE_ORIGIN}{path}"
    title = f"{school}論文格式檢查｜邊界、字體、行距參考預設｜{SITE_NAME}"
    description = (
        f"{school}論文格式檢查：整理本站「{label}」的紙張、邊界、字體、內文字級、行距、標題與頁碼設定，"
        "一鍵帶入參考預設，免費上傳 Word 論文自我健檢。"
    )
    faq = _faq_items(school, label, rows)
    crumbs = [("首頁", f"{SITE_ORIGIN}/"), ("各校論文格式檢查", f"{SITE_ORIGIN}{FORMATS_INDEX_PATH}"), (school, canonical)]
    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            _breadcrumb_ld(crumbs),
            {
                "@type": "WebPage",
                "@id": canonical,
                "url": canonical,
                "name": title,
                "description": description,
                "inLanguage": "zh-Hant-TW",
                "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": f"{SITE_ORIGIN}/"},
                "about": {"@type": "CollegeOrUniversity", "name": school},
            },
            {
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": q,
                        "acceptedAnswer": {"@type": "Answer", "text": a},
                    }
                    for q, a in faq
                ],
            },
        ],
    }

    cta_href = preset_href(preset_id)
    spec_rows = "".join(
        f'<tr data-spec="{esc(key)}"><th scope="row">{_DETAIL_ICONS.get(key, "")}{esc(name)}</th>'
        f"<td>{esc(value)}</td></tr>"
        for key, name, value in rows
    )
    faq_html = "".join(f"<dt>{esc(q)}</dt><dd>{esc(a)}</dd>" for q, a in faq)
    desc_html = f'<p class="fmt-desc">{esc(description_text)}</p>' if description_text else ""

    body = (
        _breadcrumb_html([("首頁", "/"), ("各校論文格式檢查", FORMATS_INDEX_PATH), (school, None)])
        + '<main id="main-content">\n'
        + f"<h1>{esc(school)}論文格式檢查</h1>\n"
        + f'<p class="lead">{esc(DETAIL_LEAD)}</p>\n'
        + '<div class="fmt-cta">'
        + f'<a class="btn" data-preset-apply="{esc(preset_id)}" data-track-cta="{esc(slug)}" '
        + f'data-preset="{esc(preset_id)}" href="{esc(cta_href)}">用{esc(school)}參考預設開始健檢</a>'
        + f'<a class="fmt-secondary" href="/schools/{esc(school_sid)}/">{esc(school)}論文資料庫</a>'
        + "</div>\n"
        + f'<p class="fmt-note">{esc(REFERENCE_NOTE)}</p>\n'
        + f'<section id="format-preset" data-preset="{esc(preset_id)}" aria-labelledby="format-preset-title">'
        + f'<h2 id="format-preset-title">{esc(school)}論文格式參考預設</h2>'
        + desc_html
        + '<div class="tablewrap"><table class="fmt-spec"><thead><tr><th scope="col">項目</th>'
        + '<th scope="col">參考預設設定</th></tr></thead>'
        + f"<tbody>{spec_rows}</tbody></table></div>"
        + '<div class="fmt-cta">'
        + f'<a class="btn" data-preset-apply="{esc(preset_id)}" data-track-cta="{esc(slug)}" '
        + f'data-preset="{esc(preset_id)}" href="{esc(cta_href)}">一鍵帶入{esc(label)}開始健檢</a>'
        + "</div></section>\n"
        + '<section id="format-steps" aria-labelledby="format-steps-title">'
        + f'<h2 id="format-steps-title">如何檢查{esc(school)}論文格式</h2>'
        + "<ol>"
        + f"<li>按下「用{esc(school)}參考預設開始健檢」，格式健檢會預先選好「{esc(label)}」。</li>"
        + "<li>若系所規範不同，可在健檢頁調整或改選其他規則。</li>"
        + "<li>上傳 Word .docx 論文檔，查看格式健康分數與各項格式問題。</li>"
        + "</ol></section>\n"
        + '<section id="format-faq" aria-labelledby="format-faq-title">'
        + '<h2 id="format-faq-title">常見問題</h2>'
        + f'<dl class="fmt-faq">{faq_html}</dl></section>\n'
        + '<section id="other-formats" aria-labelledby="other-formats-title">'
        + '<h2 id="other-formats-title">其他學校論文格式檢查</h2>'
        + _other_school_links(slug)
        + '<p><a href="/formats/">查看全部學校論文格式檢查</a></p></section>\n'
        + "</main>\n"
    )
    return _head(title=title, description=description, canonical=canonical, json_ld=json_ld) + _header() + body + _footer()


def render_formats_index() -> str:
    canonical = f"{SITE_ORIGIN}{FORMATS_INDEX_PATH}"
    title = f"各校論文格式檢查｜12 所大學參考預設一覽｜{SITE_NAME}"
    description = (
        "整理本站 12 所大學的論文格式參考預設，包含紙張、邊界、字體、行距與標題設定，"
        "選擇學校即可一鍵帶入參考預設，免費檢查碩博士論文格式。"
    )
    crumbs = [("首頁", f"{SITE_ORIGIN}/"), ("各校論文格式檢查", canonical)]
    json_ld = {
        "@context": "https://schema.org",
        "@graph": [
            _breadcrumb_ld(crumbs),
            {
                "@type": "CollectionPage",
                "@id": canonical,
                "url": canonical,
                "name": title,
                "description": description,
                "inLanguage": "zh-Hant-TW",
                "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": f"{SITE_ORIGIN}/"},
                "mainEntity": {
                    "@type": "ItemList",
                    "numberOfItems": len(FORMAT_SCHOOLS),
                    "itemListElement": [
                        {
                            "@type": "ListItem",
                            "position": i + 1,
                            "name": f"{name}論文格式檢查",
                            "url": f"{SITE_ORIGIN}{format_path(slug)}",
                        }
                        for i, (slug, _pid, name, _sid) in enumerate(FORMAT_SCHOOLS)
                    ],
                },
            },
        ],
    }
    cards = []
    for slug, preset_id, school, _sid in FORMAT_SCHOOLS:
        profile = _profile(preset_id)
        chips = ""
        if profile is not None:
            try:
                chips = _index_spec_chips(profile)
            except (KeyError, TypeError, ValueError, ArithmeticError):
                chips = ""
        cards.append(
            f'<li data-format-slug="{esc(slug)}">'
            f'<a class="fmt-card" href="{format_path(slug)}">'
            f"<h2>{esc(_short_school_name(school))}</h2>"
            + chips
            + "</a></li>"
        )
    body = (
        _breadcrumb_html([("首頁", "/"), ("各校論文格式檢查", None)])
        + '<main id="main-content">\n<h1>各校論文格式檢查</h1>\n'
        + '<p class="lead">選擇學校，查看參考預設並開始健檢。</p>\n'
        + f'<p class="fmt-note">{esc(INDEX_NOTE)}</p>\n'
        + f'<ul class="fmt-grid">{"".join(cards)}</ul>\n'
        + "</main>\n"
    )
    return _head(title=title, description=description, canonical=canonical, json_ld=json_ld) + _header() + body + _footer()


def _short_school_name(school: str) -> str:
    return school[2:] if school.startswith("國立") else school


def _index_margin_chip(margin_text: str) -> str:
    if not margin_text or margin_text.startswith("四邊"):
        return margin_text
    return margin_text.replace(" 公分", "").replace("、", " ")


def _index_spec_chips(profile: dict[str, Any]) -> str:
    display = {key: value for key, _name, value in school_preset_display_rows(profile)}
    values = (
        ("margins", _index_margin_chip(display.get("margins") or "")),
        ("fonts", str((profile.get("fonts") or {}).get("eastAsia") or "")),
        ("line-spacing", display.get("line-spacing") or ""),
    )
    chips = []
    for key, value in values:
        if not value:
            continue
        chips.append(
            f'<span class="fmt-chip" data-spec="{esc(key)}">{_INDEX_ICONS[key]}<i class="fmt-sr">{ {"margins": "邊界", "fonts": "字體", "line-spacing": "行距"}[key] }</i>{esc(value)}</span>'
        )
    if not chips:
        return ""
    return f'<span class="fmt-chips">{"".join(chips)}</span>'


def sitemap_format_urls() -> list[str]:
    return [f"{SITE_ORIGIN}{FORMATS_INDEX_PATH}"] + [
        f"{SITE_ORIGIN}{format_path(slug)}" for slug, _pid, _name, _sid in FORMAT_SCHOOLS
    ]
