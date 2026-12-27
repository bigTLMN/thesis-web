from __future__ import annotations

import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from tests.conftest import make_bad_docx
from tests.test_api import upload


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def test_upload_rate_limit_dict_hard_cap_expired_and_lru(monkeypatch):
    from app import limits

    limits.reset_limits()
    monkeypatch.setenv("THESIS_MAX_TRACKED_IPS", "3")
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "10")
    monkeypatch.setenv("THESIS_UPLOAD_RATE_WINDOW_SEC", "60")

    limits.check_upload_rate("10.0.0.1")
    limits.check_upload_rate("10.0.0.2")
    limits.check_upload_rate("10.0.0.3")
    assert len(limits._hits) == 3

    limits.check_upload_rate("10.0.0.1")
    limits.check_upload_rate("10.0.0.4")
    assert len(limits._hits) <= 3
    assert "10.0.0.4" in limits._hits
    assert "10.0.0.2" not in limits._hits

    limits.reset_limits()
    now = time.time()
    limits._hits["expired-a"] = deque([now - 120])
    limits._hits["expired-b"] = deque([now - 90])
    limits._hits["live"] = deque([now])
    limits.check_upload_rate("fresh")
    assert len(limits._hits) <= 3
    assert "fresh" in limits._hits
    assert "live" in limits._hits
    assert "expired-a" not in limits._hits or "expired-b" not in limits._hits


def test_ndltd_rate_limit_dict_hard_cap_expired_and_lru(monkeypatch):
    from app import limits

    limits.reset_limits()
    monkeypatch.setenv("THESIS_MAX_TRACKED_IPS", "3")
    monkeypatch.setenv("THESIS_NDLTD_RATE_LIMIT", "30")
    monkeypatch.setenv("THESIS_NDLTD_RATE_WINDOW_SEC", "60")

    limits.check_ndltd_rate("10.1.0.1")
    limits.check_ndltd_rate("10.1.0.2")
    limits.check_ndltd_rate("10.1.0.3")
    assert len(limits._ndltd_hits) == 3

    limits.check_ndltd_rate("10.1.0.1")
    limits.check_ndltd_rate("10.1.0.4")
    assert len(limits._ndltd_hits) <= 3
    assert "10.1.0.4" in limits._ndltd_hits
    assert "10.1.0.2" not in limits._ndltd_hits

    limits.reset_limits()
    now = time.time()
    limits._ndltd_hits["expired-a"] = deque([now - 120])
    limits._ndltd_hits["expired-b"] = deque([now - 90])
    limits._ndltd_hits["live"] = deque([now])
    limits.check_ndltd_rate("fresh")
    assert len(limits._ndltd_hits) <= 3
    assert "fresh" in limits._ndltd_hits
    assert "live" in limits._ndltd_hits
    assert "expired-a" not in limits._ndltd_hits or "expired-b" not in limits._ndltd_hits


def test_rate_limit_status_and_detail_unchanged(monkeypatch):
    from fastapi import HTTPException

    from app import limits

    limits.reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "1")
    monkeypatch.setenv("THESIS_UPLOAD_RATE_WINDOW_SEC", "60")
    limits.check_upload_rate("rate-ip")
    try:
        limits.check_upload_rate("rate-ip")
        raise AssertionError("expected 429")
    except HTTPException as exc:
        assert exc.status_code == 429
        assert exc.detail == "上傳次數過多，請稍後再試"

    monkeypatch.setenv("THESIS_NDLTD_RATE_LIMIT", "1")
    monkeypatch.setenv("THESIS_NDLTD_RATE_WINDOW_SEC", "60")
    limits.check_ndltd_rate("ndltd-ip")
    try:
        limits.check_ndltd_rate("ndltd-ip")
        raise AssertionError("expected 429")
    except HTTPException as exc:
        assert exc.status_code == 429
        assert exc.detail == "查詢次數過多，請稍後再試"


def test_concurrent_uploads_cannot_race_past_quota(app, tmp_path, monkeypatch):
    from app import limits
    from app.worker import create_job as real_create_job

    limits.reset_limits()
    src = make_bad_docx(tmp_path / "quota-race.docx")
    payload = src.read_bytes()
    usage = limits.uploads_usage_bytes()
    monkeypatch.setenv("THESIS_UPLOAD_QUOTA_BYTES", str(usage + len(payload) + max(len(payload) // 2, 1)))
    monkeypatch.setenv("THESIS_UPLOAD_MAX_CONCURRENT", "2")
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "20")

    started = threading.Barrier(2)

    def slow_create_job(session_id, filename, data, profile_id):
        time.sleep(0.35)
        return real_create_job(session_id, filename, data, profile_id)

    monkeypatch.setattr("app.main.create_job", slow_create_job)

    results: list[int] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        with TestClient(app) as local:
            local.get("/api/session")
            started.wait(timeout=5)
            resp = local.post(
                "/api/jobs",
                files={"file": (f"quota-{index}.docx", payload, DOCX_MIME)},
                data={"profile_id": "tw-thesis-default"},
            )
            with lock:
                results.append(resp.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(worker, (1, 2)))

    assert sorted(results) in ([200, 507], [507, 200])
    assert limits.uploads_usage_bytes() <= limits.quota_limit_bytes()
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0


def test_failed_upload_releases_quota_reservation(client, tmp_path, monkeypatch):
    from app import limits

    limits.reset_limits()
    src = make_bad_docx(tmp_path / "ok.docx")
    payload = src.read_bytes()
    usage = limits.uploads_usage_bytes()
    # Middleware checks Content-Length, which includes multipart overhead.
    monkeypatch.setenv("THESIS_UPLOAD_QUOTA_BYTES", str(usage + len(payload) + 64 * 1024))

    failed = client.post(
        "/api/jobs",
        files={"file": ("broken.docx", b"not-a-docx", DOCX_MIME)},
        data={"profile_id": "tw-thesis-default"},
    )
    assert failed.status_code == 400, failed.text
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0

    ok = upload(client, payload, "ok.docx")
    assert ok.status_code == 200, ok.text
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0


def test_chunked_upload_without_content_length_does_not_rescan_per_chunk(app, monkeypatch):
    import asyncio

    from app import limits

    limits.reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "20")
    scans = {"n": 0}
    real_usage = limits.uploads_usage_bytes

    def counting_usage():
        scans["n"] += 1
        return real_usage()

    monkeypatch.setattr(limits, "uploads_usage_bytes", counting_usage)

    n_chunks = 48
    chunks = [b"x" * 8 for _ in range(n_chunks)]
    sent = {"n": 0}
    pending = list(chunks)

    async def receive():
        if not pending:
            return {"type": "http.request", "body": b"", "more_body": False}
        body = pending.pop(0)
        sent["n"] += len(body)
        return {"type": "http.request", "body": body, "more_body": bool(pending)}

    messages = []

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"multipart/form-data; boundary=----abc"),
            (b"transfer-encoding", b"chunked"),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8798),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    assert start["status"] in {400, 413, 422}
    assert sent["n"] == n_chunks * 8
    assert scans["n"] < n_chunks
    assert scans["n"] <= 8


def test_second_upload_succeeds_after_commit_without_double_counting(client, tmp_path, monkeypatch):
    from app import limits

    limits.reset_limits()
    src = make_bad_docx(tmp_path / "quota-after-commit.docx")
    payload = src.read_bytes()
    usage = limits.uploads_usage_bytes()
    overhead = 64 * 1024
    monkeypatch.setenv(
        "THESIS_UPLOAD_QUOTA_BYTES",
        str(usage + 2 * (len(payload) + overhead)),
    )
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "20")

    first = upload(client, payload, "first.docx")
    assert first.status_code == 200, first.text
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0

    second = upload(client, payload, "second.docx")
    assert second.status_code == 200, second.text
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0
    assert limits.uploads_usage_bytes() <= limits.quota_limit_bytes()


def test_reservation_released_when_file_is_committed_before_handler_returns(
    app, tmp_path, monkeypatch
):
    from app import limits
    from app.worker import create_job as real_create_job

    limits.reset_limits()
    src = make_bad_docx(tmp_path / "quota-commit-window.docx")
    payload = src.read_bytes()
    usage = limits.uploads_usage_bytes()
    overhead = 64 * 1024
    monkeypatch.setenv(
        "THESIS_UPLOAD_QUOTA_BYTES",
        str(usage + 2 * (len(payload) + overhead)),
    )
    monkeypatch.setenv("THESIS_UPLOAD_MAX_CONCURRENT", "2")
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "20")

    committed = threading.Event()
    finish = threading.Event()
    hold_first = {"pending": True}

    def hold_after_commit(session_id, filename, data, profile_id):
        job = real_create_job(session_id, filename, data, profile_id)
        if hold_first["pending"]:
            hold_first["pending"] = False
            committed.set()
            assert finish.wait(timeout=5)
        return job

    monkeypatch.setattr("app.main.create_job", hold_after_commit)

    results: dict[str, int] = {}

    def first_upload() -> None:
        with TestClient(app) as local:
            local.get("/api/session")
            resp = local.post(
                "/api/jobs",
                files={"file": ("first-commit.docx", payload, DOCX_MIME)},
                data={"profile_id": "tw-thesis-default"},
            )
            results["first"] = resp.status_code

    worker = threading.Thread(target=first_upload)
    worker.start()
    try:
        assert committed.wait(timeout=5)
        assert getattr(limits, "_reserved_quota_bytes", 0) == 0

        with TestClient(app) as local:
            local.get("/api/session")
            second = local.post(
                "/api/jobs",
                files={"file": ("second-commit.docx", payload, DOCX_MIME)},
                data={"profile_id": "tw-thesis-default"},
            )
            results["second"] = second.status_code
    finally:
        finish.set()
        worker.join(timeout=5)
    assert results.get("first") == 200
    assert results.get("second") == 200
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0


def test_commit_upload_bytes_releases_reservation_under_quota_lock(tmp_path):
    from app import limits

    limits.reset_limits()
    payload = b"committed-upload-bytes"
    reservation = limits.QuotaReservation()
    reservation.ensure(len(payload))
    dest = tmp_path / "committed.docx"
    limits.commit_upload_bytes(dest, payload, reservation)
    assert dest.read_bytes() == payload
    assert reservation._released is True
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0

    other = limits.QuotaReservation()
    other.ensure(len(payload))
    token = limits.bind_upload_quota_commit(other.release)
    dest2 = tmp_path / "committed-callback.docx"
    try:
        limits.commit_upload_bytes(dest2, payload)
    finally:
        limits.reset_upload_quota_commit(token)
        other.release()
    assert dest2.read_bytes() == payload
    assert other._released is True
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0


def test_reset_limits_clears_rate_and_quota_state(monkeypatch):
    from app import limits

    monkeypatch.setenv("THESIS_MAX_TRACKED_IPS", "8")
    limits.reset_limits()
    limits.check_upload_rate("reset-upload")
    limits.check_ndltd_rate("reset-ndltd")
    limits.begin_ndltd_query("reset-ndltd")
    assert limits._try_begin_upload()
    reserve = getattr(limits, "reserve_disk_quota", None)
    if callable(reserve):
        reserve(128)
    limits.reset_limits()
    assert len(limits._hits) == 0
    assert len(limits._ndltd_hits) == 0
    assert len(limits._ndltd_ip_active) == 0
    assert limits._active_uploads == 0
    assert limits._ndltd_global_active == 0
    assert getattr(limits, "_reserved_quota_bytes", 0) == 0
