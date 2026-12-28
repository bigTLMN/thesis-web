import { landingData, PAYMENT_COMING_SOON_NOTE } from "./landingData.js";

export default function LandingSections({
  onSelectPlan,
  busy,
  showIntro = true,
  showPlans = true,
  paymentsEnabled = false,
}) {
  return (
    <div className="landing-sections">
      {showIntro ? (
      <>
      <section className="landing-block" aria-labelledby="landing-pain-title">
        <h2 id="landing-pain-title">為什麼要先做格式健檢</h2>
        <p className="landing-block-lead">先確認問題再決定是否修復，避免送印前才發現整份版面需要重排。</p>
        <div className="landing-card-grid">
          {landingData.painPoints.map((item) => (
            <article key={item.id} className="landing-card">
              <h3>{item.title}</h3>
              <p>{item.body}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="landing-block" aria-labelledby="landing-school-title">
        <h2 id="landing-school-title">支援各校格式清單</h2>
        <p className="landing-block-lead">對齊目前內建規則。各校項目皆為參考預設，可依系所規範微調。</p>
        <ul className="landing-school-list">
          {landingData.schools.map((school) => (
            <li key={school.id}>
              <h3>{school.name}</h3>
              <p>{school.note}</p>
              {school.formatSlug ? (
                <a className="landing-school-format-link" href={`/formats/${school.formatSlug}/`}>
                  {school.name}論文格式檢查
                </a>
              ) : null}
            </li>
          ))}
        </ul>
        <p className="landing-block-lead">
          <a href="/formats/">查看各校論文格式檢查頁</a>
        </p>
      </section>

      <section className="landing-block" aria-labelledby="landing-example-title">
        <h2 id="landing-example-title">範例前後對照</h2>
        <p className="landing-block-lead">以下為格式錯誤與自動修復後的示意，實際結果依文件與所選規則而定。</p>
        <div className="landing-example-list">
          {landingData.examples.map((item) => (
            <article key={item.id} className="landing-example">
              <h3>{item.title}</h3>
              <div className="landing-compare">
                <div>
                  <p className="landing-compare-label">格式錯誤</p>
                  <p>{item.before}</p>
                </div>
                <div>
                  <p className="landing-compare-label">自動修復後</p>
                  <p>{item.after}</p>
                </div>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="landing-block" aria-labelledby="landing-faq-title">
        <h2 id="landing-faq-title">常見問題</h2>
        <div className="landing-faq-list">
          {landingData.faq.map((item) => (
            <article key={item.id} className="landing-faq-item">
              <h3>{item.question}</h3>
              <p>{item.answer}</p>
            </article>
          ))}
        </div>
      </section>
      </>
      ) : null}

      {showPlans ? (
      <section className="landing-block" id="landing-plans" aria-labelledby="landing-plan-title">
        <h2 id="landing-plan-title">價格方案</h2>
        <p className="landing-block-lead">免費健檢可先看問題清單；需要一鍵修復與下載時再解鎖。</p>
        {paymentsEnabled ? null : <p className="landing-block-lead">{PAYMENT_COMING_SOON_NOTE}</p>}
        <div className="landing-plan-grid">
          {landingData.plans.map((plan) => {
            const paidLocked = Boolean(plan.planId) && !paymentsEnabled;
            return (
              <article key={plan.id} className={`landing-plan-card ${plan.planId ? "is-paid" : ""}`}>
                <h3>{plan.name}</h3>
                <p className="landing-plan-price">{plan.priceLabel}</p>
                <p>{plan.summary}</p>
                <ul>
                  {plan.features.map((feature) => (
                    <li key={feature}>{feature}</li>
                  ))}
                </ul>
                <button
                  className={plan.planId ? "btn btn-primary" : "btn btn-secondary"}
                  type="button"
                  disabled={Boolean(busy) || paidLocked}
                  onClick={() => {
                    if (paidLocked) return;
                    onSelectPlan?.(plan);
                  }}
                >
                  {paidLocked ? "即將開放" : plan.cta}
                </button>
              </article>
            );
          })}
        </div>
      </section>
      ) : null}
    </div>
  );
}
