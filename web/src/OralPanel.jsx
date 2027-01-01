import { useEffect, useRef, useState } from "react";
import { api } from "./api.js";

function isOralFile(file) {
  if (!file) return false;
  const name = (file.name || "").toLowerCase();
  return name.endsWith(".docx") || name.endsWith(".txt");
}

export default function OralPanel({ unlockEpoch = 0, onNeedUnlock, paymentsEnabled = false }) {
  const [text, setText] = useState("");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const lastPayloadRef = useRef(null);
  const fileRef = useRef(null);

  async function generate(payload) {
    lastPayloadRef.current = payload;
    setBusy(true);
    setError("");
    try {
      let data;
      if (payload.file) {
        const fd = new FormData();
        fd.append("file", payload.file);
        data = await api("/api/oral/generate", { method: "POST", body: fd });
      } else {
        data = await api("/api/oral/generate", {
          method: "POST",
          body: JSON.stringify({ text: payload.text }),
        });
      }
      setResult(data);
    } catch (err) {
      setError(err.message || "無法產生口試題目，請稍後再試");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!unlockEpoch || !lastPayloadRef.current) return;
    generate(lastPayloadRef.current);
  }, [unlockEpoch]);

  async function onSubmit(ev) {
    ev.preventDefault();
    setResult(null);
    lastPayloadRef.current = null;
    if (file) {
      if (!isOralFile(file)) {
        setError("口試模擬只接受 .docx 或 .txt");
        return;
      }
      await generate({ file });
      return;
    }
    const trimmed = text.trim();
    if (trimmed) {
      await generate({ text: trimmed });
      return;
    }
    setError("請貼上論文摘要或章節文字，或上傳 .docx／.txt");
  }

  const questions = result?.questions || [];
  const lockedCount = questions.filter((item) => item.locked).length;

  return (
    <section className="oral-panel" aria-labelledby="oral-panel-title">
      <h2 id="oral-panel-title">口試 Q&A 模擬器</h2>
      <p className="landing-block-lead">
        免費顯示 3 題完整內容，其餘題目需解鎖。
      </p>
      <form className="oral-form" onSubmit={onSubmit}>
        <label className="field-label" htmlFor="oral-text">論文摘要或章節文字</label>
        <textarea
          id="oral-text"
          rows={6}
          value={text}
          disabled={busy || !!file}
          maxLength={200000}
          placeholder="貼上摘要、研究方法或主要發現…"
          onChange={(e) => setText(e.target.value)}
        />
        <label className="field-label oral-file-label" htmlFor="oral-file">或上傳 .docx／.txt</label>
        <div className="oral-file-row">
          <div className="oral-file-picker">
            <input
              ref={fileRef}
              id="oral-file"
              className="oral-file-input"
              disabled={busy}
              type="file"
              accept=".docx,.txt,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
            <label className="btn btn-secondary oral-file-btn" htmlFor="oral-file">
              選擇檔案
            </label>
          </div>
          <span className="oral-file-status" role="status">
            {file ? file.name : text.trim() ? "將送出貼上的文字" : "尚未選擇檔案"}
          </span>
          {file && (
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => {
              fileRef.current.value = "";
              setFile(null);
              setError("");
            }}>
              移除檔案
            </button>
          )}
        </div>
        <button className="btn btn-primary" type="submit" disabled={busy}>
          {busy ? "產生題目中…" : "產生口試題目"}
        </button>
      </form>
      {error ? <div role="alert" className="banner banner-error">{error}</div> : null}
      {result ? (
        <div className="oral-result">
          <p className="oral-result-meta">
            {result.unlocked
              ? `已顯示完整 ${result.total || questions.length} 題`
              : `免費顯示 ${result.free_count || 3} 題，其餘 ${lockedCount} 題已鎖定`}
          </p>
          <div className="oral-question-list">
            {questions.map((item) => (
              item.locked ? (
                <article key={item.number} className="oral-card is-locked">
                  <h3>第 {item.number} 題 · {item.category}</h3>
                  <p>此題完整內容已鎖定。解鎖後可查看題目、提問意圖與答題要點。</p>
                  <button
                    className="btn btn-secondary"
                    type="button"
                    disabled={!paymentsEnabled}
                    onClick={() => {
                      if (!paymentsEnabled) return;
                      onNeedUnlock?.();
                    }}
                  >
                    {paymentsEnabled ? "升級解鎖" : "即將開放"}
                  </button>
                </article>
              ) : (
                <article key={item.number} className="oral-card">
                  <h3>第 {item.number} 題 · {item.category}</h3>
                  <p className="oral-question">{item.question}</p>
                  <p><strong>提問意圖：</strong>{item.intent}</p>
                  <p><strong>答題要點</strong></p>
                  <ul>
                    {(item.answer_points || []).map((point) => (
                      <li key={point}>{point}</li>
                    ))}
                  </ul>
                </article>
              )
            ))}
          </div>
          {!result.unlocked ? (
            <div className="oral-upgrade">
              <p>解鎖後可查看完整 15 題。請選擇 NT$149 單次修復或 NT$399 論文季方案。</p>
              <button
                className="btn btn-primary"
                type="button"
                disabled={!paymentsEnabled}
                onClick={() => {
                  if (!paymentsEnabled) return;
                  onNeedUnlock?.();
                }}
              >
                {paymentsEnabled ? "前往解鎖" : "即將開放"}
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
