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
_PRESET_SVG_ATTRS = (
    'xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" '
    'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true"'
)
_PRESET_ICONS = {
    "paper": (
        f'<svg class="lucide lucide-file preset-icon" {_PRESET_SVG_ATTRS}>'
        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
        '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
        "</svg>"
    ),
    "margins": (
        f'<svg class="lucide lucide-scan preset-icon" {_PRESET_SVG_ATTRS}>'
        '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/>'
        '<path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>'
        "</svg>"
    ),
    "fonts": (
        f'<svg class="lucide lucide-type preset-icon" {_PRESET_SVG_ATTRS}>'
        '<polyline points="4 7 4 4 20 4 20 7"/><line x1="9" x2="15" y1="20" y2="20"/>'
        '<line x1="12" x2="12" y1="4" y2="20"/>'
        "</svg>"
    ),
    "body-size": (
        f'<svg class="lucide lucide-a-large-small preset-icon" {_PRESET_SVG_ATTRS}>'
        '<path d="M21 14h-5"/><path d="M16 16v-3.5a2.5 2.5 0 0 1 5 0V16"/>'
        '<path d="M4.5 13h6"/><path d="m3 16 4.5-9 4.5 9"/>'
        "</svg>"
    ),
    "line-spacing": (
        f'<svg class="lucide lucide-align-justify preset-icon" {_PRESET_SVG_ATTRS}>'
        '<path d="M3 12h18"/><path d="M3 18h18"/><path d="M3 6h18"/>'
        "</svg>"
    ),
    "headings": (
        f'<svg class="lucide lucide-heading preset-icon" {_PRESET_SVG_ATTRS}>'
        '<path d="M6 12h12"/><path d="M6 20V4"/><path d="M18 20V4"/>'
        "</svg>"
    ),
    "page-numbers": (
        f'<svg class="lucide lucide-hash preset-icon" {_PRESET_SVG_ATTRS}>'
        '<line x1="4" x2="20" y1="9" y2="9"/><line x1="4" x2="20" y1="15" y2="15"/>'
        '<line x1="10" x2="8" y1="3" y2="21"/><line x1="16" x2="14" y1="3" y2="21"/>'
        "</svg>"
    ),
}
PRESET_CSS = (
    f'<style id="{PRESET_STYLE_ID}">'
    f"#{PRESET_SECTION_ID}{{max-width:100%;border-color:#c9d9ee;padding:12px;margin:8px 0}}"
    f"#{PRESET_SECTION_ID} h2{{margin:0 0 4px;overflow-wrap:anywhere;font-size:1.05rem}}"
    f"#{PRESET_SECTION_ID} .preset-note{{margin:0 0 8px;color:#3e4c59;font-size:.88rem}}"
    f"#{PRESET_SECTION_ID} dl{{display:grid;grid-template-columns:minmax(0,1fr);"
    "gap:6px;margin:10px 0 0}"
    f"#{PRESET_SECTION_ID} .preset-item{{display:grid;grid-template-columns:minmax(0,1fr);"
    "grid-template-rows:auto auto;row-gap:2px;align-items:center;background:#f4f7fc;"
    "border-radius:8px;padding:8px 10px;min-width:0}"
    f"#{PRESET_SECTION_ID} dt{{display:flex;align-items:center;gap:8px;color:#3e4c59;"
    "font-size:.8rem;line-height:1.25}"
    f"#{PRESET_SECTION_ID} .preset-icon{{color:#1d4e89;flex-shrink:0}}"
    f"#{PRESET_SECTION_ID} dd{{margin:0;padding-left:28px;font-weight:600;"
    "overflow-wrap:anywhere;line-height:1.3}"
    f"#{PRESET_SECTION_ID} .preset-apply{{display:flex;align-items:center;justify-content:center;"
    "width:100%;min-height:48px;padding:10px 16px;background:#B83B08;color:#fff;"
    "border-radius:8px;font-weight:700;box-sizing:border-box}"
    f"#{PRESET_SECTION_ID} .preset-apply:hover{{text-decoration:none;opacity:.94;color:#fff}}"
    f"#{PRESET_SECTION_ID} .preset-format-link{{margin:8px 0 0;overflow-wrap:anywhere}}"
    f"#{PRESET_SECTION_ID} .preset-format-link a{{display:inline-flex;align-items:center;"
    "min-height:44px;min-width:44px;color:#1d4e89;font-weight:600}"
    "@media (min-width:641px){"
    f"#{PRESET_SECTION_ID} dl{{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}"
    f"#{PRESET_SECTION_ID} .preset-apply{{width:auto;min-width:220px}}"
    "}"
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


def _cm_number(mm: Any) -> str:
    value = Decimal(str(mm)) / Decimal(10)
    text = format(value.normalize(), "f")
    if "." not in text:
        text += ".0"
    return text


def _cm(mm: Any) -> str:
    return f"{_cm_number(mm)} cm"


def _cm_zh(mm: Any) -> str:
    return f"{_cm_number(mm)} 公分"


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


def _margin_values_mm(page: dict[str, Any]) -> tuple[Any, Any, Any, Any]:
    return (
        page["margin_top_mm"],
        page["margin_bottom_mm"],
        page["margin_left_mm"],
        page["margin_right_mm"],
    )


def school_preset_display_rows(profile: dict[str, Any]) -> list[tuple[str, str, str]]:
    rows = preset_spec_rows(profile)
    page = profile["page"]
    top, bottom, left, right = _margin_values_mm(page)
    if len({_cm_number(top), _cm_number(bottom), _cm_number(left), _cm_number(right)}) == 1:
        margin_text = f"四邊 {_cm_zh(top)}"
    else:
        margin_text = (
            f"上 {_cm_zh(top)}、下 {_cm_zh(bottom)}、左 {_cm_zh(left)}、右 {_cm_zh(right)}"
        )
    display: list[tuple[str, str, str]] = []
    for key, name, value in rows:
        if key == "margins":
            display.append((key, name, margin_text))
        else:
            display.append((key, name, value.replace(" cm", " 公分") if " cm" in value else value))
    return display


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
        rows = school_preset_display_rows(profile)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, json.JSONDecodeError):
        return ""
    esc = html_lib.escape
    items = "".join(
        f'<div class="preset-item" data-spec="{esc(key)}">'
        f"<dt>{_PRESET_ICONS.get(key, '')}{esc(name)}</dt><dd>{esc(value)}</dd></div>"
        for key, name, value in rows
    )
    return (
        f'<section id="{PRESET_SECTION_ID}" data-preset="{esc(preset_id)}" '
        f'aria-labelledby="{PRESET_SECTION_ID}-title">'
        f'<h2 id="{PRESET_SECTION_ID}-title">論文格式參考預設</h2>'
        f'<p class="preset-note">僅供參考，請依系所規定調整</p>'
        f'<a class="btn preset-apply" data-preset-apply="{esc(preset_id)}" '
        f'href="{esc(preset_href(preset_id))}">套用預設並健檢</a>'
        + _format_page_link(preset_id)
        + f"<dl>{items}</dl>"
        + "</section>"
    )


def _format_page_link(preset_id: str) -> str:
    slug = FORMAT_SLUG_BY_PRESET.get(preset_id)
    if not slug:
        return ""
    esc = html_lib.escape
    return (
        f'<p class="preset-format-link"><a href="/formats/{esc(slug)}/">'
        "查看格式參考預設</a></p>"
    )
