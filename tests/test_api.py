from __future__ import annotations

import time

from tests.conftest import (
    docx_bytes,
    grant_single_fix,
    make_bad_docx,
    make_macro_docx,
    make_xxe_docx,
    make_zip_bomb,
)

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def wait_job(client, job_id: str, wanted: set[str], timeout: float = 25) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get(f"/api/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last["status"] in wanted or last["status"] == "error":
            return last
        time.sleep(0.15)
    raise AssertionError(f"timeout status={last}")


def upload(client, payload: bytes, filename: str = "論文樣本.docx", profile_id: str = "tw-thesis-default"):
    return client.post(
        "/api/jobs",
        files={"file": (filename, payload, DOCX_MIME)},
        data={"profile_id": profile_id},
    )


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_frontend_has_no_login_gate(client):
    home = client.get("/")
    assert home.status_code == 200
    html = home.text
    assert "邀請碼" not in html
    assert "免登入" in html
    assert "登入" not in html.replace("免登入", "")
    assert 'id="root"' in html
    marker = 'type="module"'
    if marker in html:
        module_at = html.index(marker)
        src_at = html.index('src="', module_at) + len('src="')
        asset = html[src_at : html.index('"', src_at)]
        js = client.get(asset)
        assert js.status_code == 200
        assert "邀請碼" not in js.text
        assert "登出" not in js.text


def test_anonymous_session_cookie(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as fresh:
        r = fresh.get("/api/session")
        assert r.status_code == 200
        cookie = r.cookies.get("thesis_anon") or fresh.cookies.get("thesis_anon")
        assert cookie
        header = r.headers.get("set-cookie", "")
        assert "thesis_anon=" in header
        assert "HttpOnly" in header
        assert "samesite=lax" in header.lower()


def test_upload_inspect_fix_reinspect_download_without_login(client, tmp_path):
    src = make_bad_docx(tmp_path / "sample.docx")
    original = src.read_bytes()
    r = upload(client, original)
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    assert len(job_id) == 32
    assert all(c in "0123456789abcdef" for c in job_id)
    job = wait_job(client, job_id, {"ready"})
    assert job["status"] == "ready"
    assert job["findings"]
    assert any(f["autofixable"] for f in job["findings"])
    assert job["outline"]
    listed = client.get("/api/jobs")
    assert listed.status_code == 200
    assert any(item["id"] == job_id for item in listed.json()["jobs"])
    selected = [f["id"] for f in job["findings"] if f["autofixable"]]
    assert selected
    grant_single_fix(client, job_id)
    r = client.post(f"/api/jobs/{job_id}/fix", json={"finding_ids": selected})
    assert r.status_code == 200, r.text
    job = wait_job(client, job_id, {"fixed"})
    assert job["status"] == "fixed"
    assert job["has_fixed"] is True
    dl = client.get(f"/api/jobs/{job_id}/download/fixed")
    assert dl.status_code == 200
    assert dl.content[:2] == b"PK"
    orig = client.get(f"/api/jobs/{job_id}/download/orig")
    assert orig.content == original
    report = client.get(f"/api/jobs/{job_id}/download/report")
    assert report.status_code == 200
    assert isinstance(job["findings"], list)
    deleted = client.delete(f"/api/jobs/{job_id}")
    assert deleted.status_code == 200
    missing = client.get(f"/api/jobs/{job_id}")
    assert missing.status_code == 404


def test_missing_job_returns_404(client):
    dummy = "a" * 32
    assert client.get(f"/api/jobs/{dummy}").status_code == 404
    assert client.get(f"/api/jobs/{dummy}/download/orig").status_code == 404
    assert client.post(f"/api/jobs/{dummy}/inspect").status_code == 404
    assert client.post(f"/api/jobs/{dummy}/fix", json={"finding_ids": ["missing-id"]}).status_code == 404
    assert client.delete(f"/api/jobs/{dummy}").status_code == 404
    assert client.get("/api/jobs/not-a-real-id").status_code == 404


def test_session_recent_list_isolation(client, other_client, tmp_path):
    src = make_bad_docx(tmp_path / "iso.docx")
    created = upload(client, src.read_bytes(), "iso.docx")
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    wait_job(client, job_id, {"ready"})

    mine = client.get("/api/jobs")
    assert mine.status_code == 200
    assert any(item["id"] == job_id for item in mine.json()["jobs"])

    theirs = other_client.get("/api/jobs")
    assert theirs.status_code == 200
    assert all(item["id"] != job_id for item in theirs.json()["jobs"])

    # Knowing the unguessable job id is enough to open a share link.
    shared = other_client.get(f"/api/jobs/{job_id}")
    assert shared.status_code == 200
    assert shared.json()["id"] == job_id


def test_no_global_job_or_file_listing(client, other_client, tmp_path):
    src = make_bad_docx(tmp_path / "global.docx")
    a = upload(client, src.read_bytes(), "a.docx")
    b = upload(other_client, src.read_bytes(), "b.docx")
    assert a.status_code == 200 and b.status_code == 200
    job_a = a.json()["id"]
    job_b = b.json()["id"]
    wait_job(client, job_a, {"ready"})
    wait_job(other_client, job_b, {"ready"})

    listed = client.get("/api/jobs").json()["jobs"]
    ids = {item["id"] for item in listed}
    assert job_a in ids
    assert job_b not in ids

    for path in (
        "/api/jobs/all",
        "/api/admin/jobs",
        "/api/files",
        "/api/uploads",
        "/api/jobs/list",
        "/api/profiles/all",
    ):
        r = client.get(path)
        assert r.status_code in {404, 405, 422}, path
        if r.headers.get("content-type", "").startswith("application/json"):
            payload = r.json()
            assert "jobs" not in payload
            assert "files" not in payload
            assert "profiles" not in payload

    spa = client.get("/uploads")
    assert spa.status_code == 404
    assert "jobs" not in spa.text
    assert job_a not in spa.text
    assert job_b not in spa.text


def test_custom_profile_isolation(client, other_client):
    builtin = client.get("/api/profiles/tw-thesis-default")
    assert builtin.status_code == 200
    rules = builtin.json()["rules"]
    created = client.post(
        "/api/profiles",
        json={"name": "A 的規則", "base_id": "tw-thesis-default", "rules": rules},
    )
    assert created.status_code == 200, created.text
    pid = created.json()["id"]

    mine = client.get("/api/profiles")
    assert mine.status_code == 200
    mine_ids = {p["id"] for p in mine.json()["profiles"]}
    assert "tw-thesis-default" in mine_ids
    assert pid in mine_ids

    theirs = other_client.get("/api/profiles")
    assert theirs.status_code == 200
    their_ids = {p["id"] for p in theirs.json()["profiles"]}
    assert "tw-thesis-default" in their_ids
    assert pid not in their_ids

    assert other_client.get(f"/api/profiles/{pid}").status_code == 404
    stolen = other_client.put(
        f"/api/profiles/{pid}",
        json={"name": "偷改", "base_id": "tw-thesis-default", "rules": rules},
    )
    assert stolen.status_code == 404

    builtin_put = client.put(
        "/api/profiles/tw-thesis-default",
        json={"name": "不該改內建", "base_id": "tw-thesis-default", "rules": rules},
    )
    assert builtin_put.status_code in {403, 404}


def test_xxe_rejected_or_not_expanded(client):
    payload = make_xxe_docx()
    r = upload(client, payload, "xxe.docx")
    if r.status_code == 400:
        return
    assert r.status_code == 200
    job = wait_job(client, r.json()["id"], {"ready", "error"})
    blob = str(job)
    assert "root:" not in blob
    preview = "".join(p.get("text", "") for p in job.get("preview") or [])
    assert "root:" not in preview


def test_zip_bomb_rejected(client):
    r = upload(client, make_zip_bomb(), "bomb.docx")
    assert r.status_code == 400


def test_macro_rejected(client):
    r = upload(client, make_macro_docx(), "macro.docx")
    assert r.status_code == 400
    r2 = client.post(
        "/api/jobs",
        files={"file": ("evil.docm", make_macro_docx(), "application/vnd.ms-word.document.macroEnabled.12")},
    )
    assert r2.status_code == 400


def test_path_traversal_rejected(client, tmp_path):
    src = make_bad_docx(tmp_path / "ok.docx")
    r = upload(client, docx_bytes(src), "../../etc/passwd.docx")
    assert r.status_code in {200, 400}
    if r.status_code == 200:
        job_id = r.json()["id"]
        wait_job(client, job_id, {"ready"})
        bad = client.get(f"/api/jobs/{job_id}/download/../../etc/passwd")
        assert bad.status_code in {400, 404, 405, 422}
        bad2 = client.get("/api/jobs/../../../../etc/passwd")
        assert bad2.status_code in {400, 404, 405, 422}
        trav = client.get(f"/api/jobs/{'../' * 6}etc/passwd/download/orig")
        assert trav.status_code in {400, 404, 405, 422}


def test_upload_rate_limit(client):
    codes = []
    for i in range(11):
        r = upload(client, make_zip_bomb(), f"bomb-{i}.docx")
        codes.append(r.status_code)
    assert codes[:10] == [400] * 10
    assert codes[10] == 429
    detail = client.post(
        "/api/jobs",
        files={"file": ("bomb-again.docx", make_zip_bomb(), DOCX_MIME)},
    )
    assert detail.status_code == 429
    assert "detail" in detail.json()
