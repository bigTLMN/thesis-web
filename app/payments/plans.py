from __future__ import annotations

import os
from typing import Any

SINGLE_FIX_PRICE = 149
SEASON_PASS_PRICE = 399
DEFAULT_SEASON_PASS_DAYS = 90


def season_pass_days() -> int:
    raw = os.environ.get("SEASON_PASS_DAYS", str(DEFAULT_SEASON_PASS_DAYS)).strip()
    try:
        days = int(raw)
    except ValueError:
        return DEFAULT_SEASON_PASS_DAYS
    return days if days > 0 else DEFAULT_SEASON_PASS_DAYS


PLANS: dict[str, dict[str, Any]] = {
    "single_fix": {
        "id": "single_fix",
        "name": "單次修復",
        "description": "解鎖單一文件的一鍵修復與修復檔下載",
        "price_twd": SINGLE_FIX_PRICE,
        "currency": "TWD",
        "bind": "job",
        "requires_job": True,
    },
    "season_pass": {
        "id": "season_pass",
        "name": "論文季無限次",
        "description": "有效期間內可無限次一鍵修復並下載修復檔",
        "price_twd": SEASON_PASS_PRICE,
        "currency": "TWD",
        "bind": "owner",
        "requires_job": False,
        "duration_days": DEFAULT_SEASON_PASS_DAYS,
    },
}


def public_plan(plan_id: str) -> dict[str, Any]:
    plan = dict(PLANS[plan_id])
    if plan_id == "season_pass":
        plan["duration_days"] = season_pass_days()
        plan["description"] = f"有效期間 {season_pass_days()} 天內可無限次一鍵修復並下載修復檔"
    return plan


def public_plans() -> list[dict[str, Any]]:
    return [public_plan("single_fix"), public_plan("season_pass")]


def get_plan(plan_id: str) -> dict[str, Any] | None:
    if plan_id not in PLANS:
        return None
    return public_plan(plan_id)
