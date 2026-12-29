from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

from tests.test_review_fixes import _asgi_post_jobs
from tests.test_round4_fixes import _write_docx

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


def _temp_files_over(limit: int) -> set[tuple[str, int]]:
    from app.config import DATA_DIR

    roots = {DATA_DIR, Path("/tmp"), Path("/var/tmp")}
    if os.name != "nt":
        roots.add(Path(tempfile.gettempdir()))
    found: set[tuple[str, int]] = set()
    for root in roots:
        if not root.exists():
            continue
        try:
            walker = root.rglob("*")
            for path in walker:
                try:
                    if path.is_file() and path.stat().st_size > limit:
                        found.add((str(path), path.stat().st_size))
                except OSError:
                    continue
        except OSError:
            continue
    return found


def test_upload_guard_rejects_oversized_content_length_before_body(app):
    from app.config import MAX_UPLOAD_BYTES
    from app.limits import reset_limits

    reset_limits()
    before = _temp_files_over(1024 * 1024)
    huge = MAX_UPLOAD_BYTES + 512 * 1024
    status, consumed = _asgi_post_jobs(
        app,
        [(b"content-type", b"multipart/form-data; boundary=----abc")],
        [b"this-body-must-not-be-read"],
        declared_total=huge,
    )
    after = _temp_files_over(1024 * 1024)
    assert status == 413
    assert consumed == 0
    assert after == before


def test_upload_guard_aborts_oversized_chunked_body(app):
    from app.config import MAX_UPLOAD_BYTES
    from app.limits import MAX_UPLOAD_REQUEST_BYTES, reset_limits

    reset_limits()
    before = _temp_files_over(1024 * 1024)
    oversized = MAX_UPLOAD_REQUEST_BYTES + 128 * 1024
    chunk = b"x" * (64 * 1024)
    chunks: list[bytes] = []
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
    after = _temp_files_over(1024 * 1024)
    assert status == 413
    assert consumed <= MAX_UPLOAD_REQUEST_BYTES + len(chunk)
    assert consumed < oversized
    assert after == before
    assert MAX_UPLOAD_BYTES < MAX_UPLOAD_REQUEST_BYTES


def test_upload_guard_is_outer_and_covers_jobs_post(app):
    stack = app.build_middleware_stack()
    names: list[str] = []
    node = stack
    for _ in range(20):
        if node is None:
            break
        names.append(type(node).__name__)
        node = getattr(node, "app", None)
    assert "UploadGuardMiddleware" in names
    assert names.index("UploadGuardMiddleware") < names.index("BaseHTTPMiddleware")


def _toc_field_docx(path: Path) -> Path:
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p>
      <w:r><w:fldChar w:fldCharType="begin"/></w:r>
      <w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>
      <w:r><w:fldChar w:fldCharType="separate"/></w:r>
      <w:r><w:t>目錄,開始.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>第一章 緒論,頁碼 1.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:fldChar w:fldCharType="begin"/></w:r>
      <w:r><w:instrText xml:space="preserve"> PAGEREF _Toc1 \\h </w:instrText></w:r>
      <w:r><w:fldChar w:fldCharType="separate"/></w:r>
      <w:r><w:t>3</w:t></w:r>
      <w:r><w:fldChar w:fldCharType="end"/></w:r>
      <w:r><w:t> 研究背景,續.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>1.1 小節,頁碼 2.</w:t></w:r>
      <w:r><w:fldChar w:fldCharType="end"/></w:r>
    </w:p>
    <w:p>
      <w:fldSimple w:instr=" PAGE ">
        <w:r><w:t>頁碼,結果.</w:t></w:r>
      </w:fldSimple>
    </w:p>
    <w:p>
      <w:r><w:t>這是正文,應該轉換.</w:t></w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701" w:header="720" w:footer="720" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    return _write_docx(path, document)


def _paragraph_plain_text(paragraph: etree._Element) -> str:
    return "".join(node.text or "" for node in paragraph.findall(f".//{_w('t')}"))


def test_punctuation_skips_cross_paragraph_toc_field_and_keeps_body(tmp_path):
    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = _toc_field_docx(tmp_path / "toc-cross.docx")
    rules = load_builtin()
    before = inspect_docx(src, rules)
    punct = [f for f in before["findings"] if f["rule_id"] == "punct-fullwidth"]
    assert punct, "body halfwidth punctuation should still be flagged"
    assert any(f["rule_id"] in {"fields-present", "fields-update-hint"} for f in before["findings"])

    dest = tmp_path / "toc-cross-fixed.docx"
    fix_docx(src, dest, rules, before["findings"], [punct[0]["id"]])
    with zipfile.ZipFile(dest) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
    body = document.find(_w("body"))
    assert body is not None
    paras = [n for n in body if etree.QName(n).localname == "p"]
    texts = [_paragraph_plain_text(p) for p in paras]
    assert texts[0] == "目錄,開始."
    assert texts[1] == "第一章 緒論,頁碼 1."
    assert texts[2] == "3 研究背景,續."
    assert texts[3] == "1.1 小節,頁碼 2."
    assert texts[4] == "頁碼,結果."
    assert texts[5] == "這是正文，應該轉換。"


def test_inspect_does_not_autofix_punctuation_inside_open_toc_field(tmp_path):
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}">
  <w:body>
    <w:p>
      <w:r><w:fldChar w:fldCharType="begin"/></w:r>
      <w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" </w:instrText></w:r>
      <w:r><w:fldChar w:fldCharType="separate"/></w:r>
      <w:r><w:t>目錄結果</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>第一章 緒論,仍在目錄欄位中.</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>第二章 文獻</w:t></w:r>
      <w:r><w:fldChar w:fldCharType="end"/></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>正文已經是全形標點。</w:t></w:r>
    </w:p>
    <w:sectPr>
      <w:pgSz w:w="11906" w:h="16838"/>
      <w:pgMar w:top="1701" w:right="1418" w:bottom="1418" w:left="1701"/>
    </w:sectPr>
  </w:body>
</w:document>
""".encode("utf-8")
    src = _write_docx(tmp_path / "toc-inspect.docx", document)
    report = inspect_docx(src, load_builtin())
    assert not any(f["rule_id"] == "punct-fullwidth" and f.get("autofixable") for f in report["findings"])
    hints = [f for f in report["findings"] if f["category"] == "fields"]
    assert hints
    assert any("F9" in (f.get("message") or "") for f in hints)


def test_punctuation_keeps_filenames_extensions_and_urls():
    from app.engine.punctuation import convert_chinese_punctuation

    assert convert_chinese_punctuation("請開啟論文.docx") == "請開啟論文.docx"
    assert convert_chinese_punctuation("請開啟論文.DOCX") == "請開啟論文.DOCX"
    assert convert_chinese_punctuation("請下載附件.pdf") == "請下載附件.pdf"
    assert convert_chinese_punctuation("執行 main.py 即可") == "執行 main.py 即可"
    assert convert_chinese_punctuation("執行腳本.py") == "執行腳本.py"
    assert convert_chinese_punctuation("造訪 example.com 下載") == "造訪 example.com 下載"
    assert convert_chinese_punctuation("造訪網站.com.tw") == "造訪網站.com.tw"
    converted = convert_chinese_punctuation("這是一段內文,含有半形標點.結束")
    assert converted == "這是一段內文，含有半形標點。結束"
    assert convert_chinese_punctuation("這是一段內文.") == "這是一段內文。"
    assert convert_chinese_punctuation("這是一段內文. ") == "這是一段內文。 "
    url = "請見 https://example.com/a,b:c 與 http://foo.bar/x,y"
    assert convert_chinese_punctuation(url) == url
    mixed = "下載點 https://cdn.example.com/pkg,ver 後開啟."
    kept = convert_chinese_punctuation(mixed)
    assert "https://cdn.example.com/pkg,ver" in kept
    assert "https：" not in kept
    assert "http：" not in kept
    assert ":/" in kept
