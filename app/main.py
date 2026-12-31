from __future__ import annotations

import html as html_lib
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.ai_jobs import ai_status, apply_ai_rewrites, paragraphs_for_job, rewrite_paragraph
from app.anon import (
    check_origin,
    client_ip,
    ensure_anon_session,
    get_anon_session,
    pending_checkout_ttl_seconds,
    refresh_anon_cookie_after_payment,
    refresh_anon_session_cookie,
    require_anon_session,
    set_anon_cookie,
)
from app.auth import (
    check_csrf,
    clear_session_cookie,
    ensure_invites,
    get_session,
    login,
    logout,
    public_user,
    require_user,
    set_session_cookie,
)
from app.config import (
    AUTH_REQUIRED,
    MAX_ORAL_TEXT_CHARS,
    MAX_PAYMENT_CALLBACK_BYTES,
    MAX_PAYMENT_CALLBACK_FIELDS,
    MAX_UPLOAD_BYTES,
    WEB_DIST,
)
from app.db import connect, dumps, init_db, loads, row_to_dict, tx, utcnow
from app.engine.demo import DEMO_FILENAME, build_demo_thesis_bytes
from app.events import (
    check_event_rate,
    read_limited_event_body,
    save_event,
    validate_event,
)
from app.format_pages import FORMAT_SLUGS, render_format_page, render_formats_index
from app.inquiries import (
    SUCCESS_MESSAGE as INQUIRY_SUCCESS_MESSAGE,
    check_inquiry_rate,
    read_limited_body,
    save_inquiry,
    validate_inquiry,
)
from app.legal_pages import ABOUT_HTML, PRIVACY_HTML, TERMS_HTML
from app.member_proxy import (
    clear_tmf_member_cookie,
    is_cached_static_member_response,
    proxy_to_member_service,
    response_clears_tmf_member,
)
from app.ndltd import create_query_router, register_page_routes
from app.engine.profile import BUILTIN_ORDER, DEFAULT_PROFILE_ID, list_profiles, load_builtin, sanitize_rules
from app.engine.safety import DocxSafetyError
from app.limits import (
    UploadGuardMiddleware,
    attach_disk_quota_reservation,
    bind_upload_quota_commit,
    clear_upload_tmp,
    release_committed_disk_quota,
    release_request_disk_quota,
    reset_upload_quota_commit,
)
from app.oral import extract_docx_text, extract_txt_text, generate_oral_questions
from app.payments.plans import public_plans
from app.payments.provider import (
    KNOWN_PAYMENT_PROVIDERS,
    get_provider,
    payment_provider_name,
    require_configured_provider,
    require_provider_ready,
)
from app.payments.store import (
    bind_unfulfilled_single_fix,
    can_download_fixed,
    cancel_order,
    create_order,
    entitlement_status,
    get_order,
    get_order_for_owner,
    grant_paid_order,
    job_has_pending_single_fix,
    list_orders_for_owner,
    mark_single_fix_used,
    payment_required_payload,
)
from app.seo import (
    ROBOTS_TXT,
    SITE_WEBMANIFEST,
    conditional_public_response,
    favicon_ico,
    icon_png,
    og_image_bytes,
    sitemap_xml_bytes,
)
from app.worker import (
    create_job,
    delete_job,
    enqueue,
    latest_fixed_path,
    get_job,
    list_jobs,
    load_profile_rules,
    orig_path,
    report_path,
    resolve_fix_selection,
    start_worker,
    wait_idle,
    ensure_identity_fixed,
)

app = FastAPI(title="論文格式健檢", docs_url=None, redoc_url=None, openapi_url=None)

_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https:; "
    "connect-src 'self' https://cloudflareinsights.com; "
    "form-action 'self' https://ccore.newebpay.com https://core.newebpay.com https://payment-stage.ecpay.com.tw https://payment.ecpay.com.tw; "
    "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; manifest-src 'self'"
)
_PUBLIC_HTML_CACHE = "public, max-age=60, s-maxage=300, stale-while-revalidate=60"
_PUBLIC_SITEMAP_CACHE = "public, max-age=300, s-maxage=3600"
_PUBLIC_ROBOTS_CACHE = "public, max-age=14400"
_SITE_ORIGIN = "https://thesis.tmfdesk.com"
_SPA_ROUTE_META = {
    "guide": {
        "title": "使用說明｜論文格式健檢",
        "description": "說明論文格式健檢的使用方式、各校參考規則與常見問題。回到首頁即可上傳 Word 論文或試玩範例。",
        "canonical": "https://thesis.tmfdesk.com/guide",
    },
    "pricing": {
        "title": "價格與訂單｜論文格式健檢",
        "description": "查看論文格式健檢的方案、價格與訂單狀態。免費健檢可先看問題清單，付款相關資訊集中在此頁。",
        "canonical": "https://thesis.tmfdesk.com/pricing",
    },
    "oral": {
        "title": "口試練習｜論文格式健檢",
        "description": "貼上論文摘要或上傳文字檔，產生口試練習題。此功能不會改動你的論文檔案。",
        "canonical": "https://thesis.tmfdesk.com/oral",
    },
}
_GUIDE_HERO_LEAD = "只要 3 步驟，找出論文格式問題。上傳或試玩後，會依所選的參考格式規則健檢。這是參考規則，不是系所正式規定。"
_GUIDE_STEPS = (
    ("先看問題", "上傳或試玩後，會依所選的參考格式規則健檢，列出格式差異。這是參考規則，不是系所正式規定。"),
    ("知道怎麼改", "每一項都會寫在哪一段，以及在 Word 裡的修改步驟。"),
    ("原檔不會被覆寫", "系統另外產生結果，你原本上傳的檔案會保留。"),
)
_GUIDE_FLOW_STEPS = (
    ("選擇規則", "選擇學校或系所規則"),
    ("上傳論文", "Word .docx，最大 25 MB"),
    ("查看結果", "查看健康分數與修改建議"),
)
_LANDING_FAQ = (
    ("免費健檢包含哪些內容？", "上傳 .docx 後即可看到問題清單、健康分數與結構統計。免費方案不會提供修復檔下載。"),
    ("何時需要付費解鎖？", "若要一鍵自動修復並下載修好的 .docx，可選擇單次修復 NT$149，或論文季無限次 NT$399。"),
    ("各校預設是否等於系所正式規範？", "台大、清大、陽明交大、成大、政大皆為參考預設，可依系所規範微調後再健檢。"),
    ("論文檔案會保存多久？", "免帳號即可使用。上傳檔案會在 7 天後自動清除，原檔不會被覆寫。"),
    ("口試模擬題如何計費？", "可貼上摘要或上傳 .docx／.txt。免費可看前 3 題完整內容，其餘 12 題需解鎖後顯示，付費後共 15 題。"),
)
_PRICING_PLANS = (
    {
        "name": "免費健檢",
        "price_label": "NT$0",
        "price": "0",
        "summary": "上傳後即可查看問題清單與健康分數。",
        "features": ("格式問題清單", "健康分數與統計", "修復檔下載鎖定"),
        "cta": "開始免費健檢",
        "paid": False,
    },
    {
        "name": "單次修復",
        "price_label": "NT$149",
        "price": "149",
        "summary": "解鎖單一文件的一鍵修復與修復檔下載。",
        "features": ("綁定目前這份文件", "一鍵自動修復", "下載修好的 .docx"),
        "cta": "即將開放",
        "paid": True,
    },
    {
        "name": "論文季無限次",
        "price_label": "NT$399",
        "price": "399",
        "summary": "有效期間內可無限次一鍵修復並下載修復檔。",
        "features": ("期間內不限文件次數", "一鍵自動修復", "口試 15 題完整內容"),
        "cta": "即將開放",
        "paid": True,
    },
)
_PAYMENT_COMING_SOON_NOTE = (
    "目前尚未開放線上付款，付費方案即將開放；付款方式、發票開立與退款方式會在開放付款時於本站公告。免費健檢不受影響，可直接使用。"
)
_ORAL_HERO_LEAD = "可貼上摘要或上傳文字檔，產生口試練習題。這不會改動你的論文檔案。"
_ORAL_PANEL_LEAD = "可貼上論文摘要或章節文字，或上傳 .docx／.txt。免費顯示 3 題完整內容，其餘題目需解鎖。"
_GUIDE_CTA = '<a href="/#upload">回到首頁開始健檢</a>'
_PRICING_CTA = '<a href="/#upload">開始免費健檢</a>'
_ORAL_CTA = '<a href="/#upload">回到首頁免費健檢</a>'
_TITLE_RE = re.compile(r"<title>.*?</title>", re.I | re.S)
_CANONICAL_RE = re.compile(
    r"""<link\s+rel=["']canonical["']\s+href=["'][^"']*["']\s*/?>""",
    re.I,
)
_OG_TITLE_RE = re.compile(
    r"""<meta\s+property=["']og:title["']\s+content=["'][^"']*["']\s*/?>""",
    re.I,
)
_OG_URL_RE = re.compile(
    r"""<meta\s+property=["']og:url["']\s+content=["'][^"']*["']\s*/?>""",
    re.I,
)
_TWITTER_TITLE_RE = re.compile(
    r"""<meta\s+name=["']twitter:title["']\s+content=["'][^"']*["']\s*/?>""",
    re.I,
)
_DESCRIPTION_RE = re.compile(
    r"""<meta\s+name=["']description["']\s+content=["'][^"']*["']\s*/?>""",
    re.I | re.S,
)
_OG_DESCRIPTION_RE = re.compile(
    r"""<meta\s+property=["']og:description["']\s+content=["'][^"']*["']\s*/?>""",
    re.I | re.S,
)
_TWITTER_DESCRIPTION_RE = re.compile(
    r"""<meta\s+name=["']twitter:description["']\s+content=["'][^"']*["']\s*/?>""",
    re.I | re.S,
)
_JSON_LD_RE = re.compile(
    r"""<script\s+type=["']application/ld\+json["']>.*?</script>""",
    re.I | re.S,
)
_STATIC_FALLBACK_OPEN_RE = re.compile(r"""<div\s+id=["']static-fallback["']\s*>""", re.I)


def _json_ld_script(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{serialized}</script>'


def _breadcrumb(route_name: str, route_url: str) -> dict[str, Any]:
    return {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "首頁", "item": f"{_SITE_ORIGIN}/"},
            {"@type": "ListItem", "position": 2, "name": route_name, "item": route_url},
        ],
    }


def _spa_route_json_ld(route: str) -> dict[str, Any]:
    meta = _SPA_ROUTE_META[route]
    canonical = meta["canonical"]
    webpage = {
        "@type": "WebPage",
        "@id": canonical,
        "url": canonical,
        "name": meta["title"],
        "description": meta["description"],
        "inLanguage": "zh-Hant",
    }
    if route == "guide":
        return {
            "@context": "https://schema.org",
            "@graph": [
                _breadcrumb("使用說明", canonical),
                webpage,
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {
                            "@type": "Question",
                            "name": question,
                            "acceptedAnswer": {"@type": "Answer", "text": answer},
                        }
                        for question, answer in _LANDING_FAQ
                    ],
                },
                {
                    "@type": "HowTo",
                    "name": "論文格式健檢三步驟",
                    "step": [
                        {"@type": "HowToStep", "position": index, "name": name, "text": text}
                        for index, (name, text) in enumerate(_GUIDE_STEPS, start=1)
                    ],
                },
            ],
        }
    if route == "pricing":
        webpage["hasOfferCatalog"] = {
            "@type": "OfferCatalog",
            "name": "價格與方案",
            "itemListElement": [
                {
                    "@type": "Offer",
                    "name": plan["name"],
                    "price": plan["price"],
                    "priceCurrency": "TWD",
                    "description": f'{plan["price_label"]} {plan["summary"]}',
                }
                for plan in _PRICING_PLANS
            ],
        }
        return {
            "@context": "https://schema.org",
            "@graph": [_breadcrumb("價格與方案", canonical), webpage],
        }
    return {
        "@context": "https://schema.org",
        "@graph": [_breadcrumb("口試練習", canonical), webpage],
    }


_SPA_INTERNAL_LINKS = (
    '<nav id="spa-internal-links" aria-label="網站導覽" '
    'style="display:flex;flex-wrap:wrap;gap:8px 14px;justify-content:center;'
    'max-width:100%;margin:20px 0 8px">'
    '<a href="/">首頁／免費健檢</a>'
    '<a href="/guide">使用說明</a>'
    '<a href="/pricing">價格與訂單</a>'
    '<a href="/oral">口試練習</a>'
    '<a href="/schools/">論文資料庫</a>'
    '<a href="/topics/">論文主題</a>'
    "</nav>"
)


def _spa_route_fallback_html(route: str) -> str:
    if route == "guide":
        steps = "".join(
            (
                '<article class="step">'
                f'<div class="step-index">{index}</div>'
                f"<h3>{html_lib.escape(name)}</h3>"
                f"<p>{html_lib.escape(text)}</p>"
                "</article>"
            )
            for index, (name, text) in enumerate(_GUIDE_STEPS, start=1)
        )
        flow = "".join(
            (
                '<article class="step">'
                f'<div class="step-index">{index}</div>'
                f"<h3>{html_lib.escape(name)}</h3>"
                f"<p>{html_lib.escape(text)}</p>"
                "</article>"
            )
            for index, (name, text) in enumerate(_GUIDE_FLOW_STEPS, start=1)
        )
        faqs = "".join(
            (
                '<details class="landing-faq-item">'
                f"<summary>{html_lib.escape(question)}</summary>"
                f"<p>{html_lib.escape(answer)}</p>"
                "</details>"
            )
            for question, answer in _LANDING_FAQ
        )
        return (
            '<div class="app-shell"><section class="landing guide-page"><div class="landing-inner">'
            '<h1 class="hero-title">使用說明</h1>'
            f'<p class="hero-lead">{html_lib.escape(_GUIDE_HERO_LEAD)}</p>'
            f'<div class="steps">{flow}</div>'
            f'<div class="steps">{steps}</div>'
            '<section class="landing-block" aria-labelledby="landing-faq-title">'
            '<h2 id="landing-faq-title">常見問題</h2>'
            f'<div class="landing-faq-list">{faqs}</div>'
            "</section>"
            '<p class="landing-more"><a href="/#upload">上傳論文，免費健檢</a></p>'
            f'<p class="landing-more">{_GUIDE_CTA}</p>'
            f"{_SPA_INTERNAL_LINKS}"
            "</div></section></div>"
        )
    if route == "pricing":
        cards = "".join(
            (
                f'<article class="landing-plan-card{" is-paid" if plan["paid"] else ""}">'
                f'<h3>{html_lib.escape(plan["name"])}</h3>'
                f'<p class="landing-plan-price">{html_lib.escape(plan["price_label"])}</p>'
                f'<p>{html_lib.escape(plan["summary"])}</p>'
                "<ul>"
                + "".join(f"<li>{html_lib.escape(feature)}</li>" for feature in plan["features"])
                + "</ul>"
                f'<p>{html_lib.escape(plan["cta"])}</p>'
                "</article>"
            )
            for plan in _PRICING_PLANS
        )
        return (
            '<div class="app-shell"><section class="landing"><div class="landing-inner">'
            '<h1 class="hero-title">價格與訂單</h1>'
            '<section class="landing-block" id="landing-plans" aria-labelledby="landing-plan-title">'
            '<h2 id="landing-plan-title">價格方案</h2>'
            f'<p class="landing-block-lead">{html_lib.escape(_PAYMENT_COMING_SOON_NOTE)}</p>'
            f'<div class="landing-plan-grid">{cards}</div>'
            "</section>"
            f'<p class="landing-more">{_PRICING_CTA}</p>'
            '<section class="landing-block" id="pricing-inquiry" aria-labelledby="pricing-inquiry-title">'
            '<h2 id="pricing-inquiry-title">客製學校格式／系所團體授權詢價</h2>'
            '<p class="landing-block-lead">需要其他學校或系所的格式預設，或想為整個系所申請團體授權？'
            "請在本頁填寫詢價表單（需啟用 JavaScript），或透過本站公開頁面所提供的網站資訊與管理者聯繫。</p>"
            "</section>"
            f"{_SPA_INTERNAL_LINKS}"
            "</div></section></div>"
        )
    return (
        '<div class="app-shell"><section class="landing"><div class="landing-inner">'
        '<h1 class="hero-title">口試練習</h1>'
        f'<p class="hero-lead">{html_lib.escape(_ORAL_HERO_LEAD)}</p>'
        f'<p class="landing-block-lead">{html_lib.escape(_ORAL_PANEL_LEAD)}</p>'
        f'<p class="landing-more">{_ORAL_CTA}</p>'
        f"{_SPA_INTERNAL_LINKS}"
        "</div></section></div>"
    )


def _replace_static_fallback(html: str, inner: str) -> str:
    match = _STATIC_FALLBACK_OPEN_RE.search(html)
    if match is None:
        return html
    cursor = match.end()
    depth = 1
    length = len(html)
    while cursor < length and depth:
        next_open = html.find("<div", cursor)
        next_close = html.find("</div>", cursor)
        if next_close == -1:
            return html
        if next_open != -1 and next_open < next_close:
            depth += 1
            cursor = next_open + 4
            continue
        depth -= 1
        if depth == 0:
            return html[: match.end()] + inner + html[next_close:]
        cursor = next_close + 6
    return html


def _replace_spa_route_meta(html: str, route: str) -> str:
    meta = _SPA_ROUTE_META[route]
    title = meta["title"]
    description = meta["description"]
    canonical = meta["canonical"]
    safe_description = html_lib.escape(description, quote=True)
    html = _TITLE_RE.sub(f"<title>{title}</title>", html, count=1)
    html = _DESCRIPTION_RE.sub(f'<meta name="description" content="{safe_description}" />', html, count=1)
    html = _CANONICAL_RE.sub(f'<link rel="canonical" href="{canonical}" />', html, count=1)
    if _OG_TITLE_RE.search(html):
        html = _OG_TITLE_RE.sub(f'<meta property="og:title" content="{title}" />', html, count=1)
    if _OG_URL_RE.search(html):
        html = _OG_URL_RE.sub(f'<meta property="og:url" content="{canonical}" />', html, count=1)
    if _OG_DESCRIPTION_RE.search(html):
        html = _OG_DESCRIPTION_RE.sub(
            f'<meta property="og:description" content="{safe_description}" />', html, count=1
        )
    if _TWITTER_TITLE_RE.search(html):
        html = _TWITTER_TITLE_RE.sub(f'<meta name="twitter:title" content="{title}" />', html, count=1)
    if _TWITTER_DESCRIPTION_RE.search(html):
        html = _TWITTER_DESCRIPTION_RE.sub(
            f'<meta name="twitter:description" content="{safe_description}" />', html, count=1
        )
    html = _JSON_LD_RE.sub(lambda _match: _json_ld_script(_spa_route_json_ld(route)), html, count=1)
    html = _replace_static_fallback(html, _spa_route_fallback_html(route))
    return html


def _frontend_ready() -> bool:
    return (WEB_DIST / "index.html").is_file()


_HTML_FRONTEND_UNAVAILABLE = """<!doctype html>
<html lang="zh-Hant-TW">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>服務暫時無法使用｜論文格式健檢</title>
    <meta name="robots" content="noindex" />
    <link rel="icon" href="/favicon.ico" />
    <meta name="theme-color" content="#122a4a" />
    <style>
      body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif;color:#1f2933;background:#f6f8fa;line-height:1.65}
      main{max-width:40rem;margin:0 auto;padding:32px 16px}
      a{color:#0b5cad}
    </style>
  </head>
  <body>
    <main>
      <h1>服務暫時無法使用</h1>
      <p>前端尚未建置，論文格式健檢頁面暫時無法使用。請稍後再試。</p>
      <p><a href="/schools/">全臺學校論文統計</a>｜<a href="/topics/">熱門研究主題</a>｜<a href="/about">關於本站</a></p>
    </main>
  </body>
</html>
"""


def _frontend_unavailable_response() -> HTMLResponse:
    return HTMLResponse(
        _HTML_FRONTEND_UNAVAILABLE,
        status_code=503,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


def _spa_index_response(request: Request, route: str | None = None) -> Response:
    index = WEB_DIST / "index.html"
    if not index.is_file():
        return _frontend_unavailable_response()
    html = index.read_text(encoding="utf-8")
    if route is not None:
        html = _replace_spa_route_meta(html, route)
    return conditional_public_response(
        request,
        html,
        "text/html; charset=utf-8",
        _PUBLIC_HTML_CACHE,
    )


_HTML_404 = """<!doctype html>
<html lang="zh-Hant">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>找不到頁面｜論文格式健檢</title>
    <meta name="description" content="這個網址沒有對應的內容。請回到論文格式健檢首頁重新開始。" />
    <meta name="robots" content="noindex" />
    <link rel="canonical" href="https://thesis.tmfdesk.com/" />
    <link rel="icon" href="/favicon.ico" />
    <link rel="icon" type="image/png" sizes="32x32" href="/icon-32.png" />
    <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png" />
    <link rel="manifest" href="/site.webmanifest" />
    <meta name="theme-color" content="#122a4a" />
    <style>
      body { margin: 0; font-family: "Noto Sans TC", "Microsoft JhengHei", sans-serif; color: #0a0a0a; background: #fff; line-height: 1.7; }
      header, main, footer { max-width: 760px; margin: 0 auto; padding: 0 20px; }
      header { padding-top: 28px; }
      .skip-link { position: absolute; left: 12px; top: -48px; z-index: 40; display: inline-flex; align-items: center; min-height: 44px; padding: 8px 14px; background: #fff; color: #0a0a0a; border: 1px solid #e5e5e5; border-radius: 8px; text-decoration: none; }
      .skip-link:focus, .skip-link:focus-visible { top: 12px; }
      header.site-header { max-width: 960px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; padding-top: 16px; }
      .brand { display: inline-flex; align-items: center; gap: 10px; min-height: 44px; color: #0a0a0a; text-decoration: none; font-weight: 600; }
      .brand-mark { width: 22px; height: 22px; border-radius: 9999px; background: #00d4a4; box-shadow: inset 0 0 0 5px #fff, 0 0 0 1px #00d4a4; }
      header p a, nav a, .home-link { color: #0a0a0a; display: inline-flex; align-items: center; min-height: 44px; }
      nav { display: flex; flex-wrap: wrap; gap: 12px; margin: 12px 0 24px; }
      h1 { font-size: 32px; line-height: 1.25; }
      p { color: #3a3a3c; }
      .home-link { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; min-width: 44px; padding: 10px 18px; border: 1px solid #0a0a0a; border-radius: 9999px; text-decoration: none; font-weight: 500; }
      footer { padding: 32px 20px 48px; color: #5a5a5c; font-size: 14px; }
    </style>
  </head>
  <body>
    <a class="skip-link" href="#main-content">跳至主要內容</a>
    <header class="site-header">
      <a class="brand" href="/"><span class="brand-mark" aria-hidden="true"></span>論文格式健檢</a>
      <nav aria-label="網站導覽">
        <a href="/">開始健檢</a>
        <a href="/guide">使用說明</a>
        <a href="/pricing">價格與訂單</a>
        <a href="/oral">口試練習</a>
        <a href="/schools/">論文資料庫</a>
        <a href="/topics/">論文主題</a>
        <a href="/about">關於本站</a>
      </nav>
    </header>
    <main id="main-content">
      <h1>找不到頁面</h1>
      <p>這個網址沒有對應的內容。</p>
      <p><a class="home-link" href="/">回首頁</a></p>
    </main>
    <footer>
      <p>本站提供論文格式檢查說明，實際繳交仍以學校與系所規定為準。</p>
    </footer>
  </body>
</html>
"""


def _apply_security_headers(response: Response) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Strict-Transport-Security"] = "max-age=31536000"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
    return response


def _is_private_no_store_path(path: str) -> bool:
    return (
        path.startswith("/api/")
        or path == "/member"
        or path.startswith("/member/")
        or path == "/_member"
        or path.startswith("/_member/")
    )


def _response_has_set_cookie(response: Response) -> bool:
    for key, _value in response.raw_headers:
        if key.lower() == b"set-cookie":
            return True
    return False


def _apply_security_and_cache_headers(request: Request, response: Response) -> Response:
    _apply_security_headers(response)
    no_store = _is_private_no_store_path(request.url.path) and not is_cached_static_member_response(
        request, response
    )
    if no_store:
        response.headers["Cache-Control"] = "no-store"
    if _response_has_set_cookie(response):
        if "etag" in response.headers:
            del response.headers["ETag"]
        if not no_store:
            response.headers["Cache-Control"] = "private, no-store"
    if (
        request.url.path.startswith("/assets/")
        and response.status_code in {200, 304}
        and re.search(r"/assets/[^/]+-[A-Za-z0-9_-]{6,}\.(?:js|css)$", request.url.path)
        and not _response_has_set_cookie(response)
    ):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def _wants_browser_html_404(request: Request) -> bool:
    if request.url.path.startswith("/api/"):
        return False
    accept = (request.headers.get("accept") or "").lower()
    return "text/html" in accept


class LoginBody(BaseModel):
    account: str = Field(min_length=1, max_length=120)
    pin: str = Field(default="", max_length=32)


class FixBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    finding_ids: list[str] = Field(min_length=1)

    @field_validator("finding_ids")
    @classmethod
    def _finding_ids_nonempty_strings(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if not cleaned or any(not item for item in cleaned):
            raise ValueError("finding_ids 必須是非空字串陣列")
        return cleaned


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_id: str = DEFAULT_PROFILE_ID
    rules: dict[str, Any]


class InspectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str | None = Field(default=None, max_length=80)


class DemoBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str | None = Field(default=None, max_length=80)


class RewriteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paragraph_index: int = Field(ge=0)
    mode: Literal["academic", "concise", "grammar", "abstract_en", "critique"]
    custom_instruction: str | None = Field(default=None, max_length=300)


class ApplyAiBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rewrite_ids: list[str] = Field(min_length=1)

    @field_validator("rewrite_ids")
    @classmethod
    def _rewrite_ids_nonempty_strings(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value]
        if not cleaned or any(not item for item in cleaned):
            raise ValueError("rewrite_ids 必須是非空字串陣列")
        return cleaned


class OrderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(min_length=1, max_length=40)
    job_id: str | None = Field(default=None, max_length=32)


class BindJobBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str = Field(min_length=32, max_length=32)


class OralJsonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)


@app.on_event("startup")
def _startup() -> None:
    init_db()
    clear_upload_tmp()
    if AUTH_REQUIRED:
        ensure_invites()
    _ensure_builtin_profile()
    start_worker()


def _ensure_builtin_profile() -> None:
    builtins = list_profiles() or [load_builtin()]
    for builtin in builtins:
        row = connect().execute("SELECT id, owner_id FROM profiles WHERE id = ?", (builtin["id"],)).fetchone()
        if row:
            if row["owner_id"] is None:
                with tx() as db:
                    db.execute(
                        "UPDATE profiles SET name = ?, rules_json = ?, updated_at = ? WHERE id = ? AND owner_id IS NULL",
                        (builtin["name"], dumps(builtin), utcnow(), builtin["id"]),
                    )
            continue
        with tx() as db:
            db.execute(
                """
                INSERT INTO profiles (id, owner_id, name, base_id, rules_json, updated_at)
                VALUES (?, NULL, ?, NULL, ?, ?)
                """,
                (builtin["id"], builtin["name"], dumps(builtin), utcnow()),
            )


def _owner_id(request: Request) -> str:
    if AUTH_REQUIRED:
        return require_user(request)["id"]
    return require_anon_session(request)["id"]


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    request.state.new_anon_token = None
    try:
        payment_callbacks = {
            "/api/billing/callback/ecpay",
            "/api/billing/callback/newebpay",
            "/api/billing/newebpay/notify",
        }
        payment_returns = {
            "/api/billing/return/ecpay",
            "/api/billing/return/newebpay",
            "/api/billing/newebpay/return",
        }
        payment_public = payment_callbacks | payment_returns
        auth_exempt = {
            "/api/auth/login",
            "/api/auth/status",
            "/api/auth/register",
            "/api/auth/me",
            "/api/billing/newebpay/plans",
        } | payment_public
        if AUTH_REQUIRED:
            if path.startswith("/api/") and path not in auth_exempt:
                require_user(request)
                check_csrf(request)
            elif path.startswith("/api/auth/login") and request.method == "POST":
                check_csrf(request)
        else:
            if path == "/" or path.startswith("/api/"):
                if path not in payment_public:
                    if path == "/" and request.method in {"GET", "HEAD"}:
                        get_anon_session(request, write=False)
                    else:
                        ensure_anon_session(request)
                    check_origin(request)
    except HTTPException as exc:
        return _apply_security_and_cache_headers(
            request,
            JSONResponse({"detail": exc.detail}, status_code=exc.status_code),
        )
    response = await call_next(request)
    token = getattr(request.state, "new_anon_token", None)
    cookie_max_age = getattr(request.state, "anon_cookie_max_age", None)
    if path in {"/api/billing/return/ecpay", "/api/billing/return/newebpay"}:
        token = None
        request.state.refresh_anon_cookie = False
    if token:
        set_anon_cookie(response, token, max_age=cookie_max_age)
    elif getattr(request.state, "refresh_anon_cookie", False):
        existing_token = getattr(request.state, "anon_token", None) or request.cookies.get("thesis_anon")
        if existing_token:
            set_anon_cookie(response, existing_token, max_age=cookie_max_age)
    return _apply_security_and_cache_headers(request, response)


@app.exception_handler(StarletteHTTPException)
async def thesis_http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and _wants_browser_html_404(request):
        return _apply_security_headers(
            HTMLResponse(
                _HTML_404,
                status_code=404,
                media_type="text/html; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            )
        )
    cache_headers = {"Cache-Control": "no-store"} if exc.status_code == 404 else None
    if isinstance(exc.detail, dict):
        return _apply_security_headers(
            JSONResponse(exc.detail, status_code=exc.status_code, headers=cache_headers)
        )
    response = await http_exception_handler(request, exc)
    if cache_headers:
        response.headers["Cache-Control"] = "no-store"
    return _apply_security_headers(response)


@app.get("/healthz")
def healthz() -> Response:
    if not _frontend_ready():
        return JSONResponse(
            {"status": "unavailable", "detail": "前端尚未建置", "frontend": "missing"},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})


@app.api_route("/robots.txt", methods=["GET", "HEAD"])
def robots_txt(request: Request) -> Response:
    return conditional_public_response(
        request,
        ROBOTS_TXT,
        "text/plain; charset=utf-8",
        _PUBLIC_ROBOTS_CACHE,
    )


@app.api_route("/sitemap.xml", methods=["GET", "HEAD"])
def sitemap_xml(request: Request) -> Response:
    return conditional_public_response(
        request,
        sitemap_xml_bytes(),
        "application/xml; charset=utf-8",
        _PUBLIC_SITEMAP_CACHE,
    )


@app.get("/privacy")
def privacy_page() -> HTMLResponse:
    return HTMLResponse(
        PRIVACY_HTML,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": _PUBLIC_HTML_CACHE},
    )


@app.get("/terms")
def terms_page() -> HTMLResponse:
    return HTMLResponse(
        TERMS_HTML,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": _PUBLIC_HTML_CACHE},
    )


@app.get("/about")
def about_page() -> HTMLResponse:
    return HTMLResponse(
        ABOUT_HTML,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": _PUBLIC_HTML_CACHE},
    )


@app.get("/favicon.ico")
def favicon() -> Response:
    return Response(favicon_ico(), media_type="image/x-icon")


@app.get("/og-image.png")
def og_image() -> Response:
    return Response(og_image_bytes(), media_type="image/png")


@app.get("/apple-touch-icon.png")
def apple_touch_icon() -> Response:
    return Response(icon_png(180), media_type="image/png")


@app.get("/apple-touch-icon-precomposed.png")
def apple_touch_icon_precomposed() -> Response:
    return Response(icon_png(180), media_type="image/png")


@app.get("/icon-192.png")
def icon_192() -> Response:
    return Response(icon_png(192), media_type="image/png")


@app.get("/icon-512.png")
def icon_512() -> Response:
    return Response(icon_png(512), media_type="image/png")


@app.get("/icon-32.png")
def icon_32() -> Response:
    return Response(icon_png(32), media_type="image/png")


@app.get("/site.webmanifest")
def site_webmanifest() -> Response:
    return Response(SITE_WEBMANIFEST, media_type="application/manifest+json")


@app.get("/api/session")
def api_session(request: Request) -> dict[str, Any]:
    if AUTH_REQUIRED:
        sess = get_session(request)
        if not sess:
            return {"authenticated": False, "auth_required": True}
        return {"authenticated": True, "auth_required": True, "user": public_user(sess["user"])}
    sess = ensure_anon_session(request)
    return {"ok": True, "auth_required": False, "session": True}


@app.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    if not AUTH_REQUIRED:
        return {"authenticated": True, "auth_required": False, "needs_setup_hint": False}
    sess = get_session(request)
    if not sess:
        return {"authenticated": False, "needs_setup_hint": True}
    return {
        "authenticated": True,
        "user": public_user(sess["user"]),
        "csrf": sess["csrf_token"],
        "needs_setup": not bool(sess["user"].get("pin_hash")),
    }


@app.post("/api/auth/login")
async def auth_login(request: Request) -> Response:
    if not AUTH_REQUIRED:
        return await proxy_to_member_service(request, "/api/auth/login")
    try:
        payload = await request.json()
        body = LoginBody.model_validate(payload)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="登入資料格式錯誤") from exc
    def _do_invite_login():
        res = login(body.account, body.pin, request)
        usr = row_to_dict(connect().execute("SELECT * FROM users WHERE id = ?", (res["user_id"],)).fetchone())
        return res, usr

    result, user = await run_in_threadpool(_do_invite_login)
    payload = {
        "ok": True,
        "user": public_user(user),
        "csrf": result["csrf"],
        "needs_setup": False,
    }
    resp = JSONResponse(payload)
    set_session_cookie(resp, result["token"])
    return resp


@app.post("/api/auth/logout")
async def auth_logout(request: Request) -> Response:
    if AUTH_REQUIRED:
        await run_in_threadpool(logout, request)
        resp = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        clear_session_cookie(resp)
        if (request.cookies.get("tmf_member") or "").strip():
            upstream_resp = await proxy_to_member_service(request, "/api/auth/logout")
            if 200 <= upstream_resp.status_code < 300:
                for cookie in upstream_resp.headers.getlist("set-cookie"):
                    resp.headers.append("set-cookie", cookie)
                if not response_clears_tmf_member(resp):
                    clear_tmf_member_cookie(resp)
            else:
                err_resp = JSONResponse(
                    {
                        "ok": False,
                        "local_logged_out": True,
                        "member_logged_out": False,
                        "detail": "會員登出失敗，請重新嘗試",
                    },
                    status_code=upstream_resp.status_code,
                    headers={"Cache-Control": "no-store"},
                )
                clear_session_cookie(err_resp)
                return err_resp
        else:
            clear_tmf_member_cookie(resp)
        return resp
    if request.cookies.get("tmf_member"):
        resp = await proxy_to_member_service(request, "/api/auth/logout")
        if 200 <= resp.status_code < 300 and not response_clears_tmf_member(resp):
            clear_tmf_member_cookie(resp)
        resp.headers["Cache-Control"] = "no-store"
        return resp
    resp = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    clear_tmf_member_cookie(resp)
    return resp


@app.get("/api/me")
def me(request: Request) -> dict[str, Any]:
    if AUTH_REQUIRED:
        user = require_user(request)
        return {"user": public_user(user)}
    sess = require_anon_session(request)
    return {"anonymous": True, "session": True}


def _profile_item(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "owner_id": row["owner_id"],
        "name": row["name"],
        "base_id": row["base_id"],
        "rules": loads(row["rules_json"], {}),
        "builtin": row["owner_id"] is None,
        "updated_at": row["updated_at"],
    }


@app.get("/api/profiles")
def profiles(request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    rows = connect().execute(
        "SELECT id, owner_id, name, base_id, rules_json, updated_at FROM profiles WHERE owner_id IS NULL OR owner_id = ? ORDER BY owner_id IS NOT NULL, name",
        (owner,),
    ).fetchall()
    items = [_profile_item(r) for r in rows]
    order = {pid: index for index, pid in enumerate(BUILTIN_ORDER)}

    def _sort_key(item: dict[str, Any]) -> tuple:
        if item["builtin"]:
            return (0, order.get(item["id"], len(order)), item["name"])
        return (1, 0, item["name"])

    items.sort(key=_sort_key)
    return {"profiles": items}


@app.post("/api/profiles")
def create_profile(body: ProfileBody, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    try:
        rules = sanitize_rules(body.rules)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    pid = uuid.uuid4().hex
    with tx() as db:
        db.execute(
            """
            INSERT INTO profiles (id, owner_id, name, base_id, rules_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (pid, owner, body.name, body.base_id, dumps(rules), utcnow()),
        )
    return {"id": pid, "name": body.name, "rules": rules}


@app.get("/api/profiles/{profile_id}")
def get_profile(profile_id: str, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    row = connect().execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row or (row["owner_id"] not in {None, owner}):
        raise HTTPException(status_code=404, detail="找不到 profile")
    return {
        "id": row["id"],
        "name": row["name"],
        "rules": loads(row["rules_json"], {}),
        "builtin": row["owner_id"] is None,
    }


@app.put("/api/profiles/{profile_id}")
def update_profile(profile_id: str, body: ProfileBody, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    row = connect().execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row or row["owner_id"] != owner:
        raise HTTPException(status_code=404, detail="只能修改自己的 profile")
    try:
        rules = sanitize_rules(body.rules)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with tx() as db:
        db.execute(
            "UPDATE profiles SET name = ?, rules_json = ?, updated_at = ? WHERE id = ?",
            (body.name, dumps(rules), utcnow(), profile_id),
        )
    return {"id": profile_id, "name": body.name, "rules": rules}


@app.get("/api/jobs")
def jobs(request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    return {"jobs": list_jobs(owner)}


@app.post("/api/jobs")
async def upload_job(
    request: Request,
    file: UploadFile = File(...),
    profile_id: str = Form(DEFAULT_PROFILE_ID),
) -> dict[str, Any]:
    owner = _owner_id(request)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="檔案超過 25MB 上限")
    attach_disk_quota_reservation(request, len(data))
    token = bind_upload_quota_commit(lambda: release_committed_disk_quota(request))
    try:
        load_profile_rules(profile_id, owner)
        job = create_job(owner, file.filename or "upload.docx", data, profile_id)
        release_committed_disk_quota(request)
    except DocxSafetyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        reset_upload_quota_commit(token)
        release_request_disk_quota(request)
    return job


@app.post("/api/jobs/demo")
def create_demo_job(request: Request, body: DemoBody | None = None) -> dict[str, Any]:
    owner = _owner_id(request)
    profile_id = (body.profile_id.strip() if body and body.profile_id else "") or DEFAULT_PROFILE_ID
    data = build_demo_thesis_bytes()
    attach_disk_quota_reservation(request, len(data))
    token = bind_upload_quota_commit(lambda: release_committed_disk_quota(request))
    try:
        load_profile_rules(profile_id, owner)
        job = create_job(owner, DEMO_FILENAME, data, profile_id)
        release_committed_disk_quota(request)
    except DocxSafetyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    finally:
        reset_upload_quota_commit(token)
        release_request_disk_quota(request)
    wait_idle()
    ready = get_job(job["id"])
    return ready or job


def _job_or_404(job_id: str) -> dict[str, Any]:
    _assert_job_id(job_id)
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到文件")
    return job


def _require_job_owner(job_id: str, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    job = _job_or_404(job_id)
    if job.get("session_id") != owner:
        raise HTTPException(status_code=403, detail="只有建立此工作的工作階段可以修改")
    return job


@app.get("/api/ai/status")
def api_ai_status(request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    status = ai_status(owner, client_ip(request))
    return {"enabled": bool(status.get("enabled"))}


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str, request: Request) -> dict[str, Any]:
    _owner_id(request)
    return _job_or_404(job_id)


@app.get("/api/jobs/{job_id}/paragraphs")
def job_paragraphs(job_id: str, request: Request) -> dict[str, Any]:
    job = _require_job_owner(job_id, request)
    return paragraphs_for_job(job)


@app.post("/api/jobs/{job_id}/rewrite")
async def job_rewrite(job_id: str, body: RewriteBody, request: Request) -> dict[str, Any]:
    job = _require_job_owner(job_id, request)
    owner = job["session_id"]
    return await run_in_threadpool(
        rewrite_paragraph,
        job=job,
        session_id=owner,
        ip=client_ip(request),
        paragraph_index=body.paragraph_index,
        mode=body.mode,
        custom_instruction=body.custom_instruction,
    )


@app.post("/api/jobs/{job_id}/apply-ai")
def job_apply_ai(job_id: str, body: ApplyAiBody, request: Request) -> dict[str, Any]:
    job = _require_job_owner(job_id, request)
    return apply_ai_rewrites(job=job, session_id=job["session_id"], rewrite_ids=body.rewrite_ids)


@app.post("/api/jobs/{job_id}/inspect")
def job_inspect(job_id: str, request: Request, body: InspectBody | None = None) -> dict[str, Any]:
    job = _require_job_owner(job_id, request)
    profile_id = body.profile_id if body and body.profile_id else None
    if profile_id:
        try:
            load_profile_rules(profile_id, job["session_id"])
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        with tx() as db:
            db.execute(
                "UPDATE jobs SET status = ?, profile_id = ? WHERE id = ?",
                ("queued", profile_id, job_id),
            )
    else:
        with tx() as db:
            db.execute("UPDATE jobs SET status = ? WHERE id = ?", ("queued", job_id))
    enqueue(job_id, "inspect")
    return {"ok": True, "status": "queued"}


def _wait_for_fix_summary(job_id: str, timeout: float = 60) -> dict[str, Any] | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = get_job(job_id)
        if not current:
            return None
        if current["status"] == "fixed":
            summary = current.get("fix_summary")
            return summary if isinstance(summary, dict) else None
        if current["status"] == "error":
            return None
        time.sleep(0.1)
    return None


@app.post("/api/jobs/{job_id}/fix")
def job_fix(job_id: str, body: FixBody, request: Request) -> dict[str, Any]:
    job = _require_job_owner(job_id, request)
    if not can_download_fixed(job_id, job["session_id"]):
        return JSONResponse(
            payment_required_payload("尚未解鎖一鍵修復"),
            status_code=402,
        )
    if job["status"] in {"queued", "inspecting", "fixing"}:
        raise HTTPException(status_code=409, detail="工作處理中")
    try:
        resolve_fix_selection(job_id, body.finding_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with tx() as db:
        db.execute("UPDATE jobs SET status = ? WHERE id = ?", ("queued", job_id))
    enqueue(
        job_id,
        "fix",
        {
            "finding_ids": body.finding_ids,
            "from_fixed": job["status"] == "fixed" or latest_fixed_path(job_id, job["orig_name"]).exists(),
        },
    )
    mark_single_fix_used(job_id)
    payload: dict[str, Any] = {"ok": True, "status": "queued"}
    summary = _wait_for_fix_summary(job_id)
    if summary:
        payload["fix_summary"] = summary
    return payload


@app.post("/api/jobs/{job_id}/unlock-fix")
def job_unlock_fix(job_id: str, request: Request) -> dict[str, Any]:
    job = _require_job_owner(job_id, request)
    if not can_download_fixed(job_id, job["session_id"]):
        return JSONResponse(
            payment_required_payload("尚未解鎖一鍵修復"),
            status_code=402,
        )
    if job["status"] in {"queued", "inspecting", "fixing"}:
        raise HTTPException(status_code=409, detail="工作處理中")
    selected = [item["id"] for item in job.get("findings") or [] if item.get("autofixable")]
    download_url = f"/api/jobs/{job_id}/download/fixed"
    if not selected:
        current = get_job(job_id) or job
        if not current.get("has_fixed"):
            try:
                current = ensure_identity_fixed(job_id) or current
            except Exception as exc:
                raise HTTPException(status_code=500, detail="無法產生修復檔") from exc
        payload: dict[str, Any] = {
            "ok": True,
            "status": current.get("status"),
            "applied": 0,
            "download_url": download_url if current.get("has_fixed") else None,
            "job": current,
        }
        summary = current.get("fix_summary")
        if isinstance(summary, dict):
            payload["fix_summary"] = summary
        if current.get("has_fixed"):
            mark_single_fix_used(job_id)
        return payload
    try:
        resolve_fix_selection(job_id, selected)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with tx() as db:
        db.execute("UPDATE jobs SET status = ? WHERE id = ?", ("queued", job_id))
    enqueue(
        job_id,
        "fix",
        {
            "finding_ids": selected,
            "from_fixed": job["status"] == "fixed" or latest_fixed_path(job_id, job["orig_name"]).exists(),
        },
    )
    mark_single_fix_used(job_id)
    payload: dict[str, Any] = {
        "ok": True,
        "status": "queued",
        "applied": len(selected),
        "download_url": download_url,
    }
    summary = _wait_for_fix_summary(job_id)
    if summary:
        payload["fix_summary"] = summary
        payload["status"] = "fixed"
    return payload


@app.get("/api/jobs/{job_id}/download/{kind}")
def job_download(job_id: str, kind: str, request: Request):
    _owner_id(request)
    _assert_job_id(job_id)
    if kind not in {"orig", "fixed", "report"}:
        raise HTTPException(status_code=400, detail="不支援的下載類型")
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到文件")
    if kind == "orig":
        path = orig_path(job_id)
        filename = job["orig_name"]
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif kind == "fixed":
        if not can_download_fixed(job_id, job["session_id"]):
            return JSONResponse(
                payment_required_payload("尚未解鎖修復檔下載"),
                status_code=402,
            )
        path = latest_fixed_path(job_id, job["orig_name"])
        filename = path.name
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        phase = "reinspect" if job["status"] == "fixed" else "inspect"
        path = report_path(job_id, phase)
        filename = f"{Path(job['orig_name']).stem}_report.json"
        media = "application/json"
    path = path.resolve()
    base = orig_path(job_id).parent.resolve()
    if base not in path.parents and path != base:
        raise HTTPException(status_code=400, detail="路徑不合法")
    if not path.exists():
        raise HTTPException(status_code=404, detail="檔案尚未產生")
    if kind == "fixed":
        mark_single_fix_used(job_id)
    return FileResponse(path, media_type=media, filename=filename)


@app.delete("/api/jobs/{job_id}")
def job_delete(job_id: str, request: Request) -> dict[str, Any]:
    job = _require_job_owner(job_id, request)
    owner = job["session_id"]
    if job_has_pending_single_fix(job_id):
        raise HTTPException(
            status_code=409,
            detail="此文件尚有待付款的單次修復訂單，請先完成付款後再刪除",
        )
    if not delete_job(job_id, owner):
        raise HTTPException(status_code=404, detail="找不到文件")
    return {"ok": True}


def _assert_job_id(job_id: str) -> None:
    if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
        raise HTTPException(status_code=404, detail="找不到文件")


def _payment_unavailable_if_not_mock() -> None:
    if require_configured_provider() != "mock":
        raise HTTPException(status_code=404, detail="目前金流不提供模擬付款")


def _require_order_provider(order: dict[str, Any], expected: str) -> None:
    if (order.get("provider") or "") != expected:
        raise HTTPException(status_code=400, detail="訂單金流與回呼不符")


def _declared_content_length(request: Request) -> int | None:
    raw_length = request.headers.get("content-length")
    if raw_length is None or raw_length.strip() == "":
        return None
    try:
        declared = int(raw_length)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="無效的 Content-Length") from exc
    if declared < 0:
        raise HTTPException(status_code=400, detail="無效的 Content-Length")
    return declared


async def _read_callback_body(request: Request) -> bytes:
    declared = _declared_content_length(request)
    if declared is not None and declared > MAX_PAYMENT_CALLBACK_BYTES:
        raise HTTPException(status_code=413, detail="請求內容過大")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_PAYMENT_CALLBACK_BYTES:
            raise HTTPException(status_code=413, detail="請求內容過大")
        body.extend(chunk)
    return bytes(body)


def _reject_if_too_many_fields(count: int) -> None:
    if count > MAX_PAYMENT_CALLBACK_FIELDS:
        raise HTTPException(status_code=413, detail="回呼欄位過多")


def _json_object_without_duplicate_keys(pairs: list[tuple[Any, Any]]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    seen: set[str] = set()
    for key, value in pairs:
        lowered = str(key).lower()
        if lowered in seen:
            raise ValueError("duplicate callback field")
        seen.add(lowered)
        payload[str(key)] = value
    return payload


async def _form_payload_from_body(request: Request, body: bytes) -> dict[str, Any]:
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type:
        consumed = False

        async def receive() -> dict[str, Any]:
            nonlocal consumed
            if consumed:
                return {"type": "http.request", "body": b"", "more_body": False}
            consumed = True
            return {"type": "http.request", "body": body, "more_body": False}

        replay = Request(request.scope, receive)
        try:
            form = await replay.form(
                max_fields=MAX_PAYMENT_CALLBACK_FIELDS,
                max_files=0,
                max_part_size=MAX_PAYMENT_CALLBACK_BYTES,
            )
        except Exception as exc:
            raise HTTPException(status_code=413, detail="回呼欄位過多") from exc
        items = list(form.multi_items())
        _reject_if_too_many_fields(len(items))
        return _unique_callback_fields((str(key), str(value)) for key, value in items)

    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="回呼內容無法解析") from exc
    pairs = parse_qsl(text, keep_blank_values=True)
    _reject_if_too_many_fields(len(pairs))
    return _unique_callback_fields((str(key), str(value)) for key, value in pairs)


def _unique_callback_fields(pairs) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    seen: set[str] = set()
    for key, value in pairs:
        lowered = str(key).lower()
        if lowered in seen:
            raise HTTPException(status_code=400, detail="回呼欄位重複")
        seen.add(lowered)
        payload[str(key)] = value
    return payload


async def _callback_payload(request: Request) -> dict[str, Any]:
    body = await _read_callback_body(request)
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        if not body:
            return {}
        try:
            data = json.loads(body, object_pairs_hook=_json_object_without_duplicate_keys)
        except HTTPException:
            raise
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="回呼內容無法解析") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="回呼欄位重複") from exc
        if not isinstance(data, dict):
            return {}
        _reject_if_too_many_fields(len(data))
        return data
    return await _form_payload_from_body(request, body)


@app.get("/api/billing/plans")
def billing_plans(request: Request) -> dict[str, Any]:
    _owner_id(request)
    name = payment_provider_name()
    if name not in KNOWN_PAYMENT_PROVIDERS:
        return {
            "plans": [],
            "payments_enabled": False,
            "message": "目前尚未開放付款",
        }
    return {"plans": public_plans(), "provider": name, "payments_enabled": True}


@app.post("/api/billing/orders")
def billing_create_order(body: OrderBody, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    job_id = body.job_id.strip() if body.job_id else None
    if job_id:
        _assert_job_id(job_id)
    payload = create_order(owner, body.plan_id.strip(), job_id)
    if not AUTH_REQUIRED:
        refresh_anon_session_cookie(request, owner, ttl_seconds=pending_checkout_ttl_seconds(owner))
    return payload


def _should_proxy_member_orders(request: Request) -> bool:
    return bool((request.cookies.get("tmf_member") or "").strip())


@app.get("/api/billing/orders")
async def billing_list_orders(request: Request) -> Response:
    if _should_proxy_member_orders(request):
        return await proxy_to_member_service(request, "/api/billing/orders")

    def _list_local_orders():
        owner = _owner_id(request)
        return list_orders_for_owner(owner)

    return JSONResponse(await run_in_threadpool(_list_local_orders))


@app.get("/api/billing/orders/{order_id}")
def billing_get_order(order_id: str, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    payload = get_order_for_owner(order_id, owner)
    if not AUTH_REQUIRED:
        refresh_anon_session_cookie(request, owner)
    return payload


@app.post("/api/billing/orders/{order_id}/cancel")
def billing_cancel_order(order_id: str, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    cancelled = cancel_order(order_id, owner)
    return {"ok": True, "order": cancelled}


@app.post("/api/billing/orders/{order_id}/bind-job")
def billing_bind_order_job(order_id: str, body: BindJobBody, request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    job_id = body.job_id.strip()
    _assert_job_id(job_id)
    bound = bind_unfulfilled_single_fix(order_id, owner, job_id)
    return {"ok": True, "order": bound}


@app.get("/api/billing/entitlement")
def billing_entitlement(request: Request, job_id: str | None = None) -> dict[str, Any]:
    owner = _owner_id(request)
    if job_id:
        _assert_job_id(job_id)
    payload = entitlement_status(owner, job_id)
    if not AUTH_REQUIRED:
        refresh_anon_cookie_after_payment(request, owner)
    return payload


@app.post("/api/billing/mock/pay/{order_id}")
def billing_mock_pay(order_id: str, request: Request) -> dict[str, Any]:
    _payment_unavailable_if_not_mock()
    owner = _owner_id(request)
    order = get_order_for_owner(order_id, owner)
    if (order.get("provider") or "") != "mock":
        raise HTTPException(status_code=400, detail="訂單金流與模擬付款不符")
    paid = grant_paid_order(order["id"], provider_trade_no=f"mock-{order['id'][:12]}")
    if not AUTH_REQUIRED:
        refresh_anon_cookie_after_payment(request, owner)
    return {"ok": True, "order": paid}


@app.post("/api/billing/callback/ecpay")
async def billing_callback_ecpay(request: Request) -> Response:
    provider = get_provider("ecpay")
    require_provider_ready(provider)
    payload = await _callback_payload(request)
    parsed = provider.parse_callback(payload)
    order_id = parsed.get("order_id") or ""
    order = get_order(order_id)
    if not order:
        # 綠界商店訂單編號最長 20 碼，允許以前綴對回完整訂單。
        row = None
        if order_id:
            row = connect().execute(
                "SELECT * FROM orders WHERE id = ? OR id LIKE ? ORDER BY created_at DESC",
                (order_id, f"{order_id}%"),
            ).fetchone()
        order = row_to_dict(row) if row else None
    if not order:
        raise HTTPException(status_code=404, detail="找不到訂單")
    _require_order_provider(order, "ecpay")
    if parsed.get("paid"):
        grant_paid_order(order["id"], provider_trade_no=parsed.get("provider_trade_no"))
    return Response(str(parsed.get("ack") or "1|OK"), media_type="text/plain; charset=utf-8")


@app.post("/api/billing/callback/newebpay")
async def billing_callback_newebpay(request: Request) -> Response:
    provider = get_provider("newebpay")
    require_provider_ready(provider)
    payload = await _callback_payload(request)
    parsed = provider.parse_callback(payload)
    order_id = parsed.get("order_id") or ""
    order = get_order(order_id) or (
        row_to_dict(
            connect().execute(
                "SELECT * FROM orders WHERE id = ? OR id LIKE ? ORDER BY created_at DESC",
                (order_id, f"{order_id}%"),
            ).fetchone()
        )
        if order_id
        else None
    )
    if not order:
        raise HTTPException(status_code=404, detail="找不到訂單")
    _require_order_provider(order, "newebpay")
    if parsed.get("paid"):
        grant_paid_order(order["id"], provider_trade_no=parsed.get("provider_trade_no"))
    return Response(str(parsed.get("ack") or "OK"), media_type="text/plain; charset=utf-8")


def _billing_browser_return() -> RedirectResponse:
    # 瀏覽器從金流頁 POST 回來時只導回首頁，解鎖只靠 NotifyURL／callback。
    return RedirectResponse(url="/", status_code=303)


@app.api_route("/api/billing/return/ecpay", methods=["GET", "POST"])
async def billing_return_ecpay() -> RedirectResponse:
    return _billing_browser_return()


@app.api_route("/api/billing/return/newebpay", methods=["GET", "POST"])
async def billing_return_newebpay() -> RedirectResponse:
    return _billing_browser_return()


@app.post("/api/pricing/inquiries", status_code=201)
async def create_pricing_inquiry(request: Request) -> JSONResponse:
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" not in content_type:
        raise HTTPException(status_code=400, detail="請以 JSON 格式送出")
    raw = await read_limited_body(request)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="請求格式不正確") from None
    fields = validate_inquiry(payload)
    check_inquiry_rate(client_ip(request))
    if fields is None:
        # 蜜罐欄位被填寫：視為自動程式，回覆相同成功訊息但不儲存。
        return JSONResponse({"ok": True, "message": INQUIRY_SUCCESS_MESSAGE}, status_code=201)
    inquiry_id = await run_in_threadpool(save_inquiry, fields)
    return JSONResponse(
        {"ok": True, "id": inquiry_id, "message": INQUIRY_SUCCESS_MESSAGE},
        status_code=201,
    )


@app.post("/api/oral/generate")
async def oral_generate(request: Request) -> dict[str, Any]:
    owner = _owner_id(request)
    content_type = (request.headers.get("content-type") or "").lower()
    text = ""
    if "application/json" in content_type:
        try:
            body = OralJsonBody.model_validate(await request.json())
        except Exception as exc:
            raise HTTPException(status_code=422, detail="請提供 text 欄位") from exc
        text = body.text
        if len(text) > MAX_ORAL_TEXT_CHARS:
            raise HTTPException(status_code=413, detail="文字超過 20 萬字上限")
    else:
        form = await request.form()
        try:
            upload = form.get("file")
            raw_text = form.get("text")
            if isinstance(raw_text, str) and raw_text.strip():
                text = raw_text
                if len(text) > MAX_ORAL_TEXT_CHARS:
                    raise HTTPException(status_code=413, detail="文字超過 20 萬字上限")
            elif upload is not None and hasattr(upload, "read"):
                filename = (getattr(upload, "filename", None) or "").lower()
                data = await upload.read(MAX_UPLOAD_BYTES + 1)
                if len(data) > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="檔案超過 25MB 上限")
                if filename.endswith(".docx"):
                    text = await run_in_threadpool(extract_docx_text, data)
                elif filename.endswith(".txt"):
                    text = await run_in_threadpool(extract_txt_text, data)
                else:
                    raise HTTPException(status_code=400, detail="只接受 .docx 或 .txt")
            else:
                raise HTTPException(status_code=400, detail="請提供論文文字或上傳檔案")
        finally:
            close = getattr(form, "close", None)
            if callable(close):
                maybe_awaitable = close()
                if hasattr(maybe_awaitable, "__await__"):
                    await maybe_awaitable
    return await run_in_threadpool(generate_oral_questions, text, owner)


@app.api_route("/_member/{path:path}", methods=["GET", "HEAD"])
async def member_asset_proxy(request: Request, path: str) -> Response:
    return await proxy_to_member_service(request)


@app.api_route("/member", methods=["GET", "HEAD", "POST"])
async def member_root_proxy(request: Request) -> Response:
    return await proxy_to_member_service(request)


@app.api_route("/member/{path:path}", methods=["GET", "HEAD", "POST"])
async def member_page_proxy(request: Request, path: str) -> Response:
    return await proxy_to_member_service(request)


@app.post("/api/auth/register")
async def member_register_proxy(request: Request) -> Response:
    return await proxy_to_member_service(request)


@app.get("/api/auth/me")
async def member_me_proxy(request: Request) -> Response:
    return await proxy_to_member_service(request)


@app.api_route("/api/billing/newebpay/{path:path}", methods=["GET", "POST"])
async def member_newebpay_proxy(request: Request, path: str) -> Response:
    return await proxy_to_member_service(request)



def _formats_redirect(request: Request, url: str) -> RedirectResponse:
    query = request.url.query
    if query:
        url = f"{url}?{query}"
    return RedirectResponse(url=url, status_code=301)


@app.api_route("/formats", methods=["GET", "HEAD"])
def formats_redirect(request: Request) -> RedirectResponse:
    return _formats_redirect(request, "/formats/")


@app.api_route("/formats/", methods=["GET", "HEAD"])
def formats_index(request: Request) -> Response:
    return conditional_public_response(
        request, render_formats_index(), "text/html; charset=utf-8", _PUBLIC_HTML_CACHE
    )


@app.api_route("/formats/{slug}", methods=["GET", "HEAD"])
def format_page_redirect(request: Request, slug: str) -> RedirectResponse:
    if slug not in FORMAT_SLUGS:
        raise HTTPException(status_code=404, detail="找不到頁面")
    return _formats_redirect(request, f"/formats/{slug}/")


@app.api_route("/formats/{slug}/", methods=["GET", "HEAD"])
def format_page(request: Request, slug: str) -> Response:
    html = render_format_page(slug) if slug in FORMAT_SLUGS else None
    if html is None:
        raise HTTPException(status_code=404, detail="找不到頁面")
    return conditional_public_response(request, html, "text/html; charset=utf-8", _PUBLIC_HTML_CACHE)


@app.post("/api/events", status_code=202)
async def create_site_event(request: Request) -> JSONResponse:
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" not in content_type:
        raise HTTPException(status_code=400, detail="請以 JSON 格式送出")
    raw = await read_limited_event_body(request)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="請求格式不正確") from None
    fields = validate_event(payload, request)
    check_event_rate(client_ip(request))
    await run_in_threadpool(save_event, fields)
    return JSONResponse({"ok": True}, status_code=202)


register_page_routes(app)
app.include_router(create_query_router())


if (WEB_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.api_route("/", methods=["GET", "HEAD"])
def spa_index(request: Request):
    return _spa_index_response(request)


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"])
def spa(request: Request, full_path: str):
    if full_path.startswith("api/") or full_path == "api" or full_path == "healthz":
        raise HTTPException(status_code=404, detail="找不到")
    if full_path.startswith("assets/"):
        raise HTTPException(status_code=404, detail="找不到")
    spa_pages = {"guide", "pricing", "oral"}
    route = full_path.rstrip("/")
    if route in spa_pages:
        return _spa_index_response(request, route)
    if not _frontend_ready():
        if full_path:
            raise HTTPException(status_code=404, detail="找不到頁面")
        return _frontend_unavailable_response()
    candidate = (WEB_DIST / full_path).resolve()
    web_root = WEB_DIST.resolve()
    if (
        full_path
        and candidate.exists()
        and candidate.is_file()
        and (web_root in candidate.parents or candidate == web_root)
    ):
        return FileResponse(candidate)
    raise HTTPException(status_code=404, detail="找不到頁面")


app.add_middleware(UploadGuardMiddleware)
