from __future__ import annotations

import re
import socket
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO_PAGES = ROOT / "seo_pages"
TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.I | re.S)
TR_RE = re.compile(r"<tr\b[^>]*>.*?</tr>", re.I | re.S)
TD_RE = re.compile(r"<td\b([^>]*)>(.*?)</td>", re.I | re.S)
YEAR_LABELS = ("112 學年", "113 學年", "114 學年")


@pytest.fixture()
def repo_pages(monkeypatch):
    from app.ndltd import pages as ndltd_pages

    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()
    yield REPO_PAGES
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()


def _topics_html(client) -> str:
    response = client.get("/topics/")
    assert response.status_code == 200
    return response.text


def _plain(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


def _row_cells(row: str) -> list[tuple[str, str]]:
    cells = []
    for attrs, inner in TD_RE.findall(row):
        label_match = re.search(r'data-label="([^"]*)"', attrs)
        cells.append((label_match.group(1) if label_match else "", _plain(inner)))
    return cells


def _data_rows(table_html: str) -> list[str]:
    return [row for row in TR_RE.findall(table_html) if "<td" in row.lower()]


def test_topics_cards_use_clear_academic_year_labels(client, repo_pages):
    html = _topics_html(client)
    tables = TABLE_RE.findall(html)
    assert len(tables) >= 2
    for table in tables[:2]:
        for year_label in YEAR_LABELS:
            assert f'data-label="{year_label}"' in table
            assert f">{year_label}<" in table
        assert 'data-label="112"' not in table
        assert 'data-label="113"' not in table
        assert 'data-label="114"' not in table
        assert "<th>112</th>" not in table
        assert "<th>113</th>" not in table
        assert "<th>114</th>" not in table


def test_topics_rising_cards_keep_one_growth_figure_on_mobile(client, repo_pages):
    html = _topics_html(client)
    tables = TABLE_RE.findall(html)
    rising = tables[0]
    main = tables[1]
    assert 'data-label="占比成長率"' in rising
    assert 'data-label="占比成長率"' in main
    compact = html.replace(" ", "")
    assert "@media(max-width:640px)" in compact or "@media (max-width: 640px)" in html
    hide_score = (
        'td[data-label="上升分數"]' in html
        and ("display:none" in compact or "display: none" in html)
    )
    assert hide_score
    assert "topics-overview" in html
    rising_mobile_css = html[html.find("topics-overview") :]
    assert "上升分數" in rising_mobile_css
    assert "占比成長率" in html


def test_topics_card_numbers_stay_accurate(client, repo_pages):
    html = _topics_html(client)
    tables = TABLE_RE.findall(html)
    rising_rows = _data_rows(tables[0])
    main_rows = _data_rows(tables[1])
    language_model = next(row for row in rising_rows if "語言模型" in row)
    language_cells = dict(_row_cells(language_model))
    assert language_cells["112 學年"] == "195"
    assert language_cells["113 學年"] == "454"
    assert language_cells["114 學年"] == "757"
    assert language_cells["合計"] == "1,406"
    assert language_cells["占比成長率"] == "+277.9%"
    assert language_cells["上升分數"] == "277.9"

    resilience = next(row for row in rising_rows if "心理韌性" in row)
    resilience_cells = dict(_row_cells(resilience))
    assert resilience_cells["112 學年"] == "20"
    assert resilience_cells["113 學年"] == "48"
    assert resilience_cells["114 學年"] == "89"
    assert resilience_cells["合計"] == "157"
    assert resilience_cells["占比成長率"] == "+333.1%"
    assert resilience_cells["上升分數"] == "133.2"

    education = next(row for row in main_rows if ">教育<" in row or "教育" in row)
    education_cells = dict(_row_cells(education))
    assert education_cells["112 學年"] == "827"
    assert education_cells["113 學年"] == "972"
    assert education_cells["114 學年"] == "1,027"
    assert education_cells["合計"] == "2,826"
    assert education_cells["占比成長率"] == "+20.9%"
    assert "上升分數" not in education_cells


def test_topics_mobile_cards_use_three_year_columns(client, repo_pages):
    html = _topics_html(client)
    compact = html.replace(" ", "")
    assert "topics-overview" in html
    assert "grid-template-columns:repeat(3,1fr)" in compact or "grid-template-columns: repeat(3, 1fr)" in html
    assert "112 學年" in html
    label_rule = re.search(
        r"topics-overview[^{]*td:not\(:first-child\)::before\{[^}]+\}",
        compact,
    )
    assert label_rule is not None
    rule = label_rule.group(0)
    assert "font-size:.8rem" in rule or "font-size:0.8rem" in rule or "font-weight:600" in rule


def test_topics_overview_rewrite_keeps_year_labels_idempotent():
    from app.ndltd.pages import rewrite_html

    raw = (REPO_PAGES / "topics" / "index.html").read_text(encoding="utf-8")
    once = rewrite_html(raw, "topics")
    twice = rewrite_html(once, "topics")
    assert once == twice
    assert once.count('data-label="112 學年"') == twice.count('data-label="112 學年"')
    assert 'data-label="112"' not in once
    assert once.count("<th>112 學年</th>") == 2


def test_schools_overview_is_unchanged_by_topics_card_labels(client, repo_pages):
    html = client.get("/schools/").text
    assert "topics-overview" not in html
    assert 'data-label="112 學年"' not in html
    assert 'data-label="學校"' in html


def _start_topics_server(app):
    import uvicorn

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while time.time() < deadline:
        if server.started:
            break
        time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=5)
        raise RuntimeError("測試伺服器未能啟動")
    return server, thread, port


def test_topics_mobile_cards_are_scannable_at_390px(client, app, repo_pages):
    from playwright.sync_api import sync_playwright

    server, thread, port = _start_topics_server(app)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            try:
                page.goto(f"http://127.0.0.1:{port}/topics/", wait_until="networkidle")
                overflow = page.evaluate(
                    "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
                )
                assert overflow is False
                rising = page.locator("table.overview-cards-table").nth(0)
                first_card = rising.locator("tbody tr").nth(0)
                card_text = first_card.inner_text()
                assert "語言模型" in card_text
                assert "195" in card_text
                assert "454" in card_text
                assert "757" in card_text
                assert "1,406" in card_text
                assert "+277.9%" in card_text
                assert "277.9" not in card_text.replace("+277.9%", "")
                for index, expected in ((1, "112 學年"), (2, "113 學年"), (3, "114 學年")):
                    cell = first_card.locator("td").nth(index)
                    assert cell.get_attribute("data-label") == expected
                    label_style = cell.evaluate(
                        """el => {
                          const before = getComputedStyle(el, '::before');
                          return {content: before.content, fontSize: before.fontSize, fontWeight: before.fontWeight};
                        }"""
                    )
                    assert expected in label_style["content"]
                    assert float(label_style["fontSize"].replace("px", "")) >= 12
                growth_label = first_card.locator('td[data-label="占比成長率"]').evaluate(
                    "el => getComputedStyle(el, '::before').content"
                )
                assert "占比成長率" in growth_label
                score_cell = first_card.locator('td[data-label="上升分數"]')
                assert score_cell.count() == 1
                assert score_cell.is_hidden()
                growth_cell = first_card.locator('td[data-label="占比成長率"]')
                assert growth_cell.is_visible()
                year_boxes = [first_card.locator("td").nth(i).bounding_box() for i in (1, 2, 3)]
                assert all(box is not None for box in year_boxes)
                ys = [box["y"] for box in year_boxes]
                assert max(ys) - min(ys) < 4
                main_card = page.locator("table.overview-cards-table").nth(1).locator("tbody tr").nth(0)
                main_text = main_card.inner_text()
                assert "教育" in main_text
                assert "827" in main_text
                assert "+20.9%" in main_text
                assert main_card.locator("td").nth(1).get_attribute("data-label") == "112 學年"
                page.locator("#topic-search").fill("教育")
                visible_main = page.locator("table.overview-cards-table").nth(1).locator("tbody tr:not(.is-collapsed)")
                assert visible_main.count() >= 1
                assert "教育" in visible_main.nth(0).inner_text()
            finally:
                browser.close()

            browser = playwright.chromium.launch()
            desktop = browser.new_page(viewport={"width": 1280, "height": 800})
            try:
                desktop.goto(f"http://127.0.0.1:{port}/topics/", wait_until="networkidle")
                header = desktop.locator("table.overview-cards-table").nth(0).locator("thead")
                assert header.is_visible()
                header_text = header.inner_text()
                assert "112 學年" in header_text
                assert "上升分數" in header_text
                first_row = desktop.locator("table.overview-cards-table").nth(0).locator("tbody tr").nth(0)
                assert first_row.locator('td[data-label="上升分數"]').is_visible()
                assert "277.9" in first_row.inner_text()
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=8)
