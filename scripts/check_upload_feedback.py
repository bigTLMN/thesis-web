"""先在 web 執行 npm run build，再以 Playwright 的 Chromium 驗證上傳流程。"""

from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
ORIGIN = "http://thesis.test"


def respond(route):
    path = urlsplit(route.request.url).path
    if path in ("/", "/oral"):
        route.fulfill(path=DIST / "index.html")
    elif path.startswith("/assets/"):
        route.fulfill(path=DIST / "assets" / Path(path).name)
    elif path == "/api/oral/generate":
        route.fulfill(json={"questions": [{"number": 1, "question": "舊題目"}]})
    elif path.startswith("/api/"):
        route.fulfill(json={})
    else:
        route.abort()


def check(page):
    page.route("**/*", respond)
    page.set_default_timeout(4000)
    page.goto(ORIGIN + "/oral")
    draft = page.locator("#oral-text")
    draft.fill("原本的摘要")
    file = {"name": "B.txt", "mimeType": "text/plain", "buffer": b"file content"}
    page.locator(".oral-form input[type=file]").set_input_files(file)
    expect(draft).to_be_disabled()
    submit = page.get_by_role("button", name="產生口試題目")
    with page.expect_request("**/api/oral/generate") as sent:
        submit.click()
    assert "multipart/form-data" in sent.value.headers["content-type"]
    assert b"file content" in sent.value.post_data_buffer
    expect(page.get_by_text("舊題目")).to_be_visible()
    page.get_by_role("button", name="移除檔案").click()
    expect(draft).to_have_value("原本的摘要")
    draft.fill("")
    submit.click()
    expect(page.get_by_role("alert")).to_contain_text("請貼上")
    expect(page.get_by_text("舊題目")).to_have_count(0)

    page.goto(ORIGIN + "/")
    for _ in range(2):
        with page.expect_file_chooser() as chooser:
            page.get_by_role("button", name="開始免費健檢").click()
        chooser.value.set_files(file)
        alert = page.get_by_role("alert")
        expect(alert).to_have_text("請上傳 Word .docx 檔案")
        expect(alert).to_be_focused()
        expect(alert).to_be_in_viewport(ratio=1)

    upload = page.locator("#upload .dropzone")
    expect(upload).to_be_visible()
    for _ in range(2):
        with page.expect_file_chooser() as chooser:
            upload.click()
        chooser.value.set_files(file)
        alert = page.get_by_role("alert")
        expect(alert).to_have_text("請上傳 Word .docx 檔案")
        expect(alert).to_be_focused()
        expect(alert).to_be_in_viewport(ratio=1)
    with page.expect_file_chooser() as chooser:
        page.get_by_text("選擇 Word 檔案").click()
    chooser.value.set_files(file)
    alert = page.get_by_role("alert")
    expect(alert).to_have_text("請上傳 Word .docx 檔案")
    expect(alert).to_be_focused()

    if page.viewport_size and page.viewport_size["width"] == 390:
        overflow = page.evaluate(
            "() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })"
        )
        assert overflow["scrollWidth"] <= overflow["innerWidth"]


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for width, height in ((390, 844), (1280, 900), (1440, 844)):
                check(browser.new_page(viewport={"width": width, "height": height}))
                print(f"{width} × {height} 通過")
        finally:
            browser.close()
