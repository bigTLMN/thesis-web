from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

from fastapi import HTTPException

from app.config import billing_browser_return_url, billing_callback_url, public_site_home
from app.db import connect, row_to_dict
from app.payments.crypto import ecpay_check_mac_value, ecpay_verify_mac
from app.payments.plans import get_plan

REQUIRED_ENV = ("ECPAY_MERCHANT_ID", "ECPAY_HASH_KEY", "ECPAY_HASH_IV")


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


class EcpayProvider:
    name = "ecpay"

    def missing_settings(self) -> list[str]:
        return [name for name in REQUIRED_ENV if not _env(name)]

    def _endpoint(self) -> str:
        env = (_env("ECPAY_ENV") or "stage").lower()
        if env in {"prod", "production", "live"}:
            return "https://payment.ecpay.com.tw/Cashier/AioCheckOut/V5"
        return "https://payment-stage.ecpay.com.tw/Cashier/AioCheckOut/V5"

    def create_checkout(self, order: dict[str, Any]) -> dict[str, Any]:
        plan = get_plan(order["plan_id"]) or {}
        merchant_id = _env("ECPAY_MERCHANT_ID")
        hash_key = _env("ECPAY_HASH_KEY")
        hash_iv = _env("ECPAY_HASH_IV")
        return_url = (
            _env("ECPAY_RETURN_URL")
            or _env("ECPAY_CALLBACK_URL")
            or billing_callback_url("ecpay")
        )
        order_result_url = _env("ECPAY_ORDER_RESULT_URL") or billing_browser_return_url("ecpay")
        client_back = _env("ECPAY_CLIENT_BACK_URL") or public_site_home()
        trade_date = datetime.now(timezone.utc).astimezone().strftime("%Y/%m/%d %H:%M:%S")
        params = {
            "MerchantID": merchant_id,
            "MerchantTradeNo": order["id"][:20],
            "MerchantTradeDate": trade_date,
            "PaymentType": "aio",
            "TotalAmount": str(order["amount_twd"]),
            "TradeDesc": "論文格式修復",
            "ItemName": str(plan.get("name") or order["plan_id"]),
            "ReturnURL": return_url,
            "OrderResultURL": order_result_url,
            "ChoosePayment": "ALL",
            "EncryptType": "1",
            "CustomField1": order["id"],
            "ClientBackURL": client_back,
        }
        params["CheckMacValue"] = ecpay_check_mac_value(params, hash_key, hash_iv)
        return {
            "provider": self.name,
            "action": self._endpoint(),
            "method": "POST",
            "fields": params,
            "query": urlencode(params),
        }

    def parse_callback(self, payload: dict[str, Any]) -> dict[str, Any]:
        hash_key = _env("ECPAY_HASH_KEY")
        hash_iv = _env("ECPAY_HASH_IV")
        _reject_ambiguous_callback_fields(payload)
        if not ecpay_verify_mac(payload, hash_key, hash_iv):
            raise HTTPException(status_code=400, detail="綠界金流驗簽失敗")
        if str(payload.get("MerchantID") or "") != _env("ECPAY_MERCHANT_ID"):
            raise HTTPException(status_code=400, detail="綠界金流商店代號不符")
        merchant_trade_no = str(payload.get("MerchantTradeNo") or "")
        custom_field = str(payload.get("CustomField1") or "")
        order = _lookup_order(custom_field or merchant_trade_no)
        if not order:
            raise HTTPException(status_code=404, detail="找不到訂單")
        if merchant_trade_no and order["id"] != merchant_trade_no and not str(order["id"]).startswith(merchant_trade_no):
            raise HTTPException(status_code=400, detail="綠界金流訂單編號不符")
        if custom_field and custom_field != order["id"] and not str(order["id"]).startswith(custom_field):
            raise HTTPException(status_code=400, detail="綠界金流訂單編號不符")
        amount = _parse_amount(payload.get("TradeAmt"))
        if amount is None or amount != int(order["amount_twd"]):
            raise HTTPException(status_code=400, detail="綠界金流金額不符")
        simulate_paid = _require_simulate_paid_flag(payload)
        paid = (not simulate_paid) and str(_payload_get_ci(payload, "RtnCode") or "") == "1"
        return {
            "order_id": order["id"],
            "paid": paid,
            "provider_trade_no": str(payload.get("TradeNo") or ""),
            "ack": "1|OK",
        }


def _payload_get_ci(payload: dict[str, Any], name: str) -> Any:
    target = name.lower()
    for key, value in payload.items():
        if str(key).lower() == target:
            return value
    return None


def _simulate_paid_flag(payload: dict[str, Any]) -> bool:
    found, raw = _lookup_simulate_paid(payload)
    if not found:
        return True
    text = str(raw if raw is not None else "").strip()
    if text in {"", "0"}:
        return False
    return True


def _require_simulate_paid_flag(payload: dict[str, Any]) -> bool:
    found, _raw = _lookup_simulate_paid(payload)
    if not found:
        raise HTTPException(status_code=400, detail="綠界金流缺少 SimulatePaid")
    return _simulate_paid_flag(payload)


def _lookup_simulate_paid(payload: dict[str, Any]) -> tuple[bool, Any]:
    found = False
    raw: Any = None
    target = "simulatepaid"
    for key, value in payload.items():
        if str(key).lower() == target:
            found = True
            raw = value
            break
    return found, raw


def _reject_ambiguous_callback_fields(payload: dict[str, Any]) -> None:
    seen: set[str] = set()
    for key, value in payload.items():
        name = str(key)
        lowered = name.lower()
        if lowered in seen:
            raise HTTPException(status_code=400, detail="綠界金流回呼欄位重複")
        seen.add(lowered)
        if "&" in name or "=" in name:
            raise HTTPException(status_code=400, detail="綠界金流回呼欄位格式無效")
        if _value_hides_parameters(value):
            raise HTTPException(status_code=400, detail="綠界金流回呼欄位格式無效")


def _value_hides_parameters(value: Any) -> bool:
    text = "" if value is None else str(value)
    if "&" not in text:
        return False
    for fragment in text.split("&")[1:]:
        name, separator, _rest = fragment.partition("=")
        if separator and name.strip():
            return True
    return False


def _parse_amount(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _lookup_order(order_ref: str) -> dict[str, Any] | None:
    if not order_ref:
        return None
    row = connect().execute(
        "SELECT * FROM orders WHERE id = ? OR id LIKE ? ORDER BY created_at DESC LIMIT 1",
        (order_ref, f"{order_ref}%"),
    ).fetchone()
    return row_to_dict(row) if row else None
