from __future__ import annotations

import os
import posixpath
from urllib.parse import unquote

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response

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

    response = Response(content=upstream_resp.content, status_code=upstream_resp.status_code)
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
