from __future__ import annotations

import re
import struct
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO_PAGES = ROOT / "seo_pages"
OG_IMAGE_FILE = ROOT / "app" / "assets" / "og-image.png"
OG_IMAGE_URL = "https://thesis.tmfdesk.com/og-image.png?v=2"
UNVERSIONED_OG_IMAGE_URL = "https://thesis.tmfdesk.com/og-image.png"
NTU_SID = "s-0ae53f54ab"
NTU_DID = "d-ae7e4d640e"
TOPIC_SLUG = "yu-yan-mo-xing"
SCHOOL_INDEX_HREF_RE = re.compile(r"""href=["'][^"']*?/schools/s-[0-9a-f]+(?:/d-[0-9a-f]+)?/index\.html["']""", re.I)


@pytest.fixture()
def repo_seo_pages(monkeypatch):
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    return REPO_PAGES


def _png_size(content: bytes) -> tuple[int, int]:
    assert content[:8] == b"\x89PNG\r\n\x1a\n"
    assert content[12:16] == b"IHDR"
    width, height = struct.unpack(">II", content[16:24])
    return width, height


def test_og_image_is_committed_1200x630_png(client):
    committed = OG_IMAGE_FILE.read_bytes()
    assert OG_IMAGE_FILE.is_file()
    assert len(committed) < 300 * 1024
    assert _png_size(committed) == (1200, 630)

    response = client.get("/og-image.png")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/png")
    assert response.content == committed
    assert _png_size(response.content) == (1200, 630)
    assert len(response.content) > 8000

    versioned = client.get("/og-image.png?v=2")
    assert versioned.status_code == 200
    assert versioned.content == committed


def test_topics_canonical_and_sitemap_use_directory_url(client, repo_seo_pages):
    index = client.get("/topics/")
    assert index.status_code == 200
    assert "topics/index.html" not in index.text
    assert 'rel="canonical" href="https://thesis.tmfdesk.com/topics/"' in index.text
    assert 'property="og:url" content="https://thesis.tmfdesk.com/topics/"' in index.text

    sitemap = client.get("/sitemap-topics.xml")
    assert sitemap.status_code == 200
    assert "topics/index.html" not in sitemap.text
    assert "https://thesis.tmfdesk.com/topics/" in sitemap.text

    topic = client.get(f"/topics/{TOPIC_SLUG}.html")
    assert topic.status_code == 200
    assert "topics/index.html" not in topic.text
    assert "https://thesis.tmfdesk.com/topics/" in topic.text
    assert f'property="og:image" content="{OG_IMAGE_URL}"' in topic.text
    assert f'name="twitter:image" content="{OG_IMAGE_URL}"' in topic.text
    assert f'content="{UNVERSIONED_OG_IMAGE_URL}"' not in topic.text


def test_schools_share_tags_and_directory_hrefs(client, repo_seo_pages):
    overview = client.get("/schools/")
    assert overview.status_code == 200
    html = overview.text
    assert f'property="og:image" content="{OG_IMAGE_URL}"' in html
    assert 'property="og:image:width" content="1200"' in html
    assert 'property="og:image:height" content="630"' in html
    assert f'name="twitter:image" content="{OG_IMAGE_URL}"' in html
    assert f'content="{UNVERSIONED_OG_IMAGE_URL}"' not in html
    assert 'name="twitter:card" content="summary_large_image"' in html
    assert 'rel="apple-touch-icon"' in html
    assert 'href="/apple-touch-icon.png"' in html
    assert 'rel="icon" href="/favicon.ico"' in html
    assert 'rel="manifest" href="/site.webmanifest"' in html
    assert SCHOOL_INDEX_HREF_RE.search(html) is None
    assert f'href="/schools/{NTU_SID}/"' in html

    school = client.get(f"/schools/{NTU_SID}/")
    assert school.status_code == 200
    assert f'property="og:image" content="{OG_IMAGE_URL}"' in school.text
    assert f'name="twitter:image" content="{OG_IMAGE_URL}"' in school.text
    assert f'content="{UNVERSIONED_OG_IMAGE_URL}"' not in school.text
    assert 'name="twitter:card" content="summary_large_image"' in school.text
    assert f"/schools/{NTU_SID}/{NTU_DID}/index.html" not in school.text

    dept = client.get(f"/schools/{NTU_SID}/{NTU_DID}/")
    assert dept.status_code == 200
    assert f'property="og:image" content="{OG_IMAGE_URL}"' in dept.text
    assert f'name="twitter:image" content="{OG_IMAGE_URL}"' in dept.text
    assert f'content="{UNVERSIONED_OG_IMAGE_URL}"' not in dept.text
    assert 'rel="apple-touch-icon"' in dept.text


def test_school_index_html_urls_redirect_to_directory(client, repo_seo_pages):
    school = client.get(f"/schools/{NTU_SID}/index.html", follow_redirects=False)
    assert school.status_code == 301
    assert school.headers["location"].endswith(f"/schools/{NTU_SID}/")

    dept = client.get(f"/schools/{NTU_SID}/{NTU_DID}/index.html", follow_redirects=False)
    assert dept.status_code == 301
    assert dept.headers["location"].endswith(f"/schools/{NTU_SID}/{NTU_DID}/")

    missing_school = client.get("/schools/s-ffffffffffff/index.html", follow_redirects=False)
    assert missing_school.status_code == 404

    missing_dept = client.get(f"/schools/{NTU_SID}/d-ffffffffffffffff/index.html", follow_redirects=False)
    assert missing_dept.status_code == 404


def test_ndltd_rewrite_versions_existing_share_image_urls():
    from app.ndltd.pages import rewrite_html

    html = (
        "<html><head>"
        f'<meta property="og:image" content="{UNVERSIONED_OG_IMAGE_URL}">'
        f'<meta name="twitter:image" content="{UNVERSIONED_OG_IMAGE_URL}">'
        "</head><body></body></html>"
    )
    rewritten = rewrite_html(html, "overview")
    assert f'property="og:image" content="{OG_IMAGE_URL}"' in rewritten
    assert f'name="twitter:image" content="{OG_IMAGE_URL}"' in rewritten
    assert f'content="{UNVERSIONED_OG_IMAGE_URL}"' not in rewritten

    already = rewrite_html(rewritten, "overview")
    assert already.count(OG_IMAGE_URL) == rewritten.count(OG_IMAGE_URL)
    assert f"{OG_IMAGE_URL}?v=2" not in already


def test_spa_routes_have_own_title_and_canonical(client):
    cases = {
        "/guide": ("使用說明｜論文格式健檢", "https://thesis.tmfdesk.com/guide"),
        "/pricing": ("價格與訂單｜論文格式健檢", "https://thesis.tmfdesk.com/pricing"),
        "/oral": ("口試練習｜論文格式健檢", "https://thesis.tmfdesk.com/oral"),
    }
    home = client.get("/")
    assert home.status_code == 200
    assert "<title>台灣碩博士論文格式檢查｜免費核對字體、邊界與行距｜論文格式健檢</title>" in home.text
    assert 'rel="canonical" href="https://thesis.tmfdesk.com/"' in home.text
    assert f'property="og:image" content="{OG_IMAGE_URL}"' in home.text
    assert f'name="twitter:image" content="{OG_IMAGE_URL}"' in home.text
    assert f'content="{UNVERSIONED_OG_IMAGE_URL}"' not in home.text

    for path, (title, canonical) in cases.items():
        response = client.get(path)
        assert response.status_code == 200, path
        assert f"<title>{title}</title>" in response.text, path
        assert f'rel="canonical" href="{canonical}"' in response.text, path
        assert 'name="description"' in response.text, path
        assert "<title>台灣碩博士論文格式檢查｜免費核對字體、邊界與行距｜論文格式健檢</title>" not in response.text, path
        assert 'rel="canonical" href="https://thesis.tmfdesk.com/"' not in response.text, path
        assert 'id="root"' in response.text, path
        assert f'property="og:image" content="{OG_IMAGE_URL}"' in response.text, path
        assert f'name="twitter:image" content="{OG_IMAGE_URL}"' in response.text, path
        assert f'content="{UNVERSIONED_OG_IMAGE_URL}"' not in response.text, path
