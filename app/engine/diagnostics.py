from __future__ import annotations

import re
from typing import Any

from app.engine.punctuation import CJK_RE, has_cjk
from app.engine.xmlutil import text_of_paragraph

EN_WORD_RE = re.compile(r"[A-Za-z]+")
CAPTION_LINE_RE = re.compile(
    r"^\s*(?:"
    r"(?P<zh>圖|表)\s*(?P<zhnum>\d+(?:[-.]\d+)?)"
    r"|"
    r"(?P<en>Figure|Fig\.?|Table)\s*(?P<ennum>\d+(?:[-.]\d+)?)"
    r")",
    re.I,
)
CHAPTER_NUM_RE = re.compile(r"^(\d+)([-.])(\d+)$")
DOUBLE_SPACE_CJK_RE = re.compile(
    r"[\u3400-\u9fff\uF900-\uFAFF][ \t\u00a0\u3000]{2,}[\u3400-\u9fff\uF900-\uFAFF]"
)


def _paragraph_text(paragraph: Any) -> str:
    if paragraph is None:
        return ""
    if isinstance(paragraph, str):
        return paragraph
    if isinstance(paragraph, dict):
        return str(paragraph.get("text") or "")
    try:
        return text_of_paragraph(paragraph)
    except Exception:
        return str(paragraph)


def count_words(text: str) -> tuple[int, int]:
    raw = text or ""
    cjk_chars = len(CJK_RE.findall(raw))
    en_words = len(EN_WORD_RE.findall(raw))
    return cjk_chars, en_words


def has_cjk_double_space(text: str) -> bool:
    return bool(text) and has_cjk(text) and bool(DOUBLE_SPACE_CJK_RE.search(text))


def _series_name(match: re.Match[str]) -> str:
    zh = match.group("zh")
    if zh:
        return zh
    en = (match.group("en") or "").rstrip(".").lower()
    if en in {"figure", "fig"}:
        return "Figure"
    return "Table"


def _caption_number(match: re.Match[str]) -> str:
    return match.group("zhnum") or match.group("ennum") or ""


def _numbering_style(number: str) -> str:
    return "chapter" if CHAPTER_NUM_RE.match(number) else "simple"


def _parse_chapter_number(number: str) -> tuple[int, str, int] | None:
    m = CHAPTER_NUM_RE.match(number)
    if not m:
        return None
    return int(m.group(1)), m.group(2), int(m.group(3))


def _detect_captions(texts: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for i, text in enumerate(texts):
        stripped = (text or "").strip()
        if not stripped:
            continue
        match = CAPTION_LINE_RE.match(stripped)
        if not match:
            continue
        number = _caption_number(match)
        if not number:
            continue
        items.append(
            {
                "series": _series_name(match),
                "number": number,
                "paragraph": i,
                "text": stripped[:200],
            }
        )
    return items


def _issue(
    *,
    kind: str,
    series: str,
    expected: str,
    found: str,
    paragraph: int,
    message: str,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "series": series,
        "expected": expected,
        "found": found,
        "paragraph": paragraph,
        "message": message,
    }


def _continuity_for_sequence(
    series: str,
    rows: list[tuple[int, str, int]],
    *,
    format_number,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    seen: dict[int, int] = {}
    last_max: int | None = None
    for value, raw, paragraph in rows:
        label = f"{series} {format_number(value)}"
        if value in seen:
            issues.append(
                _issue(
                    kind="duplicate",
                    series=series,
                    expected=format_number(value),
                    found=raw,
                    paragraph=paragraph,
                    message=f"{series}編號重複：{label} 出現不只一次。",
                )
            )
            continue
        expected_next = 1 if last_max is None else last_max + 1
        if value > expected_next:
            issues.append(
                _issue(
                    kind="skip",
                    series=series,
                    expected=format_number(expected_next),
                    found=raw,
                    paragraph=paragraph,
                    message=(
                        f"{series}編號跳號：預期 {series} {format_number(expected_next)}，"
                        f"實際出現 {series} {raw}。"
                    ),
                )
            )
        seen[value] = paragraph
        last_max = value if last_max is None else max(last_max, value)
    return issues


def _caption_issues(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in items:
        key = (item["series"], _numbering_style(item["number"]))
        grouped.setdefault(key, []).append(item)

    issues: list[dict[str, Any]] = []
    for (series, style), rows in grouped.items():
        if style == "simple":
            sequence = []
            for item in rows:
                if not str(item["number"]).isdigit():
                    continue
                sequence.append((int(item["number"]), item["number"], item["paragraph"]))
            issues.extend(
                _continuity_for_sequence(series, sequence, format_number=lambda n: str(n))
            )
            continue
        by_chapter: dict[int, list[tuple[int, str, int]]] = {}
        separators: dict[int, str] = {}
        for item in rows:
            parsed = _parse_chapter_number(item["number"])
            if not parsed:
                continue
            chapter, sep, index = parsed
            separators.setdefault(chapter, sep)
            by_chapter.setdefault(chapter, []).append((index, item["number"], item["paragraph"]))
        for chapter, sequence in by_chapter.items():
            sep = separators.get(chapter, "-")
            issues.extend(
                _continuity_for_sequence(
                    series,
                    sequence,
                    format_number=lambda n, chapter=chapter, sep=sep: f"{chapter}{sep}{n}",
                )
            )
    issues.sort(key=lambda row: (row["paragraph"], row["series"], row["kind"]))
    return issues


def _chapter_spans(outline: list[dict[str, Any]], paragraph_count: int) -> list[dict[str, Any]]:
    items = [item for item in (outline or []) if isinstance(item, dict)]
    spans: list[dict[str, Any]] = []
    for i, item in enumerate(items):
        start = int(item.get("paragraph") or 0)
        end = paragraph_count
        if i + 1 < len(items):
            end = int(items[i + 1].get("paragraph") or paragraph_count)
        start = max(0, min(start, paragraph_count))
        end = max(start, min(end, paragraph_count))
        spans.append(
            {
                "title": str(item.get("text") or ""),
                "level": int(item.get("level") or 1),
                "start": start,
                "end": end,
            }
        )
    return spans


def analyze_diagnostics(paragraphs, outline) -> dict[str, Any]:
    texts = [_paragraph_text(p) for p in (paragraphs or [])]
    cjk_chars = 0
    en_words = 0
    non_empty = 0
    per_para: list[tuple[int, int, bool]] = []
    for text in texts:
        cjk, en = count_words(text)
        nonempty = bool((text or "").strip())
        per_para.append((cjk, en, nonempty))
        cjk_chars += cjk
        en_words += en
        if nonempty:
            non_empty += 1
    total_words = cjk_chars + en_words
    chapters = []
    for span in _chapter_spans(outline or [], len(texts)):
        ch_cjk = 0
        ch_en = 0
        para_count = 0
        for idx in range(span["start"], span["end"]):
            cjk, en, _nonempty = per_para[idx]
            ch_cjk += cjk
            ch_en += en
            para_count += 1
        ch_total = ch_cjk + ch_en
        pct = round((100.0 * ch_total / total_words), 1) if total_words else 0.0
        chapters.append(
            {
                "title": span["title"],
                "level": span["level"],
                "cjk_chars": ch_cjk,
                "en_words": ch_en,
                "total_words": ch_total,
                "paragraph_count": para_count,
                "start_paragraph": span["start"],
                "pct": pct,
            }
        )

    items = _detect_captions(texts)
    figure_count = sum(1 for item in items if item["series"] in {"圖", "Figure"})
    table_count = sum(1 for item in items if item["series"] in {"表", "Table"})
    return {
        "stats": {
            "cjk_chars": cjk_chars,
            "en_words": en_words,
            "total_words": total_words,
            "non_empty_paragraphs": non_empty,
            "estimated_pages": max(1, round(total_words / 650)),
            "reading_minutes": max(1, round(total_words / 400)),
            "chapters": chapters,
        },
        "captions": {
            "figure_count": figure_count,
            "table_count": table_count,
            "items": items,
            "issues": _caption_issues(items),
        },
    }
