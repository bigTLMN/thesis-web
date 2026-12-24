from __future__ import annotations

import zipfile
from pathlib import Path

from lxml import etree

from tests.test_review_fixes import _minimal_docx_parts, _plain_content_types

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
V_NS = "urn:schemas-microsoft-com:vml"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
STYLES_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
STYLES_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"

PGMAR_REQUIRED = ("top", "right", "bottom", "left", "header", "footer", "gutter")
SECTPR_ORDER = (
    "headerReference",
    "footerReference",
    "footnotePr",
    "endnotePr",
    "type",
    "pgSz",
    "pgMar",
    "paperSrc",
    "pgBorders",
    "lnNumType",
    "pgNumType",
    "cols",
    "formProt",
    "vAlign",
    "noEndnote",
    "titlePg",
    "textDirection",
    "bidi",
    "rtlGutter",
    "docGrid",
    "printerSettings",
    "sectPrChange",
)


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _write_docx(path: Path, document: bytes, styles: bytes | None = None) -> Path:
    extra = {
        "word/_rels/document.xml.rels": f"""<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="{REL_NS}">
<Relationship Id="rId1" Type="{STYLES_REL}" Target="styles.xml"/>
</Relationships>""".encode("utf-8"),
    }
    if styles is None:
        styles = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:styles xmlns:w="{W_NS}">'
            f'<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
            f'<w:name w:val="Normal"/></w:style></w:styles>'
        ).encode("utf-8")
    extra["word/styles.xml"] = styles
    content_types = f"""<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="{CT_NS}">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="{STYLES_CT}"/>
</Types>""".encode("utf-8")
    path.write_bytes(_minimal_docx_parts(content_types, extra=extra, document=document))
    return path


def _document_root(path: Path) -> etree._Element:
    with zipfile.ZipFile(path) as zf:
        return etree.fromstring(zf.read("word/document.xml"))


def _sectpr(path: Path) -> etree._Element:
    document = _document_root(path)
    sect = document.find(f".//{_w('sectPr')}")
    assert sect is not None
    return sect


def _pgmar_attrs(sect: etree._Element) -> dict[str, str | None]:
    pgmar = sect.find(_w("pgMar"))
    assert pgmar is not None
    return {name: pgmar.get(_w(name)) for name in PGMAR_REQUIRED}


def _local_children(el: etree._Element) -> list[str]:
    return [etree.QName(child).localname for child in el]


def _assert_sectpr_order(sect: etree._Element) -> None:
    names = _local_children(sect)
    ranks = [SECTPR_ORDER.index(name) for name in names if name in SECTPR_ORDER]
    assert ranks == sorted(ranks), names


def _paragraphs(path: Path) -> list[etree._Element]:
    document = _document_root(path)
    body = document.find(_w("body"))
    assert body is not None
    return [n for n in body if etree.QName(n).localname == "p"]


def _run_size_pt(run: etree._Element) -> float | None:
    sz = run.find(f"{_w('rPr')}/{_w('sz')}")
    if sz is None:
        return None
    val = sz.get(_w("val"))
    return None if val is None else int(val) / 2


def _run_bold(run: etree._Element) -> bool:
    b = run.find(f"{_w('rPr')}/{_w('b')}")
    if b is None:
        return False
    return b.get(_w("val")) not in {"0", "false", "off"}


def _para_line(p: etree._Element) -> tuple[str | None, str | None]:
    spacing = p.find(f"{_w('pPr')}/{_w('spacing')}")
    if spacing is None:
        return None, None
    return spacing.get(_w("line")), spacing.get(_w("lineRule"))


def test_missing_pgmar_gets_word_defaults_and_ooxml_order(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p><w:r><w:t>缺少邊界設定的文件</w:t></w:r></w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgNumType w:fmt="decimal"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    src = _write_docx(tmp_path / "no-pgmar.docx", document)
    rules = load_builtin()
    report = inspect_docx(src, rules)
    top = next(f for f in report["findings"] if f["rule_id"] == "margin-top" and f.get("autofixable"))
    dest = tmp_path / "no-pgmar-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [top["id"]])

    sect = _sectpr(dest)
    attrs = _pgmar_attrs(sect)
    expected_top = str(int(round(float(rules["page"]["margin_top_mm"]) * 1440 / 25.4)))
    assert attrs["top"] == expected_top
    assert attrs["bottom"] == "1440"
    assert attrs["left"] == "1440"
    assert attrs["right"] == "1440"
    assert attrs["header"] == "720"
    assert attrs["footer"] == "720"
    assert attrs["gutter"] == "0"
    names = _local_children(sect)
    assert names.index("pgSz") < names.index("pgMar") < names.index("pgNumType")
    _assert_sectpr_order(sect)


def test_incomplete_pgmar_fills_missing_required_attrs(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p><w:r><w:t>邊界屬性不完整的文件</w:t></w:r></w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1134" w:left="1701"/>
      <w:cols w:space="720"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    src = _write_docx(tmp_path / "partial-pgmar.docx", document)
    rules = load_builtin()
    report = inspect_docx(src, rules)
    top = next(f for f in report["findings"] if f["rule_id"] == "margin-top" and f.get("autofixable"))
    dest = tmp_path / "partial-pgmar-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [top["id"]])

    sect = _sectpr(dest)
    attrs = _pgmar_attrs(sect)
    expected_top = str(int(round(float(rules["page"]["margin_top_mm"]) * 1440 / 25.4)))
    assert attrs["top"] == expected_top
    assert attrs["left"] == "1701"
    assert attrs["bottom"] == "1440"
    assert attrs["right"] == "1440"
    assert attrs["header"] == "720"
    assert attrs["footer"] == "720"
    assert attrs["gutter"] == "0"
    _assert_sectpr_order(sect)


def _textbox_docx(path: Path, body_text: str, box_text: str, vml: bool = False) -> Path:
    if vml:
        box = f"""
      <w:r>
        <w:pict>
          <v:shape xmlns:v="{V_NS}">
            <v:textbox>
              <w:txbxContent>
                <w:p><w:r><w:t>{box_text}</w:t></w:r></w:p>
              </w:txbxContent>
            </v:textbox>
          </v:shape>
        </w:pict>
      </w:r>"""
    else:
        box = f"""
      <w:r>
        <w:drawing>
          <w:txbxContent>
            <w:p><w:r><w:t>{box_text}</w:t></w:r></w:p>
          </w:txbxContent>
        </w:drawing>
      </w:r>"""
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}" xmlns:v="{V_NS}">
  <w:body>
    <w:p>
      <w:r><w:t>{body_text}</w:t></w:r>
      {box}
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701" w:header="720" w:footer="720" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    return _write_docx(path, document)


def _textbox_texts(path: Path) -> list[str]:
    document = _document_root(path)
    texts = []
    for node in document.findall(f".//{_w('txbxContent')}//{_w('t')}"):
        texts.append(node.text or "")
    return texts


def test_punctuation_skips_textbox_content(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    rules = load_builtin()
    src = _textbox_docx(
        tmp_path / "textbox-punct.docx",
        "這是內文,需要轉全形.",
        "文字方塊,必須保留.",
    )
    before = inspect_docx(src, rules)
    punct = [f for f in before["findings"] if f["rule_id"] == "punct-fullwidth"]
    assert punct, "body halfwidth punctuation should still be flagged"
    dest = tmp_path / "textbox-punct-fixed.docx"
    fix_docx(src, dest, rules, before["findings"], [punct[0]["id"]])

    body_texts = [
        t.text or ""
        for t in _paragraphs(dest)[0].findall(f"{_w('r')}/{_w('t')}")
    ]
    assert any(text == "這是內文，需要轉全形。" for text in body_texts)
    assert _textbox_texts(dest) == ["文字方塊,必須保留."]

    vml_src = _textbox_docx(
        tmp_path / "vml-textbox.docx",
        "這是內文全形標點。",
        "VML文字方塊,不可改.",
        vml=True,
    )
    vml_report = inspect_docx(vml_src, rules)
    assert not any(f["rule_id"] == "punct-fullwidth" for f in vml_report["findings"])
    vml_dest = tmp_path / "vml-textbox-fixed.docx"
    leftover = [f["id"] for f in vml_report["findings"] if f.get("autofixable")]
    if leftover:
        # Even if other findings exist, punctuation fix must not rewrite text boxes.
        punct_ids = [f["id"] for f in vml_report["findings"] if f["rule_id"] == "punct-fullwidth"]
        if punct_ids:
            fix_docx(vml_src, vml_dest, rules, vml_report["findings"], punct_ids)
        else:
            vml_dest.write_bytes(vml_src.read_bytes())
    else:
        vml_dest.write_bytes(vml_src.read_bytes())
    assert _textbox_texts(vml_dest) == ["VML文字方塊,不可改."]

    only_box = _textbox_docx(
        tmp_path / "textbox-only.docx",
        "內文已經是全形標點。",
        "只有文字方塊有半形,標點.",
    )
    only_report = inspect_docx(only_box, rules)
    assert not any(f["rule_id"] == "punct-fullwidth" for f in only_report["findings"])


def _two_same_level_headings(path: Path) -> Path:
    styles = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W_NS}">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:pPr><w:outlineLvl w:val="0"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="36"/></w:rPr>
  </w:style>
</w:styles>
""".encode("utf-8")
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r>
        <w:rPr><w:sz w:val="24"/><w:b w:val="0"/></w:rPr>
        <w:t>第一章 緒論</w:t>
      </w:r>
    </w:p>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r>
        <w:rPr><w:sz w:val="24"/><w:b w:val="0"/></w:rPr>
        <w:t>第二章 文獻探討</w:t>
      </w:r>
    </w:p>
    <w:p><w:r><w:t>這是一段內文。</w:t></w:r></w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701" w:header="720" w:footer="720" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    return _write_docx(path, document, styles=styles)


def test_heading_direct_format_fix_only_selected_paragraph(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = _two_same_level_headings(tmp_path / "two-h1.docx")
    rules = load_builtin()
    report = inspect_docx(src, rules)
    size_findings = [
        f
        for f in report["findings"]
        if f["rule_id"] == "heading-run-size-1" and f.get("autofixable")
    ]
    assert len(size_findings) == 2, [f["id"] for f in report["findings"]]
    first = next(f for f in size_findings if f["location"]["paragraph"] == 0)
    dest = tmp_path / "two-h1-size-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [first["id"]])

    paras = _paragraphs(dest)
    h1 = paras[0].find(_w("r"))
    h2 = paras[1].find(_w("r"))
    assert h1 is not None and h2 is not None
    assert _run_size_pt(h1) == 18
    assert _run_bold(h1) is False
    assert _run_size_pt(h2) == 12
    assert _run_bold(h2) is False

    after = inspect_docx(dest, rules)
    bold_findings = [
        f
        for f in after["findings"]
        if f["rule_id"] == "heading-run-bold-1" and f.get("autofixable")
    ]
    second_bold = next(f for f in bold_findings if f["location"]["paragraph"] == 1)
    dest_bold = tmp_path / "two-h1-bold-fixed.docx"
    fix_docx(dest, dest_bold, rules, after["findings"], [second_bold["id"]])
    paras_b = _paragraphs(dest_bold)
    h1b = paras_b[0].find(_w("r"))
    h2b = paras_b[1].find(_w("r"))
    assert h1b is not None and h2b is not None
    assert _run_bold(h1b) is False
    assert _run_size_pt(h1b) == 18
    assert _run_bold(h2b) is True
    assert _run_size_pt(h2b) == 12


def test_heading_style_fix_does_not_rewrite_paragraph_runs(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    styles = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W_NS}">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:pPr><w:outlineLvl w:val="0"/></w:pPr>
    <w:rPr><w:sz w:val="24"/></w:rPr>
  </w:style>
</w:styles>
""".encode("utf-8")
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r>
        <w:rPr><w:sz w:val="24"/><w:b w:val="0"/></w:rPr>
        <w:t>第一章 緒論</w:t>
      </w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701" w:header="720" w:footer="720" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    src = _write_docx(tmp_path / "heading-style.docx", document, styles=styles)
    rules = load_builtin()
    report = inspect_docx(src, rules)
    style1 = next(f for f in report["findings"] if f["rule_id"] == "heading-style-1" and f.get("autofixable"))
    dest = tmp_path / "heading-style-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [style1["id"]])

    with zipfile.ZipFile(dest) as zf:
        styles_root = etree.fromstring(zf.read("word/styles.xml"))
    heading1 = next(st for st in styles_root.findall(_w("style")) if st.get(_w("styleId")) == "Heading1")
    sz = heading1.find(f"{_w('rPr')}/{_w('sz')}")
    assert sz is not None and sz.get(_w("val")) == "36"
    run = _paragraphs(dest)[0].find(_w("r"))
    assert run is not None
    assert _run_size_pt(run) == 12
    assert _run_bold(run) is False


def _custom_heading_docx(path: Path) -> Path:
    styles = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W_NS}">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
  <w:style w:type="paragraph" w:styleId="ThesisTitle">
    <w:name w:val="標題 1"/>
    <w:rPr><w:sz w:val="24"/></w:rPr>
  </w:style>
</w:styles>
""".encode("utf-8")
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="ThesisTitle"/></w:pPr>
      <w:r>
        <w:rPr><w:sz w:val="40"/><w:b w:val="0"/></w:rPr>
        <w:t>自訂樣式名稱的標題</w:t>
      </w:r>
    </w:p>
    <w:p>
      <w:pPr><w:outlineLvl w:val="0"/></w:pPr>
      <w:r>
        <w:rPr><w:sz w:val="40"/><w:b w:val="0"/></w:rPr>
        <w:t>僅靠大綱層級的標題</w:t>
      </w:r>
    </w:p>
    <w:p>
      <w:r>
        <w:rPr><w:sz w:val="24"/></w:rPr>
        <w:t>這是一段內文。</w:t>
      </w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701" w:header="720" w:footer="720" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    return _write_docx(path, document, styles=styles)


def test_outline_and_heading_checks_share_paragraph_heading_level(tmp_path):
    from app.engine.inspect import inspect_docx
    from app.engine.outline import build_outline, paragraph_heading_level
    from app.engine.profile import load_builtin
    from app.engine.xmlutil import parse_xml

    src = _custom_heading_docx(tmp_path / "custom-heading.docx")
    rules = load_builtin()
    with zipfile.ZipFile(src) as zf:
        document = parse_xml(zf.read("word/document.xml"))
        styles = parse_xml(zf.read("word/styles.xml"))
    outline = build_outline(document, styles)
    texts = [item["text"] for item in outline]
    assert "自訂樣式名稱的標題" in texts
    assert "僅靠大綱層級的標題" in texts
    paras = [n for n in document.find(_w("body")) if etree.QName(n).localname == "p"]
    assert paragraph_heading_level(paras[0], styles) == 1
    assert paragraph_heading_level(paras[1], styles) == 1
    assert paragraph_heading_level(paras[2], styles) is None

    report = inspect_docx(src, rules)
    assert [item["text"] for item in report["outline"]] == texts
    heading_size = [
        f
        for f in report["findings"]
        if f["rule_id"] == "heading-run-size-1" and f.get("autofixable")
    ]
    flagged_paras = {f["location"]["paragraph"] for f in heading_size}
    assert 0 in flagged_paras
    assert 1 in flagged_paras
    body_size = [f for f in report["findings"] if f["rule_id"] == "run-size"]
    assert not body_size


def test_body_spacing_checks_line_rule_not_just_line_value(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p>
      <w:pPr><w:spacing w:line="360" w:lineRule="exact"/></w:pPr>
      <w:r><w:t>固定行高剛好等於目標倍數數值的內文。</w:t></w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701" w:header="720" w:footer="720" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    src = _write_docx(tmp_path / "exact-line.docx", document)
    rules = load_builtin()
    report = inspect_docx(src, rules)
    spacing = next(
        (f for f in report["findings"] if f["rule_id"] == "para-spacing" and f.get("autofixable")),
        None,
    )
    assert spacing, [f["rule_id"] for f in report["findings"]]
    dest = tmp_path / "exact-line-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [spacing["id"]])
    line, line_rule = _para_line(_paragraphs(dest)[0])
    assert line == "360"
    assert line_rule == "auto"
    after = inspect_docx(dest, rules)
    assert not any(f["rule_id"] == "para-spacing" for f in after["findings"])
