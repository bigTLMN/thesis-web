from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path
from typing import Any, Iterable

from lxml import etree

from app.config import R_NS, W_NS
from app.engine.inspect import TWIPS_PER_MM, inspect_docx
from app.engine.outline import iter_paragraphs, paragraph_heading_level
from app.engine.punctuation import convert_chinese_punctuation, has_cjk
from app.engine.safety import inspect_zip_bytes
from app.engine.xmlutil import (
    attr,
    child,
    ensure_child,
    inside_math,
    inside_textbox,
    is_wordprocessing_text,
    iter_wordprocessing_text,
    local,
    paragraph_field_flags,
    parse_xml,
    qn,
    serialize_xml,
    text_of_paragraph,
)

CATEGORY_RULES = {
    "page": {"page-size", "margin-top", "margin-bottom", "margin-left", "margin-right"},
    "fonts": {"docdefaults-fonts", "run-fonts", "styles-missing"},
    "body": {"docdefaults-size", "docdefaults-spacing", "run-size", "para-spacing"},
    "headings": None,  # prefix match
    "punct": {"punct-fullwidth"},
    "sections": {"sections-pgnum"},
}


def _selected_findings(
    findings: list[dict[str, Any]], selected_ids: Iterable[str] | None
) -> list[dict[str, Any]]:
    autofixable = [f for f in findings if f.get("autofixable")]
    if selected_ids is None:
        return autofixable
    selected = set(selected_ids)
    if not selected:
        return []
    return [f for f in autofixable if f["id"] in selected]


def _selected_rule_ids(findings: list[dict[str, Any]], selected_ids: Iterable[str] | None) -> set[str]:
    return {f["rule_id"] for f in _selected_findings(findings, selected_ids)}


def fix_docx(
    src: str | Path,
    dest: str | Path,
    rules: dict[str, Any],
    findings: list[dict[str, Any]],
    selected_ids: list[str] | None = None,
) -> dict[str, Any]:
    src = Path(src)
    dest = Path(dest)
    if dest.resolve() == src.resolve():
        raise ValueError("拒絕覆寫原檔")
    dest.parent.mkdir(parents=True, exist_ok=True)
    selected_findings = _selected_findings(findings, selected_ids)
    rule_ids = {f["rule_id"] for f in selected_findings}
    data = src.read_bytes()
    inspect_zip_bytes(data)

    with zipfile.ZipFile(io.BytesIO(data), "r") as zin:
        names = [i.filename for i in zin.infolist()]
        parts = {name: zin.read(name) for name in names}

    document = parse_xml(parts["word/document.xml"])
    styles = parse_xml(parts["word/styles.xml"]) if "word/styles.xml" in parts else None

    apply_page = any(r.startswith("margin-") or r == "page-size" for r in rule_ids)
    apply_fonts = bool(rule_ids & {"docdefaults-fonts", "run-fonts", "styles-missing"})
    apply_default_size = "docdefaults-size" in rule_ids
    apply_default_spacing = "docdefaults-spacing" in rule_ids
    apply_run_size = "run-size" in rule_ids
    apply_para_spacing = "para-spacing" in rule_ids
    heading_style_ops, heading_para_ops = _heading_ops(selected_findings)
    apply_headings = bool(heading_style_ops or heading_para_ops)
    apply_punct = "punct-fullwidth" in rule_ids
    apply_sections = "sections-pgnum" in rule_ids
    styles_created = False

    if apply_page:
        _fix_page(document, rules, selected_findings)
    if apply_fonts or apply_default_size or apply_default_spacing or apply_headings:
        if styles is None:
            styles = _minimal_styles()
            styles_created = True
        if apply_fonts or apply_default_size or apply_default_spacing:
            _fix_doc_defaults(
                styles,
                rules,
                fonts=apply_fonts,
                size=apply_default_size,
                spacing=apply_default_spacing,
            )
        if heading_style_ops:
            _fix_heading_styles(styles, rules, heading_style_ops)
    paragraphs = iter_paragraphs(document)
    if apply_fonts or apply_run_size or apply_para_spacing or apply_headings or apply_punct:
        _fix_paragraphs(
            paragraphs,
            rules,
            styles=styles,
            fonts=apply_fonts,
            run_size=apply_run_size,
            para_spacing=apply_para_spacing,
            heading_para_ops=heading_para_ops,
            punct=apply_punct,
        )
    if apply_sections:
        _fix_sections_if_safe(document, parts, rules)

    parts["word/document.xml"] = serialize_xml(document)
    styles_dirty = bool(
        styles_created
        or apply_fonts
        or apply_default_size
        or apply_default_spacing
        or heading_style_ops
    )
    if styles is not None and styles_dirty:
        parts["word/styles.xml"] = serialize_xml(styles)
        if styles_created:
            _ensure_styles_package(parts)

    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, content in parts.items():
            zout.writestr(name, content)
    shutil.move(tmp, dest)

    report = inspect_docx(dest, rules, phase="reinspect")
    return report


def _twips(mm: float) -> str:
    return str(int(round(float(mm) * TWIPS_PER_MM)))


_MARGIN_RULES = {
    "margin-top": ("top", "margin_top_mm"),
    "margin-bottom": ("bottom", "margin_bottom_mm"),
    "margin-left": ("left", "margin_left_mm"),
    "margin-right": ("right", "margin_right_mm"),
}

# Word defaults: 1 inch margins, 0.5 inch header/footer, no gutter.
_PGMAR_DEFAULTS = (
    ("top", "1440"),
    ("right", "1440"),
    ("bottom", "1440"),
    ("left", "1440"),
    ("header", "720"),
    ("footer", "720"),
    ("gutter", "0"),
)

_SECTPR_BEFORE_PGMAR = {
    "headerReference",
    "footerReference",
    "footnotePr",
    "endnotePr",
    "type",
    "pgSz",
}


def _fill_pgmar_defaults(pgmar: etree._Element) -> None:
    for name, value in _PGMAR_DEFAULTS:
        if pgmar.get(qn(f"w:{name}")) is None:
            pgmar.set(qn(f"w:{name}"), value)


def _place_pgmar(sect: etree._Element, pgmar: etree._Element) -> None:
    parent = pgmar.getparent()
    if parent is sect:
        sect.remove(pgmar)
    insert_at = 0
    for i, node in enumerate(list(sect)):
        if local(node) in _SECTPR_BEFORE_PGMAR:
            insert_at = i + 1
    sect.insert(insert_at, pgmar)


def _ensure_pgmar(sect: etree._Element) -> etree._Element:
    pgmar = child(sect, "w:pgMar")
    if pgmar is None:
        pgmar = etree.Element(qn("w:pgMar"))
    _place_pgmar(sect, pgmar)
    _fill_pgmar_defaults(pgmar)
    return pgmar


def _fix_page(
    document: etree._Element,
    rules: dict[str, Any],
    selected_findings: list[dict[str, Any]],
) -> None:
    page = rules["page"]
    sects = list(document.findall(".//" + qn("w:sectPr")))
    for finding in selected_findings:
        rule_id = finding.get("rule_id")
        if rule_id != "page-size" and rule_id not in _MARGIN_RULES:
            continue
        section = (finding.get("location") or {}).get("section")
        if section is None:
            continue
        try:
            index = int(section)
        except (TypeError, ValueError):
            continue
        if index < 0 or index >= len(sects):
            continue
        sect = sects[index]
        if rule_id == "page-size":
            pgsz = ensure_child(sect, "w:pgSz")
            pgsz.set(qn("w:w"), "11906")
            pgsz.set(qn("w:h"), "16838")
            continue
        side, key = _MARGIN_RULES[rule_id]
        pgmar = _ensure_pgmar(sect)
        pgmar.set(qn(f"w:{side}"), _twips(page[key]))


def _clear_theme_fonts(rf: etree._Element) -> None:
    for key in list(rf.attrib):
        if etree.QName(key).localname.lower().endswith("theme"):
            del rf.attrib[key]


def _set_rfonts(rpr: etree._Element, fonts: dict[str, Any]) -> None:
    rf = ensure_child(rpr, "w:rFonts")
    _clear_theme_fonts(rf)
    rf.set(qn("w:eastAsia"), fonts["eastAsia"])
    rf.set(qn("w:ascii"), fonts["ascii"])
    rf.set(qn("w:hAnsi"), fonts.get("hAnsi") or fonts["ascii"])
    rf.set(qn("w:cs"), fonts.get("cs") or fonts["ascii"])


def _set_size(rpr: etree._Element, size_pt: float) -> None:
    half = str(int(round(float(size_pt) * 2)))
    sz = ensure_child(rpr, "w:sz")
    sz.set(qn("w:val"), half)
    szcs = ensure_child(rpr, "w:szCs")
    szcs.set(qn("w:val"), half)


def _set_bold(rpr: etree._Element, bold: bool) -> None:
    b = child(rpr, "w:b")
    if bold:
        if b is None:
            b = etree.SubElement(rpr, qn("w:b"))
        b.set(qn("w:val"), "true")
    elif b is not None:
        rpr.remove(b)


def _heading_ops(
    selected_findings: list[dict[str, Any]],
) -> tuple[dict[int, set[str]], dict[int, set[str]]]:
    style_ops: dict[int, set[str]] = {}
    para_ops: dict[int, set[str]] = {}
    for finding in selected_findings:
        rule_id = finding.get("rule_id") or ""
        location = finding.get("location") or {}
        if rule_id.startswith("heading-style-"):
            try:
                level = int(rule_id.rsplit("-", 1)[-1])
            except ValueError:
                continue
            style_ops.setdefault(level, set()).update({"style-size", "style-bold"})
        elif rule_id.startswith("heading-run-size-") or rule_id.startswith("heading-run-bold-"):
            paragraph = location.get("paragraph")
            if paragraph is None:
                continue
            try:
                index = int(paragraph)
            except (TypeError, ValueError):
                continue
            if rule_id.startswith("heading-run-size-"):
                para_ops.setdefault(index, set()).add("run-size")
            else:
                para_ops.setdefault(index, set()).add("run-bold")
    return style_ops, para_ops


def _normal_style(styles: etree._Element) -> etree._Element | None:
    for st in styles.findall(qn("w:style")):
        if attr(st, "w:styleId") in {"Normal", "a", "內文"}:
            return st
    return None


def _fix_doc_defaults(
    styles: etree._Element,
    rules: dict[str, Any],
    fonts: bool,
    size: bool,
    spacing: bool,
) -> None:
    defaults = styles.find(qn("w:docDefaults"))
    if defaults is None:
        defaults = etree.Element(qn("w:docDefaults"))
        styles.insert(0, defaults)
    rpr_default = ensure_child(defaults, "w:rPrDefault")
    rpr = ensure_child(rpr_default, "w:rPr")
    ppr_default = ensure_child(defaults, "w:pPrDefault")
    ppr = ensure_child(ppr_default, "w:pPr")
    if fonts:
        _set_rfonts(rpr, rules["fonts"])
        for st in styles.findall(qn("w:style")):
            st_rpr = child(st, "w:rPr")
            if st_rpr is None:
                st_rpr = etree.SubElement(st, qn("w:rPr"))
            _set_rfonts(st_rpr, rules["fonts"])
        for nested_rpr in styles.findall(".//" + qn("w:rPr")):
            _set_rfonts(nested_rpr, rules["fonts"])
    if size:
        _set_size(rpr, rules["body"]["size_pt"])
    if spacing:
        sp = ensure_child(ppr, "w:spacing")
        sp.set(qn("w:line"), str(int(float(rules["body"]["line_spacing"]) * 240)))
        sp.set(qn("w:lineRule"), rules["body"].get("line_rule") or "auto")
    if size or spacing or fonts:
        normal = _normal_style(styles)
        if normal is not None:
            if size or fonts:
                nrpr = child(normal, "w:rPr")
                if nrpr is None:
                    nrpr = etree.SubElement(normal, qn("w:rPr"))
                if size:
                    _set_size(nrpr, rules["body"]["size_pt"])
                if fonts:
                    _set_rfonts(nrpr, rules["fonts"])
            if spacing:
                nppr = child(normal, "w:pPr")
                if nppr is None:
                    nppr = etree.SubElement(normal, qn("w:pPr"))
                nsp = ensure_child(nppr, "w:spacing")
                nsp.set(qn("w:line"), str(int(float(rules["body"]["line_spacing"]) * 240)))
                nsp.set(qn("w:lineRule"), "auto")


def _heading_style(styles: etree._Element, level: int) -> etree._Element | None:
    for st in styles.findall(qn("w:style")):
        sid = attr(st, "w:styleId") or ""
        name_el = child(st, "w:name")
        name = attr(name_el, "w:val") or ""
        if sid in {f"Heading{level}", str(level)} or name.lower() in {
            f"heading {level}",
            f"標題 {level}",
        }:
            return st
    return None


def _fix_heading_styles(
    styles: etree._Element,
    rules: dict[str, Any],
    heading_ops: dict[int, set[str]],
) -> None:
    heading_map = {int(h["level"]): h for h in rules.get("headings", [])}
    for level, ops in heading_ops.items():
        if not ({"style-size", "style-bold"} & ops):
            continue
        spec = heading_map.get(level)
        if spec is None:
            continue
        target = _heading_style(styles, level)
        if target is None:
            continue
        rpr = child(target, "w:rPr")
        if rpr is None:
            rpr = etree.SubElement(target, qn("w:rPr"))
        if "style-size" in ops:
            _set_size(rpr, spec["size_pt"])
        if "style-bold" in ops:
            _set_bold(rpr, bool(spec.get("bold", True)))


def _inside_instr_text(node: etree._Element) -> bool:
    parent = node.getparent()
    while parent is not None:
        if local(parent) == "instrText" and etree.QName(parent).namespace == W_NS:
            return True
        parent = parent.getparent()
    return False


def _fix_paragraph_punctuation(p: etree._Element) -> None:
    nodes = [
        n
        for n in iter_wordprocessing_text(p)
        if is_wordprocessing_text(n)
        and not inside_math(n)
        and not inside_textbox(n)
        and not _inside_instr_text(n)
    ]
    if not nodes:
        return
    full = "".join(n.text or "" for n in nodes)
    converted = convert_chinese_punctuation(full)
    if converted == full or len(converted) != len(full):
        return
    offset = 0
    for node in nodes:
        text = node.text or ""
        node.text = converted[offset : offset + len(text)]
        offset += len(text)


def _ensure_run_rpr(run: etree._Element) -> etree._Element:
    rpr = child(run, "w:rPr")
    if rpr is None:
        rpr = etree.Element(qn("w:rPr"))
        run.insert(0, rpr)
    return rpr


def _fix_paragraphs(
    paragraphs,
    rules,
    styles,
    fonts: bool,
    run_size: bool,
    para_spacing: bool,
    heading_para_ops: dict[int, set[str]],
    punct: bool,
) -> None:
    body_rules = rules["body"]
    expected_line = str(int(float(body_rules["line_spacing"]) * 240))
    heading_map = {int(h["level"]): h for h in rules.get("headings", [])}
    in_field_flags = paragraph_field_flags(list(paragraphs))
    for index, p in enumerate(paragraphs):
        text = text_of_paragraph(p)
        level = paragraph_heading_level(p, styles)
        if punct and not in_field_flags[index]:
            _fix_paragraph_punctuation(p)
        if level:
            spec = heading_map.get(level)
            ops = heading_para_ops.get(index) or set()
            if spec and ({"run-size", "run-bold"} & ops):
                for run in p.findall(qn("w:r")):
                    rpr = _ensure_run_rpr(run)
                    if "run-size" in ops:
                        _set_size(rpr, spec["size_pt"])
                    if "run-bold" in ops:
                        _set_bold(rpr, bool(spec.get("bold", True)))
            if fonts:
                ppr_mark = child(p, "w:pPr")
                if ppr_mark is not None:
                    mark_rpr = child(ppr_mark, "w:rPr")
                    if mark_rpr is not None:
                        _set_rfonts(mark_rpr, rules["fonts"])
                for run in p.findall(qn("w:r")):
                    rtext = "".join(t.text or "" for t in run.findall(qn("w:t")))
                    if not rtext:
                        continue
                    _set_rfonts(_ensure_run_rpr(run), rules["fonts"])
            continue
        if not text.strip():
            continue
        if fonts:
            ppr_mark = child(p, "w:pPr")
            if ppr_mark is not None:
                mark_rpr = child(ppr_mark, "w:rPr")
                if mark_rpr is not None:
                    _set_rfonts(mark_rpr, rules["fonts"])
        if para_spacing:
            ppr = child(p, "w:pPr")
            if ppr is None:
                ppr = etree.Element(qn("w:pPr"))
                p.insert(0, ppr)
            spacing = ensure_child(ppr, "w:spacing")
            spacing.set(qn("w:line"), expected_line)
            spacing.set(qn("w:lineRule"), "auto")
        for run in p.findall(qn("w:r")):
            rtext = "".join(t.text or "" for t in run.findall(qn("w:t")))
            if not rtext:
                continue
            rpr = _ensure_run_rpr(run)
            if fonts:
                _set_rfonts(rpr, rules["fonts"])
            if run_size:
                # Don't shrink runs that are clearly not body (e.g. 9pt footnotes) if size missing we still set
                sz = attr(child(rpr, "w:sz"), "w:val")
                if sz is None or abs(int(sz) / 2 - float(body_rules["size_pt"])) <= 4:
                    _set_size(rpr, body_rules["size_pt"])
                elif has_cjk(rtext) or any(c.isalpha() for c in rtext):
                    _set_size(rpr, body_rules["size_pt"])


def _headers_present(parts: dict[str, bytes]) -> bool:
    return any(name.startswith("word/header") or name.startswith("word/footer") for name in parts)


def _fix_sections_if_safe(document: etree._Element, parts: dict[str, bytes], rules: dict[str, Any]) -> None:
    sects = list(document.findall(".//" + qn("w:sectPr")))
    if len(sects) < 2 or not _headers_present(parts):
        return
    front = rules["sections"]["front_page_fmt"]
    body = rules["sections"]["body_page_fmt"]
    first = sects[0]
    last = sects[-1]
    pg0 = ensure_child(first, "w:pgNumType")
    pg0.set(qn("w:fmt"), front)
    if attr(pg0, "w:start") is None:
        pg0.set(qn("w:start"), "1")
    pg1 = ensure_child(last, "w:pgNumType")
    pg1.set(qn("w:fmt"), body)
    if attr(pg1, "w:start") is None:
        pg1.set(qn("w:start"), "1")


def _minimal_styles() -> etree._Element:
    xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:docDefaults><w:rPrDefault><w:rPr/></w:rPrDefault>"
        f"<w:pPrDefault><w:pPr/></w:pPrDefault></w:docDefaults>"
        f'<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        f'<w:name w:val="Normal"/></w:style></w:styles>'
    )
    return parse_xml(xml.encode("utf-8"))


CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
STYLES_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
STYLES_REL_TYPE = f"{R_NS}/styles"


def _ensure_styles_package(parts: dict[str, bytes]) -> None:
    ct_name = "[Content_Types].xml"
    ct_root = parse_xml(parts.get(ct_name, b""))
    has_override = False
    for el in ct_root:
        part_name = (el.get("PartName") or "").replace("\\", "/")
        if part_name in {"/word/styles.xml", "word/styles.xml"}:
            has_override = True
            break
    if not has_override:
        override = etree.SubElement(ct_root, f"{{{CT_NS}}}Override")
        override.set("PartName", "/word/styles.xml")
        override.set("ContentType", STYLES_CONTENT_TYPE)
        parts[ct_name] = serialize_xml(ct_root)

    rels_name = "word/_rels/document.xml.rels"
    if rels_name in parts:
        rels_root = parse_xml(parts[rels_name])
    else:
        rels_root = parse_xml(
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{REL_NS}"/>'
            ).encode("utf-8")
        )
    used_ids: set[str] = set()
    has_styles_rel = False
    for el in rels_root:
        used_ids.add(el.get("Id") or "")
        rel_type = el.get("Type") or ""
        target = (el.get("Target") or "").replace("\\", "/").lstrip("/")
        if rel_type == STYLES_REL_TYPE or target in {"styles.xml", "word/styles.xml"}:
            has_styles_rel = True
    if not has_styles_rel:
        index = 1
        while f"rId{index}" in used_ids:
            index += 1
        rel = etree.SubElement(rels_root, f"{{{REL_NS}}}Relationship")
        rel.set("Id", f"rId{index}")
        rel.set("Type", STYLES_REL_TYPE)
        rel.set("Target", "styles.xml")
        parts[rels_name] = serialize_xml(rels_root)
    elif rels_name not in parts:
        parts[rels_name] = serialize_xml(rels_root)
