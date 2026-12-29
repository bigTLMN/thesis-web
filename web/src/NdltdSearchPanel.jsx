import { useEffect, useMemo, useState } from "react";

const PAGE_SIZE = 10;
const INDEX_UNAVAILABLE = "論文索引資料庫尚未就緒，請稍後再試。你仍可先查看全臺校系論文統計。";

function safeUrl(url) {
  const value = String(url || "").trim();
  if (!/^https:\/\//i.test(value)) return "";
  return value;
}

export default function NdltdSearchPanel() {
  const [advisor, setAdvisor] = useState("");
  const [keyword, setKeyword] = useState("");
  const [school, setSchool] = useState("");
  const [department, setDepartment] = useState("");
  const [schools, setSchools] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [offset, setOffset] = useState(0);
  const [submitted, setSubmitted] = useState(null);
  const [indexReady, setIndexReady] = useState(null);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/ndltd/status")
      .then(async (res) => {
        if (!res.ok) return { ready: false };
        return res.json();
      })
      .then((data) => {
        if (cancelled) return null;
        const ready = Boolean(data?.ready);
        setIndexReady(ready);
        if (!ready) {
          setError(INDEX_UNAVAILABLE);
          return null;
        }
        return fetch("/api/ndltd/schools?include_departments=false").then(async (res) => {
          if (!res.ok) return null;
          return res.json();
        });
      })
      .then((data) => {
        if (!cancelled && data?.schools) setSchools(data.schools);
      })
      .catch(() => {
        if (!cancelled) {
          setIndexReady(false);
          setError(INDEX_UNAVAILABLE);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!school || indexReady !== true) {
      setDepartments([]);
      setDepartment("");
      return undefined;
    }
    let cancelled = false;
    fetch(`/api/ndltd/schools?school=${encodeURIComponent(school)}`)
      .then(async (res) => {
        if (!res.ok) return null;
        return res.json();
      })
      .then((data) => {
        if (!cancelled) setDepartments(data?.departments || []);
      })
      .catch(() => {
        if (!cancelled) setDepartments([]);
      });
    return () => {
      cancelled = true;
    };
  }, [school, indexReady]);

  const canSearch = useMemo(
    () => Boolean(advisor.trim() || keyword.trim() || school || department),
    [advisor, keyword, school, department],
  );
  const searchDisabled = busy || indexReady !== true;

  function currentFilters() {
    return {
      keyword: keyword.trim(),
      advisor: advisor.trim(),
      school,
      department,
    };
  }

  async function runSearch(nextOffset = 0, filters = null) {
    if (indexReady !== true) {
      setError(INDEX_UNAVAILABLE);
      return;
    }
    const active = filters || submitted || currentFilters();
    const canSearchActive = Boolean(active.advisor || active.keyword || active.school || active.department);
    if (!canSearchActive) {
      setError("請至少輸入指導教授、關鍵字，或選擇學校／系所。");
      return;
    }
    if (active.keyword && active.keyword.length <= 2 && !active.advisor && !active.school && !active.department) {
      setError("關鍵字僅 1～2 字時，請同時選擇學校、系所或輸入指導教授。");
      return;
    }
    setBusy(true);
    setError("");
    const params = new URLSearchParams();
    if (active.keyword) params.set("q", active.keyword);
    if (active.advisor) params.set("advisor", active.advisor);
    if (active.school) params.set("school", active.school);
    if (active.department) params.set("department", active.department);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(nextOffset));
    try {
      const res = await fetch(`/api/ndltd/search?${params.toString()}`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setResult(null);
        setSubmitted(null);
        setError(typeof data.detail === "string" ? data.detail : "查詢失敗，請稍後再試。");
        return;
      }
      setResult(data);
      setOffset(nextOffset);
      setSubmitted(active);
    } catch {
      setResult(null);
      setSubmitted(null);
      setError("目前無法連線查詢服務，請稍後再試。");
    } finally {
      setBusy(false);
    }
  }

  const total = result?.total || 0;
  const totalLabel = result?.total_capped ? `至少 ${total}` : `共 ${total}`;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <section className="landing-block ndltd-panel" id="ndltd-search" aria-labelledby="ndltd-search-title">
      <h2 id="ndltd-search-title">指導教授歷屆論文／研究主題查詢</h2>
      <p className="landing-block-lead">
        依國家圖書館開放書目，查詢指導教授歷屆論文與研究主題。資料涵蓋近年學年度，僅提供書目資訊。
        <a href="/schools/"> 查看全臺校系論文統計</a>
      </p>
      <form
        className="ndltd-form"
        onSubmit={(ev) => {
          ev.preventDefault();
          runSearch(0, currentFilters());
        }}
      >
        <label>
          指導教授
          <input
            type="search"
            maxLength={100}
            value={advisor}
            onChange={(ev) => setAdvisor(ev.target.value)}
            placeholder="請輸入完整姓名"
            autoComplete="off"
            disabled={indexReady === false}
          />
        </label>
        <label>
          關鍵字
          <input
            type="search"
            maxLength={100}
            value={keyword}
            onChange={(ev) => setKeyword(ev.target.value)}
            placeholder="論文題目或研究主題"
            autoComplete="off"
            disabled={indexReady === false}
          />
        </label>
        <label>
          學校
          <select
            value={school}
            onChange={(ev) => {
              setSchool(ev.target.value);
              setDepartment("");
            }}
            disabled={indexReady !== true}
          >
            <option value="">全部學校</option>
            {schools.map((item) => (
              <option key={item.school} value={item.school}>
                {item.school}
              </option>
            ))}
          </select>
        </label>
        <label>
          系所
          <select
            value={department}
            onChange={(ev) => setDepartment(ev.target.value)}
            disabled={!school || indexReady !== true}
          >
            <option value="">全部系所</option>
            {departments.map((item) => (
              <option key={item.department} value={item.department}>
                {item.department}
              </option>
            ))}
          </select>
        </label>
        <button className="btn btn-primary" type="submit" disabled={searchDisabled}>
          {busy ? "查詢中…" : "查詢"}
        </button>
      </form>
      {error ? <p className="banner banner-error">{error}</p> : null}
      {result ? (
        <div className="ndltd-results">
          <p className="muted">
            {totalLabel} 筆，第 {page} / {pageCount} 頁
          </p>
          <ul className="ndltd-result-list">
            {(result.results || []).map((item) => {
              const href = safeUrl(item.url);
              return (
                <li key={item.id}>
                  <strong>{item.title_zh || item.title_en || "（無題名）"}</strong>
                  <span>
                    {item.school} · {item.department} · {item.year} 學年度 · {item.degree}
                  </span>
                  <span>指導教授：{item.advisor || "未著錄"}</span>
                  {href ? (
                    <a href={href} target="_blank" rel="noopener noreferrer">
                      書目連結
                    </a>
                  ) : null}
                </li>
              );
            })}
          </ul>
          <div className="ndltd-pager">
            <button
              className="btn btn-secondary"
              type="button"
              disabled={busy || offset <= 0}
              onClick={() => runSearch(Math.max(0, offset - PAGE_SIZE), submitted)}
            >
              上一頁
            </button>
            <button
              className="btn btn-secondary"
              type="button"
              disabled={busy || offset + PAGE_SIZE >= total}
              onClick={() => runSearch(offset + PAGE_SIZE, submitted)}
            >
              下一頁
            </button>
          </div>
          <div className="ndltd-cta">
            <p>找到參考方向後，可先用免費格式健檢檢查自己的論文檔案。</p>
            <a className="btn btn-primary" href="#upload">
              免費 5 秒格式健檢
            </a>
          </div>
          {result.attribution ? <p className="muted ndltd-attribution">{result.attribution}</p> : null}
        </div>
      ) : null}
    </section>
  );
}
