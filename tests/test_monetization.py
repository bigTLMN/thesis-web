from __future__ import annotations

import io
import struct
import zlib
from xml.etree import ElementTree

from tests.conftest import grant_season_pass, grant_single_fix, make_bad_docx
from tests.test_api import upload, wait_job

SAMPLE_ORAL = """
題目：深度學習於光學檢測之應用
本研究探討深度學習模型在光學瑕疵檢測的可行性。
研究方法：卷積神經網路實驗法
研究對象與資料：共 1200 張產線影像
研究結果：模型準確率達 96%，可降低人工複檢時間。
關鍵詞包含光學檢測、瑕疵分類與產線自動化。
"""


def _ready_job(client, tmp_path, name: str = "pay.docx"):
    src = make_bad_docx(tmp_path / name)
    created = upload(client, src.read_bytes(), name)
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    job = wait_job(client, job_id, {"ready"})
    return job_id, job, src.read_bytes()


def test_free_inspect_still_works(client, tmp_path):
    job_id, job, original = _ready_job(client, tmp_path, "free.docx")
    assert job["status"] == "ready"
    assert job["findings"]
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.status_code == 200
    assert orig.content == original
    report = client.get(f"/api/jobs/{job_id}/download/report")
    assert report.status_code == 200


def test_billing_plans_and_create_order(client, tmp_path):
    plans = client.get("/api/billing/plans")
    assert plans.status_code == 200, plans.text
    payload = plans.json()["plans"]
    by_id = {item["id"]: item for item in payload}
    assert by_id["single_fix"]["price_twd"] == 149
    assert by_id["season_pass"]["price_twd"] == 399
    job_id, _job, _original = _ready_job(client, tmp_path, "order.docx")
    created = client.post("/api/billing/orders", json={"plan_id": "single_fix", "job_id": job_id})
    assert created.status_code == 200, created.text
    order = created.json()
    assert order["plan_id"] == "single_fix"
    assert order["amount_twd"] == 149
    assert order["status"] == "pending"
    fetched = client.get(f"/api/billing/orders/{order['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == order["id"]


def test_other_owner_cannot_read_or_pay_order(client, other_client, tmp_path):
    job_id, _job, _original = _ready_job(client, tmp_path, "owner.docx")
    created = client.post("/api/billing/orders", json={"plan_id": "single_fix", "job_id": job_id})
    order_id = created.json()["id"]
    assert other_client.get(f"/api/billing/orders/{order_id}").status_code == 404
    stolen = other_client.post(f"/api/billing/mock/pay/{order_id}")
    assert stolen.status_code == 404
    unpaid = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert unpaid.status_code in {402, 404}


def test_unpaid_fixed_download_returns_402(client, tmp_path):
    job_id, job, _original = _ready_job(client, tmp_path, "unpaid.docx")
    selected = [item["id"] for item in job["findings"] if item.get("autofixable")]
    unpaid_fix = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert unpaid_fix.status_code == 402, unpaid_fix.text
    blocked = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert blocked.status_code == 402
    body = blocked.json()
    plans = body.get("plans") or (body.get("detail") or {}).get("plans")
    assert plans
    prices = {item["id"]: item["price_twd"] for item in plans}
    assert prices["single_fix"] == 149
    assert prices["season_pass"] == 399
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    report = client.get(f"/api/jobs/{job_id}/download/report")
    assert orig.status_code == 200
    assert report.status_code == 200
    unlock = client.post(f"/api/jobs/{job_id}/unlock-fix")
    assert unlock.status_code == 402


def test_mock_pay_single_fix_unlocks_download(client, tmp_path):
    job_id, job, _original = _ready_job(client, tmp_path, "paid149.docx")
    selected = [item["id"] for item in job["findings"] if item.get("autofixable")]
    grant_single_fix(client, job_id)
    assert client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected}).status_code == 200
    wait_job(client, job_id, {"fixed"})
    entitlement = client.get(f"/api/billing/entitlement?job_id={job_id}")
    assert entitlement.status_code == 200
    assert entitlement.json()["can_download_fixed"] is True
    dl = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"


def test_mock_pay_season_pass_unlocks_any_job(client, tmp_path):
    grant_season_pass(client)
    job_id, job, _original = _ready_job(client, tmp_path, "paid399.docx")
    selected = [item["id"] for item in job["findings"] if item.get("autofixable")]
    assert client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected}).status_code == 200
    wait_job(client, job_id, {"fixed"})
    dl = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"


def test_paid_unlock_fix_and_download_valid_docx(client, tmp_path):
    job_id, _job, original = _ready_job(client, tmp_path, "unlock.docx")
    grant_single_fix(client, job_id)
    unlocked = client.post(f"/api/jobs/{job_id}/unlock-fix")
    assert unlocked.status_code == 200, unlocked.text
    body = unlocked.json()
    assert body["download_url"].endswith("/download/fixed")
    wait_job(client, job_id, {"fixed"})
    dl = client.get(body["download_url"])
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.content == original


def test_oral_free_and_paid_questions(client):
    free = client.post("/api/oral/generate", json={"text": SAMPLE_ORAL})
    assert free.status_code == 200, free.text
    payload = free.json()
    questions = payload["questions"]
    assert len(questions) == 15
    unlocked = [item for item in questions if not item.get("locked")]
    locked = [item for item in questions if item.get("locked")]
    assert len(unlocked) == 3
    assert len(locked) == 12
    for item in unlocked:
        assert item["question"]
        assert item["intent"]
        assert item["answer_points"]
        assert item["category"]
        blob = item["question"] + "".join(item["answer_points"])
        assert "深度學習" in blob or "光學" in blob or "檢測" in blob
    for item in locked:
        assert item.get("locked") is True
        assert "question" not in item
        assert "answer_points" not in item
        assert "intent" not in item
        assert item.get("category")
        assert item.get("number")
    assert payload["upgrade_plans"]
    grant_season_pass(client)
    paid = client.post("/api/oral/generate", json={"text": SAMPLE_ORAL})
    assert paid.status_code == 200, paid.text
    paid_questions = paid.json()["questions"]
    assert len(paid_questions) == 15
    assert all(not item.get("locked") for item in paid_questions)
    assert all(item.get("question") and item.get("answer_points") for item in paid_questions)


def test_oral_upload_txt(client):
    files = {"file": ("thesis.txt", SAMPLE_ORAL.encode("utf-8"), "text/plain")}
    r = client.post("/api/oral/generate", files=files)
    assert r.status_code == 200, r.text
    assert len(r.json()["questions"]) == 15


def test_ecpay_newebpay_missing_env(client, monkeypatch):
    monkeypatch.setenv("PAYMENT_PROVIDER", "ecpay")
    for name in ("ECPAY_MERCHANT_ID", "ECPAY_HASH_KEY", "ECPAY_HASH_IV", "ECPAY_ENV"):
        monkeypatch.delenv(name, raising=False)
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 503, created.text
    body = created.json()
    missing = body.get("missing") or (body.get("detail") or {}).get("missing")
    assert missing
    assert set(missing) <= {"ECPAY_MERCHANT_ID", "ECPAY_HASH_KEY", "ECPAY_HASH_IV", "ECPAY_ENV"}
    assert "ECPAY_HASH_KEY" in missing
    dumped = created.text
    assert "HashKey=" not in dumped

    monkeypatch.setenv("PAYMENT_PROVIDER", "newebpay")
    for name in ("NEWEBPAY_MERCHANT_ID", "NEWEBPAY_HASH_KEY", "NEWEBPAY_HASH_IV"):
        monkeypatch.delenv(name, raising=False)
    created2 = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created2.status_code == 503, created2.text
    body2 = created2.json()
    missing2 = body2.get("missing") or (body2.get("detail") or {}).get("missing")
    assert "NEWEBPAY_MERCHANT_ID" in missing2
    assert "NEWEBPAY_HASH_KEY" in missing2
    assert "NEWEBPAY_HASH_IV" in missing2


def test_signature_helpers():
    from app.payments.crypto import (
        ecpay_check_mac_value,
        ecpay_verify_mac,
        newebpay_decrypt_trade_info,
        newebpay_encrypt_trade_info,
        newebpay_trade_sha,
        newebpay_verify_trade_sha,
    )

    params = {
        "MerchantID": "TESTMID",
        "MerchantTradeNo": "ORDER123",
        "TotalAmount": "149",
        "TradeDesc": "論文格式修復",
    }
    mac = ecpay_check_mac_value(params, "hashkey-demo", "hashiv-demo")
    assert mac == mac.upper()
    assert len(mac) == 64
    signed = dict(params)
    signed["CheckMacValue"] = mac
    assert ecpay_verify_mac(signed, "hashkey-demo", "hashiv-demo")
    signed["CheckMacValue"] = "0" * 64
    assert not ecpay_verify_mac(signed, "hashkey-demo", "hashiv-demo")

    key = "A" * 32
    iv = "B" * 16
    trade_info = newebpay_encrypt_trade_info("MerchantID=TEST&Amt=149", key, iv)
    assert trade_info == trade_info.lower()
    assert newebpay_decrypt_trade_info(trade_info, key, iv) == "MerchantID=TEST&Amt=149"
    sha = newebpay_trade_sha(trade_info, key, iv)
    assert newebpay_verify_trade_sha(trade_info, sha, key, iv)
    assert not newebpay_verify_trade_sha(trade_info, "0" * 64, key, iv)


def test_ecpay_callback_rejects_bad_mac(client, monkeypatch):
    monkeypatch.setenv("PAYMENT_PROVIDER", "ecpay")
    monkeypatch.setenv("ECPAY_MERCHANT_ID", "TESTMID")
    monkeypatch.setenv("ECPAY_HASH_KEY", "hashkey-demo")
    monkeypatch.setenv("ECPAY_HASH_IV", "hashiv-demo")
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    order_id = created.json()["id"]
    bad = client.post(
        "/api/billing/callback/ecpay",
        data={
            "MerchantID": "TESTMID",
            "CustomField1": order_id,
            "RtnCode": "1",
            "CheckMacValue": "DEADBEEF",
        },
    )
    assert bad.status_code == 400
    unpaid = client.get(f"/api/billing/orders/{order_id}")
    assert unpaid.json()["status"] == "pending"


def test_seo_and_404_routes(client):
    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert robots.headers["content-type"].startswith("text/plain")
    assert "charset=utf-8" in robots.headers["content-type"].lower()
    assert "User-agent: *" in robots.text
    assert "Allow: /" in robots.text
    assert "Sitemap: https://thesis.tmfdesk.com/sitemap.xml" in robots.text

    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert sitemap.headers["content-type"].startswith("application/xml")
    assert "charset=utf-8" in sitemap.headers["content-type"].lower()
    root = ElementTree.fromstring(sitemap.content)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [node.text for node in root.findall("sm:url/sm:loc", ns)]
    assert "https://thesis.tmfdesk.com/" in locs

    favicon = client.get("/favicon.ico")
    assert favicon.status_code == 200
    assert favicon.headers["content-type"].startswith("image/x-icon")
    assert favicon.content[:4] == b"\x00\x00\x01\x00"
    assert b"<html" not in favicon.content.lower()

    og = client.get("/og-image.png")
    assert og.status_code == 200
    assert og.headers["content-type"].startswith("image/png")
    assert og.content[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", og.content[16:24])
    assert (width, height) == (1200, 630)
    zlib.decompress  # keep import used if needed

    home = client.get("/")
    assert home.status_code == 200
    assert 'id="root"' in home.text

    missing = client.get("/this-page-does-not-exist")
    assert missing.status_code == 404

    api_missing = client.get("/api/does-not-exist")
    assert api_missing.status_code == 404
    assert api_missing.headers["content-type"].startswith("application/json")
    assert "detail" in api_missing.json()

    asset_missing = client.get("/assets/definitely-missing-file.js")
    assert asset_missing.status_code == 404
