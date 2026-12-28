from __future__ import annotations

import html as html_lib
import json
import re
from decimal import Decimal
from typing import Any

from app.engine.profile import load_builtin

# 只對應 repo 內既有的各校參考預設；規格數值一律從 profiles/*.json 讀取。
SCHOOL_PRESET_BY_NAME: dict[str, str] = {
    "國立臺灣大學": "ntu-thesis",
    "國立清華大學": "nthu-thesis",
    "國立陽明交通大學": "nycu-thesis",
    "國立成功大學": "ncku-thesis",
    "國立政治大學": "nccu-thesis",
    "國立中興大學": "nchu-thesis",
    "國立中山大學": "nsysu-thesis",
    "國立中央大學": "ncu-thesis",
    "國立中正大學": "ccu-thesis",
    "國立臺灣師範大學": "ntnu-thesis",
    "國立臺灣科技大學": "ntust-thesis",
    "國立臺北科技大學": "ntut-thesis",
}

# 學校參考預設 id -> 可讀網址格式檢查頁 slug（/formats/<slug>/）。
FORMAT_SLUG_BY_PRESET: dict[str, str] = {
    preset_id: preset_id.removesuffix("-thesis") for preset_id in SCHOOL_PRESET_BY_NAME.values()
}

PRESET_SECTION_ID = "school-format-preset"
PRESET_STYLE_ID = "school-format-preset-style"
PRESET_CSS = (
    f'<style id="{PRESET_STYLE_ID}">'
    f"#{PRESET_SECTION_ID}{{max-width:100%;border-color:#c9d9ee}}"
    f"#{PRESET_SECTION_ID} h2{{margin:0 0 6px;overflow-wrap:anywhere}}"
    f"#{PRESET_SECTION_ID} .preset-note{{margin:0 0 12px;color:#5f6b7a;font-size:.92rem}}"
    f"#{PRESET_SECTION_ID} dl{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));"
    "gap:10px;margin:0 0 14px}"
    f"#{PRESET_SECTION_ID} .preset-item{{background:#f4f7fc;border-radius:8px;padding:10px 12px;min-width:0}}"
    f"#{PRESET_SECTION_ID} dt{{color:#5f6b7a;font-size:.85rem}}"
    f"#{PRESET_SECTION_ID} dd{{margin:2px 0 0;font-weight:600;overflow-wrap:anywhere}}"
    f"#{PRESET_SECTION_ID} .preset-format-link{{margin:10px 0 0;overflow-wrap:anywhere}}"
    "</style>"
)

_PAGE_FMT_LABELS = {"lowerRoman": "小寫羅馬數字", "upperRoman": "大寫羅馬數字", "decimal": "阿拉伯數字"}


def _norm(name: str) -> str:
    return re.sub(r"\s+", "", (name or "").replace("臺", "台"))


_PRESET_BY_NORMALIZED = {_norm(name): pid for name, pid in SCHOOL_PRESET_BY_NAME.items()}


def preset_id_for_school(school_name: str) -> str | None:
    return _PRESET_BY_NORMALIZED.get(_norm(school_name))


def _num(value: Any) -> str:
    number = Decimal(str(value)).normalize()
    return format(number, "f")


def _cm(mm: Any) -> str:
    value = Decimal(str(mm)) / Decimal(10)
    text = format(value.normalize(), "f")
    if "." not in text:
        text += ".0"
    return f"{text} cm"


def _spacing(value: Any) -> str:
    text = _num(value)
    if "." not in text:
        text += ".0"
    return f"{text} 倍行距"


def preset_spec_rows(profile: dict[str, Any]) -> list[tuple[str, str, str]]:
    page = profile["page"]
    fonts = profile["fonts"]
    body = profile["body"]
    rows: list[tuple[str, str, str]] = [
        ("paper", "紙張", str(page["paper"])),
        (
            "margins",
            "邊界",
            f"上 {_cm(page['margin_top_mm'])}、下 {_cm(page['margin_bottom_mm'])}、"
            f"左 {_cm(page['margin_left_mm'])}、右 {_cm(page['margin_right_mm'])}",
        ),
        ("fonts", "字體", f"中文 {fonts['eastAsia']}、英文 {fonts['ascii']}"),
        ("body-size", "內文字級", f"{_num(body['size_pt'])} pt"),
    ]
    if body.get("line_rule", "auto") == "auto":
        rows.append(("line-spacing", "內文行距", _spacing(body["line_spacing"])))
    headings = profile.get("headings") or []
    if headings:
        parts = []
        for item in headings:
            weight = " 粗體" if item.get("bold") else ""
            parts.append(f"第 {_num(item['level'])} 層 {_num(item['size_pt'])} pt{weight}")
        rows.append(("headings", "標題", "、".join(parts)))
    sections = profile.get("sections") or {}
    front = _PAGE_FMT_LABELS.get(str(sections.get("front_page_fmt") or ""))
    main = _PAGE_FMT_LABELS.get(str(sections.get("body_page_fmt") or ""))
    if front and main:
        rows.append(("page-numbers", "頁碼", f"前置頁{front}、本文{main}"))
    return rows


def preset_href(preset_id: str) -> str:
    return f"/?preset={preset_id}#upload"


def render_school_preset(school_name: str) -> str:
    preset_id = preset_id_for_school(school_name)
    if preset_id is None:
        return ""
    try:
        profile = load_builtin(preset_id)
        if profile.get("id") != preset_id:
            return ""
        rows = preset_spec_rows(profile)
        label = str(profile["name"])
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, json.JSONDecodeError):
        return ""
    esc = html_lib.escape
    items = "".join(
        f'<div class="preset-item" data-spec="{key}"><dt>{esc(name)}</dt><dd>{esc(value)}</dd></div>'
        for key, name, value in rows
    )
    return (
        f'<section id="{PRESET_SECTION_ID}" data-preset="{esc(preset_id)}" '
        f'aria-labelledby="{PRESET_SECTION_ID}-title">'
        f'<h2 id="{PRESET_SECTION_ID}-title">{esc(school_name)}論文格式參考預設</h2>'
        f'<p class="preset-note">以下為本站「{esc(label)}」的檢查設定，並非系所正式規定，'
        "可依系所規範微調。</p>"
        f"<dl>{items}</dl>"
        f'<a class="btn" data-preset-apply="{esc(preset_id)}" href="{esc(preset_href(preset_id))}">'
        f"一鍵套用{esc(label)}開始健檢</a>"
        + _format_page_link(preset_id, school_name)
        + "</section>"
    )


def _format_page_link(preset_id: str, school_name: str) -> str:
    slug = FORMAT_SLUG_BY_PRESET.get(preset_id)
    if not slug:
        return ""
    esc = html_lib.escape
    return (
        f'<p class="preset-format-link"><a href="/formats/{esc(slug)}/">'
        f"查看{esc(school_name)}論文格式檢查頁</a></p>"
    )
