from __future__ import annotations

import json
import struct

ICON_CASES = (
    ("/apple-touch-icon.png", 180, 180),
    ("/apple-touch-icon-precomposed.png", 180, 180),
    ("/icon-192.png", 192, 192),
    ("/icon-512.png", 512, 512),
    ("/icon-32.png", 32, 32),
)


def _png_ihdr(content: bytes) -> tuple[int, int, int, int]:
    assert content[:8] == b"\x89PNG\r\n\x1a\n"
    assert content[12:16] == b"IHDR"
    width, height, bit_depth, color_type = struct.unpack(">IIBB", content[16:26])
    return width, height, bit_depth, color_type


def test_icon_urls_return_png_with_expected_dimensions(client):
    for path, expected_width, expected_height in ICON_CASES:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith("image/png"), path
        width, height, _bit_depth, _color_type = _png_ihdr(response.content)
        assert (width, height) == (expected_width, expected_height), path


def test_apple_touch_icon_is_opaque_rgb(client):
    response = client.get("/apple-touch-icon.png")
    assert response.status_code == 200
    _width, _height, bit_depth, color_type = _png_ihdr(response.content)
    assert bit_depth == 8
    assert color_type == 2


def test_site_webmanifest_json(client):
    response = client.get("/site.webmanifest")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/manifest+json")
    payload = json.loads(response.content)
    assert payload["name"] == "論文格式健檢"
    assert payload["short_name"] == "論文格式健檢"
    assert payload["start_url"] == "/"
    assert payload["display"] == "standalone"
    assert payload["background_color"] == "#122a4a"
    assert payload["theme_color"] == "#122a4a"
    assert payload["icons"] == [
        {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
    ]


def test_homepage_html_includes_apple_touch_icon_and_manifest(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    assert 'rel="apple-touch-icon"' in html
    assert 'href="/apple-touch-icon.png"' in html
    assert 'rel="manifest"' in html
    assert 'href="/site.webmanifest"' in html


def test_csp_allows_manifest_src_self(client):
    response = client.get("/")
    csp = response.headers.get("content-security-policy", "")
    assert "manifest-src 'self'" in csp
