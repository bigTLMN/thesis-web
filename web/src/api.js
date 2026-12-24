const CSRF_HEADER = "X-Thesis-CSRF";
let csrfToken = "";
let csrfLoad = null;

function mutatingMethod(method) {
  const normalized = String(method || "GET").toUpperCase();
  return !["GET", "HEAD", "OPTIONS"].includes(normalized);
}

async function loadCsrfToken() {
  if (csrfToken) return csrfToken;
  if (!csrfLoad) {
    csrfLoad = fetch("/api/auth/status", { credentials: "include" })
      .then((res) => res.json())
      .then((data) => {
        csrfToken = (data && data.csrf) || "";
        return csrfToken;
      })
      .catch(() => "")
      .finally(() => {
        csrfLoad = null;
      });
  }
  return csrfLoad;
}

export async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && !headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (mutatingMethod(options.method) && !headers.has(CSRF_HEADER)) {
    const token = await loadCsrfToken();
    if (token) headers.set(CSRF_HEADER, token);
  }
  const res = await fetch(path, {
    credentials: "include",
    ...options,
    headers,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const detail = data && data.detail;
    const message = typeof detail === "string"
      ? detail
      : (detail && detail.message) || `HTTP ${res.status}`;
    const err = new Error(message);
    err.status = res.status;
    err.code = (data && data.code) || (detail && detail.code) || null;
    err.plans = (data && data.plans) || (detail && detail.plans) || null;
    throw err;
  }
  return data;
}

export function paymentRequiredMessage(err) {
  const fallback = "修復檔尚未解鎖。免費健檢可查看問題清單；一鍵修復與下載請選擇 NT$149 單次修復或 NT$399 論文季方案。";
  if (!err) return fallback;
  if (err.status === 402) return err.message || fallback;
  return err.message || "下載失敗";
}

export async function download(path, filename) {
  const res = await fetch(path, { credentials: "include" });
  if (res.status === 402) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    const detail = data && data.detail;
    const err = new Error(
      typeof detail === "string" && detail
        ? `${detail}。請選擇 NT$149 單次修復或 NT$399 論文季方案後再下載。`
        : "修復檔尚未解鎖。請選擇 NT$149 單次修復或 NT$399 論文季方案後再下載。",
    );
    err.status = 402;
    err.code = (data && data.code) || "payment_required";
    err.plans = (data && data.plans) || null;
    throw err;
  }
  if (!res.ok) throw new Error("下載失敗");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
