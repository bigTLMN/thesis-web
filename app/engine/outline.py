from __future__ import annotations

import re
from typing import Any

from lxml import etree

from app.engine.xmlutil import attr, child, local, p_style, qn, text_of_paragraph

HEADING_STYLE_RE = re.compile(
    r"^(heading|標題|标题)\s*([1-9])$",
    re.I,
)
CHAPTER_RE = re.compile(
    r"^第[一二三四五六七八九十百千零〇0-9]+[章節节]"
)
FRONT_RE = re.compile(r"^(摘要|謝辭|謝词|目錄|目录|圖目錄|表目錄|誌謝)")


def _outline_lvl_value(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    if 0 <= value <= 8:
        return value + 1
    return None


def paragraph_outline_level(paragraph) -> int | None:
    ppr = child(paragraph, "w:pPr")
    outline = child(ppr, "w:outlineLvl") if ppr is not None else None
    return _outline_lvl_value(attr(outline, "w:val") if outline is not None else None)


def style_heading_level(styles, style_id: str | None) -> int | None:
    if styles is None or not style_id:
        return None
    for st in styles.findall(qn("w:style")):
        sid = attr(st, "w:styleId") or ""
        if sid != style_id:
            continue
        name_el = child(st, "w:name")
        name = attr(name_el, "w:val") if name_el is not None else None
        named = heading_level(name, "")
        if named:
            return named
        named = heading_level(sid, "")
        if named:
            return named
        ppr = child(st, "w:pPr")
        outline = child(ppr, "w:outlineLvl") if ppr is not None else None
        return _outline_lvl_value(attr(outline, "w:val") if outline is not None else None)
    return None


def heading_level(style: str | None, text: str) -> int | None:
    if style:
        m = HEADING_STYLE_RE.match(style.strip())
        if m:
            return int(m.group(2))
        if style.lower() in {"heading1", "1"}:
            return 1
        if style.lower() in {"heading2", "2"}:
            return 2
        if style.lower() in {"heading3", "3"}:
            return 3
    stripped = text.strip()
    if CHAPTER_RE.match(stripped):
        return 1
    if FRONT_RE.match(stripped):
        return 1
    return None


def paragraph_heading_level(paragraph, styles=None) -> int | None:
    text = text_of_paragraph(paragraph).strip()
    style = p_style(paragraph)
    level = heading_level(style, text)
    if level:
        return level
    outline = paragraph_outline_level(paragraph)
    if outline:
        return outline
    return style_heading_level(styles, style)


def build_outline(document_root: etree._Element, styles=None) -> list[dict[str, Any]]:
    body = document_root.find(qn("w:body"))
    if body is None:
        return []
    items: list[dict[str, Any]] = []
    idx = 0
    for node in body:
        if local(node) != "p":
            continue
        text = text_of_paragraph(node).strip()
        style = p_style(node)
        level = paragraph_heading_level(node, styles)
        if level and text:
            items.append(
                {
                    "paragraph": idx,
                    "level": level,
                    "style": style,
                    "text": text[:120],
                }
            )
        idx += 1
    return items


def chapter_for_paragraph(outline: list[dict[str, Any]], paragraph: int) -> str | None:
    current = None
    for item in outline:
        if item["paragraph"] > paragraph:
            break
        current = item["text"]
    return current


def iter_paragraphs(document_root: etree._Element) -> list[etree._Element]:
    body = document_root.find(qn("w:body"))
    if body is None:
        return []
    return [n for n in body if local(n) == "p"]
