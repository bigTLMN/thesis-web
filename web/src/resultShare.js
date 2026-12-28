// 健檢結果分享：純前端產生 PNG 與摘要文字。
// 隱私原則：只輸出非敏感摘要（所選規則名稱、健康分數、錯誤／警告數量、各類別狀態、網站網址），
// 不包含上傳檔名、Email、論文內文或任何問題原文。

export const SHARE_SITE_URL = "thesis.tmfdesk.com";
export const SHARE_IMAGE_WIDTH = 1200;
export const SHARE_IMAGE_HEIGHT = 630;

const FONT_STACK =
  '-apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", sans-serif';

function toCount(value) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}

function clip(text, limit) {
  const value = String(text || "").replace(/\s+/g, " ").trim();
  return value.length > limit ? `${value.slice(0, limit - 1)}…` : value;
}

export function categoryStatus(row) {
  const errors = toCount(row?.errors);
  const warns = toCount(row?.warns);
  const count = toCount(row?.count);
  if (errors > 0) return { tone: "error", text: `錯誤 ${errors}${warns ? ` · 警告 ${warns}` : ""}` };
  if (warns > 0) return { tone: "warn", text: `警告 ${warns}` };
  if (count > 0) return { tone: "info", text: `提醒 ${count}` };
  return { tone: "ok", text: "未發現問題" };
}

export function buildResultShareData({ healthScore, counts, profileLabel } = {}) {
  const source = healthScore || {};
  const countSource = source.counts || counts || {};
  const scoreRaw = Number(source.score);
  const score = Number.isFinite(scoreRaw) ? Math.max(0, Math.min(100, Math.round(scoreRaw))) : null;
  const categories = (Array.isArray(source.breakdown) ? source.breakdown : [])
    .filter((row) => row && (row.label || row.key))
    .slice(0, 6)
    .map((row) => ({
      label: clip(row.label || row.key, 12),
      ...categoryStatus(row),
    }));
  return {
    title: "論文格式健檢結果",
    profileLabel: clip(profileLabel, 40) || "未指定規則",
    score,
    grade: clip(source.grade, 4),
    statusLabel: clip(source.label, 20),
    total: toCount(countSource.total),
    error: toCount(countSource.error),
    warn: toCount(countSource.warn),
    info: toCount(countSource.info),
    categories,
    siteUrl: SHARE_SITE_URL,
  };
}

export function buildResultSummaryText(data) {
  const lines = [`【${data.title}】`, `檢查規則：${data.profileLabel}`];
  if (data.score != null) {
    const grade = [data.grade, data.statusLabel].filter(Boolean).join(" ");
    lines.push(`格式健康分數：${data.score} / 100${grade ? `（${grade}）` : ""}`);
  }
  lines.push(`共 ${data.total} 項 · 錯誤 ${data.error} · 警告 ${data.warn} · 提醒 ${data.info}`);
  if (data.categories.length) {
    lines.push(`各類別：${data.categories.map((c) => `${c.label} ${c.text}`).join("、")}`);
  }
  lines.push(`免費論文格式健檢：https://${data.siteUrl}/`);
  lines.push("※ 結果依所選參考規則自動比對，正式規定請以系所最新公告為準。");
  return lines.join("\n");
}

const TONE_COLORS = {
  error: "#b91c1c",
  warn: "#b45309",
  info: "#1d4e89",
  ok: "#15803d",
};

export function drawResultShareImage(canvas, data) {
  const width = SHARE_IMAGE_WIDTH;
  const height = SHARE_IMAGE_HEIGHT;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas unsupported");

  ctx.fillStyle = "#f7f8fb";
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = "#122a4a";
  ctx.fillRect(0, 0, width, 110);
  ctx.fillStyle = "#d4a84b";
  ctx.fillRect(0, 110, width, 8);

  ctx.textBaseline = "middle";
  ctx.fillStyle = "#ffffff";
  ctx.font = `700 46px ${FONT_STACK}`;
  ctx.fillText(data.title, 64, 58);

  ctx.fillStyle = "#1f2933";
  ctx.font = `600 32px ${FONT_STACK}`;
  ctx.fillText(`檢查規則：${data.profileLabel}`, 64, 170);

  const cx = 190;
  const cy = 350;
  const radius = 100;
  ctx.lineWidth = 18;
  ctx.strokeStyle = "#e3e8ef";
  ctx.beginPath();
  ctx.arc(cx, cy, radius, 0, Math.PI * 2);
  ctx.stroke();
  if (data.score != null) {
    ctx.strokeStyle = data.score >= 80 ? "#15803d" : data.score >= 60 ? "#b45309" : "#b91c1c";
    ctx.beginPath();
    ctx.arc(cx, cy, radius, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * data.score) / 100);
    ctx.stroke();
  }
  ctx.fillStyle = "#1d4e89";
  ctx.textAlign = "center";
  ctx.font = `700 72px ${FONT_STACK}`;
  ctx.fillText(data.score == null ? "—" : String(data.score), cx, cy - 4);
  ctx.fillStyle = "#5f6b7a";
  ctx.font = `500 24px ${FONT_STACK}`;
  ctx.fillText("/ 100", cx, cy + 48);
  ctx.textAlign = "left";

  const grade = [data.grade, data.statusLabel].filter(Boolean).join(" ");
  ctx.fillStyle = "#1f2933";
  ctx.font = `700 34px ${FONT_STACK}`;
  ctx.fillText(grade ? `格式健康分數 ${grade}` : "格式健康分數", 340, 225);
  ctx.font = `500 30px ${FONT_STACK}`;
  ctx.fillText(`共 ${data.total} 項`, 340, 280);
  ctx.fillStyle = "#b91c1c";
  ctx.fillText(`錯誤 ${data.error}`, 480, 280);
  ctx.fillStyle = "#b45309";
  ctx.fillText(`警告 ${data.warn}`, 620, 280);
  ctx.fillStyle = "#1d4e89";
  ctx.fillText(`提醒 ${data.info}`, 760, 280);

  const y = 335;
  ctx.font = `500 28px ${FONT_STACK}`;
  data.categories.forEach((cat, index) => {
    const col = index % 2;
    const row = Math.floor(index / 2);
    const x = 340 + col * 420;
    const yy = y + row * 50;
    ctx.fillStyle = "#1f2933";
    ctx.fillText(cat.label, x, yy);
    ctx.fillStyle = TONE_COLORS[cat.tone] || "#1f2933";
    ctx.fillText(cat.text, x + 110, yy);
  });

  ctx.fillStyle = "#122a4a";
  ctx.fillRect(0, height - 70, width, 70);
  ctx.fillStyle = "#ffffff";
  ctx.font = `600 28px ${FONT_STACK}`;
  ctx.fillText(`免費論文格式健檢 · ${data.siteUrl}`, 64, height - 34);
  ctx.textAlign = "right";
  ctx.font = `400 22px ${FONT_STACK}`;
  ctx.fillText("參考規則自動比對，請以系所最新規定為準", width - 48, height - 34);
  ctx.textAlign = "left";
  return canvas;
}

export function renderResultSharePngBlob(data) {
  const canvas = drawResultShareImage(document.createElement("canvas"), data);
  return new Promise((resolve, reject) => {
    if (typeof canvas.toBlob !== "function") {
      reject(new Error("toBlob unsupported"));
      return;
    }
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("png failed"))), "image/png");
  });
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export async function copyTextWithFallback(text) {
  try {
    if (
      navigator.clipboard &&
      typeof navigator.clipboard.writeText === "function" &&
      window.isSecureContext !== false
    ) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to legacy copy */
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "0";
    area.style.left = "0";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    area.setSelectionRange(0, text.length);
    const ok = document.execCommand("copy");
    area.remove();
    return Boolean(ok);
  } catch {
    return false;
  }
}
