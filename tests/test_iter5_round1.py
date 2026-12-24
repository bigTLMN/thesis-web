from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import make_bad_docx
from tests.test_api import upload, wait_job

ROOT = Path(__file__).resolve().parent.parent
PROFILES_DIR = ROOT / "profiles"

BUILTIN_ORDER = [
    "tw-thesis-default",
    "ntu-thesis",
    "nthu-thesis",
    "nycu-thesis",
    "ncku-thesis",
    "nccu-thesis",
]

REQUIRED_RULE_KEYS = {
    "id",
    "name",
    "page",
    "fonts",
    "body",
    "headings",
    "sections",
    "captions",
    "punct",
}

DEFAULT_SCHEMA_KEYS = {
    "page": {
        "paper",
        "width_mm",
        "height_mm",
        "margin_top_mm",
        "margin_bottom_mm",
        "margin_left_mm",
        "margin_right_mm",
    },
    "fonts": {"eastAsia", "ascii", "hAnsi", "cs"},
    "body": {"size_pt", "line_spacing", "line_rule"},
    "sections": {"front_page_fmt", "body_page_fmt", "conservative"},
    "captions": {"figure_prefix", "table_prefix", "require_space_after_number"},
    "punct": {"enabled", "chinese_fullwidth"},
}


def test_default_profile_id_and_rules_untouched():
    data = json.loads((PROFILES_DIR / "tw-thesis-default.json").read_text(encoding="utf-8"))
    assert data["id"] == "tw-thesis-default"
    assert data["name"] == "台灣碩論常見預設"
    assert data["page"]["margin_top_mm"] == 30
    assert data["page"]["margin_bottom_mm"] == 25
    assert data["page"]["margin_left_mm"] == 30
    assert data["page"]["margin_right_mm"] == 25
    assert data["fonts"]["eastAsia"] == "標楷體"
    assert data["body"]["size_pt"] == 12
    assert data["body"]["line_spacing"] == 1.5
    assert [h["size_pt"] for h in data["headings"]] == [18, 16, 14]
    assert "description" not in data


def test_university_preset_files_follow_default_schema():
    default = json.loads((PROFILES_DIR / "tw-thesis-default.json").read_text(encoding="utf-8"))
    expected = {
        "ntu-thesis": "台大",
        "nthu-thesis": "清大",
        "nycu-thesis": "陽明交大",
        "ncku-thesis": "成大",
        "nccu-thesis": "政大",
    }
    for profile_id, school in expected.items():
        path = PROFILES_DIR / f"{profile_id}.json"
        assert path.exists(), profile_id
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["id"] == profile_id
        assert school in data["name"]
        assert "description" in data
        assert "參考預設，可依系所規範微調" in data["description"]
        assert REQUIRED_RULE_KEYS.issubset(data.keys())
        for section, keys in DEFAULT_SCHEMA_KEYS.items():
            assert keys.issubset(data[section].keys()), f"{profile_id}.{section}"
        assert len(data["headings"]) == len(default["headings"])
        for heading in data["headings"]:
            assert {"level", "size_pt", "bold"}.issubset(heading.keys())


def test_list_and_get_profile_helpers():
    from app.engine.profile import get_profile, list_profiles, load_builtin

    listed = list_profiles()
    ids = [item["id"] for item in listed]
    assert ids[:6] == BUILTIN_ORDER
    default = load_builtin()
    assert default["id"] == "tw-thesis-default"
    for profile_id in BUILTIN_ORDER:
        resolved = get_profile(profile_id)
        assert resolved["id"] == profile_id
        assert resolved["page"]["paper"] == "A4"
        if profile_id != "tw-thesis-default":
            assert "參考預設，可依系所規範微調" in resolved["description"]


def test_api_profiles_lists_all_six_builtins(client):
    listed = client.get("/api/profiles")
    assert listed.status_code == 200, listed.text
    profiles = listed.json()["profiles"]
    builtin_ids = [p["id"] for p in profiles if p.get("builtin")]
    assert builtin_ids[:6] == BUILTIN_ORDER
    for profile_id in BUILTIN_ORDER:
        detail = client.get(f"/api/profiles/{profile_id}")
        assert detail.status_code == 200, detail.text
        payload = detail.json()
        assert payload["id"] == profile_id
        assert payload["builtin"] is True
        assert payload["rules"]["id"] == profile_id
        put = client.put(
            f"/api/profiles/{profile_id}",
            json={"name": "不該改內建", "base_id": "tw-thesis-default", "rules": payload["rules"]},
        )
        assert put.status_code in {403, 404}


def test_compute_health_score_shape_and_grades():
    from app.engine.inspect import compute_health_score

    perfect = compute_health_score([])
    assert perfect["score"] == 100
    assert perfect["grade"] == "A"
    assert perfect["label"] == "格式優良"
    assert perfect["counts"] == {
        "error": 0,
        "warn": 0,
        "info": 0,
        "autofixable": 0,
        "total": 0,
    }
    assert [row["key"] for row in perfect["breakdown"]] == [
        "page",
        "font",
        "heading",
        "paragraph",
        "other",
    ]
    assert [row["label"] for row in perfect["breakdown"]] == [
        "頁面",
        "字型",
        "標題",
        "段落",
        "其他",
    ]
    for row in perfect["breakdown"]:
        assert row["count"] == 0
        assert row["score"] == 100

    findings = [
        {"severity": "error", "category": "page", "autofixable": True},
        {"severity": "error", "category": "fonts", "autofixable": True},
        {"severity": "warn", "category": "headings", "autofixable": True},
        {"severity": "warn", "category": "body", "autofixable": True},
        {"severity": "warn", "category": "punct", "autofixable": True},
        {"severity": "info", "category": "fields", "autofixable": False},
        {"severity": "error", "category": "styles", "autofixable": False},
    ]
    scored = compute_health_score(findings)
    assert 0 <= scored["score"] <= 100
    assert scored["score"] < 100
    assert scored["grade"] in {"A", "B", "C", "D"}
    assert scored["label"] in {"格式優良", "大致合規", "建議調整", "需重點修正"}
    assert scored["counts"]["error"] == 3
    assert scored["counts"]["warn"] == 3
    assert scored["counts"]["info"] == 1
    assert scored["counts"]["autofixable"] == 5
    assert scored["counts"]["total"] == 7
    by_key = {row["key"]: row for row in scored["breakdown"]}
    assert by_key["page"]["count"] == 1
    assert by_key["page"]["errors"] == 1
    assert by_key["font"]["count"] == 1
    assert by_key["heading"]["count"] == 1
    assert by_key["heading"]["warns"] == 1
    assert by_key["paragraph"]["count"] == 2
    assert by_key["other"]["count"] == 2
    for row in scored["breakdown"]:
        assert 0 <= row["score"] <= 100


def test_inspect_docx_includes_health_score(tmp_path):
    from app.engine.inspect import inspect_docx
    from app.engine.profile import load_builtin

    src = make_bad_docx(tmp_path / "health.docx")
    report = inspect_docx(src, load_builtin())
    for key in ("phase", "findings", "summary", "outline", "preview", "paragraph_count"):
        assert key in report
    health = report["health_score"]
    assert isinstance(health["score"], int)
    assert 0 <= health["score"] <= 100
    assert health["grade"] in {"A", "B", "C", "D"}
    assert len(health["breakdown"]) == 5
    assert health["counts"]["total"] == len(report["findings"])
    assert health["counts"]["error"] == report["summary"]["error"]
    assert health["counts"]["warn"] == report["summary"]["warn"]
    assert health["counts"]["info"] == report["summary"]["info"]
    assert health["counts"]["autofixable"] == report["summary"]["autofixable"]


def test_job_detail_exposes_health_score(client, tmp_path):
    src = make_bad_docx(tmp_path / "job-health.docx")
    created = upload(client, src.read_bytes(), "job-health.docx")
    assert created.status_code == 200, created.text
    job = wait_job(client, created.json()["id"], {"ready"})
    health = job["health_score"]
    assert 0 <= health["score"] <= 100
    assert health["grade"] in {"A", "B", "C", "D"}
    assert len(health["breakdown"]) == 5
    assert health["counts"]["total"] == len(job["findings"])


def test_reinspect_with_ntu_and_nthu_profiles(client, tmp_path):
    src = make_bad_docx(tmp_path / "switch.docx")
    created = upload(client, src.read_bytes(), "switch.docx", profile_id="tw-thesis-default")
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    first = wait_job(client, job_id, {"ready"})
    assert first["profile_id"] == "tw-thesis-default"

    ntu = client.post(f"/api/jobs/{job_id}/inspect", json={"profile_id": "ntu-thesis"})
    assert ntu.status_code == 200, ntu.text
    after_ntu = wait_job(client, job_id, {"ready"})
    assert after_ntu["profile_id"] == "ntu-thesis"
    assert after_ntu["findings"]
    assert 0 <= after_ntu["health_score"]["score"] <= 100

    nthu = client.post(f"/api/jobs/{job_id}/inspect", json={"profile_id": "nthu-thesis"})
    assert nthu.status_code == 200, nthu.text
    after_nthu = wait_job(client, job_id, {"ready"})
    assert after_nthu["profile_id"] == "nthu-thesis"
    assert after_nthu["findings"]
    assert 0 <= after_nthu["health_score"]["score"] <= 100

    upload_ntu = upload(client, src.read_bytes(), "ntu.docx", profile_id="ntu-thesis")
    assert upload_ntu.status_code == 200, upload_ntu.text
    ntu_job = wait_job(client, upload_ntu.json()["id"], {"ready"})
    assert ntu_job["profile_id"] == "ntu-thesis"
    assert ntu_job["findings"]
    assert "health_score" in ntu_job
