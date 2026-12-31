import { landingData, PAYMENT_COMING_SOON_NOTE } from "./landingData.js";

function IconGradCap() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M3.4 10.2 12 5.6l8.6 4.6L12 14.8 3.4 10.2Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M7.2 12.2v3.4c0 1.5 2.1 2.8 4.8 2.8s4.8-1.3 4.8-2.8v-3.4" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
      <path d="M20.6 10.4v5.2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function IconUploadDoc() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7.2 3.8h6.1L17.8 8.2v11.2c0 .7-.5 1.2-1.2 1.2H7.2c-.7 0-1.2-.5-1.2-1.2V5c0-.7.5-1.2 1.2-1.2Z" stroke="currentColor" strokeWidth="1.6" />
      <path d="M13.2 3.9V8h4.3" stroke="currentColor" strokeWidth="1.6" />
      <path d="M12 16.4V10.8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      <path d="m9.5 13.1 2.5-2.5 2.5 2.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconDocSearch() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7 3.8h6.2L17.4 8v8.2" stroke="currentColor" strokeWidth="1.6" />
      <path d="M13.1 3.9V8h4.1" stroke="currentColor" strokeWidth="1.6" />
      <path d="M7 3.8c-.7 0-1.2.5-1.2 1.2v14c0 .7.5 1.2 1.2 1.2h5.2" stroke="currentColor" strokeWidth="1.6" />
      <circle cx="15.4" cy="16.2" r="2.6" stroke="currentColor" strokeWidth="1.6" />
      <path d="m17.3 18.1 2.1 2.1" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function IconDoc() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7.2 3.8h6.1L17.8 8.2v11.2c0 .7-.5 1.2-1.2 1.2H7.2c-.7 0-1.2-.5-1.2-1.2V5c0-.7.5-1.2 1.2-1.2Z" stroke="currentColor" strokeWidth="1.6" />
      <path d="M13.2 3.9V8h4.3" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

function IconCheck() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="7" stroke="currentColor" strokeWidth="1.4" />
      <path d="M4.8 8.1 7 10.2 11.2 5.8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconDocWrench() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M7 3.8h6.2L17.4 8v4.2" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M13.1 3.9V8h4.1" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M7 3.8c-.7 0-1.2.5-1.2 1.2v14c0 .7.5 1.2 1.2 1.2h4.4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M14.2 14.1a2.3 2.3 0 0 1 3.2 3.2l2.4 2.4-1.3 1.3-2.4-2.4a2.3 2.3 0 0 1-3.2-3.2l1.1 1.1 1.3-1.3-1.1-1.1Z" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconInfinity() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M18.178 8c5.096 0 5.096 8 0 8-5.095 0-7.133-8-12.739-8-4.585 0-4.585 8 0 8 5.606 0 7.644-8 12.74-8Z" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconLock() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <rect x="3.2" y="7.1" width="9.6" height="6.4" rx="1.4" stroke="currentColor" strokeWidth="1.4" />
      <path d="M5.3 7.1V5.4a2.7 2.7 0 0 1 5.4 0v1.7" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  );
}

function IconInfo() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="6.2" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 7.2v4" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="8" cy="5.1" r="0.8" fill="currentColor" />
    </svg>
  );
}

const PLAN_TITLE_ICONS = {
  search: IconDocSearch,
  wrench: IconDocWrench,
  infinity: IconInfinity,
};

function IconCircleX() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="1.8" />
      <path d="m9 9 6 6M15 9l-6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function IconCircleCheck() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="1.8" />
      <path d="m8.2 12.2 2.5 2.5 5.1-5.4" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconChevronDown() {
  return (
    <svg className="guide-faq-chevron" width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="m6.5 9.5 5.5 5.5 5.5-5.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function IconStepArrow() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M5 12h14M13.5 6.5 19 12l-5.5 5.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

const STEP_ICONS = {
  rule: IconGradCap,
  upload: IconUploadDoc,
  result: IconDocSearch,
};

function GuideCta({ showExampleLink = true }) {
  return (
    <div className="guide-cta">
      <a className="btn btn-primary guide-cta-primary" href="/#upload">
        <IconUploadDoc />
        上傳論文，免費健檢
      </a>
      {showExampleLink ? (
        <a className="btn btn-secondary guide-cta-secondary" href="#landing-example-title">
          <IconDoc />
          查看範例對照
        </a>
      ) : null}
      {showExampleLink ? (
        <p className="guide-cta-trust">
          <IconCheck />
          免登入・原檔不覆寫
        </p>
      ) : null}
    </div>
  );
}

function GuideSteps() {
  return (
    <section className="landing-block" aria-labelledby="landing-pain-title">
      <h2 id="landing-pain-title">只要 3 步驟，找出論文格式問題。</h2>
      <ol className="guide-steps">
        {landingData.steps.map((step, index) => {
          const Icon = STEP_ICONS[step.id];
          return (
            <li key={step.id} className="guide-step-wrap">
              <article className="guide-step">
                <span className="guide-step-icon">
                  <Icon />
                </span>
                <div className="guide-step-copy">
                  <h3>
                    <span className="guide-step-index">{step.index}</span>
                    {step.title}
                  </h3>
                  <p>{step.body}</p>
                </div>
              </article>
              {index < landingData.steps.length - 1 ? (
                <span className="guide-step-arrow" aria-hidden="true">
                  <IconStepArrow />
                </span>
              ) : null}
            </li>
          );
        })}
      </ol>
      <GuideCta />
    </section>
  );
}

function SchoolList() {
  return (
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
  );
}

function ExampleList({ visual = false }) {
  return (
    <section className="landing-block" aria-labelledby="landing-example-title">
      <h2 id="landing-example-title">範例前後對照</h2>
      <p className="landing-block-lead">
        {visual
          ? "免費查看問題，解鎖後可自動修復與下載。以下為示意，實際結果依文件與所選規則而定。"
          : "以下為格式錯誤與自動修復後的示意，實際結果依文件與所選規則而定。"}
      </p>
      <div className="landing-example-list">
        {landingData.examples.map((item) => (
          <article key={item.id} className="landing-example">
            <h3>{item.title}</h3>
            <div className="landing-compare">
              <div className={visual ? "guide-compare-before" : undefined}>
                <p className="landing-compare-label">
                  {visual ? <IconCircleX /> : null}
                  {visual ? "修復前" : "格式錯誤"}
                </p>
                <p>{item.before}</p>
              </div>
              <div className={visual ? "guide-compare-after" : undefined}>
                <p className="landing-compare-label">
                  {visual ? <IconCircleCheck /> : null}
                  {visual ? "修復後" : "自動修復後"}
                </p>
                <p>{item.after}</p>
              </div>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function FaqList({ collapsible = false }) {
  return (
    <section className="landing-block" aria-labelledby="landing-faq-title">
      <h2 id="landing-faq-title">常見問題</h2>
      <div className="landing-faq-list">
        {landingData.faq.map((item) =>
          collapsible ? (
            <details key={item.id} className="landing-faq-item">
              <summary>
                <span>{item.question}</span>
                <IconChevronDown />
              </summary>
              <p>{item.answer}</p>
            </details>
          ) : (
            <article key={item.id} className="landing-faq-item">
              <h3>{item.question}</h3>
              <p>{item.answer}</p>
            </article>
          ),
        )}
      </div>
    </section>
  );
}

export default function LandingSections({
  onSelectPlan,
  busy,
  showIntro = true,
  showPlans = true,
  paymentsEnabled = false,
  guide = false,
  pricingPage = false,
}) {
  return (
    <div className="landing-sections">
      {showIntro ? (
      <>
      {guide ? (
        <GuideSteps />
      ) : (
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
      )}

      {guide ? <ExampleList visual /> : null}

      <SchoolList />

      {guide ? null : <ExampleList />}

      <FaqList collapsible={guide} />
      {guide ? <GuideCta showExampleLink={false} /> : null}
      </>
      ) : null}

      {showPlans ? (
      <section className="landing-block" id="landing-plans" aria-labelledby="landing-plan-title">
        {pricingPage ? (
          <>
            <h2 id="landing-plan-title" className="pricing-plans-title">價格方案</h2>
            {paymentsEnabled ? null : (
              <p className="pricing-status-note">
                <IconInfo />
                目前免費健檢開放中，付費方案即將推出。
              </p>
            )}
          </>
        ) : (
          <>
            <h2 id="landing-plan-title">價格方案</h2>
            <p className="landing-block-lead">免費健檢可先看問題清單；需要一鍵修復與下載時再解鎖。</p>
            {paymentsEnabled ? null : <p className="landing-block-lead">{PAYMENT_COMING_SOON_NOTE}</p>}
          </>
        )}
        <div className="landing-plan-grid">
          {landingData.plans.map((plan) => {
            const paidLocked = Boolean(plan.planId) && !paymentsEnabled;
            const TitleIcon = PLAN_TITLE_ICONS[plan.icon] || IconDocSearch;
            if (!pricingPage) {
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
            }
            return (
              <article
                key={plan.id}
                className={`landing-plan-card ${plan.planId ? "is-paid" : "is-free"} ${paidLocked ? "is-locked" : ""}`}
              >
                <div className="landing-plan-head">
                  <span className="landing-plan-icon">
                    <TitleIcon />
                  </span>
                  {plan.planId ? null : <span className="landing-plan-badge">可立即使用</span>}
                </div>
                <h3>{plan.name}</h3>
                <p className="landing-plan-price">{plan.priceLabel}</p>
                <p className="landing-plan-scope">{plan.scope}</p>
                <ul className="landing-plan-features">
                  {(plan.compare || []).map((item) => (
                    <li key={item.id} className={item.included ? "is-included" : "is-excluded"}>
                      {item.included ? <IconCheck /> : <IconLock />}
                      <span>{item.included ? item.label : `${item.label}（不包含）`}</span>
                    </li>
                  ))}
                </ul>
                <button
                  className={plan.planId ? "btn btn-primary" : "btn btn-accent landing-plan-cta-free"}
                  type="button"
                  disabled={Boolean(busy) || paidLocked}
                  onClick={() => {
                    if (paidLocked) return;
                    onSelectPlan?.(plan);
                  }}
                >
                  {paidLocked ? (
                    <>
                      <IconLock />
                      即將開放
                    </>
                  ) : plan.planId ? (
                    plan.cta
                  ) : (
                    <>
                      <IconUploadDoc />
                      開始免費健檢
                    </>
                  )}
                </button>
              </article>
            );
          })}
        </div>
        {pricingPage && !paymentsEnabled ? (
          <p className="pricing-pay-note">{PAYMENT_COMING_SOON_NOTE}</p>
        ) : null}
      </section>
      ) : null}
    </div>
  );
}
