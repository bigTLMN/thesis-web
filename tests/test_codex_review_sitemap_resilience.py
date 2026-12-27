from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

import pytest

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
ORIGIN = "https://thesis.tmfdesk.com"
XML_TYPE_PREFIX = "application/xml"

SCHOOLS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://thesis.tmfdesk.com/schools/</loc></url>
  <url><loc>https://thesis.tmfdesk.com/schools/s-0ae53f54ab/</loc></url>
</urlset>
"""

TOPICS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://thesis.tmfdesk.com/topics/index.html</loc></url>
  <url><loc>https://thesis.tmfdesk.com/topics/yu-yan-mo-xing.html</loc></url>
  <url><loc>https://thesis.tmfdesk.com/topics/sheng-cheng-shi.html</loc></url>
</urlset>
"""

INDEX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://thesis.tmfdesk.com/sitemap-schools.xml</loc></sitemap>
  <sitemap><loc>https://thesis.tmfdesk.com/sitemap-topics.xml</loc></sitemap>
</sitemapindex>
"""

UPDATED_SCHOOLS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://thesis.tmfdesk.com/schools/</loc></url>
  <url><loc>https://thesis.tmfdesk.com/schools/s-updated-cache/</loc></url>
</urlset>
"""


def _clear_sitemap_cache() -> None:
    from app.ndltd import pages as ndltd_pages

    clearer = getattr(ndltd_pages, "clear_sitemap_cache", None)
    if callable(clearer):
        clearer()


@pytest.fixture()
def sitemap_pages(tmp_path, monkeypatch):
    pages = tmp_path / "seo_pages"
    pages.mkdir()
    (pages / "sitemap-schools.xml").write_text(SCHOOLS_XML, encoding="utf-8")
    (pages / "sitemap-topics.xml").write_text(TOPICS_XML, encoding="utf-8")
    (pages / "sitemap-ndltd-index.xml").write_text(INDEX_XML, encoding="utf-8")
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(pages))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    _clear_sitemap_cache()
    yield pages
    _clear_sitemap_cache()


def _assert_xml_response(resp, *, status: int = 200) -> ElementTree.Element:
    assert resp.status_code == status, resp.text
    content_type = (resp.headers.get("content-type") or "").lower()
    assert content_type.startswith(XML_TYPE_PREFIX)
    return ElementTree.fromstring(resp.content)


def _locs(root: ElementTree.Element, tag: str) -> list[str]:
    return [node.text or "" for node in root.findall(f"sm:{tag}/sm:loc", NS)]


def test_sitemap_xml_always_returns_valid_xml(client):
    resp = client.get("/sitemap.xml")
    root = _assert_xml_response(resp)
    assert f"{ORIGIN}/" in _locs(root, "url")
    head = client.head("/sitemap.xml")
    assert head.status_code == 200


def test_missing_pages_root_returns_fallback_xml(client, monkeypatch):
    _clear_sitemap_cache()
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(Path("/tmp/thesis-missing-sitemap-root-does-not-exist")))
    for path, expected_loc, container in (
        ("/sitemap-schools.xml", f"{ORIGIN}/", "urlset"),
        ("/sitemap-topics.xml", f"{ORIGIN}/", "urlset"),
        ("/sitemap-ndltd-index.xml", f"{ORIGIN}/sitemap.xml", "sitemapindex"),
    ):
        resp = client.get(path)
        root = _assert_xml_response(resp)
        assert root.tag.endswith(container)
        locs = _locs(root, "url" if container == "urlset" else "sitemap")
        assert expected_loc in locs


def test_missing_sitemap_file_returns_fallback_xml(client, sitemap_pages):
    (sitemap_pages / "sitemap-schools.xml").unlink()
    resp = client.get("/sitemap-schools.xml")
    root = _assert_xml_response(resp)
    assert f"{ORIGIN}/" in _locs(root, "url")


def test_oserror_while_reading_sitemap_returns_fallback(client, sitemap_pages, monkeypatch):
    original = Path.read_text

    def boom(self, *args, **kwargs):
        if self.name == "sitemap-schools.xml":
            raise OSError("disk error")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", boom)
    resp = client.get("/sitemap-schools.xml")
    root = _assert_xml_response(resp)
    assert f"{ORIGIN}/" in _locs(root, "url")


def test_malformed_sitemap_xml_returns_fallback(client, sitemap_pages):
    (sitemap_pages / "sitemap-schools.xml").write_text("<urlset><url>", encoding="utf-8")
    resp = client.get("/sitemap-schools.xml")
    root = _assert_xml_response(resp)
    assert f"{ORIGIN}/" in _locs(root, "url")


UNKNOWN_ENCODING_SCHOOLS_XML = """<?xml version="1.0" encoding="unknown-enc"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://thesis.tmfdesk.com/schools/</loc></url>
</urlset>
"""


def test_unknown_xml_encoding_returns_fallback_without_cache(client, sitemap_pages):
    _clear_sitemap_cache()
    (sitemap_pages / "sitemap-schools.xml").write_text(UNKNOWN_ENCODING_SCHOOLS_XML, encoding="utf-8")
    resp = client.get("/sitemap-schools.xml")
    root = _assert_xml_response(resp)
    assert f"{ORIGIN}/" in _locs(root, "url")
    assert b"unknown-enc" not in resp.content


def test_unknown_xml_encoding_preserves_last_known_good_cache(client, sitemap_pages):
    first = client.get("/sitemap-schools.xml")
    first_root = _assert_xml_response(first)
    assert "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/" in _locs(first_root, "url")

    (sitemap_pages / "sitemap-schools.xml").write_text(UNKNOWN_ENCODING_SCHOOLS_XML, encoding="utf-8")
    second = client.get("/sitemap-schools.xml")
    second_root = _assert_xml_response(second)
    assert "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/" in _locs(second_root, "url")
    assert b"unknown-enc" not in second.content


def test_last_known_good_cache_used_when_file_becomes_unavailable(client, sitemap_pages):
    first = client.get("/sitemap-schools.xml")
    first_root = _assert_xml_response(first)
    assert "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/" in _locs(first_root, "url")

    (sitemap_pages / "sitemap-schools.xml").unlink()
    second = client.get("/sitemap-schools.xml")
    second_root = _assert_xml_response(second)
    assert "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/" in _locs(second_root, "url")

    (sitemap_pages / "sitemap-schools.xml").write_text("<not-xml", encoding="utf-8")
    third = client.get("/sitemap-schools.xml")
    third_root = _assert_xml_response(third)
    assert "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/" in _locs(third_root, "url")


def test_cache_recovers_when_valid_sitemap_returns(client, sitemap_pages):
    first = client.get("/sitemap-schools.xml")
    _assert_xml_response(first)

    (sitemap_pages / "sitemap-schools.xml").write_text("<broken", encoding="utf-8")
    cached = client.get("/sitemap-schools.xml")
    cached_root = _assert_xml_response(cached)
    assert "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/" in _locs(cached_root, "url")

    (sitemap_pages / "sitemap-schools.xml").write_text(UPDATED_SCHOOLS_XML, encoding="utf-8")
    recovered = client.get("/sitemap-schools.xml")
    recovered_root = _assert_xml_response(recovered)
    locs = _locs(recovered_root, "url")
    assert "https://thesis.tmfdesk.com/schools/s-updated-cache/" in locs
    assert "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/" not in locs


def test_topics_sitemap_keeps_canonical_and_filters_redirects(client, sitemap_pages):
    resp = client.get("/sitemap-topics.xml")
    root = _assert_xml_response(resp)
    locs = _locs(root, "url")
    assert f"{ORIGIN}/topics/" in locs
    assert f"{ORIGIN}/topics/index.html" not in locs
    assert f"{ORIGIN}/topics/yu-yan-mo-xing.html" in locs
    assert f"{ORIGIN}/topics/sheng-cheng-shi.html" not in locs


def test_fallback_does_not_overwrite_valid_cache(client, sitemap_pages):
    first = client.get("/sitemap-ndltd-index.xml")
    first_root = _assert_xml_response(first)
    assert f"{ORIGIN}/sitemap-schools.xml" in _locs(first_root, "sitemap")

    (sitemap_pages / "sitemap-ndltd-index.xml").unlink()
    second = client.get("/sitemap-ndltd-index.xml")
    second_root = _assert_xml_response(second)
    locs = _locs(second_root, "sitemap")
    assert f"{ORIGIN}/sitemap-schools.xml" in locs
    assert f"{ORIGIN}/sitemap-topics.xml" in locs


WELL_FORMED_HTML = "<html><body>error</body></html>"
WELL_FORMED_NON_SITEMAP = "<root/>"
UNNAMESPACED_URLSET = """<?xml version="1.0" encoding="UTF-8"?>
<urlset>
  <url><loc>https://thesis.tmfdesk.com/schools/</loc></url>
</urlset>
"""


@pytest.mark.parametrize(
    "filename,path,bad_xml,container,cached_loc",
    [
        (
            "sitemap-schools.xml",
            "/sitemap-schools.xml",
            WELL_FORMED_HTML,
            "urlset",
            "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/",
        ),
        (
            "sitemap-topics.xml",
            "/sitemap-topics.xml",
            WELL_FORMED_NON_SITEMAP,
            "urlset",
            "https://thesis.tmfdesk.com/topics/yu-yan-mo-xing.html",
        ),
        (
            "sitemap-ndltd-index.xml",
            "/sitemap-ndltd-index.xml",
            WELL_FORMED_HTML,
            "sitemapindex",
            f"{ORIGIN}/sitemap-schools.xml",
        ),
        (
            "sitemap-schools.xml",
            "/sitemap-schools.xml",
            UNNAMESPACED_URLSET,
            "urlset",
            "https://thesis.tmfdesk.com/schools/s-0ae53f54ab/",
        ),
    ],
)
def test_well_formed_non_sitemap_xml_preserves_last_known_good(
    client, sitemap_pages, filename, path, bad_xml, container, cached_loc
):
    first = client.get(path)
    first_root = _assert_xml_response(first)
    tag = "url" if container == "urlset" else "sitemap"
    assert cached_loc in _locs(first_root, tag)

    (sitemap_pages / filename).write_text(bad_xml, encoding="utf-8")
    second = client.get(path)
    second_root = _assert_xml_response(second)
    assert second_root.tag == f"{{http://www.sitemaps.org/schemas/sitemap/0.9}}{container}"
    assert cached_loc in _locs(second_root, tag)
    assert b"<html>" not in second.content
    assert b"<root" not in second.content


@pytest.mark.parametrize(
    "filename,path,bad_xml,container,expected_loc",
    [
        ("sitemap-schools.xml", "/sitemap-schools.xml", WELL_FORMED_HTML, "urlset", f"{ORIGIN}/"),
        ("sitemap-topics.xml", "/sitemap-topics.xml", WELL_FORMED_NON_SITEMAP, "urlset", f"{ORIGIN}/"),
        (
            "sitemap-ndltd-index.xml",
            "/sitemap-ndltd-index.xml",
            WELL_FORMED_HTML,
            "sitemapindex",
            f"{ORIGIN}/sitemap.xml",
        ),
    ],
)
def test_well_formed_non_sitemap_xml_without_cache_returns_fallback(
    client, sitemap_pages, filename, path, bad_xml, container, expected_loc
):
    _clear_sitemap_cache()
    (sitemap_pages / filename).write_text(bad_xml, encoding="utf-8")
    resp = client.get(path)
    root = _assert_xml_response(resp)
    assert root.tag == f"{{http://www.sitemaps.org/schemas/sitemap/0.9}}{container}"
    tag = "url" if container == "urlset" else "sitemap"
    assert expected_loc in _locs(root, tag)
    assert b"<html>" not in resp.content
    assert b"<root" not in resp.content


def test_root_sitemap_xml_requires_urlset_namespace():
    from app.seo import sitemap_xml_bytes

    root = ElementTree.fromstring(sitemap_xml_bytes())
    assert root.tag == "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset"
