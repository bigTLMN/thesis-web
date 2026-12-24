from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from tests.conftest import make_bad_docx, make_zip_bomb

NEWEB_KEY = "A" * 32
NEWEB_IV = "B" * 16
NEWEB_MID = "TESTNEWEB"
ECPAY_MID = "TESTMID"
ECPAY_KEY = "hashkey-demo"
ECPAY_IV = "hashiv-demo"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
APP_JSX = Path(__file__).resolve().parents[1] / "web" / "src" / "App.jsx"


def _enable_newebpay(monkeypatch) -> None:
    monkeypatch.setenv("PAYMENT_PROVIDER", "newebpay")
    monkeypatch.setenv("NEWEBPAY_MERCHANT_ID", NEWEB_MID)
    monkeypatch.setenv("NEWEBPAY_HASH_KEY", NEWEB_KEY)
    monkeypatch.setenv("NEWEBPAY_HASH_IV", NEWEB_IV)
    monkeypatch.setenv("NEWEBPAY_NOTIFY_URL", "https://thesis.tmfdesk.com/api/billing/callback/newebpay")


def _enable_ecpay(monkeypatch) -> None:
    monkeypatch.setenv("PAYMENT_PROVIDER", "ecpay")
    monkeypatch.setenv("ECPAY_MERCHANT_ID", ECPAY_MID)
    monkeypatch.setenv("ECPAY_HASH_KEY", ECPAY_KEY)
    monkeypatch.setenv("ECPAY_HASH_IV", ECPAY_IV)


def _create_season_order(client) -> dict:
    created = client.post("/api/billing/orders", json={"plan_id": "season_pass"})
    assert created.status_code == 200, created.text
    return created.json()


def _order_status(client, order_id: str) -> str:
    fetched = client.get(f"/api/billing/orders/{order_id}")
    assert fetched.status_code == 200, fetched.text
    return fetched.json()["status"]


def _newebpay_notify(
    *,
    order_id: str,
    amount: int | str,
    merchant_id: str = NEWEB_MID,
    inner_status: str = "SUCCESS",
    outer_status: str = "SUCCESS",
    as_json: bool = True,
    merchant_order_no: str | None = None,
) -> dict[str, str]:
    from app.payments.crypto import newebpay_encrypt_trade_info, newebpay_trade_sha

    trade_no = merchant_order_no if merchant_order_no is not None else order_id[:30]
    if as_json:
        plain = json.dumps(
            {
                "Status": inner_status,
                "Message": "付款成功",
                "Result": {
                    "MerchantID": merchant_id,
                    "Amt": int(amount) if str(amount).isdigit() else amount,
                    "TradeNo": "NPTRADE001",
                    "MerchantOrderNo": trade_no,
                    "PaymentType": "CREDIT",
                },
            },
            ensure_ascii=False,
        )
    else:
        plain = urlencode(
            {
                "Status": inner_status,
                "MerchantID": merchant_id,
                "Amt": str(amount),
                "TradeNo": "NPTRADE001",
                "MerchantOrderNo": trade_no,
                "PaymentType": "CREDIT",
            }
        )
    trade_info = newebpay_encrypt_trade_info(plain, NEWEB_KEY, NEWEB_IV)
    trade_sha = newebpay_trade_sha(trade_info, NEWEB_KEY, NEWEB_IV)
    return {
        "Status": outer_status,
        "MerchantID": merchant_id,
        "Version": "2.0",
        "TradeInfo": trade_info,
        "TradeSha": trade_sha,
    }


def _ecpay_notify(
    *,
    order_id: str,
    amount: int | str = 399,
    merchant_id: str = ECPAY_MID,
    rtn_code: str = "1",
    simulate_paid: str | None = "0",
    merchant_trade_no: str | None = None,
    custom_field: str | None = None,
) -> dict[str, str]:
    from app.payments.crypto import ecpay_check_mac_value

    payload = {
        "MerchantID": merchant_id,
        "MerchantTradeNo": merchant_trade_no if merchant_trade_no is not None else order_id[:20],
        "CustomField1": custom_field if custom_field is not None else order_id,
        "RtnCode": rtn_code,
        "RtnMsg": "交易成功",
        "TradeNo": "ECPAYTRADE001",
        "TradeAmt": str(amount),
        "PaymentDate": "2026/12/24 12:00:00",
        "PaymentType": "Credit_CreditCard",
        "TradeDate": "2026/12/24 11:59:00",
    }
    if simulate_paid is not None:
        payload["SimulatePaid"] = simulate_paid
    payload["CheckMacValue"] = ecpay_check_mac_value(payload, ECPAY_KEY, ECPAY_IV)
    return payload


def test_newebpay_outer_success_cannot_unlock_with_checkout_tradeinfo(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    order = _create_season_order(client)
    checkout = order.get("checkout") or {}
    fields = checkout.get("fields") or {}
    assert fields.get("TradeInfo")
    assert fields.get("TradeSha")
    replay = client.post(
        "/api/billing/callback/newebpay",
        data={
            "Status": "SUCCESS",
            "MerchantID": NEWEB_MID,
            "TradeInfo": fields["TradeInfo"],
            "TradeSha": fields["TradeSha"],
            "Version": fields.get("Version") or "2.0",
        },
    )
    assert replay.status_code in {200, 400}
    assert _order_status(client, order["id"]) == "pending"


def test_newebpay_json_notify_unlocks_only_from_decrypted_status(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    order = _create_season_order(client)
    payload = _newebpay_notify(order_id=order["id"], amount=order["amount_twd"], as_json=True, outer_status="FAIL")
    paid = client.post("/api/billing/callback/newebpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert paid.text == "OK"
    assert _order_status(client, order["id"]) == "paid"


def test_newebpay_querystring_notify_unlocks(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    order = _create_season_order(client)
    payload = _newebpay_notify(order_id=order["id"], amount=order["amount_twd"], as_json=False)
    paid = client.post("/api/billing/callback/newebpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "paid"


def test_newebpay_rejects_mismatched_amount_merchant_or_order(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    order = _create_season_order(client)
    wrong_amt = _newebpay_notify(order_id=order["id"], amount=1)
    assert client.post("/api/billing/callback/newebpay", data=wrong_amt).status_code == 400
    assert _order_status(client, order["id"]) == "pending"

    wrong_mid = _newebpay_notify(order_id=order["id"], amount=order["amount_twd"], merchant_id="OTHERMID")
    assert client.post("/api/billing/callback/newebpay", data=wrong_mid).status_code == 400
    assert _order_status(client, order["id"]) == "pending"

    wrong_order = _newebpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        merchant_order_no="ffffffffffffffffffffffffffffff",
    )
    rejected = client.post("/api/billing/callback/newebpay", data=wrong_order)
    assert rejected.status_code in {400, 404}
    assert _order_status(client, order["id"]) == "pending"


def test_newebpay_inner_fail_does_not_unlock_even_if_outer_success(client, monkeypatch):
    _enable_newebpay(monkeypatch)
    order = _create_season_order(client)
    payload = _newebpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        inner_status="FAIL",
        outer_status="SUCCESS",
    )
    paid = client.post("/api/billing/callback/newebpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "pending"


def test_ecpay_success_unlocks_when_mac_merchant_amount_and_order_match(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"])
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert paid.text == "1|OK"
    assert _order_status(client, order["id"]) == "paid"


def test_ecpay_simulate_paid_never_unlocks(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)
    payload = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"], simulate_paid="1")
    paid = client.post("/api/billing/callback/ecpay", data=payload)
    assert paid.status_code == 200, paid.text
    assert _order_status(client, order["id"]) == "pending"


def test_ecpay_rejects_mismatched_merchant_amount_or_trade_no(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    order = _create_season_order(client)

    wrong_mid = _ecpay_notify(order_id=order["id"], amount=order["amount_twd"], merchant_id="OTHERMID")
    assert client.post("/api/billing/callback/ecpay", data=wrong_mid).status_code == 400
    assert _order_status(client, order["id"]) == "pending"

    wrong_amt = _ecpay_notify(order_id=order["id"], amount=1)
    assert client.post("/api/billing/callback/ecpay", data=wrong_amt).status_code == 400
    assert _order_status(client, order["id"]) == "pending"

    wrong_no = _ecpay_notify(
        order_id=order["id"],
        amount=order["amount_twd"],
        merchant_trade_no="zzzzzzzzzzzzzzzzzzzz",
        custom_field="",
    )
    rejected = client.post("/api/billing/callback/ecpay", data=wrong_no)
    assert rejected.status_code in {400, 404}
    assert _order_status(client, order["id"]) == "pending"


def test_auth_required_payment_callbacks_skip_login_and_csrf(app, monkeypatch):
    monkeypatch.setattr("app.main.AUTH_REQUIRED", True)
    _enable_ecpay(monkeypatch)
    _enable_newebpay(monkeypatch)
    monkeypatch.setenv("PAYMENT_PROVIDER", "ecpay")
    with TestClient(app) as guest:
        ecpay = guest.post("/api/billing/callback/ecpay", data={"RtnCode": "1", "CheckMacValue": "00"})
        assert ecpay.status_code != 401, ecpay.text
        assert ecpay.status_code != 403, ecpay.text
        neweb = guest.post("/api/billing/callback/newebpay", data={"Status": "SUCCESS"})
        assert neweb.status_code != 401, neweb.text
        assert neweb.status_code != 403, neweb.text
        blocked = guest.post("/api/billing/orders", json={"plan_id": "season_pass"})
        assert blocked.status_code == 401
        plans = guest.get("/api/billing/plans")
        assert plans.status_code == 401


def test_ecpay_and_newebpay_create_order_returns_checkout(client, monkeypatch):
    _enable_ecpay(monkeypatch)
    ecpay_order = _create_season_order(client)
    checkout = ecpay_order.get("checkout") or {}
    assert checkout.get("action")
    assert (checkout.get("method") or "POST").upper() == "POST"
    fields = checkout.get("fields") or {}
    assert fields.get("MerchantID") == ECPAY_MID
    assert fields.get("CheckMacValue")
    assert ECPAY_KEY not in json.dumps(ecpay_order)
    assert "HashKey=" not in json.dumps(ecpay_order)

    _enable_newebpay(monkeypatch)
    neweb_order = _create_season_order(client)
    checkout2 = neweb_order.get("checkout") or {}
    assert checkout2.get("action")
    fields2 = checkout2.get("fields") or {}
    assert fields2.get("TradeInfo")
    assert fields2.get("TradeSha")
    dumped = json.dumps(neweb_order)
    assert NEWEB_KEY not in dumped
    assert NEWEB_IV not in dumped


def test_frontend_auto_submits_checkout_form_for_real_providers():
    src = APP_JSX.read_text(encoding="utf-8")
    start = src.index("async function startCheckout(")
    brace = src.index("{", start)
    depth = 0
    body = ""
    for index, char in enumerate(src[brace:], brace):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                body = src[start : index + 1]
                break
    assert "checkout" in body
    helper_present = "submitPaymentCheckout" in src or "createElement(\"form\")" in src or "createElement('form')" in src
    assert helper_present
    assert "form.submit" in src or ".submit()" in src
    assert "模擬付款" in src


def test_oral_docx_rejects_zip_bomb_before_parse(client):
    files = {"file": ("bomb.docx", make_zip_bomb(), DOCX_MIME)}
    response = client.post("/api/oral/generate", files=files)
    assert response.status_code == 400, response.text
    detail = str(response.json().get("detail") or "")
    assert any(token in detail for token in ("壓縮", "解壓", "過大", "上限"))


def test_oral_docx_rejects_oversized_uncompressed_entry(client):
    buf = io.BytesIO()
    huge = b"\x00" * (2 * 1024 * 1024)
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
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
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t>口試測試論文內容足夠產生問題</w:t></w:r></w:p></w:body></w:document>""",
        )
        zf.writestr("word/huge.bin", huge)
    files = {"file": ("huge.docx", buf.getvalue(), DOCX_MIME)}
    response = client.post("/api/oral/generate", files=files)
    assert response.status_code == 400, response.text
    detail = str(response.json().get("detail") or "")
    assert any(token in detail for token in ("壓縮", "解壓", "過大", "上限"))


def test_oral_valid_docx_still_extracts(client, tmp_path):
    src = make_bad_docx(tmp_path / "oral-ok.docx")
    files = {"file": ("oral-ok.docx", src.read_bytes(), DOCX_MIME)}
    response = client.post("/api/oral/generate", files=files)
    assert response.status_code == 200, response.text
    assert len(response.json()["questions"]) == 15
