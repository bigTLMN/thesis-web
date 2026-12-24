from __future__ import annotations

import os
from typing import Any, Protocol

from fastapi import HTTPException

KNOWN_PAYMENT_PROVIDERS = {"mock", "ecpay", "newebpay"}


class PaymentProvider(Protocol):
    name: str

    def missing_settings(self) -> list[str]:
        ...

    def create_checkout(self, order: dict[str, Any]) -> dict[str, Any]:
        ...

    def parse_callback(self, payload: dict[str, Any]) -> dict[str, Any]:
        ...


def payment_provider_name() -> str:
    return (os.environ.get("PAYMENT_PROVIDER") or "").strip().lower()


def payment_provider_config_error() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={"message": "需設定 PAYMENT_PROVIDER 為 mock、ecpay 或 newebpay"},
    )


def require_configured_provider() -> str:
    name = payment_provider_name()
    if name not in KNOWN_PAYMENT_PROVIDERS:
        raise payment_provider_config_error()
    return name


def missing_settings_error(missing: list[str]) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={"message": "金流設定不完整", "missing": missing},
    )


def require_provider_ready(provider: PaymentProvider) -> None:
    missing = provider.missing_settings()
    if missing:
        raise missing_settings_error(missing)


def get_provider(name: str | None = None) -> PaymentProvider:
    chosen = (name or require_configured_provider()).strip().lower()
    if chosen == "mock":
        from app.payments.mock import MockProvider

        return MockProvider()
    if chosen == "ecpay":
        from app.payments.ecpay import EcpayProvider

        return EcpayProvider()
    if chosen == "newebpay":
        from app.payments.newebpay import NewebpayProvider

        return NewebpayProvider()
    raise HTTPException(
        status_code=503,
        detail={"message": "需設定 PAYMENT_PROVIDER 為 mock、ecpay 或 newebpay", "provider": chosen},
    )
