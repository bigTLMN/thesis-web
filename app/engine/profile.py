from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.config import PROFILES_DIR

DEFAULT_PROFILE_ID = "tw-thesis-default"
BUILTIN_ORDER = (
    "tw-thesis-default",
    "ntu-thesis",
    "nthu-thesis",
    "nycu-thesis",
    "ncku-thesis",
    "nccu-thesis",
    "nchu-thesis",
    "nsysu-thesis",
    "ncu-thesis",
    "ccu-thesis",
    "ntnu-thesis",
    "ntust-thesis",
    "ntut-thesis",
)
_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


def _safe_profile_path(profile_id: str) -> Path:
    if not _PROFILE_ID_RE.match(profile_id or ""):
        raise ValueError("找不到 profile")
    path = (PROFILES_DIR / f"{profile_id}.json").resolve()
    if path.parent != PROFILES_DIR.resolve():
        raise ValueError("找不到 profile")
    return path


def load_builtin(profile_id: str = DEFAULT_PROFILE_ID) -> dict[str, Any]:
    path = _safe_profile_path(profile_id)
    return json.loads(path.read_text(encoding="utf-8"))


def list_profiles() -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    if PROFILES_DIR.exists():
        for path in PROFILES_DIR.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            pid = str(data.get("id") or path.stem)
            if pid:
                found[pid] = data
    ordered: list[dict[str, Any]] = []
    for pid in BUILTIN_ORDER:
        item = found.pop(pid, None)
        if item is not None:
            ordered.append(item)
    for pid in sorted(found):
        ordered.append(found[pid])
    return ordered


def get_profile(profile_id: str) -> dict[str, Any]:
    for item in list_profiles():
        if item.get("id") == profile_id:
            return item
    raise ValueError("找不到 profile")


def is_builtin_profile(profile_id: str) -> bool:
    try:
        get_profile(profile_id)
        return True
    except ValueError:
        return False


def merge_rules(base: dict[str, Any], overlay: dict[str, Any] | None) -> dict[str, Any]:
    result = deepcopy(base)
    if not overlay:
        return result
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            nested = deepcopy(result[key])
            nested.update(value)
            result[key] = nested
        else:
            result[key] = deepcopy(value)
    return result


def sanitize_rules(rules: dict[str, Any]) -> dict[str, Any]:
    builtin = load_builtin()
    merged = merge_rules(builtin, rules)
    page = merged.setdefault("page", {})
    for key in ("margin_top_mm", "margin_bottom_mm", "margin_left_mm", "margin_right_mm"):
        page[key] = float(page.get(key, builtin["page"][key]))
        if not (10 <= page[key] <= 50):
            raise ValueError(f"{key} 超出合理範圍")
    body = merged.setdefault("body", {})
    body["size_pt"] = float(body.get("size_pt", 12))
    body["line_spacing"] = float(body.get("line_spacing", 1.5))
    fonts = merged.setdefault("fonts", {})
    for key in ("eastAsia", "ascii", "hAnsi"):
        fonts[key] = str(fonts.get(key) or builtin["fonts"][key])[:80]
    return merged
