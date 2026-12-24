from __future__ import annotations

from tests.test_iter5_round5 import _ready_demo

ENGINEER_MARKERS = (
    "eastAsia=",
    "ascii=",
    "theme=",
    "line=",
    "rule=auto",
    "size=",
    "bold=",
    "front=",
    "body=",
    "twips",
    "sectPr",
    "styles.xml",
    "rFonts",
)


def _student_text(finding: dict) -> str:
    parts = [
        finding.get("message") or "",
        finding.get("student_message") or "",
        finding.get("how_to_fix") or "",
        finding.get("location_label") or "",
        finding.get("category_label") or "",
        finding.get("display_current") or "",
        finding.get("display_expected") or "",
    ]
    return " ".join(str(part) for part in parts)


def test_demo_findings_use_student_language(client):
    _job_id, job = _ready_demo(client)
    findings = job.get("findings") or []
    assert findings
    categories = {item.get("category") for item in findings}
    assert "fonts" in categories or "body" in categories

    for finding in findings:
        text = _student_text(finding)
        assert finding.get("category_label"), finding
        assert finding["category_label"] not in {
            "body",
            "fonts",
            "page",
            "headings",
            "punct",
            "sections",
            "fields",
            "captions",
            "citations",
            "preserve",
            "styles",
        }
        assert finding.get("how_to_fix"), finding
        assert finding.get("location_label"), finding
        assert "段落 0" not in text
        assert "第 0" not in text
        for marker in ENGINEER_MARKERS:
            visible = " ".join(
                [
                    finding.get("message") or "",
                    finding.get("student_message") or "",
                    finding.get("how_to_fix") or "",
                    finding.get("display_current") or "",
                    finding.get("display_expected") or "",
                    finding.get("category_label") or "",
                    finding.get("location_label") or "",
                ]
            )
            assert marker not in visible, (marker, finding)

        paragraph = (finding.get("location") or {}).get("paragraph")
        if paragraph is not None:
            assert f"第 {int(paragraph) + 1} 段" in (finding.get("location_label") or "")

    size_findings = [
        item
        for item in findings
        if item.get("rule_id") in {"run-size", "docdefaults-size"}
    ]
    assert size_findings
    size_text = _student_text(size_findings[0])
    assert "pt" in size_text
    assert "12" in size_text
    assert "字" in size_text

    font_findings = [item for item in findings if item.get("category") == "fonts"]
    assert font_findings
    font_text = _student_text(font_findings[0])
    assert "字型" in font_text
    assert "Word" in font_text or "常用" in font_text


def test_billing_plans_hide_config_names_when_unset(client, monkeypatch):
    monkeypatch.delenv("PAYMENT_PROVIDER", raising=False)
    response = client.get("/api/billing/plans")
    body = response.text
    assert "PAYMENT_PROVIDER" not in body
    assert "mock" not in body.lower()
    assert "ecpay" not in body.lower()
    assert "newebpay" not in body.lower()
    assert "Traceback" not in body
    if response.status_code == 200:
        payload = response.json()
        assert payload.get("plans") == []
        message = str(payload.get("message") or payload.get("detail") or "")
        assert "尚未開放" in message or payload.get("payments_enabled") is False
    else:
        assert response.status_code in {503, 404}
        payload = response.json()
        dumped = str(payload)
        assert "PAYMENT_PROVIDER" not in dumped


def test_legal_pages_return_html(client):
    for path, keyword in (
        ("/privacy", "隱私"),
        ("/terms", "條款"),
        ("/about", "關於"),
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        content_type = response.headers.get("content-type", "")
        assert "text/html" in content_type
        assert keyword in response.text
        assert "找不到頁面" not in response.text


def test_schools_and_ndltd_sitemaps_available(client):
    schools = client.get("/schools/")
    assert schools.status_code == 200
    assert "全臺大專校院博碩士論文統計總覽" in schools.text
    assert "143" in schools.text

    index = client.get("/sitemap-ndltd-index.xml")
    assert index.status_code == 200
    assert "sitemap-schools.xml" in index.text
    assert "sitemap-topics.xml" in index.text

    schools_map = client.get("/sitemap-schools.xml")
    topics_map = client.get("/sitemap-topics.xml")
    assert schools_map.status_code == 200
    assert topics_map.status_code == 200
    assert "<urlset" in schools_map.text
    assert "<urlset" in topics_map.text


def test_robots_txt_lists_ndltd_sitemap(client):
    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "sitemap-ndltd-index.xml" in robots.text
    assert "Sitemap: https://thesis.tmfdesk.com/sitemap-ndltd-index.xml" in robots.text


def test_school_page_uses_absolute_stylesheet(client):
    response = client.get("/schools/s-00a7efa797/")
    assert response.status_code == 200
    assert 'href="/schools/assets/style.css"' in response.text
    assert "../../assets/style.css" not in response.text


def test_topics_index_has_no_trends_links(client):
    response = client.get("/topics/")
    assert response.status_code == 200
    assert "/trends/" not in response.text
    assert "thesis.tmfdesk.com/trends" not in response.text
