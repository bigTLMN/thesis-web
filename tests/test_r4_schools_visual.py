from __future__ import annotations

import re

HEADER_RE = re.compile(r"<header\b[^>]*class=[\"'][^\"']*\bsite\b[^\"']*[\"'][^>]*>.*?</header>", re.I | re.S)
STAT_RE = re.compile(r'<div class="stat">.*?</div></div>', re.I | re.S)
TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.I | re.S)


def _schools_html(client) -> str:
    response = client.get("/schools/")
    assert response.status_code == 200
    return response.text


def test_schools_header_links_back_to_checker_and_guide(client):
    html = _schools_html(client)
    header = HEADER_RE.search(html)
    assert header is not None
    block = header.group(0)
    assert "免費論文健檢" in block
    assert "使用指南" in block
    assert re.search(r'<a\b[^>]*href=["\']/(?:["\']|#)', block) or 'href="/"' in block
    assert 'href="/guide"' in block
    assert 'href="https://thesis.tmfdesk.com/"' in block


def test_schools_kpi_cards_include_lucide_icons(client):
    html = _schools_html(client)
    stats = STAT_RE.findall(html)
    assert len(stats) == 4
    labels = ("學校數", "系所數", "論文總數", "熱門系所專頁數")
    for card, label in zip(stats, labels):
        assert "<svg" in card
        assert "lucide" in card
        assert label in card
        assert 'aria-hidden="true"' in card


def test_schools_rank_search_sits_above_ranking_list(client):
    html = _schools_html(client)
    search_at = html.find('id="school-rank-filter"')
    heading_at = html.find("論文數較多的學校")
    table_at = html.find("<table")
    assert search_at != -1
    assert heading_at != -1
    assert table_at != -1
    assert heading_at < search_at < table_at
    assert 'type="search"' in html[search_at - 80 : search_at + 160]
    assert "p2-schools-js" in html
    script = html[html.find("p2-schools-js") :]
    assert "school-rank-filter" in script
    assert "data-name" in script or "學校" in script


def test_schools_ranking_rows_are_compact_single_row_cards(client):
    html = _schools_html(client)
    tables = TABLE_RE.findall(html)
    assert tables
    ranking = tables[0]
    assert "school-rank-table" in ranking
    assert "rank-badge" in ranking
    assert "rank-chevron" in ranking
    assert ranking.count("rank-badge") >= 10
    assert ranking.count("rank-chevron") >= 10
    assert ".school-rank-table" in html
    assert "rank-badge" in html
    compact = html[html.find(".school-rank-table") :]
    assert "display:flex" in compact.replace(" ", "") or "display: flex" in compact


def test_schools_overview_rewrite_is_idempotent():
    from pathlib import Path

    from app.ndltd.pages import rewrite_html

    raw = (Path(__file__).resolve().parents[1] / "seo_pages" / "index.html").read_text(encoding="utf-8")
    once = rewrite_html(raw, "overview")
    twice = rewrite_html(once, "overview")
    assert once == twice
    assert once.count('id="school-rank-filter"') == 1
    assert once.count("免費論文健檢") >= 1
    assert once.count('class="rank-badge"') == 10
    assert once.count('rank-chevron"') == 10


def test_schools_hidden_rows_and_list_items_stay_hidden_on_mobile(client):
    html = _schools_html(client)
    compact = html.replace(" ", "")
    assert "tr[hidden],.schoolsli[hidden]{display:none!important;}" in compact


def test_schools_rank_search_border_meets_contrast(client):
    html = _schools_html(client)
    assert "#school-rank-filter" in html
    style = html[html.find("#school-rank-filter") :]
    rule = style[: style.find("}")]
    assert "#64748b" in rule
    assert "#94a3b8" not in rule


def test_schools_mobile_rank_chevron_clicks_through_to_school_link(client):
    html = _schools_html(client)
    tables = TABLE_RE.findall(html)
    ranking = tables[0]
    rows = re.findall(r"<tr\b[^>]*>.*?</tr>", ranking, flags=re.I | re.S)
    data_rows = [row for row in rows if "<td" in row.lower()]
    assert data_rows
    chevron_in_link = all(
        re.search(r"<a\b[^>]*>[^<]*<svg\b[^>]*rank-chevron", row, flags=re.I | re.S) for row in data_rows
    )
    compact = html.replace(" ", "")
    stretched_link = (
        "school-rank-table" in compact
        and "a::after" in compact
        and "position:absolute" in compact
        and "inset:0" in compact
    )
    assert chevron_in_link or stretched_link


def test_schools_search_aliases_and_empty_state_scope(client):
    html = _schools_html(client)
    script = html[html.find("p2-schools-js") :]
    alias_match = re.search(r"var ALIAS=\{([^}]+)\}", script)
    assert alias_match is not None
    alias_src = alias_match.group(1)
    assert "'臺大'" in alias_src
    assert "'臺科大'" in alias_src
    assert "'台大'" not in alias_src
    assert "'台科大'" not in alias_src
    assert "論文數較多的學校" in script
    assert "全部學校" in script
    assert "完整校名" in script
