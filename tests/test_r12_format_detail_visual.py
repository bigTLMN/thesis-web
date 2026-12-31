from __future__ import annotations

import re

from app.engine.profile import load_builtin
from app.format_pages import FORMAT_SCHOOLS
from app.school_preset import preset_spec_rows

MAIN_RE = re.compile(r"<main\b[^>]*>.*?</main>", re.I | re.S)
LEAD_RE = re.compile(r'<p class="lead">(.*?)</p>', re.I | re.S)
NOTE_RE = re.compile(r'<p class="fmt-note">(.*?)</p>', re.I | re.S)
ROW_RE = re.compile(r'<tr\b[^>]*data-spec="([^"]+)"[^>]*>(.*?)</tr>', re.I | re.S)
SVG_RE = re.compile(r"<svg\b[^>]*>", re.I)
LONG_LEAD = "整理國立臺灣大學碩博士論文常見的紙張、邊界、字體、行距與標題設定"
LONG_DISCLAIMER = (
    "本頁列出的是本站內建的「參考預設」檢查設定，並非學校或系所的正式規定；"
    "各系所可能另有要求，送交前請以你的系所最新公告的論文格式規範為準。"
)
KEY_SPECS = ("paper", "margins", "fonts", "body-size", "line-spacing", "headings", "page-numbers")
SIMPLIFIED_MARKERS = ("论文", "检查", "预设", "首页", "学校", "边界")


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


def test_format_detail_lead_disclaimer_and_spec_icons_are_mobile_scannable(client):
    html = client.get("/formats/ntu/").text
    main = _main(html)
    lead = LEAD_RE.search(main)
    note = NOTE_RE.search(main)
    assert lead is not None and note is not None

    lead_text = _plain(lead.group(1))
    assert LONG_LEAD not in lead_text
    assert len(lead_text) <= 28
    assert "參考預設" in lead_text

    note_text = _plain(note.group(1))
    assert LONG_DISCLAIMER not in main
    assert "各系所可能另有要求" not in note_text
    sentences = [part.strip() for part in re.split(r"[。！？]", note_text) if part.strip()]
    assert len(sentences) == 1
    assert len(note_text) <= 36
    assert "參考預設" in note_text
    assert "正式規定" in note_text
    assert "系所最新公告" in note_text

    table_at = main.find("<table")
    note_at = main.find('class="fmt-note"')
    lead_at = main.find('class="lead"')
    assert lead_at != -1 and note_at != -1 and table_at != -1
    assert lead_at < note_at < table_at

    assert "用國立臺灣大學參考預設開始健檢" in main
    assert 'href="/?preset=ntu-thesis#upload"' in html
    assert 'data-preset-apply="ntu-thesis"' in html

    profile = load_builtin("ntu-thesis")
    expected = {key: value for key, _label, value in preset_spec_rows(profile)}
    rows = ROW_RE.findall(main)
    assert [key for key, _inner in rows] == [key for key, _label, _value in preset_spec_rows(profile)]
    for key, inner in rows:
        if key not in KEY_SPECS:
            continue
        svg = SVG_RE.search(inner)
        assert svg is not None, key
        tag = svg.group(0)
        assert 'width="20"' in tag
        assert 'height="20"' in tag
        assert 'stroke-width="2"' in tag
        assert 'aria-hidden="true"' in tag
        assert "lucide" in tag
        assert expected[key].replace("&", "&amp;") in inner

    other = _main(client.get("/formats/nthu/").text)
    other_lead = _plain(LEAD_RE.search(other).group(1))
    other_note = _plain(NOTE_RE.search(other).group(1))
    assert len(other_lead) <= 28
    assert len(other_note) <= 36
    assert "用國立清華大學參考預設開始健檢" in other
    other_rows = ROW_RE.findall(other)
    assert other_rows
    assert SVG_RE.search(other_rows[0][1]) is not None
    nthu = load_builtin("nthu-thesis")
    for key, _label, value in preset_spec_rows(nthu):
        row = next(inner for spec, inner in other_rows if spec == key)
        assert value.replace("&", "&amp;") in row

    compact = _compact(html).lower()
    assert "min-height:44px" in compact
    assert "overflow-wrap:anywhere" in compact
    assert _contrast_ratio("#1F2933", "#FFFFFF") >= 4.5
    assert _contrast_ratio("#1D4E89", "#E8F0FA") >= 4.5
    assert _contrast_ratio("#7C2D12", "#FFF7ED") >= 4.5
    assert _contrast_ratio("#5F6B7A", "#F7F8FB") >= 4.5
    assert _contrast_ratio("#FFFFFF", "#C2410C") >= 4.5
    visible = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    for marker in SIMPLIFIED_MARKERS:
        assert marker not in visible
    assert 'lang="zh-Hant-TW"' in html
    assert {item[0] for item in FORMAT_SCHOOLS} >= {"ntu", "nthu"}
