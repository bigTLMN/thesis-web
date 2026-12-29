from __future__ import annotations

import os
import posixpath
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import unquote

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from app.seo import conditional_public_response

FORWARD_REQUEST_HEADERS = (
    "Cookie",
    "Origin",
    "Content-Type",
    "X-TMF-CSRF",
    "X-CSRF-Token",
    "Accept",
    "Accept-Language",
    "X-Requested-With",
    "User-Agent",
    "Referer",
)
FORWARD_RESPONSE_HEADERS = ("Content-Type", "Location", "X-Robots-Tag", "Vary")
MEMBER_UNAVAILABLE = "會員服務暫時無法連線，請稍後再試"
INVALID_PATH_DETAIL = "無效的路徑"
MAX_PROXY_BODY_BYTES = 128 * 1024
BODY_TOO_LARGE_DETAIL = "請求內容過大"
ALLOWED_EXACT_PATHS = {"/member", "/api/billing/orders"}
ALLOWED_PREFIXES = ("/_member/", "/member/", "/api/auth/", "/api/billing/newebpay/")

# 只快取本站實際嵌入的兩個公開靜態資源；其餘 /_member/ 路徑一律維持直通。
STATIC_MEMBER_ASSETS: dict[str, frozenset[str]] = {
    "/_member/member.js": frozenset({"application/javascript", "text/javascript", "application/x-javascript"}),
    "/_member/member.css": frozenset({"text/css"}),
}
STATIC_MEMBER_CACHE_CONTROL = "public, max-age=300, stale-while-revalidate=600"
STATIC_MEMBER_TTL_SECONDS = 300
STATIC_MEMBER_MAX_ENTRIES = 8
STATIC_MEMBER_MAX_ENTRY_BYTES = 256 * 1024
STATIC_MEMBER_MAX_TOTAL_BYTES = 1024 * 1024
_STATIC_QUERY_RE = re.compile(r"^(?:v=[A-Za-z0-9._-]{1,32})?$")
_UNCACHEABLE_DIRECTIVES = frozenset({"private", "no-store", "no-cache"})
_HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")
_MEMBER_TOUCH_CSS = (
    ".tmf-m-input,.tmf-m-btn,.tmf-m-toggle,.tmf-m-pill,"
    ".tmf-m-menu a,.tmf-m-menu button{min-height:44px}"
    ".tmf-m-toggle,.tmf-m-btn,.tmf-m-foot a,.tmf-m-check a,"
    ".tmf-m-menu a,.tmf-m-menu button{"
    "min-width:44px;min-height:44px;display:inline-flex;"
    "align-items:center;justify-content:center}"
    ".tmf-m-foot a,.tmf-m-check a{min-height:44px}"
)
_MEMBER_TOUCH_STYLE = f'<style id="r4-member-touch">{_MEMBER_TOUCH_CSS}</style>'
_MEMBER_TOUCH_CSS_MARK = b"r4-member-touch"
_HINT_BLOCK_RE = re.compile(
    r"<(?P<tag>p|div|aside|section|span)\b[^>]*(?:tmf-m-hint|tmf-m-demo-tag)[^>]*>.*?</(?P=tag)>",
    re.I | re.S,
)
_CREDENTIAL_HINT_RE = re.compile(
    r"(測試期間可使用[^<\n]{0,80}登入。?"
    r"|測試帳號[^<\n]{0,80}"
    r"|預設帳[號密][^<\n]{0,80}"
    r"|admin\s*/\s*admin)",
    re.I,
)


@dataclass(frozen=True)
class _StaticEntry:
    body: bytes
    content_type: str
    robots: str
    expires_at: float


_static_cache: OrderedDict[tuple[str, str, str, str, str], _StaticEntry] = OrderedDict()
_static_cache_lock = threading.Lock()


def clear_static_member_cache() -> None:
    with _static_cache_lock:
        _static_cache.clear()


def _static_cache_get(key: tuple[str, str, str, str, str]) -> _StaticEntry | None:
    now = time.monotonic()
    with _static_cache_lock:
        entry = _static_cache.get(key)
        if entry is None:
            return None
        if entry.expires_at <= now:
            del _static_cache[key]
            return None
        _static_cache.move_to_end(key)
        return entry


def _static_cache_put(key: tuple[str, str, str, str, str], entry: _StaticEntry) -> None:
    now = time.monotonic()
    with _static_cache_lock:
        for stale in [k for k, v in _static_cache.items() if v.expires_at <= now]:
            del _static_cache[stale]
        _static_cache[key] = entry
        _static_cache.move_to_end(key)
        total = sum(len(v.body) for v in _static_cache.values())
        while _static_cache and (
            len(_static_cache) > STATIC_MEMBER_MAX_ENTRIES or total > STATIC_MEMBER_MAX_TOTAL_BYTES
        ):
            _old_key, old = _static_cache.popitem(last=False)
            total -= len(old.body)


def _cache_directives(headers: httpx.Headers) -> dict[str, str]:
    directives: dict[str, str] = {}
    for value in headers.get_list("cache-control"):
        for part in value.split(","):
            name, _sep, arg = part.strip().partition("=")
            if name:
                directives[name.strip().lower()] = arg.strip().strip('"')
    return directives


def _static_ttl(directives: dict[str, str]) -> int:
    ttl = STATIC_MEMBER_TTL_SECONDS
    for name in ("s-maxage", "max-age"):
        if name in directives:
            try:
                ttl = min(ttl, int(directives[name]))
            except ValueError:
                return 0
    return ttl


def _cacheable_static_entry(path: str, upstream: httpx.Response) -> _StaticEntry | None:
    allowed_types = STATIC_MEMBER_ASSETS.get(path)
    if allowed_types is None or upstream.status_code != 200:
        return None
    headers = upstream.headers
    if headers.get_list("set-cookie") or "set-cookie2" in headers or "location" in headers:
        return None
    directives = _cache_directives(headers)
    if "public" not in directives or _UNCACHEABLE_DIRECTIVES & directives.keys():
        return None
    vary = {
        token.strip().lower()
        for value in headers.get_list("vary")
        for token in value.split(",")
        if token.strip()
    }
    if vary - {"accept-encoding"}:
        return None
    content_type = headers.get("content-type") or ""
    if content_type.split(";", 1)[0].strip().lower() not in allowed_types:
        return None
    body = _enhance_member_css(path, upstream.content)
    if not body or len(body) > STATIC_MEMBER_MAX_ENTRY_BYTES:
        return None
    ttl = _static_ttl(directives)
    if ttl <= 0:
        return None
    return _StaticEntry(
        body=body,
        content_type=content_type,
        robots=headers.get("x-robots-tag") or "noindex, nofollow",
        expires_at=time.monotonic() + ttl,
    )


def _is_static_member_request(request: Request, safe_path: str, upstream_path: str | None) -> bool:
    if upstream_path is not None or request.method not in {"GET", "HEAD"}:
        return False
    if safe_path not in STATIC_MEMBER_ASSETS or request.url.path != safe_path:
        return False
    if not _STATIC_QUERY_RE.fullmatch(request.url.query or ""):
        return False
    if "authorization" in request.headers or "range" in request.headers:
        return False
    if request.headers.get("content-length") not in (None, "", "0") or "transfer-encoding" in request.headers:
        return False
    return True


def _static_member_response(request: Request, entry: _StaticEntry) -> Response:
    response = conditional_public_response(
        request, entry.body, entry.content_type, STATIC_MEMBER_CACHE_CONTROL
    )
    response.headers["Content-Type"] = entry.content_type
    response.headers["X-Robots-Tag"] = entry.robots
    request.state.member_static_cached = True
    return response


async def _serve_static_member_asset(request: Request, safe_path: str) -> Response:
    key = (member_upstream_base(), member_site(), member_forwarded_host(), safe_path, request.url.query or "")
    entry = _static_cache_get(key)
    if entry is not None:
        return _static_member_response(request, entry)
    # 以匿名請求取得公開靜態資源，不轉送使用者的 Cookie、Authorization 或其他個人化標頭。
    headers = {"X-TMF-Site": member_site(), "X-Forwarded-Host": member_forwarded_host()}
    try:
        async with create_member_client() as client:
            upstream_resp = await client.request("GET", _build_upstream_url(request, safe_path), headers=headers)
    except httpx.HTTPError:
        return JSONResponse(
            {"detail": MEMBER_UNAVAILABLE},
            status_code=502,
            headers={"Cache-Control": "no-store"},
        )
    entry = _cacheable_static_entry(safe_path, upstream_resp)
    if entry is None:
        response = _passthrough_response(safe_path, upstream_resp)
        if "set-cookie" in response.headers:
            del response.headers["set-cookie"]
        if request.method == "HEAD":
            response.body = b""
        return response
    _static_cache_put(key, entry)
    return _static_member_response(request, entry)


def is_cached_static_member_response(request: Request, response: Response) -> bool:
    return (
        getattr(request.state, "member_static_cached", False) is True
        and request.method in {"GET", "HEAD"}
        and request.url.path in STATIC_MEMBER_ASSETS
        and response.status_code in {200, 304}
        and not _set_cookie_values(response)
    )


def member_upstream_base() -> str:
    return (os.environ.get("TMF_MEMBER_UPSTREAM") or "https://auth.tmfdesk.com").rstrip("/")


def member_site() -> str:
    return (os.environ.get("TMF_MEMBER_SITE") or "thesis").strip() or "thesis"


def member_forwarded_host() -> str:
    return (os.environ.get("TMF_MEMBER_FORWARDED_HOST") or "thesis.tmfdesk.com").strip() or "thesis.tmfdesk.com"


def create_member_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        follow_redirects=False,
        timeout=httpx.Timeout(15.0, connect=5.0),
    )


def _is_member_path(path: str) -> bool:
    return path == "/member" or path.startswith("/member/") or path.startswith("/_member")


def _is_allowed_upstream_path(path: str) -> bool:
    if path in ALLOWED_EXACT_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in ALLOWED_PREFIXES)


def _validate_upstream_path(request: Request, upstream_path: str | None) -> str | None:
    if upstream_path is not None:
        candidate = upstream_path
        raw_text = upstream_path
    else:
        candidate = request.url.path
        raw_bytes = request.scope.get("raw_path")
        raw_text = raw_bytes.decode("latin-1") if isinstance(raw_bytes, (bytes, bytearray)) else candidate

    if not candidate.startswith("/"):
        return None
    for text in (raw_text, candidate, unquote(raw_text)):
        lowered = text.lower()
        if (
            chr(0) in text
            or chr(92) in text
            or "?" in text
            or "#" in text
            or "%5c" in lowered
            or "%2f" in lowered
            or "%2e" in lowered
            or "%3f" in lowered
            or "%23" in lowered
        ):
            return None
        if any(seg in {".", ".."} for seg in text.split("/")):
            return None
    normalized = posixpath.normpath(candidate)
    if candidate.endswith("/") and not normalized.endswith("/"):
        normalized = normalized + "/"
    if not _is_allowed_upstream_path(normalized):
        return None
    return raw_text


def _build_upstream_url(request: Request, safe_path: str) -> str:
    url = f"{member_upstream_base()}{safe_path}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    return url


def _safe_ascii_header(value: str) -> str | None:
    if not value or chr(13) in value or chr(10) in value:
        return None
    try:
        value.encode("ascii")
    except UnicodeEncodeError:
        return None
    return value


def _upstream_request_headers(request: Request) -> dict[str, str]:
    headers: dict[str, str] = {}
    for name in FORWARD_REQUEST_HEADERS:
        if name.lower() == "cookie":
            cookies = [v for v in request.headers.getlist("cookie") if _safe_ascii_header(v)]
            if cookies:
                headers["Cookie"] = "; ".join(cookies)
            continue
        value = request.headers.get(name)
        if value and _safe_ascii_header(value):
            headers[name] = value
    cf_ip = _safe_ascii_header(request.headers.get("CF-Connecting-IP") or "")
    if cf_ip:
        headers["X-TMF-Client-IP"] = cf_ip
        existing_xff = _safe_ascii_header(request.headers.get("X-Forwarded-For") or "")
        headers["X-Forwarded-For"] = f"{existing_xff}, {cf_ip}" if existing_xff else cf_ip
    headers["X-TMF-Site"] = member_site()
    headers["X-Forwarded-Host"] = member_forwarded_host()
    return headers


def _set_cookie_values(headers: httpx.Headers | Response) -> list[str]:
    source = headers.headers if isinstance(headers, Response) else headers
    getter = getattr(source, "getlist", None) or getattr(source, "get_list", None)
    if callable(getter):
        return list(getter("set-cookie"))
    value = source.get("set-cookie")
    return [value] if value else []


def response_clears_tmf_member(response: Response) -> bool:
    for value in _set_cookie_values(response):
        lowered = value.lower()
        if not lowered.startswith("tmf_member="):
            continue
        pair = value.split(";", 1)[0]
        cookie_value = pair.split("=", 1)[1] if "=" in pair else ""
        if cookie_value in {"", '""'} or "max-age=0" in lowered:
            return True
    return False


async def proxy_to_member_service(request: Request, upstream_path: str | None = None) -> Response:
    safe_path = _validate_upstream_path(request, upstream_path)
    if safe_path is None:
        return JSONResponse(
            {"detail": INVALID_PATH_DETAIL},
            status_code=400,
            headers={"Cache-Control": "no-store"},
        )
    if _is_static_member_request(request, safe_path, upstream_path):
        return await _serve_static_member_asset(request, safe_path)
    url = _build_upstream_url(request, safe_path)
    headers = _upstream_request_headers(request)
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_PROXY_BODY_BYTES:
                return JSONResponse(
                    {"detail": BODY_TOO_LARGE_DETAIL},
                    status_code=413,
                    headers={"Cache-Control": "no-store"},
                )
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > MAX_PROXY_BODY_BYTES:
            return JSONResponse(
                {"detail": BODY_TOO_LARGE_DETAIL},
                status_code=413,
                headers={"Cache-Control": "no-store"},
            )
        chunks.append(chunk)
    raw_body = b"".join(chunks)
    body = raw_body if raw_body else None
    try:
        async with create_member_client() as client:
            upstream_resp = await client.request(
                request.method,
                url,
                headers=headers,
                content=body,
            )
    except httpx.HTTPError:
        return JSONResponse(
            {"detail": MEMBER_UNAVAILABLE},
            status_code=502,
            headers={"Cache-Control": "no-store"},
        )

    return _passthrough_response(safe_path, upstream_resp)


def _charset_from_content_type(content_type: str) -> str:
    for part in content_type.split(";")[1:]:
        name, _sep, value = part.strip().partition("=")
        if name.lower() == "charset" and value.strip():
            return value.strip().strip('"')
    return "utf-8"


def _looks_like_credential_hint(text: str) -> bool:
    lowered = text.lower()
    if "admin" in lowered and ("測試" in text or "登入" in text or "/" in text or "密碼" in text):
        return True
    return bool(_CREDENTIAL_HINT_RE.search(text))


def _enhance_member_css(path: str, body: bytes) -> bytes:
    if path != "/_member/member.css" or not body:
        return body
    if _MEMBER_TOUCH_CSS_MARK in body:
        return body
    extra = b"\n/* r4-member-touch */\n" + _MEMBER_TOUCH_CSS.encode("utf-8") + b"\n"
    return body + extra


def enhance_member_html(html: str) -> str:
    cleaned = sanitize_member_html(html)
    if 'id="r4-member-touch"' in cleaned or "id='r4-member-touch'" in cleaned:
        return cleaned
    if "</head>" in cleaned:
        return cleaned.replace("</head>", _MEMBER_TOUCH_STYLE + "</head>", 1)
    if "</HEAD>" in cleaned:
        return cleaned.replace("</HEAD>", _MEMBER_TOUCH_STYLE + "</HEAD>", 1)
    return _MEMBER_TOUCH_STYLE + cleaned


def sanitize_member_html(html: str) -> str:
    def drop_hint_block(match: re.Match[str]) -> str:
        block = match.group(0)
        inner = re.sub(r"<[^>]+>", "", block)
        if _looks_like_credential_hint(inner) or "admin" in inner.lower():
            return ""
        return block

    cleaned = _HINT_BLOCK_RE.sub(drop_hint_block, html)
    cleaned = _CREDENTIAL_HINT_RE.sub("", cleaned)
    return cleaned


def _maybe_sanitize_member_html(safe_path: str, upstream_resp: httpx.Response) -> bytes:
    body = upstream_resp.content
    if not body or not _is_member_path(safe_path):
        return body
    content_type = upstream_resp.headers.get("content-type") or ""
    media = content_type.split(";", 1)[0].strip().lower()
    if media not in _HTML_CONTENT_TYPES:
        return body
    charset = _charset_from_content_type(content_type)
    try:
        html = body.decode(charset)
    except (LookupError, UnicodeDecodeError):
        html = body.decode("utf-8", errors="replace")
        charset = "utf-8"
    cleaned = enhance_member_html(html)
    if cleaned == html:
        return body
    try:
        return cleaned.encode(charset)
    except LookupError:
        return cleaned.encode("utf-8")


def _passthrough_response(safe_path: str, upstream_resp: httpx.Response) -> Response:
    content = _maybe_sanitize_member_html(safe_path, upstream_resp)
    content_type = (upstream_resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if safe_path == "/_member/member.css" or content_type == "text/css":
        content = _enhance_member_css("/_member/member.css", content)
    response = Response(
        content=content,
        status_code=upstream_resp.status_code,
    )
    for name in FORWARD_RESPONSE_HEADERS:
        value = upstream_resp.headers.get(name)
        if value:
            response.headers[name] = value
    for cookie in upstream_resp.headers.get_list("set-cookie"):
        response.headers.append("set-cookie", cookie)
    response.headers["Cache-Control"] = "no-store"
    if _is_member_path(safe_path) and "x-robots-tag" not in upstream_resp.headers:
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def clear_tmf_member_cookie(response: Response) -> None:
    response.headers.append(
        "set-cookie",
        "tmf_member=; Path=/; Domain=.tmfdesk.com; Max-Age=0; HttpOnly; Secure; SameSite=Lax",
    )
