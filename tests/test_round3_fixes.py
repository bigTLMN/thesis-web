from __future__ import annotations

import io
import zipfile
from pathlib import Path

from lxml import etree

from tests.conftest import grant_single_fix, make_bad_docx, set_run_font
from tests.test_api import upload, wait_job
from tests.test_review_fixes import _minimal_docx_parts, _plain_content_types

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
STYLES_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
STYLES_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _paragraphs(path: Path) -> list[etree._Element]:
    with zipfile.ZipFile(path) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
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


def _run_fonts(run: etree._Element) -> tuple[str | None, str | None]:
    rf = run.find(f"{_w('rPr')}/{_w('rFonts')}")
    if rf is None:
        return None, None
    return rf.get(_w("eastAsia")), rf.get(_w("ascii"))


def _para_line(p: etree._Element) -> str | None:
    spacing = p.find(f"{_w('pPr')}/{_w('spacing')}")
    if spacing is None:
        return None
    return spacing.get(_w("line"))


def _set_para_line(paragraph, line: str = "240") -> None:
    ppr = paragraph._p.get_or_add_pPr()
    spacing = ppr.find(_w("spacing"))
    if spacing is None:
        spacing = etree.SubElement(ppr, _w("spacing"))
    spacing.set(_w("line"), line)
    spacing.set(_w("lineRule"), "auto")


def _set_run_bold_off(run) -> None:
    run.bold = False
    rpr = run._element.get_or_add_rPr()
    b = rpr.find(_w("b"))
    if b is None:
        b = etree.SubElement(rpr, _w("b"))
    b.set(_w("val"), "0")


def _set_outline_lvl(paragraph, level: int) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    ol = ppr.find(_w("outlineLvl"))
    if ol is None:
        ol = etree.SubElement(ppr, _w("outlineLvl"))
    ol.set(_w("val"), str(level))


def _docx_body_and_headings(path: Path) -> Path:
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    h1 = doc.add_heading("第一章 緒論", level=1)
    for run in h1.runs:
        set_run_font(run, "新細明體", "Calibri", 12)
        _set_run_bold_off(run)
    _set_para_line(h1, "240")
    h2 = doc.add_heading("1.1 研究背景", level=2)
    for run in h2.runs:
        set_run_font(run, "新細明體", "Calibri", 12)
        _set_run_bold_off(run)
    _set_para_line(h2, "240")
    outline_only = doc.add_paragraph()
    outline_run = outline_only.add_run("僅靠大綱層級的標題")
    set_run_font(outline_run, "新細明體", "Calibri", 20)
    _set_run_bold_off(outline_run)
    _set_outline_lvl(outline_only, 0)
    _set_para_line(outline_only, "240")
    body = doc.add_paragraph()
    body_run = body.add_run("這是一段需要調整格式的內文文字。")
    set_run_font(body_run, "標楷體", "Times New Roman", 11)
    _set_para_line(body, "240")
    body.paragraph_format.line_spacing = 1.0
    for run in body.runs:
        run.font.size = Pt(11)
    doc.save(path)
    return path


def test_share_link_cannot_mutate_job(client, other_client, tmp_path):
    src = make_bad_docx(tmp_path / "share.docx")
    created = upload(client, src.read_bytes(), "share.docx")
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    selected = [f["id"] for f in job["findings"] if f.get("autofixable")]
    assert selected

    shared = other_client.get(f"/api/jobs/{job_id}")
    assert shared.status_code == 200
    orig = other_client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.status_code == 200
    assert orig.content == src.read_bytes()

    stolen_fix = other_client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert stolen_fix.status_code == 403, stolen_fix.text
    stolen_inspect = other_client.post(f"/api/jobs/{job_id}/inspect")
    assert stolen_inspect.status_code == 403, stolen_inspect.text
    stolen_delete = other_client.delete(f"/api/jobs/{job_id}")
    assert stolen_delete.status_code == 403, stolen_delete.text

    after = client.get(f"/api/jobs/{job_id}").json()
    assert after["status"] == "ready"
    assert after["has_fixed"] is False
    owner_orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert owner_orig.content == src.read_bytes()

    grant_single_fix(client, job_id)
    owner_fix = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected[:1]})
    assert owner_fix.status_code == 200, owner_fix.text
    wait_job(client, job_id, {"fixed"})
    shared_fixed = other_client.get(f"/api/jobs/{job_id}/download/fixed")
    assert shared_fixed.status_code == 200
    still_blocked = other_client.post(
        f"/api/jobs/{job_id}/fix",
        json={"finding_ids": selected[:1]},
    )
    assert still_blocked.status_code == 403, still_blocked.text
    owner_delete = client.delete(f"/api/jobs/{job_id}")
    assert owner_delete.status_code == 200


def test_body_spacing_fix_does_not_change_sizes_or_headings(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = _docx_body_and_headings(tmp_path / "spacing.docx")
    rules = load_builtin()
    report = inspect_docx(src, rules)
    spacing = next(f for f in report["findings"] if f["rule_id"] == "para-spacing" and f.get("autofixable"))
    dest = tmp_path / "spacing-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [spacing["id"]])

    paras = _paragraphs(dest)
    heading, heading2, outline_heading, body = paras[0], paras[1], paras[2], paras[3]
    assert _para_line(body) == "360"
    body_run = body.find(_w("r"))
    assert body_run is not None
    assert _run_size_pt(body_run) == 11
    h1_run = heading.find(_w("r"))
    h2_run = heading2.find(_w("r"))
    ol_run = outline_heading.find(_w("r"))
    assert h1_run is not None and h2_run is not None and ol_run is not None
    assert _run_size_pt(h1_run) == 12
    assert _run_size_pt(h2_run) == 12
    assert _run_size_pt(ol_run) == 20
    assert _para_line(heading) == "240"
    assert _para_line(heading2) == "240"
    assert _para_line(outline_heading) == "240"


def test_body_size_fix_does_not_change_spacing_or_headings(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = _docx_body_and_headings(tmp_path / "size.docx")
    rules = load_builtin()
    report = inspect_docx(src, rules)
    size = [f for f in report["findings"] if f["rule_id"] in {"run-size", "docdefaults-size"} and f.get("autofixable")]
    assert size, report["findings"]
    chosen = next((f for f in size if f["rule_id"] == "run-size"), size[0])
    dest = tmp_path / "size-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [chosen["id"]])

    paras = _paragraphs(dest)
    heading, outline_heading, body = paras[0], paras[2], paras[3]
    body_run = body.find(_w("r"))
    h1_run = heading.find(_w("r"))
    ol_run = outline_heading.find(_w("r"))
    assert body_run is not None and h1_run is not None and ol_run is not None
    if chosen["rule_id"] == "run-size":
        assert _run_size_pt(body_run) == 12
    assert _para_line(body) == "240"
    assert _run_size_pt(h1_run) == 12
    assert _run_size_pt(ol_run) == 20
    assert _para_line(heading) == "240"


def test_heading_size_or_bold_fix_is_level_and_attribute_scoped(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = _docx_body_and_headings(tmp_path / "headings.docx")
    rules = load_builtin()
    report = inspect_docx(src, rules)
    size1 = next(
        (f for f in report["findings"] if f["rule_id"] == "heading-run-size-1" and f.get("autofixable")),
        None,
    )
    style1 = next(
        (f for f in report["findings"] if f["rule_id"] == "heading-style-1" and f.get("autofixable")),
        None,
    )
    assert size1, [f["rule_id"] for f in report["findings"]]

    dest_size = tmp_path / "heading-size-fixed.docx"
    fix_docx(src, dest_size, rules, report["findings"], [size1["id"]])
    paras = _paragraphs(dest_size)
    h1_run = paras[0].find(_w("r"))
    h2_run = paras[1].find(_w("r"))
    assert h1_run is not None and h2_run is not None
    assert _run_size_pt(h1_run) == 18
    assert _run_bold(h1_run) is False
    assert _run_fonts(h1_run) == ("新細明體", "Calibri")
    assert _run_size_pt(h2_run) == 12
    assert _run_bold(h2_run) is False
    assert _run_fonts(h2_run) == ("新細明體", "Calibri")

    after_size = inspect_docx(dest_size, rules)
    bold1 = next(
        (f for f in after_size["findings"] if f["rule_id"] == "heading-run-bold-1" and f.get("autofixable")),
        None,
    )
    assert bold1, [f["rule_id"] for f in after_size["findings"]]
    dest_bold = tmp_path / "heading-bold-fixed.docx"
    fix_docx(dest_size, dest_bold, rules, after_size["findings"], [bold1["id"]])
    paras_b = _paragraphs(dest_bold)
    h1b = paras_b[0].find(_w("r"))
    h2b = paras_b[1].find(_w("r"))
    assert h1b is not None and h2b is not None
    assert _run_bold(h1b) is True
    assert _run_size_pt(h1b) == 18
    assert _run_fonts(h1b) == ("新細明體", "Calibri")
    assert _run_bold(h2b) is False
    assert _run_size_pt(h2b) == 12
    assert _run_fonts(h2b) == ("新細明體", "Calibri")

    if style1:
        dest_style = tmp_path / "heading-style-fixed.docx"
        fix_docx(src, dest_style, rules, report["findings"], [style1["id"]])
        with zipfile.ZipFile(dest_style) as zf:
            styles = etree.fromstring(zf.read("word/styles.xml"))
        heading2 = None
        for st in styles.findall(_w("style")):
            sid = st.get(_w("styleId"))
            if sid == "Heading2":
                heading2 = st
                break
        assert heading2 is not None
        h2_sz = heading2.find(f"{_w('rPr')}/{_w('sz')}")
        # Selecting heading 1 style must not rewrite heading 2 style size.
        if h2_sz is not None:
            original = None
            with zipfile.ZipFile(src) as zf:
                original_styles = etree.fromstring(zf.read("word/styles.xml"))
            for st in original_styles.findall(_w("style")):
                if st.get(_w("styleId")) == "Heading2":
                    original = st.find(f"{_w('rPr')}/{_w('sz')}")
                    break
            original_val = None if original is None else original.get(_w("val"))
            assert h2_sz.get(_w("val")) == original_val


def _math_and_drawing_docx(path: Path) -> Path:
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}" xmlns:m="{M_NS}" xmlns:a="{A_NS}">
  <w:body>
    <w:p>
      <w:r><w:t>這是內文,需要轉全形.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>公式段落</w:t></w:r>
      <m:oMath>
        <m:r><m:t>當 x,y 時 f(x).</m:t></m:r>
      </m:oMath>
      <m:oMathPara>
        <m:oMath>
          <m:r><m:t>面積,單位.</m:t></m:r>
        </m:oMath>
      </m:oMathPara>
    </w:p>
    <w:p>
      <w:r>
        <w:drawing>
          <a:graphic>
            <a:graphicData>
              <a:t>圖說,半形.</a:t>
            </a:graphicData>
          </a:graphic>
        </w:drawing>
      </w:r>
      <w:r><w:t>圖後說明文字</w:t></w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    extra = {
        "word/styles.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:styles xmlns:w="{W_NS}"><w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
            f'<w:name w:val="Normal"/></w:style></w:styles>'
        ).encode("utf-8"),
        "word/_rels/document.xml.rels": f"""<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="{REL_NS}">
<Relationship Id="rId1" Type="{STYLES_REL}" Target="styles.xml"/>
</Relationships>""".encode("utf-8"),
    }
    content_types = f"""<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="{CT_NS}">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="{STYLES_CT}"/>
</Types>""".encode("utf-8")
    path.write_bytes(_minimal_docx_parts(content_types, extra=extra, document=document))
    return path


def _texts_by_tag(path: Path, ns: str, local: str) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
    return [n.text or "" for n in document.findall(f".//{{{ns}}}{local}")]


def test_punctuation_skips_math_and_drawing_text(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = _math_and_drawing_docx(tmp_path / "math-punct.docx")
    rules = load_builtin()
    before = inspect_docx(src, rules)
    punct = [f for f in before["findings"] if f["rule_id"] == "punct-fullwidth"]
    assert punct, "body halfwidth punctuation should still be flagged"
    dest = tmp_path / "math-punct-fixed.docx"
    fix_docx(src, dest, rules, before["findings"], [punct[0]["id"]])

    w_texts = _texts_by_tag(dest, W_NS, "t")
    m_texts = _texts_by_tag(dest, M_NS, "t")
    a_texts = _texts_by_tag(dest, A_NS, "t")
    assert any("這是內文，需要轉全形。" == t for t in w_texts)
    assert m_texts == ["當 x,y 時 f(x).", "面積,單位."]
    assert a_texts == ["圖說,半形."]

    math_only = tmp_path / "math-only.docx"
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}" xmlns:m="{M_NS}">
  <w:body>
    <w:p>
      <w:r><w:t>這是內文全形標點。</w:t></w:r>
      <m:oMath><m:r><m:t>當 x,y 時 f(x).</m:t></m:r></m:oMath>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    extra = {
        "word/styles.xml": (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:styles xmlns:w="{W_NS}"><w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
            f'<w:name w:val="Normal"/></w:style></w:styles>'
        ).encode("utf-8"),
        "word/_rels/document.xml.rels": f"""<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="{REL_NS}">
<Relationship Id="rId1" Type="{STYLES_REL}" Target="styles.xml"/>
</Relationships>""".encode("utf-8"),
    }
    content_types = f"""<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="{CT_NS}">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="{STYLES_CT}"/>
</Types>""".encode("utf-8")
    math_only.write_bytes(_minimal_docx_parts(content_types, extra=extra, document=document))
    math_report = inspect_docx(math_only, rules)
    assert not any(f["rule_id"] == "punct-fullwidth" for f in math_report["findings"])


def test_missing_styles_xml_gets_content_type_and_relationship(tmp_path):
    from docx import Document

    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p><w:r><w:t>缺少樣式檔的內文</w:t></w:r></w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    src = tmp_path / "no-styles.docx"
    src.write_bytes(_minimal_docx_parts(_plain_content_types(), document=document))
    with zipfile.ZipFile(src) as zf:
        assert "word/styles.xml" not in zf.namelist()
        assert "word/_rels/document.xml.rels" not in zf.namelist()

    rules = load_builtin()
    report = inspect_docx(src, rules)
    missing = next(f for f in report["findings"] if f["rule_id"] == "styles-missing")
    dest = tmp_path / "no-styles-fixed.docx"
    fix_docx(src, dest, rules, report["findings"], [missing["id"]])

    with zipfile.ZipFile(dest) as zf:
        names = zf.namelist()
        assert "word/styles.xml" in names
        assert "word/_rels/document.xml.rels" in names
        ctypes = etree.fromstring(zf.read("[Content_Types].xml"))
        overrides = {
            (el.get("PartName"), el.get("ContentType"))
            for el in ctypes
            if etree.QName(el).localname == "Override"
        }
        assert ("/word/styles.xml", STYLES_CT) in overrides
        rels = etree.fromstring(zf.read("word/_rels/document.xml.rels"))
        rel_types = [el.get("Type") for el in rels if etree.QName(el).localname == "Relationship"]
        rel_ids = [el.get("Id") for el in rels if etree.QName(el).localname == "Relationship"]
        rel_targets = [el.get("Target") for el in rels if etree.QName(el).localname == "Relationship"]
        assert STYLES_REL in rel_types
        assert "styles.xml" in rel_targets
        assert len(rel_ids) == len(set(rel_ids))
        assert all(rel_ids)

    opened = Document(str(dest))
    assert opened.paragraphs[0].text == "缺少樣式檔的內文"
