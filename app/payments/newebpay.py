from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import parse_qsl, urlencode

from fastapi import HTTPException

from app.config import billing_browser_return_url
from app.db import connect, row_to_dict
from app.payments.crypto import (
    newebpay_decrypt_trade_info,
    newebpay_encrypt_trade_info,
    newebpay_trade_sha,
    newebpay_verify_trade_sha,
)
from app.payments.plans import get_plan

REQUIRED_ENV = (
    "NEWEBPAY_MERCHANT_ID",
    "NEWEBPAY_HASH_KEY",
    "NEWEBPAY_HASH_IV",
    "NEWEBPAY_NOTIFY_URL",
)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


class NewebpayProvider:
    name = "newebpay"

    def missing_settings(self) -> list[str]:
        missing = [name for name in REQUIRED_ENV if not _env(name)]
        key = _env("NEWEBPAY_HASH_KEY")
        iv = _env("NEWEBPAY_HASH_IV")
        if key and len(key.encode("utf-8")) != 32 and "NEWEBPAY_HASH_KEY" not in missing:
            missing.append("NEWEBPAY_HASH_KEY")
        if iv and len(iv.encode("utf-8")) != 16 and "NEWEBPAY_HASH_IV" not in missing:
            missing.append("NEWEBPAY_HASH_IV")
        return missing

    def _endpoint(self) -> str:
        env = (_env("NEWEBPAY_ENV") or "stage").lower()
        if env in {"prod", "production", "live"}:
            return "https://core.newebpay.com/MPG/mpg_gateway"
        return "https://ccore.newebpay.com/MPG/mpg_gateway"

    def create_checkout(self, order: dict[str, Any]) -> dict[str, Any]:
        plan = get_plan(order["plan_id"]) or {}
        merchant_id = _env("NEWEBPAY_MERCHANT_ID")
        hash_key = _env("NEWEBPAY_HASH_KEY")
        hash_iv = _env("NEWEBPAY_HASH_IV")
        notify_url = _env("NEWEBPAY_NOTIFY_URL")
        return_url = _env("NEWEBPAY_RETURN_URL") or billing_browser_return_url("newebpay")
        trade = {
            "MerchantID": merchant_id,
            "RespondType": "JSON",
            "TimeStamp": str(int(__import__("time").time())),
            "Version": "2.0",
            "MerchantOrderNo": order["id"][:30],
            "Amt": str(order["amount_twd"]),
            "ItemDesc": str(plan.get("name") or order["plan_id"]),
            "NotifyURL": notify_url,
            "ReturnURL": return_url,
        }
        trade_info = newebpay_encrypt_trade_info(urlencode(trade), hash_key, hash_iv)
        trade_sha = newebpay_trade_sha(trade_info, hash_key, hash_iv)
        fields = {
            "MerchantID": merchant_id,
            "TradeInfo": trade_info,
            "TradeSha": trade_sha,
            "Version": "2.0",
        }
        return {
            "provider": self.name,
            "action": self._endpoint(),
            "method": "POST",
            "fields": fields,
        }

    def parse_callback(self, payload: dict[str, Any]) -> dict[str, Any]:
        hash_key = _env("NEWEBPAY_HASH_KEY")
        hash_iv = _env("NEWEBPAY_HASH_IV")
        trade_info = str(payload.get("TradeInfo") or "")
        trade_sha = str(payload.get("TradeSha") or "")
        if not trade_info or not newebpay_verify_trade_sha(trade_info, trade_sha, hash_key, hash_iv):
            raise HTTPException(status_code=400, detail="藍新金流驗簽失敗")
        try:
            plain = newebpay_decrypt_trade_info(trade_info, hash_key, hash_iv)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="藍新金流驗簽失敗") from exc
        data = _parse_trade_plain(plain)
        result = data.get("Result") if isinstance(data.get("Result"), dict) else data
        inner_merchant = str(result.get("MerchantID") or data.get("MerchantID") or "")
        if inner_merchant != _env("NEWEBPAY_MERCHANT_ID"):
            raise HTTPException(status_code=400, detail="藍新金流商店代號不符")
        order_ref = str(result.get("MerchantOrderNo") or data.get("MerchantOrderNo") or "")
        order = _lookup_order(order_ref)
        if not order:
            raise HTTPException(status_code=404, detail="找不到訂單")
        if order_ref != order["id"] and not str(order["id"]).startswith(order_ref):
            raise HTTPException(status_code=400, detail="藍新金流訂單編號不符")
        amount = _parse_amount(result.get("Amt") if result.get("Amt") is not None else data.get("Amt"))
        if amount is None or amount != int(order["amount_twd"]):
            raise HTTPException(status_code=400, detail="藍新金流金額不符")
        # 付款成功只能取自解密後 TradeInfo，外層 Status 不可作為依據。
        inner_status = str(data.get("Status") or result.get("Status") or "")
        paid = inner_status.upper() in {"SUCCESS", "SUCCESSFUL"}
        return {
            "order_id": order["id"],
            "paid": paid,
            "provider_trade_no": str(result.get("TradeNo") or data.get("TradeNo") or ""),
            "ack": "OK",
        }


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


def _parse_trade_plain(plain: str) -> dict[str, Any]:
    text = (plain or "").strip()
    if not text:
        return {}
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}
    parsed = dict(parse_qsl(text, keep_blank_values=True))
    if "Result" in parsed and isinstance(parsed["Result"], str) and parsed["Result"].startswith("{"):
        try:
            parsed["Result"] = json.loads(parsed["Result"])
        except json.JSONDecodeError:
            pass
    return parsed
