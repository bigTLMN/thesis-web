from __future__ import annotations

import asyncio
import io
import zipfile
from pathlib import Path

from lxml import etree

from tests.conftest import grant_single_fix, make_bad_docx, set_run_font
from tests.test_api import DOCX_MIME, upload, wait_job

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
DOCX_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def _minimal_docx_parts(
    content_types: bytes,
    extra: dict[str, bytes] | None = None,
    document: bytes | None = None,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr(
            "word/document.xml",
            document
            or (
                b'<?xml version="1.0" encoding="UTF-8"?>'
                b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                b"<w:body><w:p><w:r><w:t>ok</w:t></w:r></w:p></w:body></w:document>"
            ),
        )
        zf.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""",
        )
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def _plain_content_types(main_type: str = DOCX_MAIN) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="{CT_NS}">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="{main_type}"/>
</Types>""".encode("utf-8")


def test_finding_ids_are_stable_across_reinspect(client, tmp_path):
    src = make_bad_docx(tmp_path / "stable.docx")
    created = upload(client, src.read_bytes(), "stable.docx")
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    first = wait_job(client, job_id, {"ready"})
    ids_first = [f["id"] for f in first["findings"]]
    assert ids_first
    again = client.post(f"/api/jobs/{job_id}/inspect")
    assert again.status_code == 200, again.text
    second = wait_job(client, job_id, {"ready"})
    ids_second = [f["id"] for f in second["findings"]]
    assert ids_second == ids_first


def test_fix_only_applies_selected_findings(client, tmp_path):
    src = make_bad_docx(tmp_path / "partial.docx")
    created = upload(client, src.read_bytes(), "partial.docx")
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    punct = next(f for f in job["findings"] if f["category"] == "punct" and f["autofixable"])
    fonts_before = [f for f in job["findings"] if f["category"] == "fonts"]
    page_before = [f for f in job["findings"] if f["category"] == "page"]
    assert fonts_before and page_before
    grant_single_fix(client, job_id)
    r = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": [punct["id"]]})
    assert r.status_code == 200, r.text
    fixed = wait_job(client, job_id, {"fixed"})
    assert fixed["status"] == "fixed"
    cats = {f["category"] for f in fixed["findings"]}
    assert "punct" not in cats
    assert "fonts" in cats
    assert "page" in cats


def test_fix_empty_selection_does_not_fix_all(client, tmp_path):
    src = make_bad_docx(tmp_path / "empty-sel.docx")
    created = upload(client, src.read_bytes(), "empty-sel.docx")
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    before = {(f["category"], f["message"]) for f in job["findings"]}
    r = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": []})
    assert r.status_code in {400, 422}, r.text
    after = client.get(f"/api/jobs/{job_id}").json()
    assert after["status"] == "ready"
    assert after["has_fixed"] is False
    assert {(f["category"], f["message"]) for f in after["findings"]} == before


def test_fix_unmatched_ids_returns_400_and_does_not_fix(client, tmp_path):
    src = make_bad_docx(tmp_path / "nomatch.docx")
    created = upload(client, src.read_bytes(), "nomatch.docx")
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready"})
    grant_single_fix(client, job_id)
    r = client.post(
        f"/api/jobs/{job_id}/fix",
        json={"finding_ids": ["not-a-real-finding-id", "also-missing"]},
    )
    assert r.status_code == 400, r.text
    after = client.get(f"/api/jobs/{job_id}").json()
    assert after["status"] == "ready"
    assert after["has_fixed"] is False
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.content == src.read_bytes()


def _asgi_post_jobs(app, headers: list[tuple[bytes, bytes]], body_chunks: list[bytes], declared_total: int | None = None):
    sent = {"n": 0}
    chunks = list(body_chunks)

    async def receive():
        if not chunks:
            return {"type": "http.request", "body": b"", "more_body": False}
        body = chunks.pop(0)
        sent["n"] += len(body)
        return {"type": "http.request", "body": body, "more_body": bool(chunks)}

    messages = []

    async def send(message):
        messages.append(message)

    hdrs = [(b"host", b"testserver"), *headers]
    if declared_total is not None:
        hdrs.append((b"content-length", str(declared_total).encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": hdrs,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8798),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    return start["status"], sent["n"]


def test_upload_content_length_over_limit_rejected_before_parse(app):
    from app.config import MAX_UPLOAD_BYTES
    from app.limits import reset_limits

    reset_limits()
    huge = MAX_UPLOAD_BYTES + 512 * 1024
    status, consumed = _asgi_post_jobs(
        app,
        [(b"content-type", b"multipart/form-data; boundary=----abc")],
        [b"tiny"],
        declared_total=huge,
    )
    assert status == 413
    assert consumed == 0


def test_upload_chunked_over_limit_aborts(app):
    from app.config import MAX_UPLOAD_BYTES
    from app.limits import reset_limits

    reset_limits()
    limit = MAX_UPLOAD_BYTES + 256 * 1024
    oversized = limit + 64 * 1024
    chunk = b"x" * (64 * 1024)
    chunks = []
    remaining = oversized
    while remaining > 0:
        piece = chunk[: min(len(chunk), remaining)]
        chunks.append(piece)
        remaining -= len(piece)
    status, consumed = _asgi_post_jobs(
        app,
        [
            (b"content-type", b"multipart/form-data; boundary=----abc"),
            (b"transfer-encoding", b"chunked"),
        ],
        chunks,
    )
    assert status == 413
    assert consumed <= limit + len(chunk)


def test_upload_rate_limit_before_reading_body(app):
    from app.config import MAX_UPLOAD_BYTES
    from app.limits import reset_limits

    reset_limits()
    huge = MAX_UPLOAD_BYTES + 512 * 1024
    codes = []
    consumed_total = 0
    for _ in range(11):
        status, consumed = _asgi_post_jobs(
            app,
            [(b"content-type", b"multipart/form-data; boundary=----abc")],
            [b"tiny"],
            declared_total=huge,
        )
        codes.append(status)
        consumed_total += consumed
    assert codes[:10] == [413] * 10
    assert codes[10] == 429
    assert consumed_total == 0


def test_upload_disk_quota_before_reading_body(app, monkeypatch):
    from app.config import MAX_UPLOAD_BYTES
    from app.limits import reset_limits

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_QUOTA_BYTES", "1")
    huge = MAX_UPLOAD_BYTES + 512 * 1024
    status, consumed = _asgi_post_jobs(
        app,
        [(b"content-type", b"multipart/form-data; boundary=----abc")],
        [b"tiny"],
        declared_total=huge,
    )
    assert status == 507
    assert consumed == 0


def test_utf16_content_types_macro_rejected(client):
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Types xmlns="{CT_NS}">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="{DOCX_MAIN}"/>
<Override PartName="/word/payload.bin" ContentType="application/vnd.ms-office.vbaProject"/>
</Types>"""
    payload = _minimal_docx_parts(xml.encode("utf-16"), extra={"word/payload.bin": b"macro"})
    r = upload(client, payload, "utf16-macro.docx")
    assert r.status_code == 400, r.text


def test_renamed_vba_and_macrosheet_parts_rejected():
    from app.engine.safety import DocxSafetyError, validate_upload

    extra_cases = [
        {"word/VBAProject.bin": b"macro"},
        {"word/vbaData.xml": b"<xml/>"},
        {"word/macrosheets/sheet1.xml": b"<xml/>"},
        {"WORD\\vbaproject.bin": b"macro"},
    ]
    for extra in extra_cases:
        payload = _minimal_docx_parts(_plain_content_types(), extra=extra)
        try:
            validate_upload(payload, "thesis.docx")
            raise AssertionError(f"should reject {extra}")
        except DocxSafetyError:
            pass


def test_macro_enabled_main_content_type_rejected():
    from app.engine.safety import DocxSafetyError, validate_upload

    payload = _minimal_docx_parts(
        _plain_content_types("application/vnd.ms-word.document.macroEnabled.main+xml")
    )
    try:
        validate_upload(payload, "thesis.docx")
        raise AssertionError("macroEnabled main type should be rejected")
    except DocxSafetyError:
        pass


def _inject_theme_fonts(path: Path) -> Path:
    with zipfile.ZipFile(path, "r") as zin:
        parts = {name: zin.read(name) for name in zin.namelist()}
    styles = etree.fromstring(parts["word/styles.xml"])
    document = etree.fromstring(parts["word/document.xml"])
    for rf in styles.findall(".//{%s}rFonts" % W_NS) + document.findall(".//{%s}rFonts" % W_NS):
        rf.set("{%s}eastAsiaTheme" % W_NS, "minorEastAsia")
        rf.set("{%s}asciiTheme" % W_NS, "minorAscii")
        rf.set("{%s}hAnsiTheme" % W_NS, "minorHAnsi")
        rf.set("{%s}eastAsia" % W_NS, "標楷體")
        rf.set("{%s}ascii" % W_NS, "Times New Roman")
        rf.set("{%s}hAnsi" % W_NS, "Times New Roman")
    parts["word/styles.xml"] = etree.tostring(styles, xml_declaration=True, encoding="UTF-8", standalone=True)
    parts["word/document.xml"] = etree.tostring(document, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(path, "w") as zout:
        for name, data in parts.items():
            zout.writestr(name, data)
    return path


def test_theme_font_attributes_fail_inspect_and_are_removed_on_fix(tmp_path):
    from docx import Document

    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    path = tmp_path / "theme.docx"
    doc = Document()
    p = doc.add_paragraph()
    run = p.add_run("主題字型測試文字")
    set_run_font(run, "標楷體", "Times New Roman", 12)
    doc.save(path)
    _inject_theme_fonts(path)

    rules = load_builtin()
    before = inspect_docx(path, rules)
    font_findings = [f for f in before["findings"] if f["category"] == "fonts"]
    assert font_findings, "theme attributes should make fonts non-compliant"

    dest = tmp_path / "theme_fixed.docx"
    fix_docx(path, dest, rules, before["findings"], None)
    with zipfile.ZipFile(dest) as zf:
        styles = etree.fromstring(zf.read("word/styles.xml"))
        document = etree.fromstring(zf.read("word/document.xml"))
    for rf in styles.findall(".//{%s}rFonts" % W_NS) + document.findall(".//{%s}rFonts" % W_NS):
        names = {etree.QName(k).localname for k in rf.attrib}
        assert not any(n.lower().endswith("theme") for n in names), names
    after = inspect_docx(dest, rules)
    leftover = [
        f
        for f in after["findings"]
        if f["category"] == "fonts" and f["rule_id"] in {"docdefaults-fonts", "run-fonts"}
    ]
    assert leftover == []


def test_paragraph_mark_theme_fonts_removed_on_fix(tmp_path):
    from docx import Document

    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    path = tmp_path / "pmark.docx"
    doc = Document()
    p = doc.add_paragraph()
    run = p.add_run("段落標記字型")
    set_run_font(run, "新細明體", "Calibri", 12)
    ppr = p._p.get_or_add_pPr()
    rpr = etree.SubElement(ppr, "{%s}rPr" % W_NS)
    rf = etree.SubElement(rpr, "{%s}rFonts" % W_NS)
    rf.set("{%s}eastAsiaTheme" % W_NS, "minorEastAsia")
    rf.set("{%s}asciiTheme" % W_NS, "minorAscii")
    doc.save(path)

    rules = load_builtin()
    report = inspect_docx(path, rules)
    dest = tmp_path / "pmark_fixed.docx"
    selected = [f["id"] for f in report["findings"] if f.get("autofixable") and f["category"] == "fonts"]
    fix_docx(path, dest, rules, report["findings"], selected or None)
    with zipfile.ZipFile(dest) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
    for rf in document.findall(".//{%s}pPr/{%s}rPr/{%s}rFonts" % (W_NS, W_NS, W_NS)):
        names = {etree.QName(k).localname for k in rf.attrib}
        assert not any(n.lower().endswith("theme") for n in names), names


def test_punctuation_keeps_ascii_identifiers_and_domains():
    from app.engine.punctuation import convert_chinese_punctuation

    assert convert_chinese_punctuation("使用 Node.js") == "使用 Node.js"
    assert convert_chinese_punctuation("造訪 example.com 下載") == "造訪 example.com 下載"
    assert convert_chinese_punctuation("圓周率約 3.14") == "圓周率約 3.14"
    assert convert_chinese_punctuation("參考 U.S. 文獻") == "參考 U.S. 文獻"
    assert convert_chinese_punctuation("模組 foo,bar 與 a;b") == "模組 foo,bar 與 a;b"
    converted = convert_chinese_punctuation("這是一段內文,含有半形標點.結束")
    assert converted == "這是一段內文，含有半形標點。結束"


def _page_metrics(path: Path) -> dict[str, str | None]:
    with zipfile.ZipFile(path) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
    sect = document.find(".//{%s}sectPr" % W_NS)
    assert sect is not None
    pgsz = sect.find("{%s}pgSz" % W_NS)
    pgmar = sect.find("{%s}pgMar" % W_NS)

    def _attr(el, name):
        if el is None:
            return None
        return el.get("{%s}%s" % (W_NS, name))

    return {
        "w": _attr(pgsz, "w"),
        "h": _attr(pgsz, "h"),
        "top": _attr(pgmar, "top"),
        "bottom": _attr(pgmar, "bottom"),
        "left": _attr(pgmar, "left"),
        "right": _attr(pgmar, "right"),
    }


def test_fix_requires_nonempty_finding_ids(client, tmp_path):
    src = make_bad_docx(tmp_path / "require-ids.docx")
    created = upload(client, src.read_bytes(), "require-ids.docx")
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready"})

    missing = client.post(f"/api/jobs/{job_id}/fix", json={})
    assert missing.status_code in {400, 422}, missing.text
    null_ids = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": None})
    assert null_ids.status_code in {400, 422}, null_ids.text
    empty = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": []})
    assert empty.status_code in {400, 422}, empty.text
    extra = client.post(
        f"/api/jobs/{job_id}/fix",
        json={"finding_ids": ["x"], "findingIds": ["x"]},
    )
    assert extra.status_code == 422, extra.text

    after = client.get(f"/api/jobs/{job_id}").json()
    assert after["status"] == "ready"
    assert after["has_fixed"] is False


def test_fix_top_margin_does_not_change_other_page_attrs(client, tmp_path):
    src = make_bad_docx(tmp_path / "margin-top.docx")
    created = upload(client, src.read_bytes(), "margin-top.docx")
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    top = next(f for f in job["findings"] if f.get("autofixable") and "上邊界" in f["message"])
    before = _page_metrics(src)
    grant_single_fix(client, job_id)
    r = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": [top["id"]]})
    assert r.status_code == 200, r.text
    wait_job(client, job_id, {"fixed"})
    fixed = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert fixed.status_code == 200
    dest = tmp_path / "margin-top-fixed.docx"
    dest.write_bytes(fixed.content)
    after = _page_metrics(dest)
    assert after["top"] != before["top"]
    assert after["bottom"] == before["bottom"]
    assert after["left"] == before["left"]
    assert after["right"] == before["right"]
    assert after["w"] == before["w"]
    assert after["h"] == before["h"]


def test_second_fix_accepts_latest_finding_ids(client, tmp_path):
    src = make_bad_docx(tmp_path / "second-fix.docx")
    created = upload(client, src.read_bytes(), "second-fix.docx")
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    punct = next(f for f in job["findings"] if f["category"] == "punct" and f["autofixable"])
    grant_single_fix(client, job_id)
    first = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": [punct["id"]]})
    assert first.status_code == 200, first.text
    after_first = wait_job(client, job_id, {"fixed"})
    remaining = [f for f in after_first["findings"] if f.get("autofixable")]
    assert remaining, "expected leftover autofixable findings after partial fix"
    leftover_ids = [f["id"] for f in remaining]
    inspect_ids = {f["id"] for f in job["findings"]}
    assert set(leftover_ids) <= inspect_ids
    stale = client.post(
        f"/api/jobs/{job_id}/fix",
        json={"finding_ids": [punct["id"]]},
    )
    assert stale.status_code == 400, stale.text
    assert "重新整理" in stale.json()["detail"]
    second = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": leftover_ids})
    assert second.status_code == 200, second.text
    after_second = wait_job(client, job_id, {"fixed"})
    assert after_second["status"] == "fixed"
    leftover_cats = {f["category"] for f in after_second["findings"] if f.get("autofixable")}
    assert "punct" not in leftover_cats
    assert leftover_cats.isdisjoint({f["category"] for f in remaining})


def test_upload_quota_includes_this_request_size(client, tmp_path, monkeypatch):
    from app.limits import reset_limits, uploads_usage_bytes

    reset_limits()
    src = make_bad_docx(tmp_path / "quota.docx")
    payload = src.read_bytes()
    usage = uploads_usage_bytes()
    monkeypatch.setenv("THESIS_UPLOAD_QUOTA_BYTES", str(usage + max(len(payload) - 1, 1)))
    r = upload(client, payload, "quota.docx")
    assert r.status_code == 507, r.text


def test_upload_chunked_quota_counts_streamed_bytes(app, monkeypatch):
    from app.limits import reset_limits, uploads_usage_bytes

    reset_limits()
    usage = uploads_usage_bytes()
    monkeypatch.setenv("THESIS_UPLOAD_QUOTA_BYTES", str(usage + 64))
    chunk = b"x" * 48
    status, consumed = _asgi_post_jobs(
        app,
        [
            (b"content-type", b"multipart/form-data; boundary=----abc"),
            (b"transfer-encoding", b"chunked"),
        ],
        [chunk, chunk, chunk],
    )
    assert status == 507
    assert consumed <= 64 + len(chunk)


def _split_run_docx(path: Path, left: str, right: str) -> Path:
    from docx import Document

    doc = Document()
    p = doc.add_paragraph()
    run1 = p.add_run(left)
    run2 = p.add_run(right)
    set_run_font(run1, "標楷體", "Times New Roman", 12)
    set_run_font(run2, "標楷體", "Times New Roman", 12)
    doc.save(path)
    return path


def test_punctuation_fix_across_runs_keeps_run_split_and_ascii_ids(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    mixed = _split_run_docx(tmp_path / "split-punct.docx", "這是一段內文", ".")
    rules = load_builtin()
    before = inspect_docx(mixed, rules)
    punct = [f for f in before["findings"] if f["rule_id"] == "punct-fullwidth"]
    assert punct, "paragraph-level inspect should flag split CJK + halfwidth period"
    dest = tmp_path / "split-punct-fixed.docx"
    fix_docx(mixed, dest, rules, before["findings"], [punct[0]["id"]])
    with zipfile.ZipFile(dest) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
    texts = [t.text or "" for t in document.findall(".//{%s}t" % W_NS)]
    assert texts[0] == "這是一段內文"
    assert texts[1] == "。"
    runs = document.findall(".//{%s}r" % W_NS)
    assert len(runs) >= 2

    node = _split_run_docx(tmp_path / "split-node.docx", "使用 Node", ".js 文件")
    node_report = inspect_docx(node, rules)
    node_dest = tmp_path / "split-node-fixed.docx"
    node_ids = [f["id"] for f in node_report["findings"] if f["rule_id"] == "punct-fullwidth"]
    if node_ids:
        fix_docx(node, node_dest, rules, node_report["findings"], node_ids)
    else:
        node_dest.write_bytes(node.read_bytes())
    with zipfile.ZipFile(node_dest) as zf:
        node_xml = etree.fromstring(zf.read("word/document.xml"))
    joined = "".join(t.text or "" for t in node_xml.findall(".//{%s}t" % W_NS))
    assert "Node.js" in joined
    assert "Node。js" not in joined
    node_texts = [t.text or "" for t in node_xml.findall(".//{%s}t" % W_NS)]
    assert node_texts[0] == "使用 Node"
    assert node_texts[1].startswith(".js")
