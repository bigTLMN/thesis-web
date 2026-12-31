from __future__ import annotations

_TERMS_SVG_ATTRS = (
    'xmlns="http://www.w3.org/2000/svg" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"'
)
_TERMS_HEADING_ICONS = {
    "terms": (
        f'<svg class="heading-icon" {_TERMS_SVG_ATTRS} width="22" height="22" viewBox="0 0 24 24">'
        '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/>'
        '<path d="M14 3v5h5"/>'
        '<path d="M9 13h6"/>'
        '<path d="M9 17h4"/>'
        "</svg>"
    ),
    "service": (
        f'<svg class="heading-icon" {_TERMS_SVG_ATTRS} width="22" height="22" viewBox="0 0 24 24">'
        '<path d="M9 11l3 3L22 4"/>'
        '<path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>'
        "</svg>"
    ),
    "limits": (
        f'<svg class="heading-icon" {_TERMS_SVG_ATTRS} width="22" height="22" viewBox="0 0 24 24">'
        '<path d="M12 3 5 6v6c0 4.2 2.8 7.4 7 8.5 4.2-1.1 7-4.3 7-8.5V6l-7-3Z"/>'
        '<path d="M12 8v4"/>'
        '<path d="M12 16h.01"/>'
        "</svg>"
    ),
    "liability": (
        f'<svg class="heading-icon" {_TERMS_SVG_ATTRS} width="22" height="22" viewBox="0 0 24 24">'
        '<path d="M12 3v18"/>'
        '<path d="M5 7h14"/>'
        '<path d="m5 7-3 7h6L5 7Z"/>'
        '<path d="m19 7-3 7h6l-3-7Z"/>'
        "</svg>"
    ),
    "updates": (
        f'<svg class="heading-icon" {_TERMS_SVG_ATTRS} width="22" height="22" viewBox="0 0 24 24">'
        '<path d="M21 12a9 9 0 1 1-2.6-6.4"/>'
        '<path d="M21 3v6h-6"/>'
        "</svg>"
    ),
}

_TERMS_STYLE = """
*, *::before, *::after { box-sizing: border-box; }
html, body { max-width: 100%; overflow-x: hidden; }
body { margin: 0; font-family: "Noto Sans TC", "Microsoft JhengHei", sans-serif; color: #0a0a0a; background: #fff; font-size: 16px; line-height: 1.7; }
header, main, footer { max-width: 760px; margin: 0 auto; padding-left: 16px; padding-right: 16px; }
header { padding-top: 8px; padding-bottom: 0; border: 0; }
header p { margin: 0; }
nav { display: flex; flex-wrap: wrap; gap: 0 8px; margin: 0 0 4px; }
nav a, header p a { color: #0a0a0a; display: inline-flex; align-items: center; justify-content: center; min-height: 44px; min-width: 44px; padding: 0 4px; }
nav a[aria-current="page"] { font-weight: 700; text-decoration: underline; text-underline-offset: 3px; }
.skip-link { position: absolute; left: 16px; top: 8px; z-index: 40; display: inline-flex; align-items: center; min-height: 44px; padding: 8px 14px; background: #fff; color: #0a0a0a; border: 1px solid #e5e5e5; border-radius: 8px; text-decoration: none; transform: translateY(-160%); }
.skip-link:focus, .skip-link:focus-visible { transform: none; outline: 2px solid #0a0a0a; outline-offset: 2px; }
nav a:focus-visible, header p a:focus-visible { outline: 2px solid #0a0a0a; outline-offset: 2px; }
main { padding-top: 4px; padding-bottom: 16px; }
h1, h2 { display: flex; align-items: center; gap: 8px; color: #0a0a0a; }
h1 { margin: 4px 0 8px; font-size: 28px; line-height: 1.25; }
.heading-icon { flex: 0 0 auto; color: #0f766e; }
.lead { margin: 0 0 8px; color: #3a3a3c; font-size: 16px; }
section.legal-block { padding-top: 16px; border-top: 1px solid #e5e5e5; }
h2 { margin: 0 0 8px; font-size: 18px; line-height: 1.4; }
p, li { color: #3a3a3c; font-size: 16px; }
main ul { margin: 0; padding-left: 1.2em; }
main li + li { margin-top: 6px; }
footer { padding-top: 16px; padding-bottom: 40px; color: #5a5a5c; font-size: 14px; }
@media (min-width: 768px) {
  header, main, footer { padding-left: 20px; padding-right: 20px; }
  h1 { font-size: 32px; }
}
"""


def _render_terms() -> str:
    canonical = "https://thesis.tmfdesk.com/terms"
    full_title = "服務條款｜論文格式健檢"
    description = "說明論文格式健檢的服務範圍、使用限制與責任範圍。"
    icons = _TERMS_HEADING_ICONS
    body = f"""
      <h1>{icons["terms"]}服務條款</h1>
      <p class="lead">使用本站即表示你了解以下說明。本站協助檢查碩博士論文的常見格式，但不能取代學校或系所的正式規定。</p>
      <section class="legal-block">
        <h2>{icons["service"]}服務內容</h2>
        <ul>
          <li>你可以上傳 Word 檔，查看格式檢查結果。</li>
          <li>系統可能提供保守的自動修復建議；無法安全處理的項目會改列為需手動確認。</li>
          <li>各校規則是參考預設，請再對照自己系所的最新規定。</li>
        </ul>
      </section>
      <section class="legal-block">
        <h2>{icons["limits"]}使用限制</h2>
        <ul>
          <li>請只上傳你有權使用的檔案。</li>
          <li>請勿利用本站干擾服務、嘗試未經授權的存取，或上傳惡意檔案。</li>
          <li>自動檢查可能漏判或誤判，繳交前仍需自行用 Word 核對。</li>
        </ul>
      </section>
      <section class="legal-block">
        <h2>{icons["liability"]}責任範圍</h2>
        <p>本站依現況提供服務。因格式差異、學校規定更新或個人操作造成的繳交結果，需由使用者自行確認。</p>
      </section>
      <section class="legal-block">
        <h2>{icons["updates"]}條款更新</h2>
        <p>本站可能更新本頁說明。更新後繼續使用，即表示你了解新的內容。</p>
      </section>
    """
    return f"""<!doctype html>
<html lang="zh-Hant">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{full_title}</title>
    <meta name="description" content="{description}" />
    <link rel="canonical" href="{canonical}" />
    <meta name="robots" content="noindex" />
    <meta property="og:title" content="{full_title}" />
    <meta property="og:description" content="{description}" />
    <meta property="og:type" content="website" />
    <meta property="og:url" content="{canonical}" />
    <meta property="og:image" content="https://thesis.tmfdesk.com/og-image.png?v=2" />
    <meta property="og:locale" content="zh_TW" />
    <link rel="icon" href="/favicon.ico" />
    <link rel="icon" type="image/png" sizes="32x32" href="/icon-32.png" />
    <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png" />
    <link rel="manifest" href="/site.webmanifest" />
    <meta name="theme-color" content="#122a4a" />
    <style>{_TERMS_STYLE}</style>
  </head>
  <body>
    <a class="skip-link" href="#main-content">跳至主要內容</a>
    <header>
      <p><a href="/">論文格式健檢</a></p>
      <nav aria-label="主要導覽">
        <a href="/">回首頁</a>
        <a href="/about">關於本站</a>
        <a href="/privacy">隱私權說明</a>
        <a href="/terms" aria-current="page">服務條款</a>
        <a href="/schools/">論文資料庫</a>
      </nav>
    </header>
    <main id="main-content">
      {body}
    </main>
    <footer>
      <p>本站提供論文格式檢查說明，實際繳交仍以學校與系所規定為準。</p>
    </footer>
  </body>
</html>
"""


TERMS_HTML = _render_terms()

_ABOUT_SVG_ATTRS = (
    'xmlns="http://www.w3.org/2000/svg" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"'
)
_ABOUT_BRAND_ICON = (
    f'<svg class="brand-icon" {_ABOUT_SVG_ATTRS} width="20" height="20" viewBox="0 0 24 24">'
    '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
    '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
    "</svg>"
)
_ABOUT_FEATURE_ICONS = {
    "check": (
        f'<svg class="feature-icon" {_ABOUT_SVG_ATTRS} width="24" height="24" viewBox="0 0 24 24">'
        '<path d="M9 11l3 3L22 4"/>'
        '<path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>'
        "</svg>"
    ),
    "play": (
        f'<svg class="feature-icon" {_ABOUT_SVG_ATTRS} width="24" height="24" viewBox="0 0 24 24">'
        '<polygon points="6 3 20 12 6 21 6 3"/>'
        "</svg>"
    ),
    "library": (
        f'<svg class="feature-icon" {_ABOUT_SVG_ATTRS} width="24" height="24" viewBox="0 0 24 24">'
        '<path d="m16 6 4 14"/><path d="M12 6v14"/><path d="M8 8v12"/><path d="M4 4v16"/>'
        "</svg>"
    ),
}

_ABOUT_STYLE = """
*, *::before, *::after { box-sizing: border-box; }
html, body { max-width: 100%; overflow-x: hidden; }
body { margin: 0; font-family: "Noto Sans TC", "Microsoft JhengHei", sans-serif; color: #334155; background: #fff; font-size: 16px; line-height: 1.6; }
.skip-link { position: absolute; left: 16px; top: 8px; z-index: 40; display: inline-flex; align-items: center; min-height: 44px; padding: 8px 14px; background: #fff; color: #334155; border: 1px solid #cbd5e1; border-radius: 8px; text-decoration: none; transform: translateY(-160%); }
.skip-link:focus, .skip-link:focus-visible { transform: none; outline: 2px solid #0F766E; outline-offset: 2px; }
header.site-header, main, footer { max-width: 960px; margin: 0 auto; padding-left: 16px; padding-right: 16px; }
header.site-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 56px; padding-top: 8px; padding-bottom: 8px; }
.brand { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; min-width: 44px; color: #0F766E; text-decoration: none; font-weight: 700; font-size: 16px; }
.brand-icon { flex-shrink: 0; }
.home-link { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; min-width: 44px; padding: 0 12px; color: #0F766E; text-decoration: none; font-weight: 600; border-radius: 8px; }
.brand:focus-visible, .home-link:focus-visible, footer a:focus-visible, .feature-card:focus-visible { outline: 2px solid #0F766E; outline-offset: 2px; }
main { padding-top: 8px; padding-bottom: 24px; }
h1 { margin: 8px 0; font-size: 28px; line-height: 1.25; color: #0f172a; }
.lead { margin: 0 0 20px; color: #334155; font-size: 16px; }
.feature-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; margin: 0 0 28px; }
.feature-card { display: grid; grid-template-columns: auto minmax(0, 1fr); grid-template-rows: auto auto; column-gap: 12px; row-gap: 4px; align-items: start; min-height: 44px; padding: 16px; border: 1px solid #e2e8f0; border-radius: 12px; background: #fff; color: inherit; text-decoration: none; }
.feature-icon { grid-row: 1 / span 2; color: #0F766E; margin-top: 2px; }
.feature-card h2 { margin: 0; font-size: 16px; line-height: 1.4; color: #0f172a; }
.feature-card p { margin: 0; color: #334155; font-size: 16px; }
.note h2 { margin: 0 0 8px; font-size: 18px; color: #0f172a; }
.note p { margin: 0 0 20px; color: #334155; font-size: 16px; }
footer { padding-top: 8px; padding-bottom: 40px; }
footer nav { display: flex; flex-wrap: wrap; gap: 4px 16px; }
footer a { display: inline-flex; align-items: center; min-height: 44px; color: #0F766E; text-decoration: none; }
@media (min-width: 768px) {
  h1 { font-size: 32px; }
  .feature-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
"""


def _render_about() -> str:
    canonical = "https://thesis.tmfdesk.com/about"
    full_title = "關於本站｜論文格式健檢"
    description = "介紹論文格式健檢能協助檢查的 Word 論文格式項目，以及本站不能取代的事項。"
    return f"""<!doctype html>
<html lang="zh-TW">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{full_title}</title>
    <meta name="description" content="{description}" />
    <link rel="canonical" href="{canonical}" />
    <meta name="robots" content="noindex" />
    <meta property="og:title" content="{full_title}" />
    <meta property="og:description" content="{description}" />
    <meta property="og:type" content="website" />
    <meta property="og:url" content="{canonical}" />
    <meta property="og:image" content="https://thesis.tmfdesk.com/og-image.png?v=2" />
    <meta property="og:locale" content="zh_TW" />
    <link rel="icon" href="/favicon.ico" />
    <link rel="icon" type="image/png" sizes="32x32" href="/icon-32.png" />
    <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png" />
    <link rel="manifest" href="/site.webmanifest" />
    <meta name="theme-color" content="#122a4a" />
    <style>{_ABOUT_STYLE}</style>
  </head>
  <body>
    <a class="skip-link" href="#main-content">跳至主要內容</a>
    <header class="site-header">
      <a class="brand" href="/">{_ABOUT_BRAND_ICON}<span>論文格式健檢</span></a>
      <a class="home-link" href="/">回首頁</a>
    </header>
    <main id="main-content">
      <h1>關於本站</h1>
      <p class="lead">快速檢查論文格式，找出需要修改的地方。</p>
      <section class="feature-grid" aria-label="本站功能">
        <a class="feature-card" href="/#upload">
          {_ABOUT_FEATURE_ICONS["check"]}
          <h2>格式檢查</h2>
          <p>查看需要修改的格式。</p>
        </a>
        <a class="feature-card" href="/#upload">
          {_ABOUT_FEATURE_ICONS["play"]}
          <h2>範例試用</h2>
          <p>免上傳即可先試玩。</p>
        </a>
        <a class="feature-card" href="/schools/">
          {_ABOUT_FEATURE_ICONS["library"]}
          <h2>論文資料庫</h2>
          <p>查閱各校論文統計。</p>
        </a>
      </section>
      <section class="note">
        <h2>使用限制</h2>
        <p>本站不能取代學校審查，繳交前仍請依指導教授與系所規定自行核對。</p>
        <h2>資料來源</h2>
        <p>論文統計整理自國家圖書館公開書目，僅提供書目資訊，不提供論文全文。</p>
      </section>
    </main>
    <footer>
      <nav aria-label="頁尾導覽">
        <a href="/about">關於本站</a>
        <a href="/privacy">隱私權說明</a>
        <a href="/terms">服務條款</a>
        <a href="/schools/">論文資料庫</a>
      </nav>
    </footer>
  </body>
</html>
"""


ABOUT_HTML = _render_about()

_PRIVACY_SVG_ATTRS = (
    'xmlns="http://www.w3.org/2000/svg" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"'
)
_PRIVACY_CHIP_ICONS = {
    "retain": (
        f'<svg {_PRIVACY_SVG_ATTRS} width="16" height="16" viewBox="0 0 24 24">'
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M12 7v5l3 2"/>'
        "</svg>"
    ),
    "auto": (
        f'<svg {_PRIVACY_SVG_ATTRS} width="16" height="16" viewBox="0 0 24 24">'
        '<path d="M12 3 5 6v6c0 4.2 2.8 7.4 7 8.5 4.2-1.1 7-4.3 7-8.5V6l-7-3Z"/>'
        '<path d="m9 12 2 2 4-4"/>'
        "</svg>"
    ),
    "original": (
        f'<svg {_PRIVACY_SVG_ATTRS} width="16" height="16" viewBox="0 0 24 24">'
        '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/>'
        '<path d="M14 3v5h5"/>'
        '<path d="M9 13h6"/>'
        "</svg>"
    ),
}

_PRIVACY_STYLE = """
*, *::before, *::after { box-sizing: border-box; }
html, body { max-width: 100%; overflow-x: hidden; }
body { margin: 0; font-family: "Noto Sans TC", "Microsoft JhengHei", sans-serif; color: #0a0a0a; background: #fff; font-size: 16px; line-height: 1.7; }
header, main, footer { max-width: 760px; margin: 0 auto; padding-left: 16px; padding-right: 16px; }
header { padding-top: 8px; padding-bottom: 0; border: 0; }
header p { margin: 0; }
nav { display: flex; flex-wrap: wrap; gap: 0 8px; margin: 0 0 4px; }
nav a, header p a { color: #0a0a0a; display: inline-flex; align-items: center; justify-content: center; min-height: 44px; min-width: 44px; padding: 0 4px; }
.skip-link { position: absolute; left: 16px; top: 8px; z-index: 40; display: inline-flex; align-items: center; min-height: 44px; padding: 8px 14px; background: #fff; color: #0a0a0a; border: 1px solid #e5e5e5; border-radius: 8px; text-decoration: none; transform: translateY(-160%); }
.skip-link:focus, .skip-link:focus-visible { transform: none; outline: 2px solid #0a0a0a; outline-offset: 2px; }
nav a:focus-visible, header p a:focus-visible { outline: 2px solid #0a0a0a; outline-offset: 2px; }
main { padding-top: 4px; padding-bottom: 16px; }
h1 { margin: 4px 0 8px; font-size: 28px; line-height: 1.25; }
.privacy-chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 12px; padding: 0; list-style: none; }
.privacy-chip { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; padding: 6px 10px; border: 1px solid #e5e5e5; border-radius: 999px; background: #f8fafc; color: #0a0a0a; font-size: 16px; line-height: 1.4; }
.privacy-chip svg { flex: 0 0 auto; color: #0f766e; }
.lead { margin: 0 0 8px; color: #3a3a3c; font-size: 16px; }
section.legal-block { padding-top: 16px; border-top: 1px solid #e5e5e5; }
h2 { margin: 0 0 8px; font-size: 18px; line-height: 1.4; }
p, li { color: #3a3a3c; font-size: 16px; }
main ul:not(.privacy-chips) { margin: 0; padding-left: 1.2em; }
main ul:not(.privacy-chips) > li + li { margin-top: 6px; }
footer { padding-top: 16px; padding-bottom: 40px; color: #5a5a5c; font-size: 14px; }
@media (min-width: 768px) {
  header, main, footer { padding-left: 20px; padding-right: 20px; }
  h1 { font-size: 32px; }
}
"""


def _privacy_chips_html() -> str:
    chips = (
        ("retain", "上傳檔案目前保存 7 天"),
        ("auto", "全程自動檢查"),
        ("original", "原檔不覆寫"),
    )
    items = "".join(
        f'<li class="privacy-chip">{_PRIVACY_CHIP_ICONS[key]}{label}</li>'
        for key, label in chips
    )
    return f'<ul class="privacy-chips" aria-label="重點摘要">{items}</ul>'


def _render_privacy() -> str:
    canonical = "https://thesis.tmfdesk.com/privacy"
    full_title = "隱私權說明｜論文格式健檢"
    description = "說明論文格式健檢如何處理上傳檔案、匿名工作階段與資料保存期限。"
    body = f"""
      <h1>隱私權說明</h1>
      {_privacy_chips_html()}
      <p class="lead">本頁依目前系統實際做法，說明上傳檔案與使用紀錄如何處理，不會誇大保護程度。</p>
      <section class="legal-block">
        <h2>處理哪些資料</h2>
        <ul>
          <li>你上傳的 Word 論文檔，以及系統產生的檢查結果與修復後檔案。</li>
          <li>為了讓同一位使用者能找回自己的文件，系統會使用匿名工作階段 cookie。</li>
          <li>若你使用單段文字潤稿或口試練習，系統會處理你主動送出的段落或摘要文字。</li>
        </ul>
      </section>
      <section class="legal-block">
        <h2>保存多久</h2>
        <ul>
          <li>上傳檔案與相關檢查資料會在一段時間後自動清除，目前設定為 7 天。原檔不會被系統直接覆寫。</li>
          <li>上傳的檔案全程由系統自動檢查，不會人工查閱上傳檔案。</li>
        </ul>
      </section>
      <section class="legal-block">
        <h2>會不會公開</h2>
        <ul>
          <li>檢查結果預設只提供給持有該次工作階段的使用者。</li>
          <li>請不要把含有個資或未公開研究內容的檔案分享給他人。</li>
        </ul>
      </section>
      <section class="legal-block">
        <h2>Cookie</h2>
        <ul>
          <li>本站使用必要的匿名工作階段 cookie，用來辨識你上傳的文件。</li>
          <li>這不是用來刊登廣告的追蹤工具。</li>
        </ul>
      </section>
      <section class="legal-block">
        <h2>聯絡方式</h2>
        <p>若對資料處理有疑問，請透過本站公開頁面所提供的網站資訊與管理者聯繫。</p>
      </section>
    """
    return f"""<!doctype html>
<html lang="zh-Hant">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{full_title}</title>
    <meta name="description" content="{description}" />
    <link rel="canonical" href="{canonical}" />
    <meta name="robots" content="noindex" />
    <meta property="og:title" content="{full_title}" />
    <meta property="og:description" content="{description}" />
    <meta property="og:type" content="website" />
    <meta property="og:url" content="{canonical}" />
    <meta property="og:image" content="https://thesis.tmfdesk.com/og-image.png?v=2" />
    <meta property="og:locale" content="zh_TW" />
    <link rel="icon" href="/favicon.ico" />
    <link rel="icon" type="image/png" sizes="32x32" href="/icon-32.png" />
    <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png" />
    <link rel="manifest" href="/site.webmanifest" />
    <meta name="theme-color" content="#122a4a" />
    <style>{_PRIVACY_STYLE}</style>
  </head>
  <body>
    <a class="skip-link" href="#main-content">跳至主要內容</a>
    <header>
      <p><a href="/">論文格式健檢</a></p>
      <nav aria-label="主要導覽">
        <a href="/">回首頁</a>
        <a href="/about">關於本站</a>
        <a href="/privacy">隱私權說明</a>
        <a href="/terms">服務條款</a>
        <a href="/schools/">論文資料庫</a>
      </nav>
    </header>
    <main id="main-content">
      {body}
    </main>
    <footer>
      <p>本站提供論文格式檢查說明，實際繳交仍以學校與系所規定為準。</p>
    </footer>
  </body>
</html>
"""


PRIVACY_HTML = _render_privacy()
