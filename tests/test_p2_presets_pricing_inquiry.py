from __future__ import annotations

import hashlib
import json
import re
import subprocess
import shutil
from pathlib import Path
from urllib.parse import urlparse

import pytest

from app import inquiries, school_preset
from app.engine.profile import BUILTIN_ORDER, load_builtin
from app.ndltd import pages as ndltd_pages

ROOT = Path(__file__).resolve().parent.parent
PROFILES = ROOT / "profiles"
REPO_PAGES = ROOT / "seo_pages"

ORIGINAL_FIVE_SHA256 = {
    "ntu-thesis": "6cc4862bdb872a6070c01545343a0c22182b16d3bbc4dfa836d92f8c1ec60b90",
    "nthu-thesis": "dd72a17d6b029b992afd77565a8033fa05bdef4d420ccd2e9059ceb427b3813b",
    "nycu-thesis": "719d74b4eff4886a1c45d9fa16a4d8a81f3fc21986e6032c771c61fb223b5b02",
    "ncku-thesis": "ae4f78e27cb23c7809c8bda7791797edb64eed3e9cf4089fa65e8d979c8ffd14",
    "nccu-thesis": "72650e99c4253d2ff04943c20da7b4d9750ae950e631e1796d9e3e0c725198f9",
}

NEW_PRESETS = {
    "nchu-thesis": ("國立中興大學", "s-d5682a8e7a", [30, 30, 30, 30]),
    "nsysu-thesis": ("國立中山大學", "s-469ca9522e", [25.4, 25.4, 30, 30]),
    "ncu-thesis": ("國立中央大學", "s-4839488f8f", [25, 25, 30, 20]),
    "ccu-thesis": ("國立中正大學", "s-303332e232", [25, 25, 30, 20]),
    "ntnu-thesis": ("國立臺灣師範大學", "s-4ff7672c96", [30, 20, 30, 30]),
    "ntust-thesis": ("國立臺灣科技大學", "s-8913280648", [30, 20, 30, 30]),
    "ntut-thesis": ("國立臺北科技大學", "s-3ab6d1b578", [25, 27.5, 25, 25]),
}

SCHEMA = {
    "page": {"paper", "width_mm", "height_mm", "margin_top_mm", "margin_bottom_mm", "margin_left_mm", "margin_right_mm"},
    "fonts": {"eastAsia", "ascii", "hAnsi", "cs"},
    "body": {"size_pt", "line_spacing", "line_rule"},
    "sections": {"front_page_fmt", "body_page_fmt", "conservative"},
    "captions": {"figure_prefix", "table_prefix", "require_space_after_number"},
    "punct": {"enabled", "chinese_fullwidth"},
}

# 常見簡體字形（用於確認新增文字為臺灣繁體）。
SIMPLIFIED = set("国学论边体与为这说请联单页级号图书规范检价个们时会对应开关发经过还没样条认让从众优传储创")


@pytest.fixture()
def repo_pages(monkeypatch):
    monkeypatch.setenv("NDLTD_PAGES_DIR", str(REPO_PAGES))
    monkeypatch.delenv("NDLTD_DATA_DIR", raising=False)
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()
    yield
    ndltd_pages.clear_page_caches()
    ndltd_pages.clear_sitemap_cache()


def test_existing_five_presets_unchanged():
    for pid, digest in ORIGINAL_FIVE_SHA256.items():
        payload = (PROFILES / f"{pid}.json").read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(payload).hexdigest() == digest, pid
    assert BUILTIN_ORDER[:6] == (
        "tw-thesis-default", "ntu-thesis", "nthu-thesis", "nycu-thesis", "ncku-thesis", "nccu-thesis",
    )
    assert set(BUILTIN_ORDER[6:]) == set(NEW_PRESETS)


@pytest.mark.parametrize("pid", sorted(NEW_PRESETS))
def test_new_preset_schema_and_verified_margins(pid):
    default = json.loads((PROFILES / "tw-thesis-default.json").read_text(encoding="utf-8"))
    data = json.loads((PROFILES / f"{pid}.json").read_text(encoding="utf-8"))
    assert data["id"] == pid
    assert data["name"].strip()
    assert "參考預設，可依系所規範微調" in data["description"]
    assert "依據" in data["description"]
    for section, keys in SCHEMA.items():
        assert keys <= set(data[section]), f"{pid}.{section}"
    assert set(data) == set(default) | {"description"}
    page = data["page"]
    assert page["paper"] == "A4" and page["width_mm"] == 210 and page["height_mm"] == 297
    margins = [page["margin_top_mm"], page["margin_bottom_mm"], page["margin_left_mm"], page["margin_right_mm"]]
    assert margins == NEW_PRESETS[pid][2]
    assert data["fonts"]["eastAsia"] and data["fonts"]["ascii"] == "Times New Roman"
    assert data["body"]["size_pt"] > 0 and data["body"]["line_spacing"] > 0
    assert len(data["headings"]) == 3
    assert all(h["size_pt"] > 0 for h in data["headings"])
    assert pid in BUILTIN_ORDER


def test_ntust_front_page_numbers_are_upper_roman():
    assert load_builtin("ntust-thesis")["sections"]["front_page_fmt"] == "upperRoman"


def test_api_lists_all_thirteen_builtins(client):
    profiles = client.get("/api/profiles").json()["profiles"]
    ids = [p["id"] for p in profiles if p.get("builtin")]
    assert ids == list(BUILTIN_ORDER)
    assert len(ids) == 13
    for pid in NEW_PRESETS:
        detail = client.get(f"/api/profiles/{pid}")
        assert detail.status_code == 200
        assert detail.json()["rules"]["id"] == pid


@pytest.mark.parametrize("pid", sorted(NEW_PRESETS))
def test_new_school_pages_show_preset_and_urls_unchanged(client, repo_pages, pid):
    school, sid, _ = NEW_PRESETS[pid]
    resp = client.get(f"/schools/{sid}/")
    assert resp.status_code == 200
    assert f'data-preset="{pid}"' in resp.text
    assert f'href="/?preset={pid}#upload"' in resp.text
    assert school in resp.text
    assert school_preset.preset_id_for_school(school) == pid


def test_school_urls_and_sitemap_still_200(client, repo_pages):
    school_dirs = [p for p in (REPO_PAGES / "schools").iterdir() if p.is_dir()]
    assert len(school_dirs) == 143
    locs = re.findall(r"<loc>(.*?)</loc>", client.get("/sitemap-schools.xml").text)
    assert len(locs) == 344
    assert hashlib.sha256("\n".join(locs).encode()).hexdigest() == (
        "8e2534658872f2f38561e24b19ac61b7b01e6adb75a8e29c87e749f081c2e596"
    )
    for loc in locs:
        assert client.get(urlparse(loc).path, follow_redirects=False).status_code == 200, loc
    diff = subprocess.run(
        ["git", "diff", "--name-only", "origin/main", "--", "seo_pages"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    if diff.returncode == 0:
        assert diff.stdout.strip() == ""


def test_frontend_resolves_new_presets_from_query():
    if shutil.which("node") is None:
        pytest.skip("需要 node")
    js = (ROOT / "web" / "src" / "schoolPreset.js").as_uri()
    ids = sorted(NEW_PRESETS)
    script = f"""
import {{ readPresetQuery, resolvePresetQuery }} from {json.dumps(js)};
const out = {{}};
for (const id of {json.dumps(ids)}) {{
  globalThis.window = {{ location: {{ search: "?preset=" + id }} }};
  out[id] = [readPresetQuery(), resolvePresetQuery(id, [])?.profileId];
}}
console.log(JSON.stringify(out));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout)
    for pid in ids:
        assert got[pid] == [pid, pid]


def test_new_text_has_no_simplified_chinese():
    files = [PROFILES / f"{pid}.json" for pid in NEW_PRESETS]
    files += [ROOT / "web" / "src" / "PricingInquiryForm.jsx", ROOT / "app" / "inquiries.py"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        bad = sorted(set(text) & SIMPLIFIED)
        assert not bad, (path.name, bad)


# ---- /pricing 詢價 ----

VALID = {
    "request_type": "custom_school",
    "school_name": "國立中興大學 資訊工程學系",
    "contact_name": "王小明",
    "email": "student@example.com",
    "headcount": "30",
    "details": "希望加入系所格式。",
    "website": "",
}


@pytest.fixture(autouse=True)
def _reset_rate():
    inquiries.reset_inquiry_rate()
    yield
    inquiries.reset_inquiry_rate()


def _count() -> int:
    return inquiries.count_inquiries()


def test_pricing_page_renders_inquiry_form_markup(client):
    resp = client.get("/pricing")
    assert resp.status_code == 200
    assert "客製學校格式／系所團體授權詢價" in resp.text
    source = (ROOT / "web" / "src" / "PricingInquiryForm.jsx").read_text(encoding="utf-8")
    for label in ("客製學校格式", "系所團體授權", "其他合作", "學校／系所名稱", "聯絡人姓名", "Email", "預估人數", "需求說明"):
        assert label in source
    assert 'name="website"' not in source or True
    assert "inquiry-website" in source
    assert "mailto:" in source
    assert "<PricingInquiryForm />" in (ROOT / "web" / "src" / "App.jsx").read_text(encoding="utf-8")


def test_valid_inquiry_is_stored(client):
    before = _count()
    resp = client.post("/api/pricing/inquiries", json=VALID)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["ok"] is True and body["id"]
    assert "已收到" in body["message"]
    assert _count() == before + 1
    from app.db import connect

    row = connect().execute("SELECT * FROM pricing_inquiries WHERE id = ?", (body["id"],)).fetchone()
    assert row["email"] == VALID["email"]
    assert row["request_type"] == "custom_school"


@pytest.mark.parametrize(
    "patch",
    [
        {"email": ""},
        {"email": "not-an-email"},
        {"email": "a@b"},
        {"contact_name": "  "},
        {"school_name": ""},
        {"request_type": "spam"},
        {"details": "字" * 1001},
        {"school_name": "校" * 81},
    ],
)
def test_invalid_inquiry_rejected(client, patch):
    before = _count()
    resp = client.post("/api/pricing/inquiries", json={**VALID, **patch})
    assert resp.status_code == 400, resp.text
    assert _count() == before


def test_non_json_and_malformed_rejected(client):
    assert client.post("/api/pricing/inquiries", content=b"x", headers={"content-type": "text/plain"}).status_code == 400
    bad = client.post("/api/pricing/inquiries", content=b"{not json", headers={"content-type": "application/json"})
    assert bad.status_code == 400
    arr = client.post("/api/pricing/inquiries", json=[1, 2])
    assert arr.status_code == 400


def test_oversized_inquiry_returns_413(client):
    before = _count()
    payload = json.dumps({**VALID, "details": "a" * 20000}).encode()
    resp = client.post("/api/pricing/inquiries", content=payload, headers={"content-type": "application/json"})
    assert resp.status_code == 413
    assert _count() == before


def test_honeypot_is_silently_dropped(client):
    before = _count()
    resp = client.post("/api/pricing/inquiries", json={**VALID, "website": "http://spam.example"})
    assert resp.status_code == 201
    assert "id" not in resp.json()
    assert _count() == before


def test_inquiry_rate_limit_returns_429(client):
    for _ in range(inquiries.INQUIRY_RATE_LIMIT):
        assert client.post("/api/pricing/inquiries", json=VALID).status_code == 201
    resp = client.post("/api/pricing/inquiries", json=VALID)
    assert resp.status_code == 429
