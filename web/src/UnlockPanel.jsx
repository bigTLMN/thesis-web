import { landingData } from "./landing/landingData.js";

const PAID_PLANS = landingData.plans.filter((plan) => plan.planId);

export default function UnlockPanel({
  job,
  entitlement,
  pendingOrder,
  billingProvider,
  paymentsEnabled = false,
  paymentsMessage = "",
  busy,
  payBusy,
  onSelectPlan,
  onMockPay,
  onUnlockFix,
  onDownloadFixed,
}) {
  const unlocked = Boolean(entitlement?.can_download_fixed);
  const ready = job && (job.status === "ready" || job.status === "fixed");
  const showMockPay = Boolean(paymentsEnabled) && pendingOrder && (pendingOrder.provider === "mock" || billingProvider === "mock");
  const autofixableCount = (job?.findings || []).filter((item) => item.autofixable).length;
  const noAutofix = Boolean(ready) && autofixableCount === 0;

  return (
    <section className="unlock-panel" aria-labelledby="unlock-panel-title">
      <h3 id="unlock-panel-title">修復檔下載</h3>
      {unlocked ? (
        <p className="unlock-status is-open">
          {noAutofix
            ? "已解鎖。這份文件沒有可自動修復的項目，可產生並下載與目前內容相同的 .docx。"
            : "已解鎖。可一鍵自動修復並下載修好的 .docx。"}
        </p>
      ) : (
        <p className="unlock-status is-locked">目前為鎖定狀態。免費健檢可查看問題清單；一鍵修復與下載需先解鎖。</p>
      )}

      {noAutofix ? (
        <p className="muted">
          這份文件沒有可自動修復的項目。單次修復仍可購買，付款後可下載與目前內容相同的 .docx。
        </p>
      ) : null}

      {!unlocked && !paymentsEnabled ? (
        <p className="unlock-status is-locked">{paymentsMessage || "目前尚未開放付款"}</p>
      ) : null}

      {!unlocked ? (
        <div className="unlock-plan-row">
          {PAID_PLANS.map((plan) =>
            paymentsEnabled ? (
              <button
                key={plan.id}
                className="btn btn-primary"
                type="button"
                disabled={Boolean(busy) || Boolean(payBusy) || !ready}
                onClick={() => onSelectPlan(plan)}
              >
                解鎖 · {plan.name} {plan.priceLabel}
              </button>
            ) : (
              <button key={plan.id} className="btn btn-primary" type="button" disabled>
                即將開放
              </button>
            )
          )}
        </div>
      ) : null}

      {showMockPay ? (
        <div className="unlock-mock">
          <p>
            已建立模擬訂單 {pendingOrder.id.slice(0, 8)}，金額 NT${pendingOrder.amount_twd}。
          </p>
          <button
            className="btn btn-accent"
            type="button"
            disabled={Boolean(payBusy)}
            onClick={() => onMockPay(pendingOrder.id)}
          >
            {payBusy ? "模擬付款中…" : "模擬付款"}
          </button>
        </div>
      ) : null}

      {unlocked ? (
        <div className="unlock-actions">
          <button
            className="btn btn-primary"
            type="button"
            disabled={!ready || Boolean(busy)}
            onClick={onUnlockFix}
          >
            {noAutofix ? "產生可下載文件" : "一鍵自動修復"}
          </button>
          <button
            className="btn btn-secondary"
            type="button"
            disabled={!job?.has_fixed || Boolean(busy)}
            onClick={onDownloadFixed}
          >
            下載修好的 .docx
          </button>
        </div>
      ) : paymentsEnabled ? (
        <p className="muted">解鎖入口：選擇 NT$149 單次修復，或 NT$399 論文季無限次。</p>
      ) : (
        <p className="muted">免費健檢可查看問題清單。目前尚未開放付款，因此還不能解鎖修復下載。</p>
      )}
    </section>
  );
}
