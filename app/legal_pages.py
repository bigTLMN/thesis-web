from __future__ import annotations

_PAGE_STYLE = """
body { margin: 0; font-family: "Noto Sans TC", "Microsoft JhengHei", sans-serif; color: #0a0a0a; background: #fff; line-height: 1.7; }
header, main, footer { max-width: 760px; margin: 0 auto; padding: 0 20px; }
header { padding-top: 28px; }
nav { display: flex; flex-wrap: wrap; gap: 12px; margin: 12px 0 24px; }
nav a, header p a { color: #0a0a0a; display: inline-flex; align-items: center; min-height: 44px; }
.skip-link { position: absolute; left: 12px; top: -48px; z-index: 40; display: inline-flex; align-items: center; min-height: 44px; padding: 8px 14px; background: #fff; color: #0a0a0a; border: 1px solid #e5e5e5; border-radius: 8px; text-decoration: none; }
.skip-link:focus, .skip-link:focus-visible { top: 12px; }
h1 { font-size: 32px; line-height: 1.25; }
h2 { font-size: 20px; margin-top: 28px; }
p, li { color: #3a3a3c; }
footer { padding: 32px 20px 48px; color: #5a5a5c; font-size: 14px; }
"""


def _render(title: str, body: str, path: str, description: str) -> str:
    canonical = f"https://thesis.tmfdesk.com{path}"
    full_title = f"{title}｜論文格式健檢"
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
    <style>{_PAGE_STYLE}</style>
  </head>
  <body>
    <a class="skip-link" href="#main-content">跳至主要內容</a>
    <header>
      <p><a href="/">論文格式健檢</a></p>
      <nav aria-label="頁尾導覽">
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


PRIVACY_HTML = _render(
    "隱私權說明",
    """
      <h1>隱私權說明</h1>
      <p>本頁說明「論文格式健檢」如何處理你上傳的檔案與使用紀錄。內容以目前系統實際做法為準，不會誇大保護程度。</p>
      <h2>我們會處理哪些資料</h2>
      <ul>
        <li>你上傳的 Word 論文檔，以及系統產生的檢查結果與修復後檔案。</li>
        <li>為了讓同一位使用者能找回自己的文件，系統會使用匿名工作階段 cookie。</li>
        <li>若你使用單段文字潤稿或口試練習，系統會處理你主動送出的段落或摘要文字。</li>
      </ul>
      <h2>資料保存多久</h2>
      <p>上傳檔案與相關檢查資料會在一段時間後自動清除，目前設定為 7 天。原檔不會被系統直接覆寫。</p>
      <p>上傳的檔案全程由系統自動檢查，不會人工查閱上傳檔案。</p>
      <h2>資料會不會公開</h2>
      <p>檢查結果預設只提供給持有該次工作階段的使用者。請不要把含有個資或未公開研究內容的檔案分享給他人。</p>
      <h2>Cookie</h2>
      <p>本站使用必要的匿名工作階段 cookie，用來辨識你上傳的文件。這不是用來刊登廣告的追蹤工具。</p>
      <h2>聯絡方式</h2>
      <p>若對資料處理有疑問，請透過本站公開頁面所提供的網站資訊與管理者聯繫。</p>
    """,
    "/privacy",
    "說明論文格式健檢如何處理上傳檔案、匿名工作階段與資料保存期限。",
)

TERMS_HTML = _render(
    "服務條款",
    """
      <h1>服務條款</h1>
      <p>使用本站即表示你了解以下說明。本站協助檢查碩博士論文的常見格式，但不能取代學校或系所的正式規定。</p>
      <h2>服務內容</h2>
      <ul>
        <li>你可以上傳 Word 檔，查看格式檢查結果。</li>
        <li>系統可能提供保守的自動修復建議；無法安全處理的項目會改列為需手動確認。</li>
        <li>各校規則是參考預設，請再對照自己系所的最新規定。</li>
      </ul>
      <h2>使用限制</h2>
      <ul>
        <li>請只上傳你有權使用的檔案。</li>
        <li>請勿利用本站干擾服務、嘗試未經授權的存取，或上傳惡意檔案。</li>
        <li>自動檢查可能漏判或誤判，繳交前仍需自行用 Word 核對。</li>
      </ul>
      <h2>責任範圍</h2>
      <p>本站依現況提供服務。因格式差異、學校規定更新或個人操作造成的繳交結果，需由使用者自行確認。</p>
      <h2>條款更新</h2>
      <p>本站可能更新本頁說明。更新後繼續使用，即表示你了解新的內容。</p>
    """,
    "/terms",
    "說明論文格式健檢的服務範圍、使用限制與責任範圍。",
)

ABOUT_HTML = _render(
    "關於本站",
    """
      <h1>關於本站</h1>
      <p>「論文格式健檢」協助研究生檢查 Word 論文的常見格式，例如邊界、字型、字級、行距、標題與圖表編號。</p>
      <h2>可以做什麼</h2>
      <ul>
        <li>上傳論文後查看問題清單，了解哪裡和所選規則不同。</li>
        <li>先用範例論文試玩，不必立刻上傳自己的檔案。</li>
        <li>查閱各校論文統計頁，作為文獻搜尋的起點。</li>
      </ul>
      <h2>不能取代什麼</h2>
      <p>本站不是學校審查系統，也不保證通過口試或格式審查。最後仍請依指導教授與系所規定修改。</p>
      <h2>資料來源</h2>
      <p>論文統計頁整理自國家圖書館公開書目資料，僅提供書目資訊，不提供論文全文。</p>
    """,
    "/about",
    "介紹論文格式健檢能協助檢查的 Word 論文格式項目，以及本站不能取代的事項。",
)
