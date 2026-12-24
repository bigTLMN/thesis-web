from __future__ import annotations

from lxml import etree

from app.config import W_NS

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
V_NS = "urn:schemas-microsoft-com:vml"
W_T = f"{{{W_NS}}}t"

SAFE_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    load_dtd=False,
    dtd_validation=False,
    huge_tree=False,
    remove_comments=False,
)


def qn(tag: str) -> str:
    prefix, local = tag.split(":")
    if prefix != "w":
        raise ValueError(tag)
    return f"{{{W_NS}}}{local}"


def parse_xml(data: bytes) -> etree._Element:
    return etree.fromstring(data, parser=SAFE_PARSER)


def serialize_xml(root: etree._Element) -> bytes:
    return etree.tostring(
        root,
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
    )


def local(el: etree._Element) -> str:
    return etree.QName(el).localname


def child(el: etree._Element | None, name: str) -> etree._Element | None:
    if el is None:
        return None
    return el.find(qn(name))


def children(el: etree._Element | None, name: str) -> list[etree._Element]:
    if el is None:
        return []
    return list(el.findall(qn(name)))


def attr(el: etree._Element | None, name: str) -> str | None:
    if el is None:
        return None
    return el.get(qn(name))


def ensure_child(parent: etree._Element, name: str) -> etree._Element:
    found = child(parent, name)
    if found is not None:
        return found
    created = etree.SubElement(parent, qn(name))
    return created


def is_wordprocessing_text(node: etree._Element) -> bool:
    return node.tag == W_T


def inside_math(node: etree._Element) -> bool:
    parent = node.getparent()
    while parent is not None:
        qname = etree.QName(parent)
        if qname.namespace == M_NS and qname.localname in {"oMath", "oMathPara"}:
            return True
        parent = parent.getparent()
    return False


def inside_textbox(node: etree._Element) -> bool:
    parent = node.getparent()
    while parent is not None:
        qname = etree.QName(parent)
        if qname.namespace == W_NS and qname.localname == "txbxContent":
            return True
        if qname.localname == "textbox" and qname.namespace in {V_NS, W_NS, None}:
            return True
        parent = parent.getparent()
    return False


def iter_wordprocessing_text(p: etree._Element):
    for node in p.iter():
        if is_wordprocessing_text(node) and not inside_math(node) and not inside_textbox(node):
            yield node


def word_text_of_paragraph(p: etree._Element) -> str:
    return "".join(node.text or "" for node in iter_wordprocessing_text(p) if node.text)


def text_of_paragraph(p: etree._Element) -> str:
    parts: list[str] = []
    for node in p.iter():
        if local(node) == "t" and node.text:
            parts.append(node.text)
        elif local(node) == "tab":
            parts.append("\t")
    return "".join(parts)


def p_style(p: etree._Element) -> str | None:
    ppr = child(p, "w:pPr")
    st = child(ppr, "w:pStyle") if ppr is not None else None
    return attr(st, "w:val")


def paragraph_field_flags(paragraphs: list[etree._Element]) -> list[bool]:
    """True when a paragraph sits inside an open Word field, including TOC results.

    Complex fields (`w:fldChar` begin/separate/end) and nested fields may span
    paragraphs, so state is carried across the document paragraph sequence.
    `w:fldSimple` is treated as a self-contained field on that paragraph.
    """
    depth = 0
    flags: list[bool] = []
    for p in paragraphs:
        started_inside = depth > 0
        touched = False
        for node in p.iter():
            name = local(node)
            if name == "fldSimple":
                touched = True
            elif name == "instrText":
                touched = True
            elif name == "fldChar":
                touched = True
                kind = (attr(node, "w:fldCharType") or "").strip().lower()
                if kind == "begin":
                    depth += 1
                elif kind == "end" and depth > 0:
                    depth -= 1
        flags.append(started_inside or touched or depth > 0)
    return flags
