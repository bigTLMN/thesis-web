export const GUIDE_STEPS = [
  {
    id: "rule",
    index: "①",
    title: "選擇規則",
    body: "選擇學校或系所規則",
  },
  {
    id: "upload",
    index: "②",
    title: "上傳論文",
    body: "Word .docx，最大 25 MB",
  },
  {
    id: "result",
    index: "③",
    title: "查看結果",
    body: "查看健康分數與修改建議",
  },
];

export const LANDING_PAIN_POINTS = [
  {
    id: "deadline",
    title: "送印前才發現格式不符",
    body: "邊界、字級、行距或標題層級只要有一項沒對上系所規範，口試本與正式本就可能被退回重排。",
  },
  {
    id: "manual",
    title: "手動逐段調整耗時又容易漏",
    body: "Word 樣式、標點全半形與章節編號常常散落在不同段落，人工檢查很難一次看完。",
  },
  {
    id: "school-diff",
    title: "各校規定看起來相近，細節卻不同",
    body: "同樣是碩論，各校的邊界與行距預設並不一致，套錯範本就會整份重來。",
  },
];

export const LANDING_SCHOOLS = [
  {
    id: "tw-thesis-default",
    name: "台灣碩論常見預設",
    note: "內建通用規則，可依系所規範微調",
  },
  {
    id: "ntu-thesis",
    formatSlug: "ntu",
    name: "台大 NTU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "nthu-thesis",
    formatSlug: "nthu",
    name: "清大 NTHU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "nycu-thesis",
    formatSlug: "nycu",
    name: "陽明交大 NYCU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "ncku-thesis",
    formatSlug: "ncku",
    name: "成大 NCKU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "nccu-thesis",
    formatSlug: "nccu",
    name: "政大 NCCU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "nchu-thesis",
    formatSlug: "nchu",
    name: "中興 NCHU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "nsysu-thesis",
    formatSlug: "nsysu",
    name: "中山 NSYSU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "ncu-thesis",
    formatSlug: "ncu",
    name: "中央 NCU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "ccu-thesis",
    formatSlug: "ccu",
    name: "中正 CCU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "ntnu-thesis",
    formatSlug: "ntnu",
    name: "臺師大 NTNU",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "ntust-thesis",
    formatSlug: "ntust",
    name: "臺科大 NTUST",
    note: "參考預設，可依系所規範微調",
  },
  {
    id: "ntut-thesis",
    formatSlug: "ntut",
    name: "北科大 NTUT",
    note: "參考預設，可依系所規範微調",
  },
];

export const LANDING_EXAMPLES = [
  {
    id: "margin",
    title: "邊界與字型",
    before: "上邊界 2.0 cm、中文使用新細明體，與常見碩論預設不符。",
    after: "依所選規則改回建議邊界，並將中文字型對齊標楷體。",
  },
  {
    id: "heading",
    title: "標題層級",
    before: "章標題字級過小，且未套用一致的標題樣式。",
    after: "依規則調整可安全修復的標題字級與粗體，其餘項目列入手動步驟。",
  },
  {
    id: "punct",
    title: "中文標點",
    before: "中文句子夾雜半形逗號與句號。",
    after: "在可判斷的範圍內改為全形標點，無法自動判斷的項目只標記。",
  },
];

export const LANDING_FAQ = [
  {
    id: "free",
    question: "免費健檢包含哪些內容？",
    answer: "上傳 .docx 後即可看到問題清單、健康分數與結構統計。免費方案不會提供修復檔下載。",
  },
  {
    id: "unlock",
    question: "何時需要付費解鎖？",
    answer: "若要一鍵自動修復並下載修好的 .docx，可選擇單次修復 NT$149，或論文季無限次 NT$399。",
  },
  {
    id: "school",
    question: "各校預設是否等於系所正式規範？",
    answer: "台大、清大、陽明交大、成大、政大皆為參考預設，可依系所規範微調後再健檢。",
  },
  {
    id: "privacy",
    question: "論文檔案會保存多久？",
    answer: "免帳號即可使用。上傳檔案會在 7 天後自動清除，原檔不會被覆寫。",
  },
  {
    id: "oral",
    question: "口試模擬題如何計費？",
    answer: "可貼上摘要或上傳 .docx／.txt。免費可看前 3 題完整內容，其餘 12 題需解鎖後顯示，付費後共 15 題。",
  },
];

export const LANDING_PLANS = [
  {
    id: "free_check",
    planId: null,
    name: "免費健檢",
    priceLabel: "NT$0",
    priceTwd: 0,
    summary: "上傳後即可查看問題清單與健康分數。",
    scope: "免費檢查格式",
    icon: "search",
    features: ["格式問題清單", "健康分數與統計", "修復檔下載鎖定"],
    compare: [
      { id: "issues", label: "格式問題與健康分數", included: true },
      { id: "autofix", label: "一鍵自動修復", included: false },
      { id: "download", label: "修復檔下載", included: false },
    ],
    cta: "開始免費健檢",
  },
  {
    id: "single_fix",
    planId: "single_fix",
    name: "單次修復",
    priceLabel: "NT$149",
    priceTwd: 149,
    summary: "解鎖單一文件的一鍵修復與修復檔下載。",
    scope: "單一文件",
    icon: "wrench",
    features: ["綁定目前這份文件", "一鍵自動修復", "下載修好的 .docx"],
    compare: [
      { id: "issues", label: "格式問題與健康分數", included: true },
      { id: "autofix", label: "一鍵自動修復", included: true },
      { id: "download", label: "修復檔下載", included: true },
    ],
    cta: "選擇單次修復",
  },
  {
    id: "season_pass",
    planId: "season_pass",
    name: "論文季無限次",
    priceLabel: "NT$399",
    priceTwd: 399,
    summary: "有效期間內可無限次一鍵修復並下載修復檔。",
    scope: "有效期間不限文件",
    icon: "infinity",
    features: ["期間內不限文件次數", "一鍵自動修復", "口試 15 題完整內容"],
    compare: [
      { id: "issues", label: "格式問題與健康分數", included: true },
      { id: "autofix", label: "一鍵自動修復", included: true },
      { id: "download", label: "修復檔下載", included: true },
      { id: "oral", label: "口試 15 題完整內容", included: true },
    ],
    cta: "選擇論文季方案",
  },
];

export const FILE_RETENTION_NOTE =
  "上傳的論文檔案會在 7 天後由系統每日自動清除；你也可以隨時按『刪除檔案』立即刪除。原檔不會被覆寫。全程由系統自動檢查，不會人工查閱上傳檔案。";

export const FILE_PRIVACY_SUMMARY = [
  "自動檢查，無人工查閱",
  "原檔保留",
  "7 天後清除",
];

export const PAYMENT_COMING_SOON_NOTE =
  "目前尚未開放線上付款，付費方案即將開放；付款方式、發票開立與退款方式會在開放付款時於本站公告。免費健檢不受影響，可直接使用。";

export const landingData = {
  steps: GUIDE_STEPS,
  painPoints: LANDING_PAIN_POINTS,
  schools: LANDING_SCHOOLS,
  examples: LANDING_EXAMPLES,
  faq: LANDING_FAQ,
  plans: LANDING_PLANS,
};
