from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

from app.config import ROOT

SITE_ORIGIN = "https://thesis.tmfdesk.com"
SITEMAP_URL = f"{SITE_ORIGIN}/sitemap.xml"

ROBOTS_TXT = (
    "User-agent: *\n"
    "Allow: /\n"
    f"Sitemap: {SITEMAP_URL}\n"
    f"Sitemap: {SITE_ORIGIN}/sitemap-ndltd-index.xml\n"
)

SITEMAP_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    "  <url>\n"
    f"    <loc>{SITE_ORIGIN}/</loc>\n"
    "    <changefreq>weekly</changefreq>\n"
    "    <priority>1.0</priority>\n"
    "  </url>\n"
    "</urlset>\n"
)


SITEMAP_URLSET_TAG = "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset"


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
