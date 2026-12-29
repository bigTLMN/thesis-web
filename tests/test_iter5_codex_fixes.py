from __future__ import annotations

import asyncio
import threading
import time

from tests.conftest import grant_single_fix, make_bad_docx
from tests.test_ai import _first_body_index, _mock_ai, _ready_job
from tests.test_api import upload, wait_job
from tests.test_iter5_round5 import _ready_demo


def test_delete_job_mid_rewrite_does_not_leave_orphaned_ai_rewrites(client, tmp_path, monkeypatch):
    from app.db import connect

    started = threading.Event()
    release = threading.Event()

    def fake(prompt, model):
        started.set()
        assert release.wait(timeout=15)
        return "潤稿後的學術段落。"

    monkeypatch.setattr("app.ai.run_ai", fake)
    job_id, _orig = _ready_job(client, tmp_path, "orphan-rewrite.docx")
    idx = _first_body_index(client, job_id)
    result: dict = {}

    def do_rewrite():
        result["resp"] = client.post(
            f"/api/jobs/{job_id}/rewrite",
            json={"paragraph_index": idx, "mode": "academic"},
        )

    worker = threading.Thread(target=do_rewrite, name="rewrite-during-delete")
    worker.start()
    assert started.wait(timeout=10), "AI rewrite did not start"
    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200, deleted.text
    release.set()
    worker.join(timeout=15)
    assert not worker.is_alive()
    resp = result.get("resp")
    assert resp is not None
    assert resp.status_code in {404, 409, 410}
    leftover = connect().execute(
        "SELECT COUNT(*) AS n FROM ai_rewrites WHERE job_id = ?",
        (job_id,),
    ).fetchone()["n"]
    assert leftover == 0
    missing = client.get(f"/api/jobs/{job_id}")
    assert missing.status_code == 404


async def _asgi_post_demo(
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
        "path": "/api/jobs/demo",
        "raw_path": b"/api/jobs/demo",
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


def test_demo_job_respects_upload_guards(app, client, monkeypatch):
    from app.limits import reset_limits

    reset_limits()
    huge = 64 * 1024
    consumed = {"n": 0}

    async def oversized_receive():
        consumed["n"] += 4
        return {"type": "http.request", "body": b"tiny", "more_body": False}

    status, _headers = asyncio.run(
        _asgi_post_demo(
            app,
            [(b"content-type", b"application/json")],
            oversized_receive,
            declared_total=huge,
        )
    )
    assert status == 413
    assert consumed["n"] == 0

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_READ_TIMEOUT_SEC", "0.25")

    async def slow_receive():
        await asyncio.sleep(2)
        return {"type": "http.request", "body": b"{}", "more_body": False}

    t0 = time.monotonic()
    timeout_status, _timeout_headers = asyncio.run(
        _asgi_post_demo(
            app,
            [(b"content-type", b"application/json")],
            slow_receive,
            declared_total=2,
        )
    )
    elapsed = time.monotonic() - t0
    assert timeout_status == 408
    assert elapsed < 1.5

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_MAX_CONCURRENT", "1")
    started = {"n": 0}
    release_holder: dict[str, asyncio.Event] = {}

    def make_hanging_receive():
        sent_first = False

        async def hanging_receive():
            nonlocal sent_first
            if not sent_first:
                sent_first = True
                started["n"] += 1
                return {"type": "http.request", "body": b"{", "more_body": True}
            await release_holder["event"].wait()
            return {"type": "http.request", "body": b"}", "more_body": False}

        return hanging_receive

    async def concurrency_run():
        release_holder["event"] = asyncio.Event()
        release = release_holder["event"]
        headers = [(b"content-type", b"application/json")]
        first = asyncio.create_task(
            _asgi_post_demo(app, headers, make_hanging_receive(), declared_total=2)
        )
        for _ in range(50):
            if started["n"] >= 1:
                break
            await asyncio.sleep(0.02)
        assert started["n"] >= 1
        second_consumed = {"n": 0}

        async def second_receive():
            second_consumed["n"] += 2
            return {"type": "http.request", "body": b"{}", "more_body": False}

        second_status, second_headers = await _asgi_post_demo(
            app, headers, second_receive, declared_total=2
        )
        release.set()
        await first
        return second_status, second_headers, second_consumed["n"]

    second_status, second_headers, second_consumed_n = asyncio.run(concurrency_run())
    assert second_status == 503
    assert second_headers.get("retry-after")
    assert second_consumed_n == 0

    reset_limits()
    codes = []
    consumed_total = 0
    for _ in range(11):
        hit_consumed = {"n": 0}

        async def rate_receive():
            hit_consumed["n"] += 4
            return {"type": "http.request", "body": b"tiny", "more_body": False}

        status, _headers = asyncio.run(
            _asgi_post_demo(
                app,
                [(b"content-type", b"application/json")],
                rate_receive,
                declared_total=huge,
            )
        )
        codes.append(status)
        consumed_total += hit_consumed["n"]
    assert codes[:10] == [413] * 10
    assert codes[10] == 429
    assert consumed_total == 0

    reset_limits()
    created = client.post("/api/jobs/demo", json={})
    assert created.status_code in {200, 201}, created.text
    assert created.json().get("id")


def test_demo_health_score_starts_positive_below_85_and_improves_after_fix(client):
    job_id, job = _ready_demo(client)
    before = int((job.get("health_score") or {}).get("score") or 0)
    assert before > 0
    assert before < 85
    selected = [item["id"] for item in job.get("findings") or [] if item.get("autofixable")]
    assert selected
    grant_single_fix(client, job_id)
    fixed = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert fixed.status_code == 200, fixed.text
    after_job = wait_job(client, job_id, {"fixed"})
    after = int((after_job.get("health_score") or {}).get("score") or 0)
    assert after > before


def test_health_score_caps_penalty_per_category():
    from app.engine.inspect import compute_health_score

    findings = [{"severity": "error", "category": "fonts", "autofixable": True} for _ in range(20)]
    scored = compute_health_score(findings)
    assert scored["score"] > 0
    assert 0 <= scored["score"] <= 100
    font = next(row for row in scored["breakdown"] if row["key"] == "font")
    assert font["errors"] == 20
    assert font["score"] >= 88
    assert scored["score"] >= 88


def _docx_plain_text(payload: bytes) -> str:
    import io
    import zipfile

    from lxml import etree

    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        document = etree.fromstring(zf.read("word/document.xml"))
    return "".join(
        node.text or ""
        for node in document.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")
    )


def test_reinspect_after_fix_keeps_working_docx(client, tmp_path):
    src = make_bad_docx(tmp_path / "keep-fixed.docx")
    created = upload(client, src.read_bytes(), "keep-fixed.docx")
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    punct = next(f for f in job["findings"] if f["category"] == "punct" and f.get("autofixable"))
    grant_single_fix(client, job_id)
    first = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": [punct["id"]]})
    assert first.status_code == 200, first.text
    after_fix = wait_job(client, job_id, {"fixed"})
    assert after_fix["has_fixed"] is True
    orig_bytes = client.get(f"/api/jobs/{job_id}/download/orig").content
    fixed_bytes = client.get(f"/api/jobs/{job_id}/download/fixed").content
    assert "內文，含有半形標點。" in _docx_plain_text(fixed_bytes)
    assert "內文,含有半形標點." in _docx_plain_text(orig_bytes)

    again = client.post(f"/api/jobs/{job_id}/inspect", json={"profile_id": "ntu-thesis"})
    assert again.status_code == 200, again.text
    reinspected = wait_job(client, job_id, {"ready", "fixed"})
    assert reinspected["has_fixed"] is True
    assert reinspected["profile_id"] == "ntu-thesis"
    still_fixed = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert still_fixed.status_code == 200
    assert still_fixed.content == fixed_bytes
    leftover = [f for f in reinspected.get("findings") or [] if f.get("autofixable") and f["category"] != "punct"]
    assert leftover, "expected remaining autofixable findings after punctuation-only fix"
    second = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": [leftover[0]["id"]]})
    assert second.status_code == 200, second.text
    done = wait_job(client, job_id, {"fixed"})
    orig_after = client.get(f"/api/jobs/{job_id}/download/orig").content
    assert orig_after == orig_bytes
    working_text = _docx_plain_text(client.get(f"/api/jobs/{job_id}/download/fixed").content)
    assert "內文，含有半形標點。" in working_text
    assert "內文,含有半形標點." not in working_text
    assert done["has_fixed"] is True
