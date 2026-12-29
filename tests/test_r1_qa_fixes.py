from __future__ import annotations

import re
from pathlib import Path

TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.S | re.I)
HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
RISING_NO_PAGE = ("心理韌性", "邊緣運算", "知識圖譜")


def test_homepage_serves_upload_ui_not_json(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "text/html" in home.headers.get("content-type", "")
    assert "前端尚未建置" not in home.text
    assert 'id="root"' in home.text
    assert 'id="upload"' in home.text
    assert 'name="viewport"' in home.text


def test_spa_deep_links_serve_app_shell(client):
    for path in ("/guide", "/pricing", "/oral", "/guide/", "/pricing/", "/oral/"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert 'id="root"' in resp.text, path
        assert "找不到頁面" not in resp.text, path


def test_missing_frontend_returns_readable_503_html(client, monkeypatch, tmp_path):
    missing = tmp_path / "missing-web-dist"
    missing.mkdir()
    monkeypatch.setattr("app.main.WEB_DIST", missing)

    health = client.get("/healthz")
    assert health.status_code == 503
    payload = health.json()
    assert payload.get("status") != "ok"
    assert "前端" in str(payload)

    for path in ("/", "/guide", "/pricing", "/oral"):
        resp = client.get(path, headers={"accept": "text/html"})
        assert resp.status_code == 503, path
        assert "text/html" in resp.headers.get("content-type", ""), path
        assert 'name="viewport"' in resp.text, path
        assert "前端尚未建置" in resp.text or "暫時無法使用" in resp.text, path
        assert '{"detail"' not in resp.text, path
        assert 'href="/schools/"' in resp.text or 'href="/topics/"' in resp.text, path
        assert 'href="/about"' in resp.text or "關於本站" in resp.text, path


def test_rising_topics_without_pages_are_not_overview_links(client):
    html = client.get("/topics/").text
    tables = TABLE_RE.findall(html)
    assert tables
    rising = tables[0]
    for name in RISING_NO_PAGE:
        assert name in rising
        assert not re.search(
            rf'<a\b[^>]*href=["\'](?:https://thesis\.tmfdesk\.com)?/topics/?["\'][^>]*>\s*{name}\s*</a>',
            rising,
        ), name
        assert "尚無專頁" in rising
    lang = re.search(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>\s*語言模型\s*</a>', rising)
    assert lang, "語言模型應連到專頁"
    assert "yu-yan-mo-xing" in lang.group(1)


def test_topics_intro_jumps_to_trend_filter(client):
    html = client.get("/topics/").text
    assert 'id="topic-filter-bar"' in html
    assert "跳至趨勢篩選" in html
    assert re.search(r'href=["\'](?:/topics/)?#topic-filter-bar["\']', html)
    assert not re.search(
        r'研究趨勢分析頁</a>',
        html,
    )
    footer_trend = re.findall(
        r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>\s*研究趨勢分析\s*</a>',
        html,
    )
    assert footer_trend
    for href in footer_trend:
        assert href.rstrip("/").endswith("#topic-filter-bar") or href == "#topic-filter-bar"


def test_topic_detail_footer_trend_link_targets_filter(client):
    html = client.get("/topics/yu-yan-mo-xing.html").text
    footer_trend = re.findall(
        r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>\s*研究趨勢分析\s*</a>',
        html,
    )
    assert footer_trend
    for href in footer_trend:
        assert "#topic-filter-bar" in href


def test_ranking_note_uses_readable_thresholds(client):
    overview = client.get("/topics/").text
    assert "c112" not in overview
    assert "total >=" not in overview
    assert "僅納入 112 學年至少 20 篇、三學年合計至少 50 篇的主題" in overview

    detail = client.get("/topics/yu-yan-mo-xing.html").text
    assert "c112" not in detail
    assert "112 學年至少 20 篇" in detail
    assert "三學年合計至少 50 篇" in detail


def test_school_search_matches_ntu_alias_and_zero_hint(client):
    html = client.get("/schools/").text
    assert 'id="school-filter"' in html
    assert "國立臺灣大學" in html
    script = html[html.find("p2-schools-js") :]
    assert "臺大" in script or "台大" in script
    assert "國立臺灣大學" in script
    assert "完整校名" in script


def test_collapse_buttons_use_traditional_chinese_labels(client):
    topics = client.get("/topics/").text
    schools = client.get("/schools/").text
    assert "收合回 Top 20" not in topics
    assert "收合回 Top 20" not in schools
    assert "只顯示前 20 個主題" in topics
    assert "只顯示論文數前 20 所" in schools


def test_topics_index_static_rising_links_are_not_overview():
    from app.ndltd.pages import rewrite_html

    raw = Path(__file__).resolve().parent.parent / "seo_pages" / "topics" / "index.html"
    html = rewrite_html(raw.read_text(encoding="utf-8"), "topics")
    tables = TABLE_RE.findall(html)
    rising = tables[0]
    for name in RISING_NO_PAGE:
        assert not re.search(
            rf'<a\b[^>]*href=["\'](?:https://thesis\.tmfdesk\.com)?/topics/?["\'][^>]*>\s*{name}\s*</a>',
            rising,
        ), name
