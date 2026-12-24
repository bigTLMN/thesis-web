# thesis-web — AI-assisted thesis formatting, health scoring & diff review

**Live site:** https://thesis.tmfdesk.com

[English](#english) · [繁體中文](#繁體中文)

---

## English

**thesis-web** is a self-hosted web app that checks a graduate thesis (`.docx`) against a department's formatting rules, gives it a **health score (0–100)**, conservatively fixes selected problems, and lets the author review AI rewrites as a **before/after diff** before anything is written back. The original upload is never overwritten.

### Features

- **Format inspection** — parses the Word OOXML package directly (`python-docx` + `lxml`) and checks page setup, fonts, body text, headings, sections, captions and punctuation against a JSON rule profile.
- **Rule profiles** — built-in profiles for a Taiwan thesis default plus NTU, NTHU, NYCU, NCKU and NCCU (`profiles/*.json`); each anonymous session can also save its own custom profiles.
- **Health score** — findings are weighted into a 0–100 score with a grade, shown as a score ring in the UI, and recomputed after fixes (with the score delta).
- **Conservative one-click fix** — applies only the checked fixes and produces a new `_fixed.docx`, followed by a re-inspection.
- **AI academic polishing** — rewrites a single selected paragraph through the Cursor CLI (`cursor-agent --mode ask`) inside a bubblewrap sandbox, with per-session, per-IP and global daily quotas. Suggestions are stored server-side.
- **Diff review** — the frontend computes a token-level diff (`web/src/diff.js`) between the original paragraph and the AI suggestion so the author can review changes before applying them to a new file.
- **Oral-defense Q&A** — generates practice oral-defense questions from the thesis (`/api/oral/generate`; offline engine by default, optional external LLM via environment variables).
- **Payments / unlock** — optional paid unlock of fixes with ECPay (綠界) and NewebPay (藍新) integrations, signature verification on callbacks, and a mock provider for local testing only.
- **Privacy & safety** — anonymous HttpOnly session cookie, OOXML safety checks on upload (e.g. zip-bomb / XXE / path traversal defenses), upload size, rate and quota limits, and automatic cleanup of files older than 7 days.

### Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, Uvicorn, SQLite, single background worker thread |
| Documents | python-docx, lxml (direct OOXML manipulation) |
| Frontend | React 18, Vite |
| AI | Cursor CLI (`cursor-agent`) in read-only ask mode, isolated with bubblewrap |
| Auth (optional) | argon2-cffi PIN hashing; disabled by default (`AUTH_REQUIRED=false`) |
| Payments | ECPay, NewebPay, mock (local/testing) |
| Deployment | systemd service + cleanup timer, bound to `127.0.0.1:8798` behind a reverse proxy |

### Architecture

```
Browser (React + Vite SPA, web/dist)
        │  HTTPS via reverse proxy
        ▼
FastAPI app (app/main.py) ── anonymous session (app/anon.py), upload limits (app/limits.py)
        │
        ├── background worker (app/worker.py, single-threaded queue)
        │     └── engine/  safety → inspect (health score) → fix → apply_ai → outline / punctuation
        ├── AI polishing (app/ai.py, app/ai_jobs.py) ── bubblewrap ── cursor-agent
        ├── billing (app/payments/) ── ECPay / NewebPay / mock, SQLite order store
        └── SQLite + uploads in data/  (not committed; cleaned after 7 days)
```

### Main endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/healthz` | Health check |
| GET | `/api/session` | Create or resume the anonymous session |
| GET/POST | `/api/profiles` | Built-in + current session's custom rule profiles |
| GET/POST | `/api/jobs` | Recent jobs of this session / upload a `.docx` and inspect it |
| POST | `/api/jobs/demo` | Create a demo job |
| GET | `/api/jobs/{id}` | Status, outline, preview, findings, health score |
| POST | `/api/jobs/{id}/inspect` | Re-run inspection |
| POST | `/api/jobs/{id}/fix` | Apply selected fixes and re-inspect |
| POST | `/api/jobs/{id}/unlock-fix` | Unlock fixes for a job |
| GET | `/api/jobs/{id}/download/{orig\|fixed\|report}` | Download original, fixed file or report |
| DELETE | `/api/jobs/{id}` | Delete a job (owner session only) |
| GET | `/api/ai/status` | AI availability, model, remaining daily quota |
| GET | `/api/jobs/{id}/paragraphs` | Paragraph list of the current source file |
| POST | `/api/jobs/{id}/rewrite` | AI polish for one paragraph |
| POST | `/api/jobs/{id}/apply-ai` | Apply a stored AI suggestion into a new fixed file |
| POST | `/api/oral/generate` | Generate oral-defense practice questions |
| GET/POST | `/api/billing/*` | Plans, orders, entitlement, provider callbacks and returns |

### Local development

```bash
git clone https://github.com/bigTLMN/thesis-web.git
cd thesis-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd web && npm install && npm run build && cd ..

# Local run (mock payments are only for local use/testing)
PAYMENT_PROVIDER=mock THESIS_COOKIE_SECURE=0 .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8798

# Tests
.venv/bin/pytest -q
```

Frontend dev server: `cd web && npm run dev`. AI polishing needs `cursor-agent` on the host; set `THESIS_AI_ENABLED=false` to disable it (rewrite then returns 503). Payment credentials are read only from environment variables (`ECPAY_*`, `NEWEBPAY_*`); never commit them.

### Limitations

- Word fields (TOC/PAGE/SEQ) are not evaluated; open the download in Word and press Ctrl+A, F9.
- Complex tables, equations, images and text boxes are kept as-is.
- AI polishing only rewrites plain-text paragraphs; paragraphs containing fields, footnotes, equations, tracked changes, images, hyperlinks or content controls can get a suggestion but it cannot be written back.

---

## 繁體中文

**thesis-web** 是自架的論文格式工具：上傳既有的碩博士論文 `.docx`，依系所規則 JSON 做格式健檢，產生 **0–100 健康分數**，可保守地一鍵修復勾選項目，並在套用 AI 學術潤稿前以 **修改前後 diff** 審查建議。原檔永不覆寫。線上版本：https://thesis.tmfdesk.com

### 功能

- **格式健檢**：直接解析 Word OOXML（`python-docx` + `lxml`），檢查版面、字型、內文、標題、分節、圖表標題與標點。
- **規則 profile**：內建台灣碩論預設與台大、清大、陽明交大、成大、政大（`profiles/*.json`），匿名 session 也可儲存自訂規則。
- **健康分數**：將 findings 加權成 0–100 分與等級，修復後重新計算並顯示分數變化。
- **保守一鍵修復**：只套用勾選項目，產生新的 `_fixed.docx` 並複檢。
- **AI 學術潤稿**：針對單一段落，以 Cursor CLI（`cursor-agent --mode ask`）在 bubblewrap 隔離中執行，並有 session／IP／全站每日上限。
- **Diff 審查**：前端（`web/src/diff.js`）計算原文與 AI 建議的逐詞差異，確認後才寫入新檔。
- **口試問答**：依論文產生口試練習問題（`/api/oral/generate`）。
- **付費解鎖**：可選的綠界（ECPay）、藍新（NewebPay）金流，callback 驗簽；`mock` 僅供本機或測試。
- **隱私與安全**：匿名 HttpOnly session cookie、上傳 OOXML 安全檢查、上傳大小／頻率／總量限制、自動清除 7 天前的檔案。

### 技術

Python、FastAPI、Uvicorn、SQLite、單工背景佇列；React 18 + Vite 前端；Cursor CLI + bubblewrap；argon2-cffi（登入門檻預設停用）；systemd 部署，只綁 `127.0.0.1:8798`。

### 目錄

- `app/` FastAPI 與驗證
- `app/engine/` OOXML 安全檢查、健檢（健康分數）、修復、AI 套用
- `app/payments/` 金流 provider 與訂單儲存
- `profiles/` 內建規則 JSON
- `web/` React + Vite 前端，建置輸出 `web/dist/`
- `data/` SQLite、上傳檔（不進 git）
- `deploy/` systemd 單元
- `scripts/cleanup.py` 清除 7 天前檔案與過期匿名 session

### 本機開發

```bash
git clone https://github.com/bigTLMN/thesis-web.git
cd thesis-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cd web && npm install && npm run build && cd ..
PAYMENT_PROVIDER=mock THESIS_COOKIE_SECURE=0 .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8798
curl -sS http://127.0.0.1:8798/healthz
```

### 部署

```bash
ss -ltnp | grep 8798
```

系統服務（需要寫入 `/etc/systemd/system` 的權限；`deploy/thesis-web.service` 以 `/opt/thesis-web` 與使用者 `thesis` 為範本，請依實際環境調整）：

```bash
sudo cp deploy/thesis-web.service /etc/systemd/system/
sudo cp deploy/thesis-web-cleanup.service /etc/systemd/system/
sudo cp deploy/thesis-web-cleanup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now thesis-web.service thesis-web-cleanup.timer
```

若只能用 user systemd（且 linger 已開；user 單元以 `%h/thesis-web` 為路徑）：

```bash
bash deploy/install-user.sh
loginctl show-user "$USER" -p Linger
```

預設 `AUTH_REQUIRED=false`。邀請碼／PIN 程式碼仍保留，但不會擋住基本功能。若要重新啟用登入門檻，設定 `AUTH_REQUIRED=true`。

### 金流

`PAYMENT_PROVIDER` 必須明確設定，系統不會在未設定時默默啟用模擬付款。

| 變數 | 說明 |
|---|---|
| `PAYMENT_PROVIDER` | 必填。可用值：`mock`（僅本機或測試）、`ecpay`（綠界）、`newebpay`（藍新）。未設定或設成其他值時，建立訂單與模擬付款回 503，並提示需設定 `PAYMENT_PROVIDER`。 |
| `ECPAY_MERCHANT_ID` / `ECPAY_HASH_KEY` / `ECPAY_HASH_IV` | `PAYMENT_PROVIDER=ecpay` 時必填 |
| `THESIS_PUBLIC_ORIGIN` | 站台公開網址，用來組預設 callback 與瀏覽器返回網址。未設定時預設 `https://thesis.tmfdesk.com`。 |
| `ECPAY_RETURN_URL` | 綠界付款結果伺服器通知網址。未設定時預設 `https://thesis.tmfdesk.com/api/billing/callback/ecpay`，結帳請求不會送出空的 ReturnURL。 |
| `ECPAY_ORDER_RESULT_URL` | 綠界付款完成後瀏覽器導回網址。未設定時預設 `https://thesis.tmfdesk.com/api/billing/return/ecpay`。此路由接受跨站 POST／GET，不在此解鎖，並以 303 轉回首頁。 |
| `ECPAY_CLIENT_BACK_URL` | 綠界付款頁「返回商店」網址。未設定時預設站台首頁 `https://thesis.tmfdesk.com/`。 |
| `NEWEBPAY_MERCHANT_ID` / `NEWEBPAY_HASH_KEY` / `NEWEBPAY_HASH_IV` | `PAYMENT_PROVIDER=newebpay` 時必填 |
| `NEWEBPAY_NOTIFY_URL` | `PAYMENT_PROVIDER=newebpay` 時必填。藍新背景通知網址。缺少時建立訂單與 callback 回 503，錯誤內容只列出缺少的設定名稱。 |
| `NEWEBPAY_RETURN_URL` | 藍新付款完成後瀏覽器導回網址。未設定時預設 `https://thesis.tmfdesk.com/api/billing/return/newebpay`，不會改用 NotifyURL。此路由接受跨站 POST／GET，不在此解鎖，並以 303 轉回首頁。 |

模擬付款端點 `POST /api/billing/mock/pay/{order_id}` 只在 `PAYMENT_PROVIDER=mock` 時可用，且只允許訂單本身的 provider 為 `mock`。正式環境請使用綠界或藍新，並設定對應金鑰與回呼網址。金流 callback 會核對訂單建立時的 provider，不符則拒絕且不解鎖。公開 callback 會限制請求大小（64KB）與欄位數量，超過則回 413。

### API

不需登入。瀏覽器會拿到匿名 `thesis_anon` cookie（HttpOnly、Secure、SameSite=Lax）。「最近的工作」與自訂 profile 只回傳目前匿名 session 的資料。知道工作 ID 即可開啟該工作（分享連結）。不存在的 ID 回 404。沒有全域列出所有工作或所有自訂 profile 的端點。

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/healthz` | 健康檢查 |
| GET | `/api/session` | 建立或延續匿名 session |
| GET/POST | `/api/profiles` | 內建 + 目前 session 的自訂規則 |
| GET/PUT | `/api/profiles/{id}` | 讀取；只能改自己的自訂規則。內建唯讀 |
| GET/POST | `/api/jobs` | 目前 session 的最近工作／上傳並健檢 |
| POST | `/api/jobs/demo` | 建立示範工作 |
| GET | `/api/jobs/{id}` | 狀態、大綱、預覽、findings、健康分數 |
| POST | `/api/jobs/{id}/inspect` | 重新健檢 |
| POST | `/api/jobs/{id}/fix` | 依勾選項目修復並複檢 |
| POST | `/api/jobs/{id}/unlock-fix` | 解鎖工作的修復 |
| GET | `/api/jobs/{id}/download/{orig\|fixed\|report}` | 下載 |
| DELETE | `/api/jobs/{id}` | 刪除（限建立該工作的 session） |
| GET | `/api/ai/status` | AI 是否啟用、模型名稱、當日剩餘次數、段落字數上限 |
| GET | `/api/jobs/{id}/paragraphs` | 目前來源檔的段落清單（限擁有者） |
| POST | `/api/jobs/{id}/rewrite` | 對單一段落做 AI 潤稿（限擁有者） |
| POST | `/api/jobs/{id}/apply-ai` | 套用伺服器保存的潤稿建議並產生新的修復檔 |
| POST | `/api/oral/generate` | 產生口試練習問題 |
| GET | `/api/billing/plans` | 方案列表 |
| POST/GET | `/api/billing/orders` | 建立訂單／查詢目前 session 的訂單 |
| GET | `/api/billing/entitlement` | 查詢解鎖權益 |
| POST | `/api/billing/callback/ecpay` | 綠界伺服器付款通知，驗簽通過才解鎖 |
| POST | `/api/billing/callback/newebpay` | 藍新伺服器付款通知，驗簽通過才解鎖 |
| GET/POST | `/api/billing/return/ecpay` | 綠界付款後瀏覽器返回，303 轉回首頁，不解鎖 |
| GET/POST | `/api/billing/return/newebpay` | 藍新付款後瀏覽器返回，303 轉回首頁，不解鎖 |

上傳上限 25MB。處理為單工背景佇列。上傳端點每 IP 每分鐘 10 次；uploads 總量超過上限會拒絕新上傳。若請求來自本機反向代理，速率限制會讀取 `CF-Connecting-IP`。

保留但預設停用：`POST /api/auth/login`、`POST /api/auth/logout`、`GET /api/auth/status`、`GET /api/me`。

### AI 潤稿

只傳送使用者選取的單一段落。Cursor CLI 以 `--mode ask` 唯讀呼叫，並包在 bubblewrap 隔離中執行。若 `/usr/bin/bwrap` 無法啟動則拒絕呼叫並回 503。預設模型 `grok-4.7-medium`，模型錯誤時改試 `auto`。工作目錄僅使用專用 `ai_sandbox`，每次呼叫建立獨立子目錄。

| 變數 | 預設 | 說明 |
|---|---|---|
| `THESIS_AI_ENABLED` | `true` | 設為 false 時 rewrite 回 503 |
| `THESIS_AI_MODEL` | `grok-4.7-medium` | 主模型 |
| `THESIS_AI_FALLBACK_MODEL` | `auto` | 主模型無效時重試一次 |
| `THESIS_AI_BIN` | `~/.local/bin/cursor-agent` | CLI 路徑 |
| `THESIS_AI_TIMEOUT` | `90` | 單次呼叫秒數 |
| `THESIS_AI_QUOTA_SESSION` | `20` | 每個匿名 session 每日上限 |
| `THESIS_AI_QUOTA_IP` | `20` | 每個 IP 每日上限 |
| `THESIS_AI_QUOTA_GLOBAL` | `60` | 全站每日上限 |

段落編號與預覽／大綱相同：`word/document.xml` 的 `w:body` 底下、依文件順序排列的頂層 `w:p`，從 0 起算。

### 限制

- 不解譯、不重算 Word 功能變數（TOC/PAGE/SEQ）。下載後請在 Word 開啟並按 Ctrl+A、F9。
- 分節頁碼只在已有多節且頁首頁尾存在時保守寫入，否則只標記。
- 複雜表格、方程式、圖片、文字方塊原樣保留。
- 手打圖表編號與引用只列出不吻合，不自動重編。
- 伺服器未安裝標楷體時仍會寫入字型名稱；實際顯示取決於開啟檔案的電腦。
- 無 LibreOffice 預覽／PDF。
- AI 潤稿只改寫純文字段落；含功能變數、註腳、方程式、追蹤修訂、文字方塊、圖片、超連結或內容控制項的段落可取得建議，但不能寫回 Word。
- Cookie 設 `Secure`；請經 HTTPS 反向代理使用。本機 `127.0.0.1` 多數瀏覽器仍視為安全來源。

### 測試

```bash
.venv/bin/pytest -q
```
