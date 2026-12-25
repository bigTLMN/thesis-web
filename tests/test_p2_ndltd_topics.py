from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import pytest

ROOT = Path(__file__).resolve().parent.parent
REPO_PAGES = ROOT / "seo_pages"
PYTHON = "/home/tedliu/thesis-web/.venv/bin/python"
REFRESH_SCRIPT = ROOT / "scripts" / "refresh_topic_theses.py"
REAL_DB = Path("/mnt/usb/thesis-ndltd/data/thesis_index.sqlite")

TOPIC_REDIRECTS = {
    "sheng-cheng-shi": "/topics/sheng-cheng-shi-ren-gong-zhi-hui.html",
    "da-xing-yu-yan-mo-xing": "/topics/yu-yan-mo-xing.html",
    "gou-mai-yi-tu": "/topics/gou-mai-yi-yuan.html",
    "hu-li-ren-yuan": "/topics/hu-li.html",
    "tai-yang-neng-dian-chi": "/topics/tai-yang-neng.html",
}
CANONICAL_TOPIC = "yu-yan-mo-xing"
METHODOLOGY_RE = re.compile(
    r'<p class="note topic-methodology">統計口徑說明：本頁所稱「相關論文」與「題名包含」採同一定義，'
    r'均以 112–114 學年國家圖書館開放資料中論文題名包含「([^」]+)」之篇數計算。</p>'
)
THESES_UL_RE = re.compile(r'<ul class="theses">(.*?)</ul>', re.S)
TABLE_RE = re.compile(r"<table\b[^>]*>.*?</table>", re.S | re.I)
TR_RE = re.compile(r"<tr\b[^>]*>.*?</tr>", re.S | re.I)
HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
SLUG_IN_HREF_RE = re.compile(
    r"(?:https://thesis\.tmfdesk\.com)?(?:/topics/)?([a-z0-9]+(?:-[a-z0-9]+)*)\.html",
    re.I,
)


@pytest.fixture()
def repo_seo_pages(monkeypatch):
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    return REPO_PAGES


def _deprecated_slugs_in_html(html: str) -> list[str]:
    found: list[str] = []
    for href in HREF_RE.findall(html):
        match = SLUG_IN_HREF_RE.search(href)
        if match and match.group(1) in TOPIC_REDIRECTS:
            found.append(href)
    return found


def _table_topic_slugs(table_html: str) -> list[str]:
    slugs: list[str] = []
    for row in TR_RE.findall(table_html):
        if "<th" in row.lower():
            continue
        hrefs = HREF_RE.findall(row)
        for href in hrefs:
            match = SLUG_IN_HREF_RE.search(href)
            if match:
                slugs.append(match.group(1))
                break
    return slugs


def _count_degrees(html: str) -> tuple[int, int]:
    match = THESES_UL_RE.search(html)
    assert match, "缺少代表性論文清單"
    block = match.group(1)
    phd = len(re.findall(r"・博士・", block))
    master = len(re.findall(r"・碩士・", block))
    return phd, master


def test_deprecated_topics_redirect_permanently(client, repo_seo_pages):
    for old, target in TOPIC_REDIRECTS.items():
        resp = client.get(f"/topics/{old}.html", follow_redirects=False)
        assert resp.status_code == 301, old
        assert resp.headers["location"].endswith(target), (old, resp.headers.get("location"))
        head = client.head(f"/topics/{old}.html", follow_redirects=False)
        assert head.status_code == 301, old
        assert head.headers["location"].endswith(target), old
        followed = client.get(f"/topics/{old}.html")
        assert followed.status_code == 200
        assert f'href="https://thesis.tmfdesk.com{target}"' in followed.text or target in followed.text


def test_sitemap_topics_keeps_canonical_urls_only(client, repo_seo_pages):
    resp = client.get("/sitemap-topics.xml")
    assert resp.status_code == 200
    root = ElementTree.fromstring(resp.content)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [node.text or "" for node in root.findall("sm:url/sm:loc", ns)]
    assert len(locs) == 96
    assert "https://thesis.tmfdesk.com/topics/" in locs
    for slug in TOPIC_REDIRECTS:
        assert f"https://thesis.tmfdesk.com/topics/{slug}.html" not in locs
    topic_locs = [loc for loc in locs if loc.endswith(".html")]
    assert len(topic_locs) == 95
    assert len(set(topic_locs)) == 95


def _topics_json_ld_item_list(html_text: str) -> dict:
    match = re.search(
        r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        re.S | re.I,
    )
    assert match, "缺少 JSON-LD"
    data = json.loads(match.group(1))

    def walk(node):
        if isinstance(node, dict):
            if node.get("@type") == "ItemList" and "itemListElement" in node:
                return node
            for value in node.values():
                found = walk(value)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for item in node:
                found = walk(item)
                if found is not None:
                    return found
        return None

    item_list = walk(data)
    assert item_list is not None, "JSON-LD 缺少 ItemList"
    return item_list


def _item_list_slug(entry: dict) -> str:
    for key in ("url", "item"):
        value = entry.get(key)
        if isinstance(value, dict):
            value = value.get("url") or value.get("@id") or ""
        match = SLUG_IN_HREF_RE.search(str(value or ""))
        if match:
            return match.group(1)
    return ""


def test_topics_index_json_ld_itemlist_filters_redirects_and_renumbers(client, repo_seo_pages):
    resp = client.get("/topics/")
    assert resp.status_code == 200
    item_list = _topics_json_ld_item_list(resp.text)
    elements = item_list["itemListElement"]
    assert item_list["numberOfItems"] == 95
    assert len(elements) == 95
    assert [entry.get("position") for entry in elements] == list(range(1, 96))
    slugs = [_item_list_slug(entry) for entry in elements]
    assert all(slug and slug not in TOPIC_REDIRECTS for slug in slugs)
    names = {slug: entry.get("name") for slug, entry in zip(slugs, elements)}
    assert names.get("esg") == "ESG"
    assert names.get("transformer") == "Transformer"


def test_topics_index_filters_deprecated_rows_and_counts(client, repo_seo_pages):
    resp = client.get("/topics/")
    assert resp.status_code == 200
    html = resp.text
    assert _deprecated_slugs_in_html(html) == []
    tables = TABLE_RE.findall(html)
    assert len(tables) >= 2
    rising_slugs = _table_topic_slugs(tables[0])
    main_slugs = _table_topic_slugs(tables[1])
    assert all(slug not in TOPIC_REDIRECTS for slug in rising_slugs)
    assert all(slug not in TOPIC_REDIRECTS for slug in main_slugs)
    assert len(main_slugs) == 95
    assert len(set(main_slugs)) == 95
    assert "共 95 個熱門研究主題" in html or "共 95 個" in html
    assert "前 100 大" not in html
    assert ">esg</a>" not in html
    assert ">ESG</a>" in html
    assert 'href="esg.html"' in html or 'href="/topics/esg.html"' in html
    assert ">transformer</a>" not in html
    assert ">Transformer</a>" in html
    assert 'href="transformer.html"' in html or 'href="/topics/transformer.html"' in html


def test_trends_and_internal_links_skip_redirect_chains(client, repo_seo_pages):
    html = (
        '<a href="https://thesis.tmfdesk.com/trends/?topic=da-xing-yu-yan-mo-xing">趨勢</a>'
        '<a href="gou-mai-yi-tu.html">購買意圖</a>'
        '<a href="/topics/hu-li-ren-yuan.html">護理人員</a>'
        '<a href="https://thesis.tmfdesk.com/topics/sheng-cheng-shi.html">生成式</a>'
        '<a href="tai-yang-neng-dian-chi.html">太陽能電池</a>'
    )
    from app.ndltd.pages import rewrite_html

    rewritten = rewrite_html(html, "topics")
    assert "/topics/yu-yan-mo-xing.html" in rewritten
    assert "/topics/gou-mai-yi-yuan.html" in rewritten
    assert "/topics/hu-li.html" in rewritten
    assert "/topics/sheng-cheng-shi-ren-gong-zhi-hui.html" in rewritten
    assert "/topics/tai-yang-neng.html" in rewritten
    assert _deprecated_slugs_in_html(rewritten) == []

    topic = client.get(f"/topics/{CANONICAL_TOPIC}.html")
    assert topic.status_code == 200
    assert "/trends" not in topic.text
    assert _deprecated_slugs_in_html(topic.text) == []


def test_esg_and_transformer_display_casing_preserves_urls(client, repo_seo_pages):
    esg = client.get("/topics/esg.html")
    assert esg.status_code == 200
    assert "<title>ESG相關博碩士論文" in esg.text
    assert "<h1>ESG相關博碩士論文與研究趨勢</h1>" in esg.text
    assert 'aria-current="page">ESG</li>' in esg.text
    assert "題名包含「ESG」" in esg.text
    assert 'aria-label="ESG 112 至 114 學年論文篇數趨勢圖"' in esg.text
    assert "<title>ESG 112–114 學年論文篇數趨勢</title>" in esg.text
    assert 'rel="canonical" href="https://thesis.tmfdesk.com/topics/esg.html"' in esg.text or (
        "rel='canonical' href='https://thesis.tmfdesk.com/topics/esg.html'" in esg.text
    )
    assert "/topics/ESG.html" not in esg.text

    transformer = client.get("/topics/transformer.html")
    assert transformer.status_code == 200
    assert "<title>Transformer相關博碩士論文" in transformer.text
    assert "<h1>Transformer相關博碩士論文與研究趨勢</h1>" in transformer.text
    assert 'aria-current="page">Transformer</li>' in transformer.text
    assert "題名包含「Transformer」" in transformer.text
    assert 'aria-label="Transformer 112 至 114 學年論文篇數趨勢圖"' in transformer.text
    assert "<title>Transformer 112–114 學年論文篇數趨勢</title>" in transformer.text
    assert "https://thesis.tmfdesk.com/topics/transformer.html" in transformer.text
    assert "/topics/Transformer.html" not in transformer.text


def test_topic_page_aligns_related_and_title_contains_wording(client, repo_seo_pages):
    resp = client.get("/topics/jiao-yu.html")
    assert resp.status_code == 200
    html = resp.text
    assert "<span>三年合計（題名包含）</span>" in html
    assert "<span>三年合計篇數</span>" not in html
    assert "熱門主題排名（共 95）" in html
    assert "熱門主題排名（共 100）" not in html
    notes = METHODOLOGY_RE.findall(html)
    assert notes == ["教育"]
    assert html.count("topic-methodology") == 1
    lead = re.search(r"<h1>.*?</h1>\s*<p>(.*?)</p>", html, re.S)
    assert lead and "題名包含「教育」" in lead.group(1)
    assert "「相關論文」" in html and "「題名包含」" in html
    # 兩種說法只出現在同一定義說明中，避免互相矛盾。
    assert html.count("相關論文") == html.count("topic-methodology")


def test_topic_methodology_uses_display_keyword(client, repo_seo_pages):
    html = client.get("/topics/esg.html").text
    notes = METHODOLOGY_RE.findall(html)
    assert notes == ["ESG"]
    assert html.count("topic-methodology") == 1


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_topic_tree(dest: Path) -> Path:
    topics = dest / "topics"
    topics.mkdir(parents=True)
    for src in (REPO_PAGES / "topics").glob("*.html"):
        (topics / src.name).write_bytes(src.read_bytes())
    return dest


@pytest.mark.skipif(not REAL_DB.is_file(), reason="缺少正式論文索引資料庫")
def test_refresh_topic_theses_is_readonly_deterministic_and_idempotent(tmp_path):
    seo_dir = _copy_topic_tree(tmp_path / "seo_pages")
    db_copy = tmp_path / "thesis_index.sqlite"
    db_copy.write_bytes(REAL_DB.read_bytes())
    before_db = _file_digest(db_copy)

    first = subprocess.run(
        [PYTHON, str(REFRESH_SCRIPT), "--db", str(db_copy), "--seo-dir", str(seo_dir)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert first.returncode == 0, first.stderr
    assert _file_digest(db_copy) == before_db

    esg_html = (seo_dir / "topics" / "esg.html").read_text(encoding="utf-8")
    match = THESES_UL_RE.search(esg_html)
    assert match
    items = re.findall(r"<li>.*?</li>", match.group(1), re.S)
    assert 1 <= len(items) <= 10
    phd, master = _count_degrees(esg_html)
    assert phd > 0 and master > 0
    assert all("https://hdl.handle.net/" in item for item in items)
    schools_phd = []
    for item in items:
        if "・博士・" in item:
            school = re.search(r"・博士・([^・<]+)", item)
            if school:
                schools_phd.append(school.group(1).split()[0])
    if len(schools_phd) >= 2:
        assert len(set(schools_phd)) >= 2

    first_digests = {path.name: _file_digest(path) for path in (seo_dir / "topics").glob("*.html")}
    second = subprocess.run(
        [PYTHON, str(REFRESH_SCRIPT), "--db", str(db_copy), "--seo-dir", str(seo_dir)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert second.returncode == 0, second.stderr
    second_digests = {path.name: _file_digest(path) for path in (seo_dir / "topics").glob("*.html")}
    assert second_digests == first_digests
    assert _file_digest(db_copy) == before_db

    skipped = (seo_dir / "topics" / "da-xing-yu-yan-mo-xing.html").read_text(encoding="utf-8")
    original = (REPO_PAGES / "topics" / "da-xing-yu-yan-mo-xing.html").read_text(encoding="utf-8")
    assert skipped == original


@pytest.mark.skipif(not REAL_DB.is_file(), reason="缺少正式論文索引資料庫")
def test_refresh_script_uses_readonly_sqlite(tmp_path):
    text = REFRESH_SCRIPT.read_text(encoding="utf-8")
    assert "mode=ro" in text
    assert "uri=True" in text or "uri = True" in text
    conn = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("CREATE TABLE p2_should_not_write(id INTEGER)")
    conn.close()


def test_runtime_headings_match_actual_thesis_mix(client, repo_seo_pages):
    samples = [
        "/topics/jiao-yu.html",
        "/topics/zhang-zhao.html",
        "/schools/s-0ae53f54ab/",
        "/schools/s-0ae53f54ab/d-eb77492ab5/",
    ]
    for path in samples:
        resp = client.get(path)
        assert resp.status_code == 200, path
        html = resp.text
        if 'class="theses"' not in html:
            continue
        phd, master = _count_degrees(html)
        heading = re.search(
            r"<h2\b[^>]*>[^<]*(?:代表性論文|代表論文|代表性博碩士論文|代表性博士論文|代表性碩士論文)[^<]*</h2>",
            html,
        )
        assert heading, path
        if phd > 0 and master > 0:
            assert "代表性博碩士論文（碩博混合）" in heading.group(0), path
            note = (
                f"本清單為碩博混合精選（博士 {phd} 篇、碩士 {master} 篇），"
                "優先列出最新學年論文，點題名可前往國家圖書館原始論文頁面。"
            )
            if path.startswith("/topics/"):
                assert note in html, path
        elif phd > 0:
            assert "代表性博士論文" in heading.group(0), path
            if path.startswith("/topics/"):
                assert f"本清單依最新學年列出博士論文（共 {phd} 篇）" in html, path
        elif master > 0:
            assert "代表性碩士論文" in heading.group(0), path
            if path.startswith("/topics/"):
                assert f"本清單依最新學年列出碩士論文（共 {master} 篇）" in html, path


def test_topics_overview_top20_filter_and_all_canonical_links(client, repo_seo_pages):
    html = client.get("/topics/").text
    tables = TABLE_RE.findall(html)
    assert len(tables) >= 2
    assert 'class="overview-cards-table"' in tables[0] or "overview-cards-table" in tables[0]
    assert "overview-cards-table" in tables[1]
    for label in ("主題", "112", "113", "114", "合計", "占比成長率"):
        assert f'data-label="{label}"' in tables[1]
    assert 'data-label="上升分數"' in tables[0]
    main_rows = [row for row in TR_RE.findall(tables[1]) if "<td" in row.lower()]
    assert len(main_rows) == 95
    ranks = []
    extra = 0
    for row in main_rows:
        assert "data-topic=" in row
        assert "data-growth=" in row
        assert "data-rank=" in row
        rank_match = re.search(r'data-rank="(\d+)"', row)
        assert rank_match
        rank = int(rank_match.group(1))
        ranks.append(rank)
        if rank > 20:
            extra += 1
            assert "topic-extra-row" in row
            assert "is-collapsed" in row
        else:
            assert "is-collapsed" not in row
    assert ranks == list(range(1, 96))
    assert extra == 75
    assert 'id="topic-search"' in html
    assert 'placeholder="搜尋研究主題關鍵字…"' in html
    assert 'data-trend="all"' in html
    assert 'data-trend="up"' in html
    assert 'data-trend="fast"' in html
    assert 'data-trend="down"' in html
    assert 'id="topic-filter-status"' in html
    assert "顯示前 20 / 共 95 個熱門主題" in html
    assert 'id="topic-toggle-all"' in html
    assert "顯示全部（共 95 個主題）" in html
    assert "overview-cards-table" in html
    assert "@media (max-width: 640px)" in html
    assert ".is-collapsed" in html
    assert "attr(data-label)" in html


def test_schools_overview_cards_and_top20_toggle(client, repo_seo_pages):
    html = client.get("/schools/").text
    tables = TABLE_RE.findall(html)
    assert tables
    top = tables[0]
    assert "overview-cards-table" in top
    assert 'data-label="排名"' in top
    assert 'data-label="學校"' in top
    assert 'data-label="論文數"' in top
    items = re.findall(r"<li\b[^>]*>.*?</li>", html, re.S)
    school_items = [item for item in items if "/schools/s-" in item]
    assert len(school_items) == 143
    assert 'id="school-filter"' in html
    assert "顯示全部（共 143 所）" in html
    assert "收合回 Top 20" in html or "topic-toggle-all" in html or "school-toggle-all" in html
    assert "@media (max-width: 640px)" in html
    assert ".overview-cards-table" in html


def test_p2_rewrite_is_idempotent_for_topic_page(client, repo_seo_pages):
    from app.ndltd.pages import rewrite_html

    raw = (REPO_PAGES / "topics" / "jiao-yu.html").read_text(encoding="utf-8")
    once = rewrite_html(raw, "topic")
    twice = rewrite_html(once, "topic")
    assert once.count("topic-methodology") == 1
    assert twice.count("topic-methodology") == 1
    assert once == twice


def _canonical_topic_html_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted((REPO_PAGES / "topics").glob("*.html")):
        if path.name == "index.html" or path.stem in TOPIC_REDIRECTS:
            continue
        files.append(path)
    return files


def test_canonical_topic_ranks_follow_filtered_index(client, repo_seo_pages):
    html = client.get("/topics/chang-xiao-dian-jing-ti.html").text
    assert "<b>#95</b>" in html
    assert "熱門主題排名（共 95）" in html
    assert "三年總量第 95 名" in html
    assert "熱門主題排名（共 100）" not in html
    assert "#100" not in html
    for rank in range(96, 101):
        assert f"#{rank}" not in html
        assert f"第 {rank} 名" not in html
        assert f"第{rank}名" not in html

    index_html = client.get("/topics/").text
    tables = TABLE_RE.findall(index_html)
    expected_slugs = _table_topic_slugs(tables[1])
    assert expected_slugs[-1] == "chang-xiao-dian-jing-ti"
    assert len(expected_slugs) == 95

    for rank, slug in enumerate(expected_slugs, start=1):
        page = client.get(f"/topics/{slug}.html")
        assert page.status_code == 200, slug
        card = re.search(
            r"<b>#(\d+)</b><span>熱門主題排名（共 (\d+)）</span>",
            page.text,
        )
        lead = re.search(r"三年總量第 (\d+) 名", page.text)
        assert card, slug
        assert lead, slug
        assert int(card.group(1)) == rank, slug
        assert int(card.group(2)) == 95, slug
        assert int(lead.group(1)) == rank, slug
        assert int(card.group(1)) <= 95, slug


def test_refreshed_canonical_topics_respect_degree_caps():
    files = _canonical_topic_html_files()
    assert len(files) == 95
    for path in files:
        html = path.read_text(encoding="utf-8")
        phd, master = _count_degrees(html)
        assert phd <= 5, f"{path.name} 博士 {phd}"
        assert master <= 5, f"{path.name} 碩士 {master}"


def test_topics_quick_index_is_collapsed_but_keeps_static_links(client, repo_seo_pages):
    html = client.get("/topics/").text
    details = re.search(
        r'<details class="topics-all-details">\s*'
        r"<summary>展開全部 95 個主題專頁快速索引</summary>"
        r"(.*?)</details>",
        html,
        re.S,
    )
    assert details, "主題專頁一覽應預設收合在 details 內"
    inner = details.group(1)
    assert 'class="topics"' in inner
    slugs = []
    for href in HREF_RE.findall(inner):
        match = SLUG_IN_HREF_RE.search(href)
        if match:
            slugs.append(match.group(1))
    assert len(slugs) == 95
    assert len(set(slugs)) == 95
    assert all(slug not in TOPIC_REDIRECTS for slug in slugs)
    assert "chang-xiao-dian-jing-ti" in slugs
    before = html.split('<details class="topics-all-details">', 1)[0]
    assert "主題專頁一覽" in before
    assert 'class="topics"' not in before


def _thesis_row(row_id: int, school: str, year: int, degree: str) -> dict[str, object]:
    return {
        "id": row_id,
        "title_zh": f"論文{row_id}",
        "title_en": "",
        "school": school,
        "department": "測試系",
        "year": year,
        "degree": degree,
        "author": "作者",
        "advisor": "教授",
        "url": f"https://hdl.handle.net/11296/{row_id}",
    }


def test_representative_selection_never_prefers_older_year_for_school_diversity():
    from scripts.refresh_topic_theses import select_representative

    rows = [
        _thesis_row(10, "國立臺灣大學", 114, "博士"),
        _thesis_row(9, "國立臺灣大學", 114, "博士"),
        _thesis_row(8, "國立成功大學", 113, "博士"),
        _thesis_row(7, "國立清華大學", 112, "博士"),
        _thesis_row(20, "國立臺灣大學", 114, "碩士"),
        _thesis_row(19, "國立臺灣大學", 114, "碩士"),
        _thesis_row(18, "國立成功大學", 113, "碩士"),
        _thesis_row(17, "國立清華大學", 112, "碩士"),
    ]
    selected = select_representative(rows)
    phd = [row for row in selected if row["degree"] == "博士"]
    master = [row for row in selected if row["degree"] == "碩士"]
    assert [row["id"] for row in phd[:2]] == [10, 9]
    assert [row["id"] for row in master[:2]] == [20, 19]
    assert all(int(row["year"]) == 114 for row in phd[:2])
    assert all(int(row["year"]) == 114 for row in master[:2])


def test_representative_selection_never_backfills_beyond_five_per_degree():
    from scripts.refresh_topic_theses import select_representative

    rows = [_thesis_row(i, f"學校{i}", 114, "博士") for i in range(1, 3)]
    rows.extend(_thesis_row(100 + i, f"碩士校{i}", 114, "碩士") for i in range(1, 21))
    selected = select_representative(rows)
    phd = [row for row in selected if row["degree"] == "博士"]
    master = [row for row in selected if row["degree"] == "碩士"]
    assert len(phd) == 2
    assert len(master) == 5
    assert len(selected) == 7


def test_refresh_sorts_latest_year_first_and_keeps_backslash_titles(tmp_path):
    from scripts.refresh_topic_theses import connect_ro, refresh_file, select_representative

    older_phd = _thesis_row(1, "國立臺灣大學", 112, "博士")
    older_phd["title_zh"] = "測試關鍵字舊博士論文"
    newer_master = _thesis_row(2, "國立成功大學", 114, "碩士")
    newer_master["title_zh"] = r"C:\test\1 測試關鍵字"
    selected = select_representative([older_phd, newer_master])
    assert [int(row["year"]) for row in selected] == [114, 112]
    assert [row["degree"] for row in selected] == ["碩士", "博士"]
    assert selected[0]["title_zh"] == r"C:\test\1 測試關鍵字"

    db_path = tmp_path / "thesis_index.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE theses (
            id INTEGER PRIMARY KEY,
            title_zh TEXT NOT NULL DEFAULT '',
            title_en TEXT NOT NULL DEFAULT '',
            school TEXT NOT NULL,
            department TEXT NOT NULL,
            year INTEGER NOT NULL,
            degree TEXT NOT NULL DEFAULT '',
            author TEXT NOT NULL DEFAULT '',
            advisor TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            source_year INTEGER NOT NULL
        )
        """
    )
    for row in (older_phd, newer_master):
        conn.execute(
            """
            INSERT INTO theses (
                id, title_zh, title_en, school, department, year, degree, author, advisor, url, source_year
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["title_zh"],
                row["title_en"],
                row["school"],
                row["department"],
                row["year"],
                row["degree"],
                row["author"],
                row["advisor"],
                row["url"],
                row["year"],
            ),
        )
    conn.commit()
    conn.close()

    page = tmp_path / "ce-shi.html"
    page.write_text(
        "<html><body>"
        "<h1>測試關鍵字相關博碩士論文與研究趨勢</h1>"
        '<ul class="theses"><li>placeholder</li></ul>'
        "</body></html>",
        encoding="utf-8",
    )
    with connect_ro(db_path) as ro:
        assert refresh_file(page, ro) is True
    refreshed = page.read_text(encoding="utf-8")
    escaped_title = html.escape(r"C:\test\1 測試關鍵字")
    assert escaped_title in refreshed
    assert r"C:\test\1 測試關鍵字" in refreshed
    years_degrees = re.findall(r"(\d+) 學年・(博士|碩士)", refreshed)
    assert years_degrees == [("114", "碩士"), ("112", "博士")]
    with connect_ro(db_path) as ro:
        assert refresh_file(page, ro) is False
