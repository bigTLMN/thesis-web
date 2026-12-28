import { useEffect, useMemo, useRef, useState } from "react";
import {
  buildResultShareData,
  buildResultSummaryText,
  copyTextWithFallback,
  downloadBlob,
  renderResultSharePngBlob,
} from "./resultShare.js";
import { trackEvent } from "./tracking.js";

export default function ResultSharePanel({ healthScore, counts, profileLabel, preset }) {
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState("");
  const timerRef = useRef(null);
  const data = useMemo(
    () => buildResultShareData({ healthScore, counts, profileLabel }),
    [healthScore, counts, profileLabel]
  );

  useEffect(() => () => clearTimeout(timerRef.current), []);

  function showFeedback(message) {
    setFeedback(message);
    clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => setFeedback(""), 4000);
  }

  async function onDownload() {
    if (busy) return;
    setBusy("download");
    try {
      const blob = await renderResultSharePngBlob(data);
      downloadBlob(blob, "thesis-format-check-result.png");
      showFeedback("已下載結果圖（PNG）");
      trackEvent("result_png_downloaded", { preset });
    } catch {
      showFeedback("無法產生結果圖，請改用「複製摘要分享」");
    } finally {
      setBusy("");
    }
  }

  async function onCopy() {
    if (busy) return;
    setBusy("copy");
    try {
      const ok = await copyTextWithFallback(buildResultSummaryText(data));
      showFeedback(ok ? "已複製結果摘要，可貼給同學分享" : "複製失敗，請手動選取摘要文字");
      if (ok) trackEvent("result_summary_copied", { preset });
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="result-share" aria-labelledby="result-share-title">
      <div className="result-share-head">
        <h3 id="result-share-title">分享健檢結果</h3>
        <p className="result-share-note">只包含分數、問題數量與檢查規則，不含檔名或論文內容。</p>
      </div>
      <div className="result-share-actions">
        <button
          className="btn btn-secondary"
          type="button"
          data-testid="result-download-png"
          disabled={Boolean(busy)}
          onClick={onDownload}
        >
          下載結果圖（PNG）
        </button>
        <button
          className="btn btn-secondary"
          type="button"
          data-testid="result-copy-summary"
          disabled={Boolean(busy)}
          onClick={onCopy}
        >
          複製摘要分享
        </button>
      </div>
      <p className="result-share-feedback" role="status" aria-live="polite" data-testid="result-share-feedback">
        {feedback}
      </p>
    </section>
  );
}
