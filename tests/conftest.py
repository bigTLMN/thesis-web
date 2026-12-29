from __future__ import annotations

import io
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
ALLOWED_TEST_TMP_ROOTS = (Path("/mnt/usb/tmp"), Path("/tmp"))


def _choose_test_data() -> Path:
    usb_root = Path("/mnt/usb/tmp")
    usb_data = usb_root / "thesis-monetization-pytest"
    try:
        if usb_root.is_dir() and os.access(usb_root, os.W_OK):
            return usb_data
    except OSError:
        pass
    return Path("/tmp/thesis-monetization-pytest")


TEST_DATA = _choose_test_data()


def _abspath(path: Path) -> Path:
    return Path(os.path.abspath(os.fspath(path)))


def _is_strictly_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return path != root


def _clear_tree_nofollow(root: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(root, topdown=False, followlinks=False):
        current = Path(dirpath)
        for name in filenames:
            child = current / name
            if child.is_symlink() or child.is_file():
                for attempt in range(8):
                    try:
                        child.unlink()
                        break
                    except FileNotFoundError:
                        break
                    except PermissionError:
                        if attempt == 7:
                            raise
                        time.sleep(0.05)
        for name in dirnames:
            child = current / name
            if child.is_symlink():
                child.unlink()


def prepare_test_data_dir(path: Path, allowed_roots: tuple[Path, ...] | None = None) -> Path:
    roots = tuple(_abspath(root) for root in (allowed_roots or ALLOWED_TEST_TMP_ROOTS))
    if path.is_symlink():
        raise RuntimeError(f"測試資料目錄不可為符號連結：{path}")
    abs_path = _abspath(path)
    matched_root = next((root for root in roots if _is_strictly_under(abs_path, root)), None)
    if matched_root is None:
        raise RuntimeError(f"測試資料目錄必須位於預期的暫存根目錄之下：{path}")
    if abs_path.exists():
        if not abs_path.is_dir():
            raise RuntimeError(f"測試資料路徑必須是目錄：{path}")
        resolved = abs_path.resolve()
        resolved_root = matched_root.resolve()
        if not _is_strictly_under(resolved, resolved_root):
            raise RuntimeError(f"測試資料目錄解析後超出預期的暫存根目錄：{path}")
        _clear_tree_nofollow(abs_path)
    abs_path.mkdir(parents=True, exist_ok=True)
    uploads = abs_path / "uploads"
    if uploads.is_symlink():
        raise RuntimeError(f"測試上傳目錄不可為符號連結：{uploads}")
    uploads.mkdir(exist_ok=True)
    return abs_path


def pytest_configure() -> None:
    prepare_test_data_dir(TEST_DATA)
    os.environ["THESIS_ROOT"] = str(ROOT)
    os.environ["THESIS_DATA_DIR"] = str(TEST_DATA)
    os.environ["THESIS_COOKIE_SECURE"] = "0"
    os.environ["AUTH_REQUIRED"] = "false"
    os.environ["THESIS_AI_ENABLED"] = "true"
    os.environ["THESIS_AI_BIN"] = "/nonexistent/cursor-agent-for-tests"
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def app():
    pytest_configure()
    from app.main import app as fastapi_app
    from app.db import init_db
    from app.worker import start_worker

    init_db()
    start_worker()
    return fastapi_app


@pytest.fixture()
def client(app):
    from fastapi.testclient import TestClient

    from app.limits import reset_limits

    reset_limits()
    from app.db import init_db, tx

    init_db()
    with tx() as db:
        db.execute("DELETE FROM ai_usage")
        db.execute("DELETE FROM ai_rewrites")
        db.execute("DELETE FROM entitlements")
        db.execute("DELETE FROM orders")
    with TestClient(app) as c:
        c.get("/api/session")
        yield c


@pytest.fixture()
def other_client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        c.get("/api/session")
        yield c


@pytest.fixture(autouse=True)
def _block_real_ai(monkeypatch):
    def _blocked(prompt, model):
        raise RuntimeError("tests must mock app.ai.run_ai")

    monkeypatch.setattr("app.ai.run_ai", _blocked)


@pytest.fixture(autouse=True)
def _clear_static_member_cache():
    from app.member_proxy import clear_static_member_cache

    clear_static_member_cache()
    yield
    clear_static_member_cache()


@pytest.fixture(autouse=True)
def _payment_provider_mock(monkeypatch):
    monkeypatch.setenv("PAYMENT_PROVIDER", "mock")


def set_run_font(run, east_asia: str, ascii_font: str, size_pt: float) -> None:
    run.font.size = Pt(size_pt)
    run.font.name = ascii_font
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = etree.SubElement(rpr, qn("w:rFonts"))
    rfonts.set(qn("w:eastAsia"), east_asia)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)


def make_bad_docx(path: Path) -> Path:
    doc = Document()
    for section in doc.sections:
        section.page_width = Mm(215.9)
        section.page_height = Mm(279.4)
        section.top_margin = Mm(20)
        section.bottom_margin = Mm(20)
        section.left_margin = Mm(20)
        section.right_margin = Mm(20)
    h = doc.add_heading("第一章 緒論", level=1)
    for run in h.runs:
        set_run_font(run, "新細明體", "Calibri", 12)
        run.bold = False
    p = doc.add_paragraph()
    run = p.add_run("這是一段內文,含有半形標點.以及英文句點 3.14 應保留.")
    set_run_font(run, "新細明體", "Calibri", 11)
    p2 = doc.add_paragraph()
    run2 = p2.add_run("圖1 研究架構")
    set_run_font(run2, "新細明體", "Calibri", 11)
    p3 = doc.add_paragraph()
    run3 = p3.add_run("圖3 缺少圖2")
    set_run_font(run3, "新細明體", "Calibri", 11)
    doc.save(path)
    return path


def grant_single_fix(client, job_id: str) -> dict:
    created = client.post("/api/billing/orders", json={"plan_id": "single_fix", "job_id": job_id})
    assert created.status_code == 200, created.text
    order_id = created.json()["id"]
    paid = client.post(f"/api/billing/mock/pay/{order_id}")
    assert paid.status_code == 200, paid.text
    return paid.json()


def grant_season_pass(client) -> dict:
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    order_id = created.json()["id"]
    paid = client.post(f"/api/billing/mock/pay/{order_id}")
    assert paid.status_code == 200, paid.text
    return paid.json()


def docx_bytes(path: Path) -> bytes:
    return path.read_bytes()


def make_xxe_docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""",
        )
        zf.writestr(
            "word/document.xml",
            """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t>&xxe;</w:t></w:r></w:p></w:body></w:document>""",
        )
        zf.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""",
        )
    return buf.getvalue()


def make_zip_bomb() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>""",
        )
        zf.writestr("word/document.xml", "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body/></w:document>")
        zf.writestr("word/huge.bin", b"\x00" * (12 * 1024 * 1024))
    return buf.getvalue()


def make_macro_docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'></Types>")
        zf.writestr("word/document.xml", "<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body/></w:document>")
        zf.writestr("word/vbaProject.bin", b"macro")
    return buf.getvalue()
