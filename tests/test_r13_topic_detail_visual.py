from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO_PAGES = ROOT / "seo_pages"
MAIN_RE = re.compile(r"<main\b[^>]*>.*?</main>", re.I | re.S)
LEAD_RE = re.compile(r"<h1\b[^>]*>.*?</h1>\s*<p\b[^>]*>(.*?)</p>", re.I | re.S)
STAT_RE = re.compile(r'<div class="stat">.*?</div>', re.I | re.S)
SVG_RE = re.compile(r"<svg\b[^>]*>", re.I)
TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.I | re.S)
LONG_LEAD = "在國家圖書館 112–114 學年臺灣博碩士論文開放資料中"
LONG_FORMULA = "原始篇數成長率＝(114 學年篇數 − 112 學年篇數)"
LONG_CTA = "找到研究方向與參考文獻後，上傳自己的論文檔案"
SIMPLIFIED_MARKERS = ("论文", "检查", "趋势", "学校", "首页")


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


def _plain(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


def _compact(html: str) -> str:
    return html.replace(" ", "").replace("\n", "")


def _main(html: str) -> str:
    match = MAIN_RE.search(html)
    assert match is not None
    return match.group(0)


def _relative_luminance(hex_color: str) -> float:
    raw = hex_color.lstrip("#")
    channels = [int(raw[i : i + 2], 16) / 255 for i in (0, 2, 4)]

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(channel) for channel in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(foreground: str, background: str) -> float:
    lighter = max(_relative_luminance(foreground), _relative_luminance(background))
    darker = min(_relative_luminance(foreground), _relative_luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def test_topic_detail_is_mobile_scannable_with_icons_and_one_growth_figure(client, repo_pages):
    html = client.get("/topics/jiao-yu.html").text
    main = _main(html)
    lead = LEAD_RE.search(main)
    assert lead is not None

    lead_text = _plain(lead.group(1))
    assert LONG_LEAD not in lead_text
    assert len(lead_text) <= 42
    assert "題名包含「教育」" in lead_text
    assert "112–114 學年" in lead_text
    assert "三年總量第 1 名" in lead_text

    stats_at = main.find('class="stats"')
    trend_at = main.find("112–114 學年三年篇數趨勢")
    assert stats_at != -1 and trend_at != -1 and stats_at < trend_at
    stats_block = main[stats_at:trend_at]
    stats = STAT_RE.findall(stats_block)
    assert len(stats) == 3
    assert "原始篇數成長率" not in stats_block
    assert "占比成長率" in stats_block
    assert "<span>三年合計（題名包含）</span>" in stats_block
    assert "<b>#1</b>" in stats_block
    for card in stats:
        svg = SVG_RE.search(card)
        assert svg is not None
        tag = svg.group(0)
        assert 'width="20"' in tag
        assert 'height="20"' in tag
        assert 'stroke-width="2"' in tag
        assert 'aria-hidden="true"' in tag
        assert "lucide" in tag

    assert LONG_FORMULA not in main
    formula = re.search(r'<p class="note topic-growth-note">(.*?)</p>', main, re.S)
    assert formula is not None
    formula_text = _plain(formula.group(1))
    assert len(formula_text) <= 28
    assert "占比成長率" in formula_text

    year_table = TABLE_RE.search(main)
    assert year_table is not None
    year_html = year_table.group(0)
    assert "overview-cards-table" in year_html
    for label in ("學年", "主題篇數", "該學年全部論文", "占比"):
        assert f'data-label="{label}"' in year_html

    school_tables = TABLE_RE.findall(main)
    assert len(school_tables) >= 3
    assert 'data-label="學校"' in school_tables[1]
    assert 'data-label="篇數"' in school_tables[1]
    assert 'data-label="學校與系所"' in school_tables[2]

    assert LONG_CTA not in main
    cta = re.search(r'<aside class="cta".*?</aside>', main, re.S)
    assert cta is not None
    cta_copy = _plain(re.search(r"<p>(.*?)</p>", cta.group(0), re.S).group(1))
    assert len(cta_copy) <= 24
    assert "免費" in cta_copy

    compact = _compact(html).lower()
    assert "topic-detail" in html
    assert "repeat(2,minmax(0,1fr))" in compact
    assert "min-height:44px" in compact
    assert "overflow-x:hidden" in compact
    assert _contrast_ratio("#1F2933", "#FFFFFF") >= 4.5
    assert _contrast_ratio("#3E4C59", "#FFFFFF") >= 4.5
    assert _contrast_ratio("#FFFFFF", "#B83B08") >= 4.5
    assert _contrast_ratio("#7C2D12", "#FFF7ED") >= 4.5
    visible = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in visible
    assert 'lang="zh-Hant-TW"' in html

    other = _main(client.get("/topics/esg.html").text)
    other_lead = _plain(LEAD_RE.search(other).group(1))
    assert len(other_lead) <= 42
    assert "題名包含「ESG」" in other_lead
    other_stats = other[other.find('class="stats"') : other.find("112–114 學年三年篇數趨勢")]
    assert other_stats.count('<div class="stat">') == 3
    assert SVG_RE.search(other_stats) is not None
