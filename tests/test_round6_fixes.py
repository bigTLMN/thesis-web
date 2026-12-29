from __future__ import annotations

import asyncio
from pathlib import Path

from tests.conftest import make_bad_docx
from tests.test_api import upload


def _tmp_files() -> set[str]:
    from app.config import DATA_DIR

    tmp = DATA_DIR / "tmp"
    if not tmp.exists():
        return set()
    return {str(p) for p in tmp.iterdir() if p.is_file()}


async def _asgi_post_jobs_async(
    app,
    headers: list[tuple[bytes, bytes]],
    receive,
    declared_total: int | None = None,
):
    messages: list[dict] = []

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
    await app(scope, receive, send)
    start = next(m for m in messages if m["type"] == "http.response.start")
    resp_headers = {
        k.decode("latin-1").lower(): v.decode("latin-1") for k, v in start.get("headers", [])
    }
    return start["status"], resp_headers


def test_concurrent_uploads_over_limit_return_503(app, monkeypatch):
    from app.limits import reset_limits

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_MAX_CONCURRENT", "2")
    started = 0
    release_holder: dict[str, asyncio.Event] = {}

    def make_hanging_receive():
        sent_first = False

        async def hanging_receive():
            nonlocal started, sent_first
            if not sent_first:
                sent_first = True
                started += 1
                return {"type": "http.request", "body": b"partial-upload-bytes", "more_body": True}
            await release_holder["event"].wait()
            return {"type": "http.request", "body": b"", "more_body": False}

        return hanging_receive

    async def run():
        release_holder["event"] = asyncio.Event()
        release = release_holder["event"]
        headers = [(b"content-type", b"multipart/form-data; boundary=----abc")]
        tasks = [
            asyncio.create_task(
                _asgi_post_jobs_async(app, headers, make_hanging_receive(), declared_total=32)
            )
            for _ in range(2)
        ]
        for _ in range(50):
            if started >= 2:
                break
            await asyncio.sleep(0.02)
        assert started >= 2
        await asyncio.sleep(0.05)
        assert _tmp_files(), "in-progress uploads must spool to data/tmp"

        third_consumed = {"n": 0}
        third_chunks = [b"tiny"]

        async def third_receive():
            if third_chunks:
                body = third_chunks.pop(0)
                third_consumed["n"] += len(body)
                return {"type": "http.request", "body": body, "more_body": bool(third_chunks)}
            return {"type": "http.request", "body": b"", "more_body": False}

        status, headers_out = await _asgi_post_jobs_async(app, headers, third_receive, declared_total=4)
        release.set()
        await asyncio.gather(*tasks)
        return status, headers_out, third_consumed["n"]

    status, headers_out, consumed = asyncio.run(run())
    assert status == 503
    assert "retry-after" in headers_out
    assert headers_out["retry-after"]
    assert consumed == 0
    assert _tmp_files() == set()


def test_slow_upload_body_times_out(app, monkeypatch):
    import time

    from app.limits import reset_limits

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_READ_TIMEOUT_SEC", "0.25")

    async def slow_receive():
        await asyncio.sleep(2)
        return {"type": "http.request", "body": b"late", "more_body": False}

    async def run():
        return await _asgi_post_jobs_async(
            app,
            [(b"content-type", b"multipart/form-data; boundary=----abc")],
            slow_receive,
            declared_total=4,
        )

    t0 = time.monotonic()
    status, _headers = asyncio.run(run())
    elapsed = time.monotonic() - t0
    assert status == 408
    assert elapsed < 1.5
    assert _tmp_files() == set()


def test_upload_temp_files_are_removed_after_success_and_failure(client, tmp_path):
    from app.config import DATA_DIR
    from app.limits import reset_limits

    reset_limits()
    src = make_bad_docx(tmp_path / "round6.docx")
    created = upload(client, src.read_bytes(), "round6.docx")
    assert created.status_code == 200, created.text
    assert (DATA_DIR / "tmp").is_dir()
    assert _tmp_files() == set()

    reset_limits()
    bad = upload(client, b"not-a-docx", "bad.docx")
    assert bad.status_code == 400, bad.text
    assert _tmp_files() == set()


def test_startup_clears_leftover_upload_tmp_files(app):
    from app.config import DATA_DIR
    from app.limits import clear_upload_tmp

    tmp = DATA_DIR / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    leftover = tmp / "stale-upload.bin"
    leftover.write_bytes(b"leftover-bytes")
    assert leftover.exists()
    clear_upload_tmp()
    assert not leftover.exists()
    assert _tmp_files() == set()


def test_punctuation_keeps_numbered_filenames_and_drive_paths():
    from app.engine.punctuation import convert_chinese_punctuation

    assert convert_chinese_punctuation("請開啟論文(1).docx") == "請開啟論文(1).docx"
    assert convert_chinese_punctuation("請開啟論文(1).DOCX") == "請開啟論文(1).DOCX"
    assert convert_chinese_punctuation("請開啟附件(2).pdf") == "請開啟附件(2).pdf"
    assert convert_chinese_punctuation("路徑為C:論文.docx") == "路徑為C:論文.docx"
    assert convert_chinese_punctuation("路徑為 C:\\Users\\論文.docx") == "路徑為 C:\\Users\\論文.docx"
    assert convert_chinese_punctuation("路徑為 C:/Users/論文.docx") == "路徑為 C:/Users/論文.docx"
    assert convert_chinese_punctuation("備份在\\\\server\\share\\論文.docx") == "備份在\\\\server\\share\\論文.docx"
    assert convert_chinese_punctuation("請看 /home/user/專案/論文(1).docx,再繼續.") == (
        "請看 /home/user/專案/論文(1).docx，再繼續。"
    )
    assert convert_chinese_punctuation("聯絡 user.name@example.com,謝謝.") == (
        "聯絡 user.name@example.com，謝謝。"
    )
    mixed_url = "下載點 https://cdn.example.com/a,b:c(1) 後開啟."
    kept = convert_chinese_punctuation(mixed_url)
    assert "https://cdn.example.com/a,b:c(1)" in kept
    assert kept.endswith("後開啟。")
    assert convert_chinese_punctuation("執行 `print(a, b)` 即可.") == "執行 `print(a, b)` 即可。"
    assert convert_chinese_punctuation("這是說明(重要),請注意.") == "這是說明（重要），請注意。"
    assert convert_chinese_punctuation("這是一段內文,含有半形標點.結束") == "這是一段內文，含有半形標點。結束"
    assert convert_chinese_punctuation("請開啟論文.docx") == "請開啟論文.docx"


def test_punctuation_filename_keeps_halfwidth_inside_docx_paragraph(tmp_path):
    import zipfile

    from lxml import etree

    from app.engine.fix import fix_docx
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin
    from tests.conftest import set_run_font
    from docx import Document

    path = tmp_path / "name-punct.docx"
    doc = Document()
    p = doc.add_paragraph()
    run = p.add_run("請開啟論文(1).docx 並核對 C:論文.docx 即可.")
    set_run_font(run, "標楷體", "Times New Roman", 12)
    doc.save(path)

    rules = load_builtin()
    before = inspect_docx(path, rules)
    punct = [f for f in before["findings"] if f["rule_id"] == "punct-fullwidth"]
    dest = tmp_path / "name-punct-fixed.docx"
    if punct:
        fix_docx(path, dest, rules, before["findings"], [punct[0]["id"]])
    else:
        dest.write_bytes(path.read_bytes())
    with zipfile.ZipFile(dest) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
    text = "".join(node.text or "" for node in document.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
    assert "論文(1).docx" in text
    assert "C:論文.docx" in text
    assert "論文（1）.docx" not in text
    assert "C：論文.docx" not in text
    assert text.endswith("即可。")
