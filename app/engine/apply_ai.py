from __future__ import annotations

import hashlib
import uuid
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

from app.engine.outline import iter_paragraphs, paragraph_heading_level
from app.engine.safety import inspect_zip_bytes
from app.engine.xmlutil import (
    M_NS,
    W_NS,
    child,
    local,
    paragraph_field_flags,
    parse_xml,
    qn,
    serialize_xml,
    text_of_paragraph,
)

WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

REASON_EMPTY = "空白段落無法套用 AI 建議。"
REASON_FIELD = "此段落含有 Word 功能變數，無法安全寫回。"
REASON_NOTE = "此段落含有註腳或章節附註參照，無法安全寫回。"
REASON_TRACKED = "此段落含有追蹤修訂，無法安全寫回。"
REASON_MATH = "此段落含有方程式，無法安全寫回。"
REASON_TEXTBOX = "此段落含有文字方塊，無法安全寫回。"
REASON_DRAWING = "此段落含有圖片或繪圖物件，無法安全寫回。"
REASON_HYPERLINK = "此段落含有超連結或內容控制項，無法安全寫回。"
REASON_NESTED = "此段落含有超連結或內容控制項，無法安全寫回。"
REASON_TABLE = "此段落位於複雜或不完整的表格儲存格中，無法安全寫回。"
REASON_NO_RUN = "此段落沒有可安全替換的文字格式，無法寫回。"
REASON_WRITE_MISMATCH = "寫回後段落文字與建議不符，已中止。"
WRITE_NOTE_COPY_ONLY = "含超連結或功能變數，AI 結果僅供複製參考（不自動覆寫）"
_WRITE_NOTE_BY_REASON = {
    REASON_EMPTY: "空白段落無法寫回，AI 結果僅供複製參考（不自動覆寫）",
    REASON_FIELD: WRITE_NOTE_COPY_ONLY,
    REASON_NOTE: "含註腳或章節附註，AI 結果僅供複製參考（不自動覆寫）",
    REASON_TRACKED: "含追蹤修訂，AI 結果僅供複製參考（不自動覆寫）",
    REASON_MATH: "含方程式，AI 結果僅供複製參考（不自動覆寫）",
    REASON_TEXTBOX: "含文字方塊，AI 結果僅供複製參考（不自動覆寫）",
    REASON_DRAWING: "含圖片或繪圖物件，AI 結果僅供複製參考（不自動覆寫）",
    REASON_HYPERLINK: WRITE_NOTE_COPY_ONLY,
    REASON_NESTED: WRITE_NOTE_COPY_ONLY,
    REASON_TABLE: "位於複雜表格儲存格，AI 結果僅供複製參考（不自動覆寫）",
    REASON_NO_RUN: "沒有可安全替換的文字格式，AI 結果僅供複製參考（不自動覆寫）",
}


def paragraph_text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_document(path: Path) -> tuple[bytes, dict[str, bytes], etree._Element, etree._Element | None]:
    data = path.read_bytes()
    zf = inspect_zip_bytes(data)
    try:
        names = [i.filename for i in zf.infolist()]
        parts = {name: zf.read(name) for name in names}
    finally:
        zf.close()
    document = parse_xml(parts["word/document.xml"])
    styles = parse_xml(parts["word/styles.xml"]) if "word/styles.xml" in parts else None
    return data, parts, document, styles


def body_paragraphs(document: etree._Element) -> list[etree._Element]:
    """Top-level w:p children of word/document.xml body, document order, 0-based."""
    return iter_paragraphs(document)


def _has_local(paragraph: etree._Element, names: set[str], namespace: str | None = W_NS) -> bool:
    for node in paragraph.iter():
        qname = etree.QName(node)
        if qname.localname in names and (namespace is None or qname.namespace == namespace):
            return True
    return False


def _inside_table_cell(paragraph: etree._Element) -> bool:
    parent = paragraph.getparent()
    while parent is not None:
        if local(parent) == "tc":
            return True
        parent = parent.getparent()
    return False


def _table_cell_plain(paragraph: etree._Element) -> bool:
    if not _inside_table_cell(paragraph):
        return True
    cell = paragraph.getparent()
    while cell is not None and local(cell) != "tc":
        cell = cell.getparent()
    if cell is None:
        return False
    if cell.find(".//" + qn("w:tbl")) is not None:
        return False
    return True


def _has_nested_container(paragraph: etree._Element) -> bool:
    return _has_local(paragraph, {"hyperlink", "sdt", "sdtContent", "smartTag", "customXml"})


def _has_nondirect_text(paragraph: etree._Element) -> bool:
    for node in paragraph.iter():
        qname = etree.QName(node)
        if qname.localname != "t" or qname.namespace != W_NS:
            continue
        parent = node.getparent()
        if parent is None or local(parent) != "r" or parent.getparent() is not paragraph:
            return True
    return False


def apply_eligibility(paragraph: etree._Element, *, in_open_field: bool = False) -> tuple[bool, str | None]:
    text = text_of_paragraph(paragraph).strip()
    if not text:
        return False, REASON_EMPTY
    if in_open_field or _has_local(paragraph, {"fldChar", "instrText", "fldSimple"}):
        return False, REASON_FIELD
    if _has_local(paragraph, {"footnoteReference", "endnoteReference"}):
        return False, REASON_NOTE
    if _has_local(paragraph, {"ins", "del"}):
        return False, REASON_TRACKED
    if _has_local(paragraph, {"oMath", "oMathPara"}, M_NS):
        return False, REASON_MATH
    if _has_local(paragraph, {"txbxContent"}):
        return False, REASON_TEXTBOX
    if _has_local(paragraph, {"drawing", "pict", "object"}):
        return False, REASON_DRAWING
    if paragraph.find(".//{%s}drawing" % WP_NS) is not None:
        return False, REASON_DRAWING
    if paragraph.find(".//{*}imagedata") is not None:
        return False, REASON_DRAWING
    if _has_nested_container(paragraph) or _has_nondirect_text(paragraph):
        return False, REASON_NESTED
    if not _table_cell_plain(paragraph):
        return False, REASON_TABLE
    if _first_text_run(paragraph) is None:
        return False, REASON_NO_RUN
    return True, None


def check_paragraph_writable(
    p_elem: etree._Element, *, in_open_field: bool = False
) -> tuple[bool, str | None]:
    """Return whether a paragraph can be safely overwritten with AI text."""
    can_apply, reason = apply_eligibility(p_elem, in_open_field=in_open_field)
    if can_apply:
        return True, None
    return False, _WRITE_NOTE_BY_REASON.get(reason or "", WRITE_NOTE_COPY_ONLY)


def _run_has_object(run: etree._Element) -> bool:
    for node in run.iter():
        name = local(node)
        qname = etree.QName(node)
        if name in {"drawing", "pict", "object", "txbxContent"}:
            return True
        if qname.namespace == M_NS and name in {"oMath", "oMathPara"}:
            return True
    return False


def _first_text_run(paragraph: etree._Element) -> etree._Element | None:
    for run in paragraph.findall(qn("w:r")):
        if _run_has_object(run):
            continue
        texts = [t for t in run.findall(qn("w:t"))]
        if any((t.text or "") for t in texts) or texts:
            if any((t.text or "").strip() or t.text for t in texts):
                return run
            if texts:
                return run
    for run in paragraph.findall(qn("w:r")):
        if not _run_has_object(run) and run.find(qn("w:t")) is not None:
            return run
    return None


def list_paragraphs(path: Path) -> list[dict[str, Any]]:
    _data, _parts, document, styles = load_document(path)
    paragraphs = body_paragraphs(document)
    flags = paragraph_field_flags(paragraphs)
    items: list[dict[str, Any]] = []
    for index, paragraph in enumerate(paragraphs):
        text = text_of_paragraph(paragraph)
        can_apply, reason = apply_eligibility(paragraph, in_open_field=flags[index])
        writable, write_note = check_paragraph_writable(paragraph, in_open_field=flags[index])
        items.append(
            {
                "paragraph_index": index,
                "text": text,
                "is_heading": paragraph_heading_level(paragraph, styles) is not None,
                "can_apply": can_apply,
                "apply_block_reason": reason,
                "writable": writable,
                "write_note": write_note,
            }
        )
    return items


def get_paragraph(path: Path, index: int) -> tuple[etree._Element, dict[str, Any], list[etree._Element]]:
    _data, _parts, document, styles = load_document(path)
    paragraphs = body_paragraphs(document)
    if index < 0 or index >= len(paragraphs):
        raise IndexError("段落編號超出範圍")
    paragraph = paragraphs[index]
    flags = paragraph_field_flags(paragraphs)
    can_apply, reason = apply_eligibility(paragraph, in_open_field=flags[index])
    writable, write_note = check_paragraph_writable(paragraph, in_open_field=flags[index])
    info = {
        "paragraph_index": index,
        "text": text_of_paragraph(paragraph),
        "is_heading": paragraph_heading_level(paragraph, styles) is not None,
        "can_apply": can_apply,
        "apply_block_reason": reason,
        "writable": writable,
        "write_note": write_note,
    }
    return paragraph, info, paragraphs


def _set_run_text(run: etree._Element, text: str) -> None:
    texts = run.findall(qn("w:t"))
    if not texts:
        node = etree.SubElement(run, qn("w:t"))
        texts = [node]
    first = texts[0]
    first.text = text
    if text[:1].isspace() or text[-1:].isspace():
        first.set(XML_SPACE, "preserve")
    for extra in texts[1:]:
        extra.text = None


def replace_paragraph_text(paragraph: etree._Element, new_text: str, *, in_open_field: bool = False) -> None:
    can_apply, reason = apply_eligibility(paragraph, in_open_field=in_open_field)
    if not can_apply:
        raise ValueError(reason or "此段落無法安全寫回")
    ppr = child(paragraph, "w:pPr")
    target = _first_text_run(paragraph)
    if target is None:
        raise ValueError(REASON_NO_RUN)
    _set_run_text(target, new_text)
    for run in paragraph.findall(qn("w:r")):
        if run is target or _run_has_object(run):
            continue
        for node in run.findall(qn("w:t")):
            node.text = None
    # Keep paragraph properties node attached if it existed.
    if ppr is not None and child(paragraph, "w:pPr") is None:
        paragraph.insert(0, ppr)
    if text_of_paragraph(paragraph) != new_text:
        raise RuntimeError(REASON_WRITE_MISMATCH)


def write_docx(parts: dict[str, bytes], document: etree._Element, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    updated = dict(parts)
    updated["word/document.xml"] = serialize_xml(document)
    tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex}.tmp")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for name, content in updated.items():
                zout.writestr(name, content)
        tmp.replace(dest)
        dest.chmod(0o600)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def apply_rewrites_to_docx(src: Path, dest: Path, replacements: list[tuple[int, str, str]]) -> None:
    """replacements: (paragraph_index, expected_original_text, suggested_text)."""
    if dest.resolve() == src.resolve():
        raise ValueError("拒絕覆寫來源檔")
    _data, parts, document, _styles = load_document(src)
    paragraphs = body_paragraphs(document)
    flags = paragraph_field_flags(paragraphs)
    for index, original, suggested in replacements:
        if index < 0 or index >= len(paragraphs):
            raise ValueError("段落編號超出範圍")
        paragraph = paragraphs[index]
        current = text_of_paragraph(paragraph)
        if current != original:
            raise RuntimeError("段落內容已變更")
        can_apply, reason = apply_eligibility(paragraph, in_open_field=flags[index])
        if not can_apply:
            raise ValueError(reason or "此段落無法安全寫回")
        replace_paragraph_text(paragraph, suggested, in_open_field=flags[index])
        if text_of_paragraph(paragraph) != suggested:
            raise RuntimeError(REASON_WRITE_MISMATCH)
    write_docx(parts, document, dest)
    # Validate result is a readable docx zip.
    inspect_zip_bytes(dest.read_bytes()).close()
    with zipfile.ZipFile(dest, "r") as zf:
        bad = zf.testzip()
        if bad:
            raise RuntimeError("產出檔案損毀")
        parse_xml(zf.read("word/document.xml"))
