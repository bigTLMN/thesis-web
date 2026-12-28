// 自家輕量事件追蹤（不使用 GA4）。只送白名單事件名稱、預設 id 與 QA 標記，不含個資或論文內容。
import { BUILTIN_PROFILE_IDS } from "./schoolPreset.js";

export const TRACKED_EVENTS = [
  "format_landing_cta_click",
  "preset_selected",
  "check_completed",
  "result_png_downloaded",
  "result_summary_copied",
];

const QA_STORAGE_KEY = "thesis_qa";

export function isQaTraffic() {
  try {
    if (navigator.webdriver) return true;
  } catch {
    /* ignore */
  }
  try {
    const params = new URLSearchParams(window.location.search);
    if (params.get("qa") === "1") {
      try {
        sessionStorage.setItem(QA_STORAGE_KEY, "1");
      } catch {
        /* ignore */
      }
      return true;
    }
  } catch {
    /* ignore */
  }
  try {
    if (sessionStorage.getItem(QA_STORAGE_KEY) === "1") return true;
  } catch {
    /* ignore */
  }
  return false;
}

export function presetForTracking(profileId, profiles) {
  const id = String(profileId || "");
  if (BUILTIN_PROFILE_IDS.includes(id)) return id;
  if (!id) return "";
  const known = (profiles || []).some((item) => item?.id === id);
  return known ? "custom" : "";
}

export function trackEvent(event, fields = {}) {
  if (!TRACKED_EVENTS.includes(event)) return;
  try {
    const payload = { event, is_qa: isQaTraffic() };
    if (fields.preset) payload.preset = String(fields.preset);
    if (fields.slug) payload.slug = String(fields.slug);
    const body = JSON.stringify(payload);
    if (typeof navigator.sendBeacon === "function") {
      const blob = new Blob([body], { type: "application/json" });
      if (navigator.sendBeacon("/api/events", blob)) return;
    }
    fetch("/api/events", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
      credentials: "same-origin",
    }).catch(() => {});
  } catch {
    /* tracking is best-effort */
  }
}
