import { useEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { api, download, paymentRequiredMessage } from "./api.js";
import { computeInlineDiff } from "./diff.js";
import {
  categoryLabel,
  displayParagraphNumber,
  howToFix,
  locationLabel,
  severityLabel,
  studentMessage,
} from "./findingDisplay.js";
import LandingSections from "./landing/LandingSections.jsx";
import { FILE_PRIVACY_SUMMARY, FILE_RETENTION_NOTE } from "./landing/landingData.js";
import NdltdSearchPanel from "./NdltdSearchPanel.jsx";
import OralPanel from "./OralPanel.jsx";
import OrdersPanel from "./OrdersPanel.jsx";
import PricingInquiryForm from "./PricingInquiryForm.jsx";
import ResultSharePanel from "./ResultSharePanel.jsx";
import UnlockPanel from "./UnlockPanel.jsx";
import { readPresetQuery, readSchoolQuery, resolvePresetQuery, resolveSchoolPreset } from "./schoolPreset.js";
import { presetForTracking, trackEvent } from "./tracking.js";

const STATUS_LABEL = {
  queued: "排隊中",
  inspecting: "健檢中",
  ready: "健檢完成",
  fixing: "修復中",
  fixed: "已修復並複檢",
  error: "發生錯誤",
};

const AI_MODES = [
  { id: "academic", label: "學術語氣" },
  { id: "concise", label: "精簡俐落" },
  { id: "grammar", label: "修正文法" },
  { id: "abstract_en", label: "摘要中翻英" },
  { id: "critique", label: "文獻評析" },
];

const QUICK_REFINES = [
  { id: "shorter", label: "更精簡", instruction: "請更精簡，刪去冗詞，保留原意與必要學術用語。" },
  { id: "formal", label: "更正式", instruction: "請改為更正式的學術語氣，保持原意與專有名詞不變。" },
  { id: "rephrase", label: "換個寫法", instruction: "請換一種寫法，保留完全相同的意思與專有名詞。" },
];

const FINDING_FILTERS = [
  { id: "all", label: "全部" },
  { id: "error", label: "錯誤" },
  { id: "warn", label: "警告" },
  { id: "autofix", label: "可自動修復" },
];

function IconCheck() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="7" stroke="currentColor" strokeWidth="1.4" />
      <path d="M4.8 8.1 7 10.2 11.2 5.8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconShield() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path d="M8 1.8 13.2 3.6v4.3c0 3.1-2.1 5.3-5.2 6.3-3.1-1-5.2-3.2-5.2-6.3V3.6L8 1.8Z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
      <path d="M5.7 8.1 7.3 9.6 10.4 6.4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconUploadDoc() {
  return (
    <svg width="28" height="28" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7.2 3.8h6.1L17.8 8.2v11.2c0 .7-.5 1.2-1.2 1.2H7.2c-.7 0-1.2-.5-1.2-1.2V5c0-.7.5-1.2 1.2-1.2Z" stroke="currentColor" strokeWidth="1.6" />
      <path d="M13.2 3.9V8h4.3" stroke="currentColor" strokeWidth="1.6" />
      <path d="M12 16.4V10.8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <path d="m9.5 13.1 2.5-2.5 2.5 2.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconPlay() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
      <path d="M5.2 3.4v9.2L12.8 8 5.2 3.4Z" />
    </svg>
  );
}

function IconInfo() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="6.2" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 7.2v4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="8" cy="5.1" r="0.8" fill="currentColor" />
    </svg>
  );
}

function IconMenu() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden="true">
      <path d="M3 5h12M3 9h12M3 13h12" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function IconDocSearch() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7 3.8h6.2L17.4 8v8.2" stroke="currentColor" strokeWidth="1.6" />
      <path d="M13.1 3.9V8h4.1" stroke="currentColor" strokeWidth="1.6" />
      <path d="M7 3.8c-.7 0-1.2.5-1.2 1.2v14c0 .7.5 1.2 1.2 1.2h5.2" stroke="currentColor" strokeWidth="1.6" />
      <circle cx="15.4" cy="16.2" r="2.6" stroke="currentColor" strokeWidth="1.6" />
      <path d="m17.3 18.1 2.1 2.1" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function IconPencil() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M4.8 19.2 8 18.4 18.4 8a1.7 1.7 0 0 0 0-2.4l-.9-.9a1.7 1.7 0 0 0-2.4 0L4.8 15.1v4.1Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="m13.8 6.1 3.1 3.1" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

function IconDocShield() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7 3.8h6.1L17.6 8.2V12" stroke="currentColor" strokeWidth="1.6" />
      <path d="M13.1 3.9V8h4.2" stroke="currentColor" strokeWidth="1.6" />
      <path d="M7 3.8c-.7 0-1.2.5-1.2 1.2v14c0 .7.5 1.2 1.2 1.2h4.4" stroke="currentColor" strokeWidth="1.6" />
      <path d="M16.4 13.2 20 14.4v2.6c0 1.9-1.4 3.3-3.6 4-2.2-.7-3.6-2.1-3.6-4v-2.6l3.6-1.2Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
    </svg>
  );
}

function IconOral() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M5 6.5h14c.8 0 1.5.7 1.5 1.5v7c0 .8-.7 1.5-1.5 1.5H10l-4 3v-3H5c-.8 0-1.5-.7-1.5-1.5V8c0-.8.7-1.5 1.5-1.5Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M8.5 11h7M8.5 14h4.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

const NAV_LINKS = [
  { href: "/", label: "開始健檢" },
  { href: "/guide", label: "使用說明" },
  { href: "/pricing", label: "價格與訂單" },
  { href: "/oral", label: "口試練習" },
  { href: "/schools/", label: "論文資料庫" },
  { href: "/topics/", label: "論文主題" },
  { href: "/about", label: "關於本站" },
];

function currentPage() {
  const path = (window.location.pathname || "/").replace(/\/+$/, "") || "/";
  if (path === "/guide") return "guide";
  if (path === "/pricing") return "pricing";
  if (path === "/oral") return "oral";
  return "home";
}

const MOBILE_PANES = [
  { id: "body", label: "內文" },
  { id: "inspect", label: "體檢與統計" },
  { id: "outline", label: "大綱" },
];

const HEALTH_CATEGORY_MAP = {
  page: "page",
  fonts: "font",
  font: "font",
  headings: "heading",
  heading: "heading",
  body: "paragraph",
  punct: "paragraph",
  paragraph: "paragraph",
};

const RING_RADIUS = 34;
const RING_CIRC = 2 * Math.PI * RING_RADIUS;
const PENDING_ORDER_STORAGE_KEY = "thesis_monetization_pending_order_id";
const LAST_JOB_STORAGE_KEY = "thesis_last_job_id";
const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

function readLastJobId() {
  try {
    return sessionStorage.getItem(LAST_JOB_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

function writeLastJobId(jobId) {
  try {
    if (jobId) sessionStorage.setItem(LAST_JOB_STORAGE_KEY, jobId);
    else sessionStorage.removeItem(LAST_JOB_STORAGE_KEY);
  } catch {
    /* ignore private mode or quota errors */
  }
}

function clearUploadHash() {
  try {
    if ((window.location.hash || "").replace(/^#/, "") !== "upload") return;
    window.history.replaceState(
      window.history.state,
      "",
      `${window.location.pathname}${window.location.search}`,
    );
  } catch {
    /* ignore history errors */
  }
}

function readStoredOrderId() {
  try {
    return localStorage.getItem(PENDING_ORDER_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

function writeStoredOrderId(orderId) {
  try {
    if (orderId) localStorage.setItem(PENDING_ORDER_STORAGE_KEY, orderId);
    else localStorage.removeItem(PENDING_ORDER_STORAGE_KEY);
  } catch {
    /* ignore private mode or quota errors */
  }
}

function healthBucket(category) {
  return HEALTH_CATEGORY_MAP[category] || "other";
}

function submitPaymentCheckout(checkout) {
  if (!checkout || !checkout.action || !checkout.fields || typeof checkout.fields !== "object") {
    return false;
  }
  const form = document.createElement("form");
  form.method = String(checkout.method || "POST").toUpperCase();
  form.action = checkout.action;
  form.acceptCharset = "UTF-8";
  form.style.display = "none";
  Object.entries(checkout.fields).forEach(([name, value]) => {
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = name;
    input.value = value == null ? "" : String(value);
    form.appendChild(input);
  });
  document.body.appendChild(form);
  form.submit();
  return true;
}

function isReferencePreset(profile) {
  if (!profile?.builtin) return false;
  if (profile.id === "tw-thesis-default") return false;
  return true;
}

function profileOptionLabel(profile) {
  if (!profile) return "";
  if (!profile.builtin) return profile.name;
  if (isReferencePreset(profile)) {
    return String(profile.name || "").includes("參考預設") ? profile.name : `${profile.name}（參考預設）`;
  }
  return `${profile.name}（內建）`;
}

function friendlyAiError(err) {
  const status = err.status;
  const detail = err.message || "";
  if (status === 429) return detail || "今日次數已用完或 AI 潤稿忙碌中，請稍後再試";
  if (status === 503) return detail || "AI 學術潤稿目前暫停服務";
  if (status === 400) return detail || "無法處理此段落，請確認內容後再試";
  if (status === 409) return detail || "文件已更新，請重新執行 AI 潤稿後再套用";
  if (status === 504) return detail || "AI 潤稿逾時，請稍後再試";
  return detail || "AI 潤稿失敗，請稍後再試";
}

function isDocx(file) {
  if (!file) return false;
  const name = (file.name || "").toLowerCase();
  return name.endsWith(".docx") || file.type === "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
}

function paragraphWritable(para) {
  if (!para) return false;
  if (typeof para.writable === "boolean") return para.writable;
  return Boolean(para.can_apply);
}

function clipSnippet(text, limit = 36) {
  const compact = String(text || "").replace(/\s+/g, " ").trim();
  if (compact.length <= limit) return compact;
  return `${compact.slice(0, limit)}…`;
}

function InlineDiffView({ original, revised }) {
  const parts = useMemo(
    () => computeInlineDiff(original, revised),
    [original, revised]
  );
  return (
    <div className="ai-inline-diff" aria-label="行內差異">
      {parts.map((part, index) => (
        <span
          key={`${part.type}-${index}`}
          className={part.type === "del" ? "diff-del" : part.type === "ins" ? "diff-ins" : "diff-eq"}
        >
          {part.text}
        </span>
      ))}
    </div>
  );
}

export default function App() {
  const [boot, setBoot] = useState(true);
  const [profiles, setProfiles] = useState([]);
  const [profileId, setProfileId] = useState("tw-thesis-default");
  const [job, setJob] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [activePara, setActivePara] = useState(null);
  const [selected, setSelected] = useState({});
  const [editRules, setEditRules] = useState(null);
  const [profileName, setProfileName] = useState("我的系所規則");
  const [paragraphs, setParagraphs] = useState([]);
  const [paragraphsJobId, setParagraphsJobId] = useState(null);
  const [aiStatus, setAiStatus] = useState(null);
  const [aiPanel, setAiPanel] = useState(null);
  const [aiMode, setAiMode] = useState("academic");
  const [aiCustom, setAiCustom] = useState("");
  const [aiBusyJobId, setAiBusyJobId] = useState(null);
  const aiBusy = Boolean(aiBusyJobId && job?.id === aiBusyJobId);
  const [aiElapsed, setAiElapsed] = useState(0);
  const [aiResult, setAiResult] = useState(null);
  const [collected, setCollected] = useState([]);
  const [aiNotice, setAiNotice] = useState("");
  const [diffMode, setDiffMode] = useState("inline");
  const [queueOpen, setQueueOpen] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [activeFindingId, setActiveFindingId] = useState(null);
  const [findingFilter, setFindingFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState(null);
  const [customSelect, setCustomSelect] = useState(false);
  const [openGuides, setOpenGuides] = useState({});
  const [rightTab, setRightTab] = useState("findings");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchIndex, setSearchIndex] = useState(0);
  const [mobilePane, setMobilePane] = useState("inspect");
  const [entitlement, setEntitlement] = useState(null);
  const [billingProvider, setBillingProvider] = useState("");
  const [paymentsEnabled, setPaymentsEnabled] = useState(false);
  const [paymentsMessage, setPaymentsMessage] = useState("目前尚未開放付款");
  const [schoolHint, setSchoolHint] = useState("");
  const urlProfileAppliedRef = useRef(false);
  const [navOpen, setNavOpen] = useState(false);
  const [page] = useState(() => currentPage());
  const [openTech, setOpenTech] = useState({});
  const [pendingOrder, setPendingOrder] = useState(null);
  const [orders, setOrders] = useState([]);
  const [payBusy, setPayBusy] = useState(false);
  const [unlockEpoch, setUnlockEpoch] = useState(0);
  const fileInputRef = useRef(null);
  const errorBannerRef = useRef(null);
  const completedTrackedRef = useRef(new Set());
  const jobIdRef = useRef(null);
  const jobOpenSeqRef = useRef(0);
  const deletedJobIdsRef = useRef(new Set());
  const searchInputRef = useRef(null);
  const actionLockRef = useRef(false);
  const inspectLockRef = useRef(null);
  const profileDraftRef = useRef({ jobId: null, profileId: null });

  useEffect(() => {
    api("/api/session")
      .then(async () => {
        const profileListPromise = refreshProfiles().catch((e) => {
          setError(e.message);
          return [];
        });
        await Promise.allSettled([
          profileListPromise,
          refreshJobs().catch((e) => setError(e.message)),
          refreshAiStatus(),
          refreshBilling(),
          restoreBillingOrders(),
        ]);
        const profileList = await profileListPromise;
        try {
          await applySchoolQuery(profileList || []);
        } catch {
          /* school preset is best-effort; keep the default profile */
        }
        const lastJobId = readLastJobId();
        const skipRestoreForUpload =
          currentPage() === "home" && window.location.hash.replace(/^#/, "") === "upload";
        if (lastJobId && currentPage() === "home" && !skipRestoreForUpload) {
          try {
            await openJob(lastJobId);
          } catch {
            writeLastJobId("");
          }
        }
      })
      .catch((e) => setError(e.message))
      .finally(() => setBoot(false));
  }, []);

  useEffect(() => {
    if (!boot) {
      window.TMFMember?.refresh?.();
    }
  }, [boot]);

  useEffect(() => {
    if (boot) return undefined;
    const hash = (window.location.hash || "").replace(/^#/, "");
    if (!hash) return undefined;
    const timer = window.setTimeout(() => {
      document.getElementById(hash)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [boot]);

  useEffect(() => {
    if (!job || !job.id || (job.status !== "ready" && job.status !== "fixed")) return;
    if (completedTrackedRef.current.has(job.id)) return;
    completedTrackedRef.current.add(job.id);
    trackEvent("check_completed", { preset: presetForTracking(job.profile_id || profileId, profiles) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.id, job?.status]);

  useEffect(() => {
    if (!job || !["queued", "inspecting", "fixing"].includes(job.status)) return undefined;
    const polledId = job.id;
    const snapshot = job;
    let cancelled = false;
    let timer = 0;
    let attempt = 0;
    const controller = new AbortController();
    const maxAttempts = 8;

    function isPermanentLookupError(err) {
      const status = err && err.status;
      return status === 401 || status === 403 || status === 404 || status === 410;
    }

    function schedule(delay) {
      timer = window.setTimeout(poll, delay);
    }

    async function poll() {
      if (cancelled || jobIdRef.current !== polledId) return;
      try {
        const next = await api(`/api/jobs/${polledId}`, { signal: controller.signal });
        if (cancelled || jobIdRef.current !== polledId) return;
        attempt = 0;
        setPollError("");
        commitJob(next);
        if (!["queued", "inspecting", "fixing"].includes(next.status)) {
          refreshJobs();
          const sel = {};
          (next.findings || []).forEach((f) => {
            if (f.autofixable) sel[f.id] = true;
          });
          setSelected(sel);
          loadParagraphs(next.id);
          refreshEntitlement(next.id);
        }
      } catch (e) {
        if (cancelled || controller.signal.aborted || (e && e.name === "AbortError")) return;
        if (jobIdRef.current !== polledId) return;
        if (isPermanentLookupError(e)) {
          setPollError("");
          setError(e.message || "找不到這份文件，請從「我的文件」重新選擇。");
          commitJob({ ...snapshot, id: polledId, status: "error" });
          writeLastJobId("");
          refreshJobs();
          return;
        }
        attempt += 1;
        setPollError(e.message);
        if (attempt >= maxAttempts) {
          commitJob({ ...snapshot, id: polledId, status: "error" });
          return;
        }
        const backoff = Math.min(700 * 2 ** (attempt - 1), 8000);
        schedule(backoff);
      }
    }

    schedule(700);
    return () => {
      cancelled = true;
      controller.abort();
      if (timer) window.clearTimeout(timer);
    };
  }, [job]);

  useEffect(() => {
    if (!aiBusy) return undefined;
    const started = Date.now();
    setAiElapsed(0);
    const t = setInterval(() => setAiElapsed(Math.floor((Date.now() - started) / 1000)), 500);
    return () => clearInterval(t);
  }, [aiBusy]);

  useEffect(() => {
    function onKey(ev) {
      const target = ev.target;
      const tag = target && target.tagName ? target.tagName : "";
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target?.isContentEditable);
      if (ev.key === "/" && !typing && !ev.metaKey && !ev.ctrlKey && !ev.altKey) {
        if (!job) return;
        ev.preventDefault();
        searchInputRef.current?.focus();
        return;
      }
      if (ev.key === "Escape" && document.activeElement === searchInputRef.current) {
        ev.preventDefault();
        setSearchQuery("");
        setSearchIndex(0);
        searchInputRef.current?.blur();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [job]);

  useEffect(() => {
    setSearchIndex(0);
  }, [searchQuery, job?.id]);

  const currentProfile = useMemo(
    () => profiles.find((p) => p.id === profileId) || profiles[0],
    [profiles, profileId]
  );

  const findingCounts = useMemo(() => {
    const counts = { error: 0, warn: 0, info: 0, autofix: 0, total: 0 };
    (job?.findings || []).forEach((f) => {
      counts.total += 1;
      if (counts[f.severity] != null) counts[f.severity] += 1;
      if (f.autofixable) counts.autofix += 1;
    });
    return counts;
  }, [job]);

  const filteredFindings = useMemo(() => {
    return (job?.findings || []).filter((f) => {
      if (findingFilter === "error" && f.severity !== "error") return false;
      if (findingFilter === "warn" && f.severity !== "warn") return false;
      if (findingFilter === "autofix" && !f.autofixable) return false;
      if (categoryFilter && healthBucket(f.category) !== categoryFilter) return false;
      return true;
    });
  }, [job, findingFilter, categoryFilter]);

  const activeFindingIndex = useMemo(
    () => filteredFindings.findIndex((f) => f.id === activeFindingId),
    [filteredFindings, activeFindingId]
  );

  const healthScore = job?.health_score || job?.fix_summary?.after_health_score || null;
  const autofixableCount = findingCounts.autofix;
  const selectedCount = Object.values(selected).filter(Boolean).length;
  const fixBusy = Boolean(busy) || (job && ["queued", "inspecting", "fixing"].includes(job.status));
  const fixSummary = job?.status === "fixed" ? job.fix_summary : null;
  const diagnostics = job?.diagnostics || null;
  const captionIssueCount = diagnostics?.captions?.issues?.length || 0;
  const viewerParagraphs = useMemo(() => {
    if (paragraphs.length && paragraphsJobId && paragraphsJobId === job?.id) return paragraphs;
    return (job?.preview || []).map((p) => ({
      paragraph_index: p.index,
      text: p.text,
      is_heading: false,
      can_apply: false,
      apply_block_reason: null,
      writable: false,
      write_note: null,
      chapter: p.chapter,
      style: p.style,
    }));
  }, [paragraphs, paragraphsJobId, job]);
  const searchMatches = useMemo(() => {
    const query = searchQuery.trim();
    if (!query) return [];
    const hash = query.match(/^#(\d+)$/);
    if (hash) {
      const idx = Number(hash[1]) - 1;
      return viewerParagraphs.filter((p) => p.paragraph_index === idx).map((p) => p.paragraph_index);
    }
    const needle = query.toLowerCase();
    return viewerParagraphs
      .filter((p) => String(p.text || "").toLowerCase().includes(needle))
      .map((p) => p.paragraph_index);
  }, [viewerParagraphs, searchQuery]);
  const activeSearchPara = searchMatches.length
    ? searchMatches[Math.min(searchIndex, searchMatches.length - 1)]
    : null;

  useEffect(() => {
    if (activeSearchPara == null) return;
    setActivePara(activeSearchPara);
    setMobilePane("body");
    const el = document.getElementById(`p-${activeSearchPara}`);
    if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [activeSearchPara, searchQuery]);

  async function refreshProfiles() {
    const data = await api("/api/profiles");
    const list = data.profiles || [];
    setProfiles(list);
    return list;
  }

  function markUserProfileChoice() {
    urlProfileAppliedRef.current = true;
  }
  async function applySchoolQuery(profileList) {
    if (urlProfileAppliedRef.current) return;
    const presetRaw = readPresetQuery();
    const raw = presetRaw || readSchoolQuery();
    if (!raw) return;
    let nameMap = {};
    if (/^s-[0-9a-f]+$/i.test(raw)) {
      try {
        const data = await api("/api/ndltd/school-names");
        nameMap = data.schools || {};
      } catch {
        return;
      }
    }
    if (urlProfileAppliedRef.current) return;
    const resolved = presetRaw
      ? resolvePresetQuery(presetRaw, profileList || [])
      : resolveSchoolPreset(raw, nameMap, profileList || []);
    if (!resolved) return;
    if (urlProfileAppliedRef.current) return;
    urlProfileAppliedRef.current = true;
    setProfileId(resolved.profileId);
    if (resolved.hint) setSchoolHint(resolved.hint);
  }
  async function refreshJobs() {
    const data = await api("/api/jobs");
    setJobs(data.jobs || []);
  }
  async function refreshAiStatus() {
    try {
      const data = await api("/api/ai/status");
      setAiStatus(data);
    } catch {
      setAiStatus(null);
    }
  }
  async function refreshBilling() {
    try {
      const data = await api("/api/billing/plans");
      const enabled = data.payments_enabled !== false && Array.isArray(data.plans) && data.plans.length > 0;
      setPaymentsEnabled(enabled);
      setPaymentsMessage(enabled ? "" : (data.message || "目前尚未開放付款"));
      setBillingProvider(enabled ? (data.provider || "") : "");
    } catch {
      setBillingProvider("");
      setPaymentsEnabled(false);
      setPaymentsMessage("目前尚未開放付款");
    }
    await refreshEntitlement(jobIdRef.current);
    await refreshOrders();
  }
  async function refreshOrders() {
    try {
      const data = await api("/api/billing/orders");
      setOrders(data.orders || []);
      return data.orders || [];
    } catch {
      setOrders([]);
      return [];
    }
  }
  async function restoreBillingOrders() {
    await refreshOrders();
    const storedId = readStoredOrderId();
    if (!storedId) return;
    try {
      const order = await api(`/api/billing/orders/${storedId}`);
      if (order.status === "pending") {
        setPendingOrder(order);
      } else if (order.status === "paid_unfulfilled" && order.can_rebind) {
        setAiNotice(order.fulfillment_note || "付款已完成，但原文件已不存在。請在「我的訂單」把未使用的單次修復權益套用到目前文件。");
      } else if (order.status === "paid") {
        await refreshEntitlement(jobIdRef.current);
      }
      if (order.status !== "pending" && order.status !== "paid_unfulfilled") {
        writeStoredOrderId("");
      }
    } catch {
      writeStoredOrderId("");
    }
  }
  async function refreshEntitlement(jobId) {
    try {
      const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
      const data = await api(`/api/billing/entitlement${query}`);
      if (jobId && jobIdRef.current && jobIdRef.current !== jobId) return data;
      setEntitlement(data);
      return data;
    } catch {
      if (jobId && jobIdRef.current && jobIdRef.current !== jobId) return null;
      setEntitlement(null);
      return null;
    }
  }
  function paymentHint(message) {
    if (!paymentsEnabled) {
      setError(paymentsMessage || "目前尚未開放付款");
      return;
    }
    setError(message || "一鍵修復與下載需先解鎖。請選擇 NT$149 單次修復或 NT$399 論文季方案。");
  }
  function isUnlocked() {
    return Boolean(entitlement?.can_download_fixed);
  }
  function requestUnlock() {
    const targetId = job ? "unlock-panel-title" : "landing-plans";
    document.getElementById(targetId)?.scrollIntoView({ behavior: "smooth", block: "start" });
    if (!job) {
      if (!paymentsEnabled) {
        paymentHint(paymentsMessage || "目前尚未開放付款");
        return;
      }
      paymentHint("請選擇 NT$149 單次修復（需先完成健檢）或 NT$399 論文季方案以解鎖。");
    }
  }
  function beginJobSelection() {
    jobOpenSeqRef.current += 1;
    return jobOpenSeqRef.current;
  }
  function commitJob(next) {
    jobIdRef.current = next?.id ?? null;
    setJob(next);
    writeLastJobId(next?.id || "");
    if (next?.id) clearUploadHash();
  }

  function closeProfileDraft() {
    profileDraftRef.current = { jobId: null, profileId: null };
    setEditRules(null);
  }

  function replaceParagraphs(jobId, next) {
    setParagraphsJobId(jobId || null);
    setParagraphs(next || []);
  }

  async function loadParagraphs(jobId) {
    if (!jobId) {
      replaceParagraphs(null, []);
      return;
    }
    try {
      const data = await api(`/api/jobs/${jobId}/paragraphs`);
      if (jobIdRef.current !== jobId) return;
      replaceParagraphs(jobId, data.paragraphs || []);
    } catch (e) {
      if (jobIdRef.current !== jobId) return;
      if (e.status !== 403) setError(e.message);
      replaceParagraphs(jobId, []);
    }
  }

  async function enterCreatedJob(created) {
    beginJobSelection();
    setPollError("");
    commitJob(created);
    closeProfileDraft();
    replaceParagraphs(null, []);
    setSelected({});
    setActivePara(null);
    setActiveFindingId(null);
    setFindingFilter("all");
    setCategoryFilter(null);
    setCustomSelect(false);
    setOpenGuides({});
    setAiPanel(null);
    setAiResult(null);
    setCollected([]);
    setQueueOpen(false);
    setDiffMode("inline");
    setSearchQuery("");
    setSearchIndex(0);
    setRightTab("findings");
    setMobilePane("inspect");
    await refreshJobs();
    await refreshEntitlement(created.id);
    if (created.status === "ready" || created.status === "fixed") {
      const sel = {};
      (created.findings || []).forEach((f) => {
        if (f.autofixable) sel[f.id] = true;
      });
      setSelected(sel);
      await loadParagraphs(created.id);
    }
  }

  function showUploadError(message) {
    flushSync(() => setError(message));
    errorBannerRef.current?.focus({ preventScroll: true });
    errorBannerRef.current?.scrollIntoView({ block: "center" });
  }

  async function uploadFile(file) {
    if (!file) return;
    if (boot || actionLockRef.current) return;
    if (!isDocx(file)) {
      showUploadError("請上傳 Word .docx 檔案");
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      showUploadError("檔案超過 25MB 上限");
      return;
    }
    actionLockRef.current = true;
    setError("");
    setAiResult(null);
    setCollected([]);
    setAiPanel(null);
    setBusy("上傳並健檢中…");
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("profile_id", profileId);
      const created = await api("/api/jobs", { method: "POST", body: fd });
      await enterCreatedJob(created);
    } catch (err) {
      setError(err.message);
    } finally {
      actionLockRef.current = false;
      setBusy("");
    }
  }

  async function startDemo() {
    if (busy || boot || actionLockRef.current) return;
    actionLockRef.current = true;
    setError("");
    setAiResult(null);
    setCollected([]);
    setAiPanel(null);
    setBusy("產生範例論文並健檢中…");
    try {
      const created = await api("/api/jobs/demo", {
        method: "POST",
        body: JSON.stringify({ profile_id: profileId }),
      });
      await enterCreatedJob(created);
    } catch (err) {
      setError(err.message);
    } finally {
      actionLockRef.current = false;
      setBusy("");
    }
  }

  async function onUpload(ev) {
    const file = ev.target.files?.[0];
    ev.target.value = "";
    await uploadFile(file);
  }

  async function runInspect() {
    if (!job || busy || actionLockRef.current) return;
    const targetJobId = job.id;
    if (inspectLockRef.current === targetJobId) return;
    inspectLockRef.current = targetJobId;
    const snapshot = job;
    setBusy("重新健檢…");
    try {
      await api(`/api/jobs/${targetJobId}/inspect`, { method: "POST" });
      if (jobIdRef.current !== targetJobId) return;
      commitJob({ ...snapshot, status: "queued" });
    } catch (err) {
      if (jobIdRef.current !== targetJobId) return;
      setError(err.message);
    } finally {
      if (inspectLockRef.current === targetJobId) {
        inspectLockRef.current = null;
      }
      if (jobIdRef.current === targetJobId) {
        setBusy("");
      }
    }
  }

  async function downloadFixed() {
    if (!job) return;
    const requestJobId = job.id;
    const origName = job.orig_name;
    try {
      await download(`/api/jobs/${requestJobId}/download/fixed`, origName.replace(/\.docx$/i, "") + "_fixed.docx");
    } catch (err) {
      if (jobIdRef.current !== requestJobId) return;
      if (err.status === 402) {
        paymentHint(paymentRequiredMessage(err));
        await refreshEntitlement(requestJobId);
        return;
      }
      if (!isUnlocked()) {
        paymentHint(
          paymentsEnabled
            ? "修復檔尚未解鎖。免費健檢可查看問題清單；請選擇 NT$149 單次修復或 NT$399 論文季方案後再下載。"
            : (paymentsMessage || "目前尚未開放付款"),
        );
        return;
      }
      setError(err.message || "下載失敗");
    }
  }

  async function startCheckout(plan) {
    const planId = plan?.planId || plan?.id;
    if (!planId || planId === "free_check") {
      if (!job) fileInputRef.current?.click();
      return;
    }
    if (!paymentsEnabled) {
      setError(paymentsMessage || "目前尚未開放付款");
      return;
    }
    if (planId === "single_fix" && !job) {
      paymentHint("單次修復需先上傳論文並完成免費健檢。你也可以先購買論文季無限次方案。");
      return;
    }
    setPayBusy(true);
    setError("");
    try {
      const order = await api("/api/billing/orders", {
        method: "POST",
        body: JSON.stringify({
          plan_id: planId,
          job_id: job?.id || null,
        }),
      });
      setPendingOrder(order);
      writeStoredOrderId(order.id);
      await refreshOrders();
      if (order.provider && order.provider !== "mock") {
        if (!submitPaymentCheckout(order.checkout)) {
          setError("訂單已建立，但尚未取得金流付款資料，請稍後再試。");
        }
      }
    } catch (err) {
      setError(err.message || "無法建立訂單，請稍後再試");
    } finally {
      setPayBusy(false);
    }
  }

  async function mockPay(orderId) {
    if (!orderId) return;
    setPayBusy(true);
    setError("");
    try {
      await api(`/api/billing/mock/pay/${orderId}`, { method: "POST" });
      const next = await refreshEntitlement(job?.id || jobIdRef.current);
      writeStoredOrderId("");
      setPendingOrder(null);
      await refreshOrders();
      setUnlockEpoch((prev) => prev + 1);
      if (next?.can_download_fixed) {
        setAiNotice("已完成模擬付款，修復下載已解鎖。");
      } else {
        setAiNotice("已完成模擬付款，請確認解鎖狀態。");
      }
    } catch (err) {
      setError(err.message || "模擬付款失敗，請稍後再試");
    } finally {
      setPayBusy(false);
    }
  }

  async function bindUnfulfilledOrder(orderId) {
    if (!orderId) return;
    if (!job) {
      setError("請先上傳並開啟一份文件，再套用單次修復權益。");
      return;
    }
    setPayBusy(true);
    setError("");
    try {
      await api(`/api/billing/orders/${orderId}/bind-job`, {
        method: "POST",
        body: JSON.stringify({ job_id: job.id }),
      });
      writeStoredOrderId("");
      await refreshEntitlement(job.id);
      await refreshOrders();
      setUnlockEpoch((prev) => prev + 1);
      setAiNotice("已將單次修復權益套用到目前文件。");
    } catch (err) {
      setError(err.message || "無法套用單次修復權益，請稍後再試");
    } finally {
      setPayBusy(false);
    }
  }

  async function runUnlockFix() {
    if (!job) return;
    if (!isUnlocked()) {
      paymentHint(
        paymentsEnabled
          ? "尚未解鎖一鍵修復。請選擇 NT$149 單次修復或 NT$399 論文季方案。"
          : (paymentsMessage || "目前尚未開放付款"),
      );
      return;
    }
    const requestJobId = job.id;
    setBusy("一鍵自動修復中…");
    setError("");
    try {
      const result = await api(`/api/jobs/${requestJobId}/unlock-fix`, { method: "POST" });
      if (jobIdRef.current !== requestJobId) return;
      const next = result.job || await api(`/api/jobs/${requestJobId}`);
      if (jobIdRef.current !== requestJobId) return;
      commitJob(next);
      const sel = {};
      (next.findings || []).forEach((f) => {
        if (f.autofixable) sel[f.id] = true;
      });
      setSelected(sel);
      await loadParagraphs(next.id);
      if (jobIdRef.current !== requestJobId) return;
      await refreshJobs();
      if (jobIdRef.current !== requestJobId) return;
      if (next.status === "fixed" || result.status === "fixed") {
        await download(
          result.download_url || `/api/jobs/${requestJobId}/download/fixed`,
          (next.orig_name || job.orig_name).replace(/\.docx$/i, "") + "_fixed.docx",
        );
      } else {
        commitJob({ ...next, status: result.status || "queued" });
      }
    } catch (err) {
      if (jobIdRef.current !== requestJobId) return;
      if (err.status === 402) {
        paymentHint(paymentRequiredMessage(err));
        await refreshEntitlement(requestJobId);
      } else {
        setError(err.message);
      }
    } finally {
      if (jobIdRef.current === requestJobId) {
        setBusy("");
      }
    }
  }

  async function runFix(mode = "all") {
    if (!job) return;
    if (!isUnlocked()) {
      requestUnlock();
      paymentHint(
        paymentsEnabled
          ? "一鍵修復需先解鎖。請選擇 NT$149 單次修復或 NT$399 論文季方案。"
          : (paymentsMessage || "目前尚未開放付款"),
      );
      return;
    }
    const requestJobId = job.id;
    const finding_ids = mode === "selected"
      ? Object.entries(selected).filter(([, v]) => v).map(([k]) => k)
      : (job.findings || []).filter((f) => f.autofixable).map((f) => f.id);
    if (!finding_ids.length) return;
    setBusy("一鍵修復中…");
    try {
      await api(`/api/jobs/${requestJobId}/fix`, {
        method: "POST",
        body: JSON.stringify({ finding_ids }),
      });
      if (jobIdRef.current !== requestJobId) return;
      const next = await api(`/api/jobs/${requestJobId}`);
      if (jobIdRef.current !== requestJobId) return;
      commitJob(next);
      const sel = {};
      (next.findings || []).forEach((f) => {
        if (f.autofixable) sel[f.id] = true;
      });
      setSelected(sel);
      setCollected([]);
      setQueueOpen(false);
      setAiResult(null);
      await loadParagraphs(next.id);
      if (jobIdRef.current !== requestJobId) return;
      await refreshJobs();
    } catch (err) {
      if (jobIdRef.current !== requestJobId) return;
      if (err.status === 402) {
        requestUnlock();
        paymentHint(paymentRequiredMessage(err));
        await refreshEntitlement(requestJobId);
      } else {
        setError(err.message);
      }
    } finally {
      if (jobIdRef.current === requestJobId) {
        setBusy("");
      }
    }
  }

  async function removeJob() {
    if (!job) return;
    const deletedId = job.id;
    const deletedName = job.orig_name || "這份文件";
    setError("");
    try {
      await api(`/api/jobs/${deletedId}`, { method: "DELETE" });
    } catch (err) {
      if (jobIdRef.current !== deletedId) return;
      setError(`無法刪除「${deletedName}」：${(err && err.message) || "請稍後再試"}`);
      return;
    }
    deletedJobIdsRef.current.add(deletedId);
    try {
      await refreshJobs();
    } catch {
      /* 列表重新整理失敗時仍依目前選取決定是否關閉預覽 */
    }
    if (jobIdRef.current !== deletedId) return;
    commitJob(null);
    closeProfileDraft();
    replaceParagraphs(null, []);
    setCollected([]);
    setQueueOpen(false);
    setAiResult(null);
    setAiPanel(null);
    setPendingOrder(null);
    await refreshOrders();
    setActiveFindingId(null);
    setActivePara(null);
    setCustomSelect(false);
    setOpenGuides({});
    setSearchQuery("");
    setSearchIndex(0);
    setRightTab("findings");
    setMobilePane("inspect");
  }

  async function openJob(id) {
    const seq = beginJobSelection();
    setPollError("");
    try {
      const next = await api(`/api/jobs/${id}`);
      if (seq !== jobOpenSeqRef.current) return;
      if (deletedJobIdsRef.current.has(id)) return;
      setError("");
      const previousJobId = jobIdRef.current;
      commitJob(next);
      setBusy("");
      replaceParagraphs(null, []);
      setMobilePane("inspect");
      if (previousJobId !== next.id) {
        closeProfileDraft();
        setActivePara(null);
      }
      if (next.profile_id) {
        markUserProfileChoice();
        setProfileId(next.profile_id);
      }
      const sel = {};
      (next.findings || []).forEach((f) => {
        if (f.autofixable) sel[f.id] = true;
      });
      setSelected(sel);
      setCollected([]);
      setQueueOpen(false);
      setDiffMode("inline");
      setAiResult(null);
      setAiPanel(null);
      setActiveFindingId(null);
      setFindingFilter("all");
      setCategoryFilter(null);
      setCustomSelect(false);
      setOpenGuides({});
      setSearchQuery("");
      setSearchIndex(0);
      await loadParagraphs(id);
      if (seq !== jobOpenSeqRef.current) return;
      await refreshAiStatus();
      if (seq !== jobOpenSeqRef.current) return;
      await refreshEntitlement(id);
    } catch (err) {
      if (seq !== jobOpenSeqRef.current) return;
      const status = err && err.status;
      const permanent = status === 401 || status === 403 || status === 404 || status === 410;
      setError((err && err.message) || "找不到這份文件，請從「我的文件」重新選擇。");
      if (permanent) {
        if (readLastJobId() === id) writeLastJobId("");
        try {
          await refreshJobs();
        } catch {
          /* 列表重新整理失敗時仍保留原本的錯誤訊息 */
        }
      }
    }
  }

  async function reinspectJobWithProfile(targetJob, nextProfileId) {
    const targetJobId = targetJob.id;
    setBusy("依新規則重新健檢…");
    setError("");
    try {
      await api(`/api/jobs/${targetJobId}/inspect`, {
        method: "POST",
        body: JSON.stringify({ profile_id: nextProfileId }),
      });
      if (jobIdRef.current !== targetJobId) return;
      setProfileId(nextProfileId);
      commitJob({ ...targetJob, status: "queued", profile_id: nextProfileId });
      setActiveFindingId(null);
      setActivePara(null);
    } catch (err) {
      if (jobIdRef.current !== targetJobId) return;
      setError(err.message);
    } finally {
      if (jobIdRef.current === targetJobId) {
        setBusy("");
      }
    }
  }

  async function onProfileChange(nextId) {
    markUserProfileChoice();
    if (nextId !== profileId) {
      trackEvent("preset_selected", { preset: presetForTracking(nextId, profiles) });
    }
    closeProfileDraft();
    if (job) {
      if (busy || ["queued", "inspecting", "fixing"].includes(job.status)) return;
      if (nextId === job.profile_id) {
        setProfileId(nextId);
        return;
      }
      await reinspectJobWithProfile(job, nextId);
      return;
    }
    setProfileId(nextId);
  }

  function startEditProfile() {
    if (!currentProfile || boot) return;
    markUserProfileChoice();
    profileDraftRef.current = { jobId: job?.id ?? null, profileId: currentProfile.id };
    setEditRules(JSON.parse(JSON.stringify(currentProfile.rules)));
    setProfileName(currentProfile.builtin ? `${currentProfile.name}（自訂）` : currentProfile.name);
  }

  async function saveProfile() {
    if (busy || (job && ["queued", "inspecting", "fixing"].includes(job.status))) return;
    if (!editRules) return;
    const draftJobId = profileDraftRef.current.jobId;
    const draftProfileId = profileDraftRef.current.profileId;
    const currentJobId = job?.id ?? null;
    if (currentJobId !== draftJobId) return;
    if (!draftProfileId || profileId !== draftProfileId) return;
    const draftProfile = profiles.find((item) => item.id === draftProfileId);
    if (!draftProfile) return;
    markUserProfileChoice();
    const targetJob = job;
    const targetJobId = targetJob?.id ?? null;
    setBusy("儲存規則…");
    setError("");
    try {
      if ((jobIdRef.current ?? null) !== draftJobId) return;
      if (profileDraftRef.current.jobId !== draftJobId || profileDraftRef.current.profileId !== draftProfileId) return;
      let nextProfileId = draftProfileId;
      if (!draftProfile.builtin) {
        await api(`/api/profiles/${draftProfileId}`, {
          method: "PUT",
          body: JSON.stringify({ name: profileName, base_id: "tw-thesis-default", rules: editRules }),
        });
        nextProfileId = draftProfileId;
      } else {
        const created = await api("/api/profiles", {
          method: "POST",
          body: JSON.stringify({ name: profileName, base_id: "tw-thesis-default", rules: editRules }),
        });
        nextProfileId = created.id;
      }
      if (jobIdRef.current !== targetJobId) return;
      profileDraftRef.current = { jobId: null, profileId: null };
      setEditRules(null);
      await refreshProfiles();
      if (targetJobId) {
        if (jobIdRef.current !== targetJobId) return;
        await reinspectJobWithProfile(targetJob, nextProfileId);
        return;
      }
      setProfileId(nextProfileId);
    } catch (err) {
      if (jobIdRef.current !== targetJobId) return;
      setError(err.message);
    } finally {
      if (jobIdRef.current === targetJobId) {
        setBusy("");
      }
    }
  }

  function openAiPanel(para) {
    setAiPanel(para.paragraph_index);
    setAiMode("academic");
    setAiCustom("");
    setAiNotice("");
    setDiffMode("inline");
    setError("");
  }

  async function runRewrite(customOverride) {
    if (!job || aiPanel == null) return;
    const requestJobId = job.id;
    const instruction = (customOverride == null ? aiCustom : String(customOverride)).trim();
    setAiBusyJobId(requestJobId);
    setAiNotice("");
    setError("");
    try {
      const result = await api(`/api/jobs/${requestJobId}/rewrite`, {
        method: "POST",
        body: JSON.stringify({
          paragraph_index: aiPanel,
          mode: aiMode,
          custom_instruction: instruction || null,
        }),
      });
      if (jobIdRef.current !== requestJobId) return;
      setAiResult(result);
      setDiffMode("inline");
      await refreshAiStatus();
    } catch (err) {
      if (jobIdRef.current !== requestJobId) return;
      setError(friendlyAiError(err));
    } finally {
      setAiBusyJobId((current) => (current === requestJobId ? null : current));
    }
  }

  function collectSuggestion() {
    if (!aiResult || !aiResult.can_apply) return;
    setCollected((prev) => {
      const rest = prev.filter((item) => item.paragraph_index !== aiResult.paragraph_index);
      return [...rest, aiResult];
    });
    setAiNotice("已加入寫回佇列");
  }

  function removeQueued(paragraphIndex) {
    setCollected((prev) => prev.filter((item) => item.paragraph_index !== paragraphIndex));
  }

  async function copySuggestion(text) {
    try {
      await navigator.clipboard.writeText(text);
      setAiNotice("已複製改寫結果");
    } catch {
      setAiNotice("無法自動複製，請手動選取建議文字");
    }
  }

  async function applyCollected() {
    if (!job) return;
    const requestJobId = job.id;
    const origName = job.orig_name;
    const ids = collected.filter((item) => item.can_apply).map((item) => item.rewrite_id);
    if (!ids.length) {
      setError("沒有可套用的潤稿結果");
      return;
    }
    setBusy("批次寫回並下載 Word…");
    try {
      const result = await api(`/api/jobs/${requestJobId}/apply-ai`, {
        method: "POST",
        body: JSON.stringify({ rewrite_ids: ids }),
      });
      if (jobIdRef.current !== requestJobId) return;
      const next = await api(`/api/jobs/${requestJobId}`);
      if (jobIdRef.current !== requestJobId) return;
      commitJob(next);
      await loadParagraphs(requestJobId);
      if (jobIdRef.current !== requestJobId) return;
      setCollected([]);
      setQueueOpen(false);
      setAiResult(null);
      setAiNotice(`已寫回 ${result.applied} 段，正在下載 Word`);
      await download(
        result.download_url || `/api/jobs/${requestJobId}/download/fixed`,
        result.filename || `${origName.replace(/\.docx$/i, "")}_fixed.docx`,
      );
    } catch (err) {
      if (jobIdRef.current !== requestJobId) return;
      setError(err.status === 402 ? paymentRequiredMessage(err) : friendlyAiError(err));
    } finally {
      if (jobIdRef.current === requestJobId) {
        setBusy("");
      }
    }
  }

  function jumpToParagraph(para) {
    setActivePara(para);
    setMobilePane("body");
    window.requestAnimationFrame(() => {
      const el = document.getElementById(`p-${para}`);
      if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  }

  function stepSearch(delta) {
    if (!searchMatches.length) return;
    setSearchIndex((prev) => (prev + delta + searchMatches.length) % searchMatches.length);
  }

  function activateFinding(finding) {
    if (!finding) return;
    setActiveFindingId(finding.id);
    const para = finding.location?.paragraph;
    if (para != null) {
      jumpToParagraph(para);
    }
  }

  function stepFinding(delta) {
    if (!filteredFindings.length) return;
    const current = activeFindingIndex >= 0 ? activeFindingIndex : delta > 0 ? -1 : 0;
    const nextIndex = (current + delta + filteredFindings.length) % filteredFindings.length;
    activateFinding(filteredFindings[nextIndex]);
  }

  function onDropzoneKey(ev) {
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      if (boot || busy) return;
      fileInputRef.current?.click();
    }
  }

  const previewParas = viewerParagraphs;
  const queuedWrites = collected.filter((item) => item.can_apply);

  const headerStatus = busy
    || (job ? `${STATUS_LABEL[job.status] || job.status} · ${job.orig_name}` : "公開使用 · 上傳後即可健檢");
  const visibleError = error || pollError;
  const errorBanner = visibleError ? (
    <div ref={errorBannerRef} role="alert" tabIndex={-1} className="banner banner-error">
      {visibleError}
    </div>
  ) : null;
  const statusTone = visibleError ? "is-error" : busy || (job && ["queued", "inspecting", "fixing"].includes(job.status)) ? "is-busy" : job ? "is-ready" : "";

  function renderProfileEditor() {
    if (!editRules) return null;
    return (
      <div className="profile-form">
        <label className="field-label" htmlFor="profile-edit-name">名稱</label>
        <input id="profile-edit-name" value={profileName} onChange={(e) => { markUserProfileChoice(); setProfileName(e.target.value); }} />
        <div className="row">
          <div>
            <label className="field-label" htmlFor="profile-edit-margin-top">上邊界 mm</label>
            <input id="profile-edit-margin-top" type="number" value={editRules.page.margin_top_mm} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, page: { ...editRules.page, margin_top_mm: Number(e.target.value) } }); }} />
          </div>
          <div>
            <label className="field-label" htmlFor="profile-edit-margin-bottom">下邊界 mm</label>
            <input id="profile-edit-margin-bottom" type="number" value={editRules.page.margin_bottom_mm} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, page: { ...editRules.page, margin_bottom_mm: Number(e.target.value) } }); }} />
          </div>
          <div>
            <label className="field-label" htmlFor="profile-edit-margin-left">左邊界 mm</label>
            <input id="profile-edit-margin-left" type="number" value={editRules.page.margin_left_mm} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, page: { ...editRules.page, margin_left_mm: Number(e.target.value) } }); }} />
          </div>
          <div>
            <label className="field-label" htmlFor="profile-edit-margin-right">右邊界 mm</label>
            <input id="profile-edit-margin-right" type="number" value={editRules.page.margin_right_mm} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, page: { ...editRules.page, margin_right_mm: Number(e.target.value) } }); }} />
          </div>
        </div>
        <label className="field-label" htmlFor="profile-edit-font-eastasia">中文字型</label>
        <input id="profile-edit-font-eastasia" value={editRules.fonts.eastAsia} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, fonts: { ...editRules.fonts, eastAsia: e.target.value } }); }} />
        <label className="field-label" htmlFor="profile-edit-font-ascii">英文字型</label>
        <input id="profile-edit-font-ascii" value={editRules.fonts.ascii} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, fonts: { ...editRules.fonts, ascii: e.target.value, hAnsi: e.target.value } }); }} />
        <label className="field-label" htmlFor="profile-edit-size">內文字級 pt</label>
        <input id="profile-edit-size" type="number" value={editRules.body.size_pt} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, body: { ...editRules.body, size_pt: Number(e.target.value) } }); }} />
        <label className="field-label" htmlFor="profile-edit-line-spacing">行距倍數</label>
        <input id="profile-edit-line-spacing" type="number" step="0.1" value={editRules.body.line_spacing} onChange={(e) => { markUserProfileChoice(); setEditRules({ ...editRules, body: { ...editRules.body, line_spacing: Number(e.target.value) } }); }} />
        <div className="toolbar">
          <button className="btn btn-primary" type="button" disabled={Boolean(busy) || Boolean(job && ["queued", "inspecting", "fixing"].includes(job.status))} onClick={saveProfile}>儲存 profile</button>
          <button className="btn btn-secondary" type="button" onClick={closeProfileDraft}>取消</button>
        </div>
      </div>
    );
  }

  function renderProfilePicker(compact) {
    return (
      <div className={compact ? "profile-edit" : "profile-picker"}>
        {compact ? null : (
          <div className="profile-head">
            <label className="field-label" htmlFor="profile-select-hero">
              <span className="flow-index" aria-hidden="true">1</span>
              選擇學校或系所規則
            </label>
            <button className="btn btn-secondary profile-edit-btn" type="button" disabled={boot} onClick={startEditProfile}>複製／微調</button>
          </div>
        )}
        <div className={compact ? "" : "profile-row"}>
          <select
            id={compact ? "profile-select-side" : "profile-select-hero"}
            value={profileId}
            disabled={Boolean(busy) || Boolean(job && ["queued", "inspecting", "fixing"].includes(job.status))}
            onChange={(e) => onProfileChange(e.target.value)}
          >
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>{profileOptionLabel(p)}</option>
            ))}
          </select>
        </div>
        {compact ? (
          <div className="toolbar">
            <button className="btn btn-secondary" type="button" disabled={boot} onClick={startEditProfile}>複製／微調</button>
          </div>
        ) : (
          <p className="profile-hint rule-disclaimer">
            <IconInfo />
            參考規則，非系所正式規定
          </p>
        )}
        {isReferencePreset(currentProfile) ? (
          <p className="profile-hint">參考預設，可依系所規範微調</p>
        ) : null}
        {currentProfile?.rules?.description ? (
          <p className="profile-desc">{currentProfile.rules.description}</p>
        ) : null}
        {renderProfileEditor()}
      </div>
    );
  }

  function renderSearchBar() {
    const total = searchMatches.length;
    const current = total ? Math.min(searchIndex, total - 1) + 1 : 0;
    return (
      <div className="doc-search">
        <input
          ref={searchInputRef}
          className="doc-search-input"
          type="search"
          value={searchQuery}
          placeholder="搜尋段落關鍵字或 #編號，編號從 1 開始（按 / 快速搜尋）"
          aria-label="搜尋段落關鍵字或編號"
          onChange={(e) => setSearchQuery(e.target.value)}
        />
        <span className="doc-search-count">{total ? `${current} / ${total}` : "尚無符合"}</span>
        <button className="btn btn-secondary btn-sm" type="button" disabled={!total} onClick={() => stepSearch(-1)}>上一個</button>
        <button className="btn btn-secondary btn-sm" type="button" disabled={!total} onClick={() => stepSearch(1)}>下一個</button>
      </div>
    );
  }

  function renderDiagnosticsTab() {
    const stats = diagnostics?.stats;
    const captions = diagnostics?.captions;
    if (!stats) {
      return <p className="empty-note">健檢完成後會顯示章節字數與圖表編號檢查。</p>;
    }
    const issues = captions?.issues || [];
    return (
      <div className="diag-stack">
        <section className="kpi-grid" aria-label="文件統計">
          <article className="kpi-card">
            <div className="kpi-label">總字數</div>
            <div className="kpi-value">{stats.total_words || 0}</div>
            <div className="kpi-sub">中文字 {stats.cjk_chars || 0} · 英文詞 {stats.en_words || 0}</div>
          </article>
          <article className="kpi-card">
            <div className="kpi-label">預估頁數</div>
            <div className="kpi-value">{stats.estimated_pages || 1}</div>
            <div className="kpi-sub">約每頁 650 字</div>
          </article>
          <article className="kpi-card">
            <div className="kpi-label">預估閱讀</div>
            <div className="kpi-value">{stats.reading_minutes || 1}</div>
            <div className="kpi-sub">分鐘</div>
          </article>
          <article className="kpi-card">
            <div className="kpi-label">有效段落</div>
            <div className="kpi-value">{stats.non_empty_paragraphs || 0}</div>
            <div className="kpi-sub">非空白段落</div>
          </article>
        </section>

        <section className="diag-card">
          <h3 className="diag-card-title">章節字數分布</h3>
          {(stats.chapters || []).length === 0 ? (
            <p className="empty-note">尚未抽出可統計的章節標題。</p>
          ) : (
            <div className="chapter-stat-list">
              {(stats.chapters || []).map((ch) => (
                <button
                  key={`${ch.start_paragraph}-${ch.title}`}
                  type="button"
                  className="chapter-stat"
                  onClick={() => jumpToParagraph(ch.start_paragraph)}
                >
                  <span className="chapter-stat-head">
                    <span className="chapter-stat-title">{ch.title}</span>
                    <span className="chapter-stat-meta">{ch.total_words} 字 · {Number(ch.pct || 0).toFixed(1)}%</span>
                  </span>
                  <progress className="chapter-bar" max="100" value={Math.max(0, Math.min(100, Number(ch.pct) || 0))} />
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="diag-card">
          <h3 className="diag-card-title">圖表編號連續性</h3>
          <p className="diag-card-lead">圖 {captions?.figure_count || 0} · 表 {captions?.table_count || 0}</p>
          {issues.length === 0 ? (
            <span className="status-pill is-ok">圖表編號連續，未發現跳號或重號</span>
          ) : (
            <div className="caption-issue-list">
              {issues.map((issue, index) => (
                <button
                  key={`${issue.kind}-${issue.series}-${issue.paragraph}-${index}`}
                  type="button"
                  className="caption-issue"
                  onClick={() => jumpToParagraph(issue.paragraph)}
                >
                  <span className="badge warn">{issue.kind === "duplicate" ? "重號" : "跳號"}</span>
                  <span className="caption-issue-text">{issue.message}</span>
                  <span className="caption-issue-meta">第 {displayParagraphNumber(issue.paragraph)} 段</span>
                </button>
              ))}
            </div>
          )}
        </section>
      </div>
    );
  }

  function renderHealthCard() {
    if (!healthScore) return null;
    const score = Number(healthScore.score) || 0;
    const offset = RING_CIRC * (1 - Math.max(0, Math.min(100, score)) / 100);
    const counts = healthScore.counts || findingCounts;
    return (
      <section className={`health-card grade-${healthScore.grade || "D"}`}>
        <div className="health-card-top">
          <div className="health-ring-wrap">
            <svg className="health-ring" viewBox="0 0 88 88" aria-hidden="true">
              <circle className="health-ring-track" cx="44" cy="44" r={RING_RADIUS} />
              <circle
                className="health-ring-value"
                cx="44"
                cy="44"
                r={RING_RADIUS}
                strokeDasharray={RING_CIRC}
                strokeDashoffset={offset}
              />
            </svg>
            <div className="health-ring-label">
              <span className="health-score-num">{score}</span>
              <span className="health-score-max">/ 100</span>
            </div>
          </div>
          <div className="health-card-copy">
            <div className="health-card-kicker">格式健康分數</div>
            <div className="health-card-title-row">
              <span className={`health-grade grade-${healthScore.grade || "D"}`}>{healthScore.grade}</span>
              <span className="health-card-status">{healthScore.label}</span>
            </div>
            <p className="health-card-summary">
              共 {counts.total || 0} 項 · 錯誤 {counts.error || 0} · 警告 {counts.warn || 0}
            </p>
          </div>
        </div>
        <div className="health-breakdown">
          {(healthScore.breakdown || []).map((row) => (
            <button
              key={row.key}
              type="button"
              className={`health-chip ${categoryFilter === row.key ? "is-active" : ""}`}
              onClick={() => {
                setCategoryFilter((prev) => (prev === row.key ? null : row.key));
                setActiveFindingId(null);
              }}
            >
              <span className="health-chip-label">{row.label}</span>
              <span className="health-chip-count">{row.count}</span>
              <span className="health-chip-score">{row.score}</span>
            </button>
          ))}
        </div>
      </section>
    );
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        跳至主要內容
      </a>
      <input
        ref={fileInputRef}
        type="file"
        accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        onChange={(ev) => {
          if (boot || busy) {
            ev.target.value = "";
            return;
          }
          onUpload(ev);
        }}
      />
      <header className="app-header">
        <div className="brand">
          <a className="brand-home" href="/">
            <span className="brand-mark" aria-hidden="true" />
            <span className="brand-name">論文格式健檢</span>
          </a>
        </div>
        <button
          className="nav-toggle"
          type="button"
          aria-expanded={navOpen}
          aria-controls="site-nav"
          onClick={() => setNavOpen((prev) => !prev)}
        >
          <IconMenu />
          {navOpen ? "關閉選單" : "選單"}
        </button>
        <nav id="site-nav" className={`site-nav ${navOpen ? "is-open" : ""}`} aria-label="網站導覽">
          {NAV_LINKS.map((item) => (
            <a key={item.href} href={item.href} onClick={() => setNavOpen(false)}>
              {item.label}
            </a>
          ))}
        </nav>
        <div className="header-end">
          <div className="header-status" title={headerStatus}>
            <span className={`status-dot ${statusTone}`} />
            <span className="header-status-text">{headerStatus}</span>
          </div>
          <span data-tmf-member-slot></span>
        </div>
      </header>

      <div id="main-content" tabIndex={-1}>
      {!job && page === "guide" ? (
        <section className="landing guide-page">
          <div className="landing-inner landing-inner-wide">
            <h1 className="hero-title">使用說明</h1>
            <LandingSections onSelectPlan={startCheckout} busy={busy || payBusy} showPlans={false} paymentsEnabled={paymentsEnabled} guide />
          </div>
        </section>
      ) : null}

      {!job && page === "pricing" ? (
        <section className="landing pricing-page">
          <div className="landing-inner landing-inner-wide">
            <h1 className="hero-title">價格與訂單</h1>
            <p className="hero-lead">免費查看格式問題，付費一鍵修復並下載。</p>
            {errorBanner}
            <LandingSections onSelectPlan={startCheckout} busy={busy || payBusy} showIntro={false} paymentsEnabled={paymentsEnabled} pricingPage />
            <OrdersPanel orders={orders} job={job} payBusy={payBusy} onBindOrder={bindUnfulfilledOrder} />
            <PricingInquiryForm />
            {paymentsEnabled && pendingOrder && (pendingOrder.provider === "mock" || billingProvider === "mock") ? (
              <div className="landing-checkout">
                <h2>模擬付款</h2>
                <p>
                  已建立訂單，方案 {pendingOrder.plan_id === "season_pass" ? "論文季無限次" : "單次修復"}，金額 NT${pendingOrder.amount_twd}。
                </p>
                <button className="btn btn-accent" type="button" disabled={payBusy} onClick={() => mockPay(pendingOrder.id)}>
                  {payBusy ? "模擬付款中…" : "模擬付款"}
                </button>
              </div>
            ) : null}
          </div>
        </section>
      ) : null}

      {!job && page === "oral" ? (
        <section className="landing oral-page">
          <div className="landing-inner landing-inner-wide">
            <h1 className="hero-title">
              <IconOral />
              口試練習
            </h1>
            <p className="hero-lead">可貼上摘要或上傳文字檔，產生口試練習題。這不會改動你的論文檔案。</p>
            {errorBanner}
            <OralPanel unlockEpoch={unlockEpoch} onNeedUnlock={requestUnlock} paymentsEnabled={paymentsEnabled} />
          </div>
        </section>
      ) : null}

      {!job && page === "home" ? (
        <section className="landing">
          <div className="landing-inner">
            <h1 className="hero-title">論文格式健檢</h1>
            <p className="hero-lead">找出格式問題，教你在 Word 裡修改。</p>
            <ul className="hero-trust">
              <li><IconCheck />免登入</li>
              <li><IconShield />免費健檢</li>
            </ul>

            {busy ? <div className="banner banner-busy"><span className="spinner" />{busy}</div> : null}
            {errorBanner}
            {aiNotice ? <div className="banner banner-notice">{aiNotice}</div> : null}

            <div className="upload-card" id="upload">
              {renderProfilePicker(false)}
              {schoolHint ? <p className="profile-hint school-query-hint">{schoolHint}</p> : null}
              <p className="upload-step-label">
                <span className="flow-index" aria-hidden="true">2</span>
                上傳論文
              </p>
              <div
                className={`dropzone ${dragging ? "is-active" : ""} ${busy || boot ? "is-busy" : ""}`}
                role="button"
                tabIndex={0}
                aria-busy={boot || Boolean(busy)}
                onClick={() => !busy && !boot && fileInputRef.current?.click()}
                onKeyDown={onDropzoneKey}
                onDragEnter={(ev) => { ev.preventDefault(); setDragging(true); }}
                onDragOver={(ev) => { ev.preventDefault(); setDragging(true); }}
                onDragLeave={(ev) => { ev.preventDefault(); setDragging(false); }}
                onDrop={(ev) => {
                  ev.preventDefault();
                  setDragging(false);
                  if (busy || boot) return;
                  uploadFile(ev.dataTransfer.files?.[0]);
                }}
              >
                <div className="dropzone-icon" aria-hidden="true"><IconUploadDoc /></div>
                <div className="dropzone-title dropzone-drag-hint">拖放 .docx 到這裡，或點擊選擇檔案</div>
                <span className="btn btn-primary dropzone-cta">選擇 Word 檔案</span>
                <div className="dropzone-hint">.docx · 最大 25 MB</div>
              </div>
              <div className="demo-cta-row">
                <button
                  className="btn demo-cta"
                  type="button"
                  disabled={Boolean(busy) || boot}
                  onClick={startDemo}
                >
                  <IconPlay />
                  用範例論文試玩（免上傳）
                </button>
              </div>
              <div className="privacy-summary">
                <ul className="privacy-points">
                  {FILE_PRIVACY_SUMMARY.map((item) => (
                    <li key={item}><IconShield />{item}</li>
                  ))}
                </ul>
                <a href="/privacy">隱私權說明</a>
              </div>
              <details className="file-retention-details">
                <summary>完整檔案保存說明</summary>
                <p className="file-retention-note">
                  {FILE_RETENTION_NOTE}
                  {" "}
                  <a href="/privacy">隱私權說明</a>
                </p>
              </details>
            </div>

            <div className="steps">
              <article className="step">
                <div className="step-icon" aria-hidden="true"><IconDocSearch /></div>
                <div className="step-copy">
                  <h2>先看問題</h2>
                  <p>找出字型、邊界與段落格式差異。</p>
                </div>
              </article>
              <article className="step">
                <div className="step-icon" aria-hidden="true"><IconPencil /></div>
                <div className="step-copy">
                  <h2>知道怎麼改</h2>
                  <p>查看問題位置與 Word 修改步驟。</p>
                </div>
              </article>
              <article className="step">
                <div className="step-icon" aria-hidden="true"><IconDocShield /></div>
                <div className="step-copy">
                  <h2>原檔不會被覆寫</h2>
                  <p>修改結果另存新檔。</p>
                </div>
              </article>
            </div>

            {jobs.length ? (
              <div className="recent-block">
                <p className="section-kicker">我的文件</p>
                <div className="recent-list">
                  {jobs.map((j) => (
                    <button key={j.id} className="job-item" type="button" onClick={() => openJob(j.id)}>
                      <span className="job-name">{j.orig_name}</span>
                      <span className="job-status">{STATUS_LABEL[j.status] || j.status}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            <NdltdSearchPanel />
            <LandingSections
              onSelectPlan={startCheckout}
              busy={busy || payBusy || boot}
              showIntro={false}
              paymentsEnabled={paymentsEnabled}
            />
            {paymentsEnabled && pendingOrder && (pendingOrder.provider === "mock" || billingProvider === "mock") ? (
              <div className="landing-checkout">
                <h2>模擬付款</h2>
                <p>
                  已建立訂單，方案 {pendingOrder.plan_id === "season_pass" ? "論文季無限次" : "單次修復"}，金額 NT${pendingOrder.amount_twd}。
                </p>
                <button className="btn btn-accent" type="button" disabled={payBusy} onClick={() => mockPay(pendingOrder.id)}>
                  {payBusy ? "模擬付款中…" : "模擬付款"}
                </button>
              </div>
            ) : null}
            <p className="landing-more">
              想先了解規則或查各校論文？可到
              <a href="/guide">使用說明</a>
              、
              <a href="/schools/">論文資料庫</a>
              。
            </p>
            <p className="landing-more">
              <a href="/about">關於本站</a>
              {" · "}
              <a href="/privacy">隱私權說明</a>
              {" · "}
              <a href="/terms">服務條款</a>
            </p>
          </div>
        </section>
      ) : job ? (
        <div className={`workspace pane-${mobilePane}`}>
          <nav className="mobile-pane-switch" aria-label="工作區切換">
            {MOBILE_PANES.map((pane) => (
              <button
                key={pane.id}
                type="button"
                className={`mobile-pane-btn ${mobilePane === pane.id ? "is-active" : ""}`}
                aria-pressed={mobilePane === pane.id}
                onClick={() => setMobilePane(pane.id)}
              >
                {pane.label}
              </button>
            ))}
          </nav>
          <aside className="col col-left">
            <div className="sidebar-block">
              <h2 className="sidebar-title">章節大綱</h2>
              {(job?.outline || []).length === 0 ? <p className="empty-note">上傳文件後會依標題樣式抽出章節。</p> : null}
              {(job?.outline || []).map((item) => (
                <button
                  key={`${item.paragraph}-${item.text}`}
                  type="button"
                  className={`outline-item ${activePara === item.paragraph ? "active" : ""}`}
                  onClick={() => jumpToParagraph(item.paragraph)}
                >
                  <span className="lv">H{item.level}</span>
                  {item.text}
                </button>
              ))}
            </div>
            <div className="sidebar-block">
              <h2 className="sidebar-title">系所規則</h2>
              {renderProfilePicker(true)}
            </div>
            <div className="sidebar-block">
              <h2 className="sidebar-title">我的文件</h2>
              {jobs.length === 0 ? <p className="empty-note">尚無最近文件。</p> : null}
              {jobs.map((j) => (
                <button
                  key={j.id}
                  type="button"
                  className={`job-item ${job?.id === j.id ? "active" : ""}`}
                  onClick={() => openJob(j.id)}
                >
                  <span className="job-name">{j.orig_name}</span>
                  <span className="job-status">{STATUS_LABEL[j.status] || j.status}</span>
                </button>
              ))}
            </div>
          </aside>

          <main className="col col-main">
            <div className="preview-head">
              <div>
                <h2 className="preview-title">文件預覽與修復</h2>
                <p className="doc-meta">
                  <span>狀態：{STATUS_LABEL[job.status] || job.status}</span>
                  <span>檔名：{job.orig_name}</span>
                </p>
              </div>
            </div>
            <div className="toolbar">
              <button className="btn btn-primary" type="button" onClick={() => fileInputRef.current?.click()}>上傳 .docx</button>
              <button className="btn btn-secondary" type="button" disabled={!job || Boolean(busy)} onClick={runInspect}>執行健檢</button>
              <button className="btn btn-primary" type="button" disabled={!job || (job.status !== "ready" && job.status !== "fixed") || (customSelect ? !selectedCount : !autofixableCount) || fixBusy} onClick={() => runFix(customSelect ? "selected" : "all")}>{customSelect ? `修復已選 (${selectedCount} 項)` : `一鍵全部安全修復 (${autofixableCount} 項)`}</button>
              <button className="btn btn-secondary" type="button" disabled={!job} onClick={downloadFixed}>{isUnlocked() ? "下載 _fixed.docx" : "下載 _fixed.docx（鎖定）"}</button>
              <button className="btn btn-danger" type="button" disabled={!job} onClick={removeJob}>刪除檔案</button>
            </div>
            {busy ? <div className="banner banner-busy"><span className="spinner" />{busy}</div> : null}
            {errorBanner}
            {aiNotice ? <div className="banner banner-notice">{aiNotice}</div> : null}

            <UnlockPanel
              job={job}
              entitlement={entitlement}
              pendingOrder={pendingOrder}
              billingProvider={billingProvider}
              paymentsEnabled={paymentsEnabled}
              paymentsMessage={paymentsMessage}
              busy={busy}
              payBusy={payBusy}
              onSelectPlan={startCheckout}
              onMockPay={mockPay}
              onUnlockFix={runUnlockFix}
              onDownloadFixed={downloadFixed}
            />
            <OrdersPanel orders={orders} job={job} payBusy={payBusy} onBindOrder={bindUnfulfilledOrder} />

            <div className="ai-meta">
              <p className="muted">僅送出您選取的單一段落進行 AI 潤稿，不傳送整份論文</p>
              {aiStatus ? (
                <span className="quota-badge">
                  {aiStatus.enabled === false ? "目前暫停" : "AI 潤稿可用"}
                </span>
              ) : null}
            </div>

            {queuedWrites.length ? (
              <div className="queue-bar">
                <div className="queue-bar-row">
                  <span className="collect-count">待寫回佇列：{queuedWrites.length} 段</span>
                  <button
                    className="btn btn-secondary"
                    type="button"
                    aria-expanded={queueOpen}
                    onClick={() => setQueueOpen((prev) => !prev)}
                  >
                    檢視佇列
                  </button>
                  <button className="btn btn-accent" type="button" disabled={Boolean(busy)} onClick={applyCollected}>
                    批次寫回並下載 Word
                  </button>
                </div>
                {queueOpen ? (
                  <div className="queue-drawer" role="region" aria-label="待寫回佇列">
                    {queuedWrites.map((item) => (
                      <div className="queue-item" key={item.rewrite_id}>
                        <div className="queue-item-copy">
                          <div className="preview-meta">第 {displayParagraphNumber(item.paragraph_index)} 段</div>
                          <div className="queue-item-snippet">
                            {clipSnippet(item.original_text)} → {clipSnippet(item.suggested_text)}
                          </div>
                        </div>
                        <button
                          className="btn btn-secondary btn-sm"
                          type="button"
                          onClick={() => removeQueued(item.paragraph_index)}
                        >
                          移除
                        </button>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}

            {renderSearchBar()}

            {previewParas.length === 0 ? (
              <div className="workspace-empty-preview">正在載入文件預覽…</div>
            ) : null}

            {previewParas.map((p) => {
              const isSearchHit = searchMatches.includes(p.paragraph_index);
              const isSearchActive = activeSearchPara === p.paragraph_index;
              return (
              <div
                key={p.paragraph_index}
                className={`preview-p ${p.is_heading ? "is-heading" : ""} ${activePara === p.paragraph_index ? "is-active para-highlighted" : ""} ${isSearchHit ? "is-search-hit" : ""} ${isSearchActive ? "is-search-active" : ""}`}
                id={`p-${p.paragraph_index}`}
              >
                <div className="preview-meta">第 {displayParagraphNumber(p.paragraph_index)} 段{p.is_heading ? " · 標題" : ""}{p.style ? ` · ${p.style}` : ""}</div>
                {p.text || "（空白段落）"}
                {p.text && p.text.trim() ? (
                  <div className="para-actions">
                    <button className="btn btn-secondary btn-sm" type="button" onClick={() => openAiPanel(p)}>AI 學術潤稿</button>
                  </div>
                ) : null}
                {aiPanel === p.paragraph_index ? (
                  <div className="ai-panel">
                    <div className="ai-panel-head">
                      <span className="preview-meta">AI 學術潤稿 2.0</span>
                      {paragraphWritable(p) ? (
                        <span className="write-pill is-ok">可安全寫回 Word</span>
                      ) : (
                        <span className="write-pill is-copy" title={p.write_note || ""}>僅供參考複製：含超連結或功能變數</span>
                      )}
                    </div>
                    <label className="field-label">潤稿模式</label>
                    <div className="mode-pills" role="radiogroup" aria-label="潤稿模式">
                      {AI_MODES.map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          role="radio"
                          aria-checked={aiMode === m.id}
                          className={`pill ${aiMode === m.id ? "is-active" : ""}`}
                          disabled={aiBusy}
                          onClick={() => setAiMode(m.id)}
                        >
                          {m.label}
                        </button>
                      ))}
                    </div>
                    <label className="field-label">附加說明（選填，最多 300 字）</label>
                    <textarea rows={2} maxLength={300} value={aiCustom} onChange={(e) => setAiCustom(e.target.value)} disabled={aiBusy} />
                    <div className="toolbar">
                      <button className="btn btn-primary" type="button" disabled={aiBusy || aiStatus?.enabled === false} onClick={() => runRewrite()}>
                        {aiBusy ? "潤稿中…" : "開始潤稿"}
                      </button>
                      <button className="btn btn-secondary" type="button" disabled={aiBusy} onClick={() => setAiPanel(null)}>關閉</button>
                    </div>
                    {aiBusy ? (
                      <p className="muted ai-wait">
                        <span className="spinner" /> 可能需要 15–60 秒，已等待 {aiElapsed} 秒
                      </p>
                    ) : null}
                  </div>
                ) : null}
                {aiResult && aiResult.paragraph_index === p.paragraph_index ? (
                  <div className="ai-result">
                    <div className="ai-result-head">
                      <div className="diff-toggle" role="tablist" aria-label="差異檢視">
                        <button
                          type="button"
                          role="tab"
                          aria-selected={diffMode === "inline"}
                          className={`seg-tab ${diffMode === "inline" ? "is-active" : ""}`}
                          onClick={() => setDiffMode("inline")}
                        >
                          行內差異
                        </button>
                        <button
                          type="button"
                          role="tab"
                          aria-selected={diffMode === "side"}
                          className={`seg-tab ${diffMode === "side" ? "is-active" : ""}`}
                          onClick={() => setDiffMode("side")}
                        >
                          左右對照
                        </button>
                      </div>
                      {aiResult.can_apply ? (
                        <span className="write-pill is-ok">可安全寫回 Word</span>
                      ) : (
                        <span className="write-pill is-copy">僅供參考複製：含超連結或功能變數</span>
                      )}
                    </div>
                    {diffMode === "inline" ? (
                      <InlineDiffView original={aiResult.original_text} revised={aiResult.suggested_text} />
                    ) : (
                      <div className="ai-compare">
                        <div>
                          <div className="preview-meta">原文</div>
                          <div>{aiResult.original_text}</div>
                        </div>
                        <div className="is-suggest">
                          <div className="preview-meta">AI 建議</div>
                          <div>{aiResult.suggested_text}</div>
                        </div>
                      </div>
                    )}
                    {!aiBusy ? (
                      <div className="refine-chips" aria-label="快速再潤稿">
                        {QUICK_REFINES.map((chip) => (
                          <button
                            key={chip.id}
                            type="button"
                            className="refine-chip"
                            disabled={aiBusy || aiStatus?.enabled === false}
                            onClick={() => runRewrite(chip.instruction)}
                          >
                            {chip.label}
                          </button>
                        ))}
                      </div>
                    ) : null}
                    <div className="toolbar">
                      <button
                        className={aiResult.can_apply ? "btn btn-secondary" : "btn btn-primary"}
                        type="button"
                        onClick={() => copySuggestion(aiResult.suggested_text)}
                      >
                        複製改寫結果
                      </button>
                      {aiResult.can_apply ? (
                        <button className="btn btn-secondary" type="button" onClick={collectSuggestion}>
                          加入寫回佇列
                        </button>
                      ) : null}
                    </div>
                    {!aiResult.can_apply && aiResult.apply_block_reason ? <p className="muted">{aiResult.apply_block_reason}</p> : null}
                  </div>
                ) : null}
              </div>
              );
            })}
          </main>

          <aside className="col col-right">
            <h2 className="sidebar-title">格式健檢結果</h2>
            <div className="right-tabs" role="tablist" aria-label="右側面板">
              <button
                type="button"
                role="tab"
                aria-selected={rightTab === "findings"}
                className={`seg-tab ${rightTab === "findings" ? "is-active" : ""}`}
                onClick={() => setRightTab("findings")}
              >
                格式體檢
                <span className="seg-tab-badge">{findingCounts.total}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={rightTab === "stats"}
                className={`seg-tab ${rightTab === "stats" ? "is-active" : ""}`}
                onClick={() => setRightTab("stats")}
              >
                結構統計
                {captionIssueCount > 0 ? <span className="seg-tab-badge is-warn">{captionIssueCount}</span> : null}
              </button>
            </div>
            {rightTab === "stats" ? renderDiagnosticsTab() : (
            <>
            {renderHealthCard()}
            {healthScore && job && (job.status === "ready" || job.status === "fixed") ? (
              <ResultSharePanel
                healthScore={healthScore}
                counts={findingCounts}
                profileLabel={
                  (profiles.find((p) => p.id === (job.profile_id || profileId)) || currentProfile)?.name || ""
                }
                preset={presetForTracking(job.profile_id || profileId, profiles)}
              />
            ) : null}
            {fixSummary ? (
              <section className="fix-summary-card">
                <div className="fix-summary-kicker">修復結果</div>
                <p className="fix-summary-score">
                  {fixSummary.score_delta
                    ? `健康度 ${fixSummary.before_score} → ${fixSummary.after_score} (${fixSummary.score_delta > 0 ? "+" : ""}${fixSummary.score_delta})`
                    : `已安全修復 ${fixSummary.applied_count} 項`}
                </p>
                <p className="fix-summary-counts">
                  已套用 {fixSummary.applied_count} 項安全修復 · 剩餘 {fixSummary.remaining_manual_count} 項待手動微調
                </p>
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={!job}
                  onClick={downloadFixed}
                >
                  {isUnlocked() ? "下載已修復 Word (.docx)" : "下載已修復 Word（鎖定）"}
                </button>
              </section>
            ) : null}
            <div className="findings-action-bar">
              <button
                className="btn btn-primary"
                type="button"
                disabled={!job || (job.status !== "ready" && job.status !== "fixed") || !autofixableCount || fixBusy}
                onClick={() => runFix("all")}
              >
                一鍵全部安全修復 ({autofixableCount} 項)
              </button>
              <button
                className={`btn btn-ghost ${customSelect ? "is-active" : ""}`}
                type="button"
                onClick={() => setCustomSelect((prev) => !prev)}
              >
                自選項目
              </button>
              {customSelect ? (
                <button
                  className="btn btn-secondary"
                  type="button"
                  disabled={!job || (job.status !== "ready" && job.status !== "fixed") || !selectedCount || fixBusy}
                  onClick={() => runFix("selected")}
                >
                  修復已選 ({selectedCount} 項)
                </button>
              ) : null}
            </div>
            {findingCounts.total ? (
              <div className="findings-summary">
                <span className="stat-chip"><span className="stat-num">{findingCounts.total}</span> 項</span>
                <span className="stat-chip"><span className="stat-num">{findingCounts.error}</span> 錯誤</span>
                <span className="stat-chip"><span className="stat-num">{findingCounts.warn}</span> 警告</span>
              </div>
            ) : null}
            <div className="filter-bar" role="toolbar" aria-label="問題篩選">
              {FINDING_FILTERS.map((item) => {
                const count = item.id === "all"
                  ? findingCounts.total
                  : item.id === "autofix"
                    ? findingCounts.autofix
                    : findingCounts[item.id];
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`filter-chip ${findingFilter === item.id ? "is-active" : ""}`}
                    onClick={() => {
                      setFindingFilter(item.id);
                      setActiveFindingId(null);
                    }}
                  >
                    {item.label}
                    <span className="filter-chip-count">{count}</span>
                  </button>
                );
              })}
            </div>
            <div className="issue-stepper">
              <button className="btn btn-secondary btn-sm" type="button" disabled={!filteredFindings.length} onClick={() => stepFinding(-1)}>上一個</button>
              <span className="issue-stepper-index">
                {filteredFindings.length
                  ? (activeFindingIndex >= 0
                    ? `第 ${activeFindingIndex + 1} 項，共 ${filteredFindings.length} 項`
                    : `共 ${filteredFindings.length} 項，請點選一項`)
                  : "目前沒有項目"}
              </span>
              <button className="btn btn-secondary btn-sm" type="button" disabled={!filteredFindings.length} onClick={() => stepFinding(1)}>下一個</button>
            </div>
            {(job?.findings || []).length === 0 ? <p className="empty-note">尚無結果。</p> : null}
            {(job?.findings || []).length > 0 && filteredFindings.length === 0 ? (
              <p className="empty-note">此篩選沒有符合的項目。</p>
            ) : null}
            {filteredFindings.map((f) => (
              <article
                className={`finding ${activeFindingId === f.id ? "is-active" : ""}`}
                key={f.id}
                onClick={() => activateFinding(f)}
              >
                <header>
                  <span className={`badge ${f.severity}`}>{severityLabel(f)}</span>
                  {f.location?.paragraph == null ? <span className="badge doc-wide">整份文件</span> : null}
                  {f.autofixable && customSelect ? (
                    <label className="fix-check" onClick={(ev) => ev.stopPropagation()}>
                      <input
                        type="checkbox"
                        checked={!!selected[f.id]}
                        onChange={(e) => setSelected({ ...selected, [f.id]: e.target.checked })}
                      />
                      修復
                    </label>
                  ) : !f.autofixable ? <span className="muted">僅標記</span> : null}
                </header>
                <p>{studentMessage(f)}</p>
                <div className="finding-meta">
                  {categoryLabel(f)}
                  {` · ${locationLabel(f)}`}
                  {f.display_current ? <> · 目前：{f.display_current}</> : null}
                  {f.display_expected ? <> · 學校規定：{f.display_expected}</> : null}
                </div>
                {howToFix(f) ? <p className="finding-howto">在 Word 裡怎麼改：{howToFix(f)}</p> : null}
                {(f.technical_current || f.technical_expected || f.technical_message) ? (
                  <div className="finding-tech" onClick={(ev) => ev.stopPropagation()}>
                    <button
                      className="btn btn-ghost btn-sm"
                      type="button"
                      aria-expanded={!!openTech[f.id]}
                      onClick={() => setOpenTech((prev) => ({ ...prev, [f.id]: !prev[f.id] }))}
                    >
                      技術細節 {openTech[f.id] ? "▴" : "▾"}
                    </button>
                    {openTech[f.id] ? (
                      <pre className="finding-tech-body">
                        {[
                          f.technical_message ? `原始說明：${f.technical_message}` : "",
                          f.technical_current ? `原始目前值：${f.technical_current}` : "",
                          f.technical_expected ? `原始規則值：${f.technical_expected}` : "",
                        ].filter(Boolean).join("\n")}
                      </pre>
                    ) : null}
                  </div>
                ) : null}
                {!f.autofixable && Array.isArray(f.manual_guide) && f.manual_guide.length ? (
                  <div className="manual-guide" onClick={(ev) => ev.stopPropagation()}>
                    <button
                      className="btn btn-ghost btn-sm manual-guide-toggle"
                      type="button"
                      aria-expanded={!!openGuides[f.id]}
                      onClick={() => setOpenGuides((prev) => ({ ...prev, [f.id]: !prev[f.id] }))}
                    >
                      Word 手動處理步驟 {openGuides[f.id] ? "▴" : "▾"}
                    </button>
                    {openGuides[f.id] ? (
                      <ol className="manual-guide-list">
                        {f.manual_guide.map((step, index) => (
                          <li key={`${f.id}-guide-${index}`}>{step}</li>
                        ))}
                      </ol>
                    ) : null}
                  </div>
                ) : null}
              </article>
            ))}
            </>
            )}
            <div className="workspace-oral">
              <OralPanel unlockEpoch={unlockEpoch} onNeedUnlock={requestUnlock} paymentsEnabled={paymentsEnabled} />
            </div>
          </aside>
        </div>
      ) : null}
      {!job ? (
        <footer className="site-footer">
          <a href="/">免費健檢</a>
          <a href="/guide">使用說明</a>
          <a href="/pricing">價格與訂單</a>
          <a href="/oral">口試練習</a>
          <a href="/schools/">論文資料庫</a>
          <a href="/topics/">論文主題</a>
          <a href="/formats/">各校論文格式檢查</a>
          <a href="/about">關於本站</a>
          <a href="/privacy">隱私權說明</a>
          <a href="/terms">服務條款</a>
        </footer>
      ) : null}
      </div>
    </div>
  );
}
