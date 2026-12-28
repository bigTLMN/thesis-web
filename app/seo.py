from __future__ import annotations

import hashlib
import json
import re
import struct
import zlib
from pathlib import Path

from fastapi import Request
from fastapi.responses import Response

from app.config import ROOT
from app.format_pages import sitemap_format_urls

SITE_ORIGIN = "https://thesis.tmfdesk.com"
SITEMAP_URL = f"{SITE_ORIGIN}/sitemap.xml"

ROBOTS_TXT = (
    "User-agent: *\n"
    "Allow: /\n"
    f"Sitemap: {SITEMAP_URL}\n"
    f"Sitemap: {SITE_ORIGIN}/sitemap-ndltd-index.xml\n"
)

def _sitemap_url_block(loc: str, changefreq: str, priority: str) -> str:
    return (
        "  <url>\n"
        f"    <loc>{loc}</loc>\n"
        f"    <changefreq>{changefreq}</changefreq>\n"
        f"    <priority>{priority}</priority>\n"
        "  </url>\n"
    )


SITEMAP_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    + _sitemap_url_block(f"{SITE_ORIGIN}/", "weekly", "1.0")
    + _sitemap_url_block(f"{SITE_ORIGIN}/guide", "weekly", "0.8")
    + _sitemap_url_block(f"{SITE_ORIGIN}/pricing", "weekly", "0.8")
    + _sitemap_url_block(f"{SITE_ORIGIN}/oral", "weekly", "0.7")
    + _sitemap_url_block(f"{SITE_ORIGIN}/schools/", "weekly", "0.8")
    + _sitemap_url_block(f"{SITE_ORIGIN}/topics/", "weekly", "0.8")
    + "".join(
        _sitemap_url_block(url, "weekly", "0.7" if url.endswith("/formats/") else "0.8")
        for url in sitemap_format_urls()
    )
    + "</urlset>\n"
)


SITEMAP_URLSET_TAG = "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset"


def weak_etag(body: bytes) -> str:
    digest = hashlib.sha256(body).hexdigest()
    return f'W/"{digest[:16]}"'


def _etag_opaque(entity_tag: str) -> str:
    token = entity_tag[2:] if entity_tag.startswith("W/") else entity_tag
    return token[1:-1]


_IF_NONE_MATCH_TAG_RE = re.compile(r'(?:W/)?"[\x21\x23-\x7e\x80-\xff]*"')


def _if_none_match_entity_tags(header: str) -> list[str] | None:
    tags: list[str] = []
    pos = 0
    length = len(header)
    while True:
        while pos < length and header[pos] in " \t":
            pos += 1
        if pos >= length:
            break
        if header[pos] == ",":
            pos += 1
            continue
        match = _IF_NONE_MATCH_TAG_RE.match(header, pos)
        if match is None:
            return None
        tags.append(match.group(0))
        pos = match.end()
        while pos < length and header[pos] in " \t":
            pos += 1
        if pos >= length:
            break
        if header[pos] != ",":
            return None
        pos += 1
    if not tags:
        return None
    return tags


def _if_none_match_matches(header_values: list[str], current_etag: str) -> bool:
    if not header_values:
        return False
    combined = ", ".join(header_values)
    if combined.strip(" \t") == "*":
        return True
    tags = _if_none_match_entity_tags(combined)
    if tags is None:
        return False
    current = _etag_opaque(current_etag)
    for candidate in tags:
        if _etag_opaque(candidate) == current:
            return True
    return False


def _request_if_none_match_matches(request: Request, etag: str) -> bool:
    return _if_none_match_matches(request.headers.getlist("if-none-match"), etag)


def conditional_public_response(
    request: Request,
    content: bytes | str,
    media_type: str,
    cache_control: str,
    status_code: int = 200,
) -> Response:
    body = content.encode("utf-8") if isinstance(content, str) else content
    etag = weak_etag(body)
    headers: dict[str, str] = {}
    if status_code == 200:
        headers["ETag"] = etag
        headers["Cache-Control"] = cache_control
        if request.method in {"GET", "HEAD"} and _request_if_none_match_matches(
            request, etag
        ):
            return Response(content=b"", status_code=304, media_type=media_type, headers=headers)
    payload = b"" if request.method == "HEAD" else body
    response = Response(content=payload, status_code=status_code, media_type=media_type, headers=headers)
    if request.method == "HEAD":
        response.headers["Content-Length"] = str(len(body))
    return response


def sitemap_xml_bytes() -> bytes:
    payload = SITEMAP_XML.encode("utf-8")
    from xml.etree import ElementTree

    try:
        root = ElementTree.fromstring(payload)
    except (ElementTree.ParseError, ValueError, LookupError) as exc:
        raise ValueError("sitemap.xml is invalid") from exc
    if root.tag != SITEMAP_URLSET_TAG:
        raise ValueError("sitemap.xml root must be a Sitemap urlset")
    return payload

OG_WIDTH = 1200
OG_HEIGHT = 630
OG_IMAGE_FILE = ROOT / "app" / "assets" / "og-image.png"


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def build_png(width: int, height: int, rgb_rows: bytes) -> bytes:
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        start = y * stride
        raw.extend(rgb_rows[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            _png_chunk(b"IHDR", ihdr),
            _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9)),
            _png_chunk(b"IEND", b""),
        ]
    )


def _fill_rect(buf: bytearray, width: int, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> None:
    pixel = bytes(color)
    x0 = max(0, x0)
    y0 = max(0, y0)
    x1 = min(width, x1)
    span = max(0, x1 - x0)
    if span == 0:
        return
    row_bytes = pixel * span
    height = len(buf) // (width * 3)
    for y in range(y0, min(height, y1)):
        start = (y * width + x0) * 3
        buf[start : start + span * 3] = row_bytes


def og_image_png() -> bytes:
    width, height = OG_WIDTH, OG_HEIGHT
    buf = bytearray(bytes((18, 42, 74)) * (width * height))
    _fill_rect(buf, width, 0, 0, 28, height, (212, 168, 75))
    _fill_rect(buf, width, 80, 80, width - 80, 86, (212, 168, 75))
    _fill_rect(buf, width, 80, height - 86, width - 80, height - 80, (212, 168, 75))
    _fill_rect(buf, width, 96, 220, 520, 410, (245, 241, 232))
    return build_png(width, height, bytes(buf))


def og_image_bytes() -> bytes:
    try:
        if OG_IMAGE_FILE.is_file():
            data = OG_IMAGE_FILE.read_bytes()
            if data.startswith(b"\x89PNG\r\n\x1a\n"):
                return data
    except OSError:
        pass
    return og_image_png()


def _favicon_png() -> bytes:
    size = 32
    buf = bytearray(bytes((18, 42, 74)) * (size * size))
    _fill_rect(buf, size, 6, 6, 26, 26, (245, 241, 232))
    _fill_rect(buf, size, 10, 10, 22, 22, (212, 168, 75))
    return build_png(size, size, bytes(buf))


def favicon_ico() -> bytes:
    png = _favicon_png()
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 32, 32, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


_ICON_BG = (18, 42, 74)
_ICON_CREAM = (245, 241, 232)
_ICON_GOLD = (212, 168, 75)
_ICON_PNG_CACHE: dict[int, bytes] = {}


def _icon_edge(size: int, thirtyseconds: int) -> int:
    return size * thirtyseconds // 32


def icon_png(size: int) -> bytes:
    cached = _ICON_PNG_CACHE.get(size)
    if cached is not None:
        return cached
    buf = bytearray(bytes(_ICON_BG) * (size * size))
    cream0 = _icon_edge(size, 6)
    cream1 = _icon_edge(size, 26)
    gold0 = _icon_edge(size, 10)
    gold1 = _icon_edge(size, 22)
    _fill_rect(buf, size, cream0, cream0, cream1, cream1, _ICON_CREAM)
    _fill_rect(buf, size, gold0, gold0, gold1, gold1, _ICON_GOLD)
    png = build_png(size, size, bytes(buf))
    _ICON_PNG_CACHE[size] = png
    return png


SITE_WEBMANIFEST = json.dumps(
    {
        "name": "論文格式健檢",
        "short_name": "論文格式健檢",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#122a4a",
        "theme_color": "#122a4a",
        "icons": [
            {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ],
    },
    ensure_ascii=False,
    separators=(",", ":"),
)
