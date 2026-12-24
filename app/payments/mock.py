from __future__ import annotations

from typing import Any


class MockProvider:
    name = "mock"

    def missing_settings(self) -> list[str]:
        return []

    def create_checkout(self, order: dict[str, Any]) -> dict[str, Any]:
        return {
            "provider": self.name,
            "pay_url": f"/api/billing/mock/pay/{order['id']}",
            "method": "POST",
        }

    def parse_callback(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("模擬金流不接受外部回呼")
