from __future__ import annotations

import asyncio
from urllib.parse import urlencode

from tests.test_codex_review_bot12 import (
    ECPAY_IV,
    ECPAY_KEY,
    _create_season_order,
    _ecpay_notify,
    _enable_ecpay,
    _order_status,
)
from tests.test_codex_review_bot12_round2 import SAMPLE_ORAL, _asgi_post_path, _error_text
from tests.test_codex_review_bot12_round3 import _entitlement_count
from tests.test_round6_fixes import _tmp_files

ORAL_PATH = "/api/oral/generate"
ECPAY_CALLBACK = "/api/billing/callback/ecpay"


def _assert_not_unlocked(client, order_id: str) -> None:
    assert _order_status(client, order_id) == "pending"
    assert _entitlement_count(order_id) == 0
    entitlement = client.get("/api/billing/entitlement")
    assert entitlement.status_code == 200, entitlement.text
    assert not (entitlement.json().get("season_pass") or {}).get("active")


def test_ecpay_missing_simulate_paid_does_not_unlock(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        simulate_paid=None,
    )
    paid = client.post(ECPAY_CALLBACK, data=payload)
    assert paid.status_code in {200, 400}, paid.text
    _assert_not_unlocked(client, order["id"])


def test_ecpay_hidden_simulate_paid_in_previous_field_does_not_unlock(client, monkeypatch):
    from app.payments.crypto import ecpay_check_mac_value

    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    signed = _ecpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        simulate_paid="1",
    )
    hidden = dict(signed)
    hidden["RtnMsg"] = f"{signed['RtnMsg']}&SimulatePaid=1"
    hidden.pop("SimulatePaid")
    assert hidden["CheckMacValue"] == ecpay_check_mac_value(signed, ECPAY_KEY, ECPAY_IV)
    paid = client.post(ECPAY_CALLBACK, data=hidden)
    assert paid.status_code in {200, 400}, paid.text
    _assert_not_unlocked(client, order["id"])


def test_ecpay_duplicate_simulate_paid_fields_do_not_unlock(client, monkeypatch):
    from app.payments.crypto import ecpay_check_mac_value

    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    signed = _ecpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        simulate_paid="0",
    )
    fields = [(key, value) for key, value in signed.items() if key != "CheckMacValue"]
    body = urlencode([("SimulatePaid", "1")] + fields + [("CheckMacValue", signed["CheckMacValue"])])
    assert signed["CheckMacValue"] == ecpay_check_mac_value(signed, ECPAY_KEY, ECPAY_IV)
    paid = client.post(
        ECPAY_CALLBACK,
        content=body.encode("utf-8"),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert paid.status_code in {200, 400}, paid.text
    _assert_not_unlocked(client, order["id"])


def test_ecpay_case_insensitive_duplicate_fields_do_not_unlock(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    signed = _ecpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        simulate_paid="0",
    )
    fields = [(key, value) for key, value in signed.items() if key not in {"CheckMacValue", "SimulatePaid"}]
    body = urlencode(
        [("simulatepaid", "1")] + fields + [("SimulatePaid", "0"), ("CheckMacValue", signed["CheckMacValue"])]
    )
    paid = client.post(
        ECPAY_CALLBACK,
        content=body.encode("utf-8"),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert paid.status_code in {200, 400}, paid.text
    _assert_not_unlocked(client, order["id"])


def test_ecpay_official_simulate_paid_zero_unlocks(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        simulate_paid="0",
    )
    paid = client.post(ECPAY_CALLBACK, data=payload)
    assert paid.status_code == 200, paid.text
    assert paid.text == "1|OK"
    assert _order_status(client, order["id"]) == "paid"


def test_oral_json_rate_limit_returns_429(client, monkeypatch):
    from app.limits import reset_limits

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "2")
    first = client.post(ORAL_PATH, json={"text": SAMPLE_ORAL})
    second = client.post(ORAL_PATH, json={"text": SAMPLE_ORAL})
    third = client.post(ORAL_PATH, json={"text": SAMPLE_ORAL})
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert third.status_code == 429, third.text
    detail = _error_text(third)
    assert any(token in detail for token in ("次數", "稍後", "過多"))


def test_oral_upload_rate_limit_returns_429(client, monkeypatch):
    from app.limits import reset_limits

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_RATE_LIMIT", "1")
    files = {"file": ("thesis.txt", SAMPLE_ORAL.encode("utf-8"), "text/plain")}
    first = client.post(ORAL_PATH, files=files)
    second = client.post(
        ORAL_PATH,
        files={"file": ("thesis.txt", SAMPLE_ORAL.encode("utf-8"), "text/plain")},
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 429, second.text
    assert any(token in _error_text(second) for token in ("次數", "稍後", "過多"))


def test_oral_disk_quota_rejects_before_parse(app, monkeypatch):
    from app.limits import reset_limits

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_QUOTA_BYTES", "1")
    body = b'{"text":"quota-check"}'
    status, consumed = _asgi_post_path(
        app,
        ORAL_PATH,
        [(b"content-type", b"application/json")],
        [body],
        declared_total=len(body),
    )
    assert status in {413, 429, 507}
    assert consumed == 0


def test_oral_concurrent_over_limit_rejected(app, monkeypatch):
    from app.limits import reset_limits

    reset_limits()
    monkeypatch.setenv("THESIS_UPLOAD_MAX_CONCURRENT", "1")
    started = 0
    release_holder: dict[str, asyncio.Event] = {}

    def make_hanging_receive():
        sent_first = False

        async def hanging_receive():
            nonlocal started, sent_first
            if not sent_first:
                sent_first = True
                started += 1
                return {"type": "http.request", "body": b'{"text":"hang', "more_body": True}
            await release_holder["event"].wait()
            return {"type": "http.request", "body": b'ing"}', "more_body": False}

        return hanging_receive

    async def _post_oral(receive, declared_total: int):
        messages: list[dict] = []

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": ORAL_PATH,
            "raw_path": ORAL_PATH.encode("ascii"),
            "query_string": b"",
            "headers": [
                (b"host", b"testserver"),
                (b"content-type", b"application/json"),
                (b"content-length", str(declared_total).encode("ascii")),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8798),
        }
        await app(scope, receive, send)
        start = next(m for m in messages if m["type"] == "http.response.start")
        return start["status"]

    async def run():
        release_holder["event"] = asyncio.Event()
        release = release_holder["event"]
        first = asyncio.create_task(_post_oral(make_hanging_receive(), declared_total=16))
        for _ in range(50):
            if started >= 1:
                break
            await asyncio.sleep(0.02)
        assert started >= 1
        await asyncio.sleep(0.05)

        second_chunks = [b'{"text":"second"}']

        async def second_receive():
            if second_chunks:
                body = second_chunks.pop(0)
                return {"type": "http.request", "body": body, "more_body": bool(second_chunks)}
            return {"type": "http.request", "body": b"", "more_body": False}

        status = await _post_oral(second_receive, declared_total=17)
        release.set()
        await first
        return status

    status = asyncio.run(run())
    assert status in {429, 503}
    assert _tmp_files() == set()


def test_oral_upload_temp_files_removed_after_parse(client, tmp_path):
    from app.config import DATA_DIR

    src = tmp_path / "oral-temp.txt"
    src.write_text(SAMPLE_ORAL, encoding="utf-8")
    before = _tmp_files()
    response = client.post(
        ORAL_PATH,
        files={"file": ("oral-temp.txt", src.read_bytes(), "text/plain")},
    )
    assert response.status_code == 200, response.text
    tmp = DATA_DIR / "tmp"
    leftovers = _tmp_files() - before
    assert leftovers == set()
    if tmp.exists():
        assert not any(item.suffix == ".part" for item in tmp.iterdir())
