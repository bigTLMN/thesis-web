const CATEGORY_LABELS = {
  page: "頁面與邊界",
  fonts: "字型",
  font: "字型",
  styles: "樣式",
  headings: "標題",
  heading: "標題",
  body: "內文",
  punct: "標點與空白",
  paragraph: "段落",
  sections: "分節與頁碼",
  fields: "目錄與頁碼欄位",
  captions: "圖表標題",
  citations: "文獻引用",
  preserve: "表格、圖片與公式",
};

const SEVERITY_LABELS = {
  error: "錯誤",
  warn: "警告",
  info: "提醒",
};

export function categoryLabel(finding) {
  return finding?.category_label || CATEGORY_LABELS[finding?.category] || "其他";
}

export function severityLabel(finding) {
  return finding?.severity_label || SEVERITY_LABELS[finding?.severity] || "提醒";
}

export function locationLabel(finding) {
  if (finding?.location_label) return finding.location_label;
  const paragraph = finding?.location?.paragraph;
  if (typeof paragraph === "number") return `第 ${paragraph + 1} 段`;
  const section = finding?.location?.section;
  if (typeof section === "number") return `第 ${section + 1} 節`;
  return "整份文件";
}

export function studentMessage(finding) {
  return finding?.student_message || finding?.message || "";
}

export function howToFix(finding) {
  return finding?.how_to_fix || "";
}

export function displayParagraphNumber(index) {
  if (typeof index !== "number") return "";
  return String(index + 1);
}
