from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPO_PAGES = ROOT / "seo_pages"
NYCU_SID = "s-49e723ff7d"
NTU_SID = "s-0ae53f54ab"
NON_PRESET_SID = "s-00a7efa797"
STAT_RE = re.compile(r'<div class="stat">.*?</div>\s*</div>', re.I | re.S)
PRESET_RE = re.compile(r'<section id="school-format-preset".*?</section>', re.I | re.S)
SVG_RE = re.compile(r"<svg\b[^>]*>", re.I)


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


def _school_html(client, sid: str) -> str:
    response = client.get(f"/schools/{sid}/")
    assert response.status_code == 200
    return response.text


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


def test_nycu_hero_drops_repetitive_intro_and_uses_year_subtitle(client, repo_pages):
    html = _school_html(client, NYCU_SID)
    assert "國立陽明交通大學在 112–114 學年度共有" not in html
    assert "以下整理各學年度論文數、碩博士比例、熱門系所與指導教授" not in html
    h1_at = html.find("<h1>")
    stats_at = html.find('class="stats"')
    assert h1_at != -1 and stats_at != -1 and h1_at < stats_at
    hero = html[h1_at:stats_at]
    assert "112–114 學年度" in hero
    assert 'class="lead' in hero


def test_nycu_kpi_grid_uses_concise_labels_and_20px_icons(client, repo_pages):
    html = _school_html(client, NYCU_SID)
    stats_block = html[html.find('class="stats"') : html.find("<section")]
    stats = STAT_RE.findall(stats_block)
    assert len(stats) == 4
    labels = ("論文總數", "碩士（90.4%）", "博士（9.6%）", "系所")
    for card, label in zip(stats, labels):
        assert f'<div class="l">{label}</div>' in card
        svg = SVG_RE.search(card)
        assert svg is not None
        tag = svg.group(0)
        assert 'width="20"' in tag
        assert 'height="20"' in tag
        assert 'stroke-width="2"' in tag
        assert 'aria-hidden="true"' in tag
        assert "lucide" in tag
    assert "112–114 學年度論文總數" not in stats_block
    assert "碩士論文（" not in stats_block
    assert "博士論文（" not in stats_block
    assert "系所數" not in stats_block
    assert "90.4%" in stats_block
    assert "9.6%" in stats_block


def test_school_detail_css_uses_2x2_mobile_and_4col_desktop_grids(client, repo_pages):
    html = _school_html(client, NYCU_SID)
    compact = html.replace(" ", "")
    assert "school-detail" in html
    assert "repeat(2,minmax(0,1fr))" in compact
    assert "repeat(4,minmax(0,1fr))" in compact
    assert "padding:016px" in compact or "padding:0 16px" in html
    assert "overflow-x:hidden" in compact
    assert "minmax(0,1fr)" in compact
    assert ".wrap{padding:016px;max-width:100%}" not in compact
    assert "body.school-detail.wrap{max-width:100%}" not in compact
    css = client.get("/schools/assets/style.css")
    assert css.status_code == 200
    assert "max-width:1040px" in css.text.replace(" ", "")


def test_nycu_preset_section_is_compact_with_merged_margins(client, repo_pages):
    html = _school_html(client, NYCU_SID)
    section_match = PRESET_RE.search(html)
    assert section_match is not None
    section = section_match.group(0)
    assert "論文格式參考預設" in section
    assert "國立陽明交通大學論文格式參考預設" not in section
    assert "僅供參考，請依系所規定調整" in section
    assert "四邊 2.54 公分" in section
    assert "上 2.54" not in section
    items = re.findall(r'class="preset-item"', section)
    assert len(items) >= 5
    for item_html in re.findall(r'<div class="preset-item"[^>]*>.*?</div>', section, flags=re.S):
        assert "<svg" in item_html
        assert 'width="20"' in item_html
        assert 'stroke-width="2"' in item_html
        assert "<dt>" in item_html and "<dd>" in item_html
        assert re.search(r"<dt>\s*<svg\b", item_html)
        assert not re.search(r'<div class="preset-item"[^>]*>\s*<svg\b', item_html)
    compact = html.replace(" ", "")
    assert "#school-format-preset" in html
    assert "grid-template-columns:minmax(0,1fr)" in compact or "grid-template-columns:1fr" in compact
    assert "repeat(2,minmax(0,1fr))" in compact


def test_ntu_unequal_margins_stay_listed_separately(client, repo_pages):
    html = _school_html(client, NTU_SID)
    section = PRESET_RE.search(html).group(0)
    assert "四邊" not in section
    assert "上 3 公分" in section or "上 3.0 公分" in section
    assert "下 2.5 公分" in section
    assert "左 3 公分" in section or "左 3.0 公分" in section
    assert "右 2.5 公分" in section


def test_primary_cta_is_high_contrast_and_secondary_link_is_tappable(client, repo_pages):
    html = _school_html(client, NYCU_SID)
    section = PRESET_RE.search(html).group(0)
    assert "套用預設並健檢" in section
    assert 'href="/?preset=nycu-thesis#upload"' in section
    assert "查看格式參考預設" in section
    assert "查看格式規範" not in section
    assert 'href="/formats/nycu/"' in section
    compact = html.replace(" ", "").lower()
    assert "#b83b08" in compact
    assert "min-height:48px" in compact
    assert "min-height:44px" in compact
    assert _contrast_ratio("#FFFFFF", "#B83B08") >= 5.7
    cta_at = html.find("套用預設並健檢")
    stats_at = html.find('class="stats"')
    yearly_at = html.find("各學年度論文數")
    preset_list_at = html.find('data-spec="paper"')
    assert stats_at < cta_at < yearly_at
    assert cta_at < preset_list_at


def test_non_preset_school_still_gets_tight_hero_and_kpis(client, repo_pages):
    html = _school_html(client, NON_PRESET_SID)
    assert "美和科技大學在 112–114 學年度共有" not in html
    assert "112–114 學年度" in html[html.find("<h1>") : html.find('class="stats"')]
    stats_block = html[html.find('class="stats"') : html.find("<section")]
    assert '<div class="l">論文總數</div>' in stats_block
    assert '<div class="l">碩士（100.0%）</div>' in stats_block
    assert '<div class="l">博士（0.0%）</div>' in stats_block
    assert '<div class="l">系所</div>' in stats_block
    assert 'id="school-format-preset"' not in html


def test_department_page_keeps_original_hero_copy(client, repo_pages):
    html = client.get(f"/schools/{NYCU_SID}/d-ed64aaacf1/").text
    assert "school-detail" not in html
    assert "112–114 學年度論文總數" in html or "論文總數" in html


def test_school_detail_rewrite_is_idempotent(repo_pages):
    from app.ndltd.pages import rewrite_html

    raw = (REPO_PAGES / "schools" / NYCU_SID / "index.html").read_text(encoding="utf-8")
    once = rewrite_html(raw, "school", school_id=NYCU_SID)
    twice = rewrite_html(once, "school", school_id=NYCU_SID)
    assert once == twice
    assert once.count("112–114 學年度") >= 1
    assert once.count('id="school-format-preset"') == 1
    assert once.count("套用預設並健檢") == 1
    assert once.count('class="lucide lucide-') >= 4
    assert once.count('<div class="stat">') == 4
    assert once.count('kpi-icon"') == 4


def test_school_detail_copy_is_traditional_chinese(client, repo_pages):
    html = _school_html(client, NYCU_SID)
    visible = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    for simplified in ("论文", "预设", "硕士", "仅供参考", "查看格式规范"):
        assert simplified not in visible
    assert "論文總數" in html
    assert "套用預設並健檢" in html


def test_static_school_html_files_are_not_rewritten_on_disk(repo_pages):
    raw = (REPO_PAGES / "schools" / NYCU_SID / "index.html").read_text(encoding="utf-8")
    assert "國立陽明交通大學在 112–114 學年度共有" in raw
    assert "kpi-icon" not in raw
    assert "套用預設並健檢" not in raw
