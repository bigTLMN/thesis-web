export const BUILTIN_PROFILE_IDS = [
  "tw-thesis-default",
  "ntu-thesis",
  "nthu-thesis",
  "nycu-thesis",
  "ncku-thesis",
  "nccu-thesis",
  "nchu-thesis",
  "nsysu-thesis",
  "ncu-thesis",
  "ccu-thesis",
  "ntnu-thesis",
  "ntust-thesis",
  "ntut-thesis",
];

export const SCHOOL_PROFILE_BY_NAME = {
  國立臺灣大學: "ntu-thesis",
  國立清華大學: "nthu-thesis",
  國立陽明交通大學: "nycu-thesis",
  國立成功大學: "ncku-thesis",
  國立政治大學: "nccu-thesis",
  國立中興大學: "nchu-thesis",
  國立中山大學: "nsysu-thesis",
  國立中央大學: "ncu-thesis",
  國立中正大學: "ccu-thesis",
  國立臺灣師範大學: "ntnu-thesis",
  國立臺灣科技大學: "ntust-thesis",
  國立臺北科技大學: "ntut-thesis",
};

export const PROFILE_HINT_LABEL = {
  "tw-thesis-default": "台灣碩論常見預設",
  "ntu-thesis": "台大 NTU 參考預設",
  "nthu-thesis": "清大 NTHU 參考預設",
  "nycu-thesis": "陽明交大 NYCU 參考預設",
  "ncku-thesis": "成大 NCKU 參考預設",
  "nccu-thesis": "政大 NCCU 參考預設",
  "nchu-thesis": "中興 NCHU 參考預設",
  "nsysu-thesis": "中山 NSYSU 參考預設",
  "ncu-thesis": "中央 NCU 參考預設",
  "ccu-thesis": "中正 CCU 參考預設",
  "ntnu-thesis": "臺師大 NTNU 參考預設",
  "ntust-thesis": "臺科大 NTUST 參考預設",
  "ntut-thesis": "北科大 NTUT 參考預設",
};

export const FILE_RETENTION_NOTE =
  "上傳的論文檔案會在 7 天後由系統每日自動清除；你也可以隨時按『刪除檔案』立即刪除。原檔不會被覆寫。全程由系統自動檢查，不會人工查閱上傳檔案。";

export const FILE_PRIVACY_SUMMARY = [
  "自動檢查，無人工查閱",
  "原檔保留",
  "7 天後清除",
];

export const PAYMENT_COMING_SOON_NOTE =
  "目前尚未開放線上付款，付費方案即將開放；付款方式、發票開立與退款方式會在開放付款時於本站公告。免費健檢不受影響，可直接使用。";

const SCHOOL_ID_RE = /^s-[0-9a-f]+$/i;

export function readSchoolQuery() {
  try {
    return String(new URLSearchParams(window.location.search).get("school") || "").trim();
  } catch {
    return "";
  }
}

export function readPresetQuery() {
  try {
    const value = String(new URLSearchParams(window.location.search).get("preset") || "").trim();
    return BUILTIN_PROFILE_IDS.includes(value) ? value : "";
  } catch {
    return "";
  }
}

export function resolvePresetQuery(raw, profiles) {
  const value = String(raw || "").trim();
  if (!BUILTIN_PROFILE_IDS.includes(value)) return null;
  const loaded = (profiles || []).find((item) => item?.id === value);
  const label = String(loaded?.name || PROFILE_HINT_LABEL[value] || value);
  return { profileId: value, schoolName: "", hint: `已預選『${label}』，可依系所規範微調。` };
}

export function resolveSchoolPreset(raw, nameMap, profiles) {
  const value = String(raw || "").trim();
  if (!value) return null;
  const knownIds = new Set([
    ...BUILTIN_PROFILE_IDS,
    ...((profiles || []).map((item) => item?.id).filter(Boolean)),
  ]);
  if (knownIds.has(value)) {
    return { profileId: value, schoolName: "", hint: "" };
  }

  let schoolName = "";
  if (SCHOOL_ID_RE.test(value)) {
    schoolName = String((nameMap && nameMap[value]) || "").trim();
    if (!schoolName) return null;
  } else if (/[\u4e00-\u9fff]/.test(value) && value.length <= 40) {
    schoolName = value;
  } else {
    return null;
  }

  const profileId = SCHOOL_PROFILE_BY_NAME[schoolName] || "tw-thesis-default";
  const presetLabel = PROFILE_HINT_LABEL[profileId] || PROFILE_HINT_LABEL["tw-thesis-default"];
  const hint =
    profileId === "tw-thesis-default"
      ? `已帶入『${schoolName}』：目前沒有該校專屬預設，已先套用『台灣碩論常見預設』，可依系所規範複製／微調。`
      : `已依${schoolName}頁面預選『${presetLabel}』，可依系所規範微調。`;
  return { profileId, schoolName, hint };
}
