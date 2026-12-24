const PLAN_LABEL = {
  single_fix: "單次修復",
  season_pass: "論文季無限次",
};

const STATUS_LABEL = {
  pending: "待付款",
  paid: "已付款",
  paid_unfulfilled: "已付款，待套用文件",
  expired: "已過期",
  cancelled: "已取消",
};

export default function OrdersPanel({
  orders,
  job,
  payBusy,
  onBindOrder,
}) {
  const items = Array.isArray(orders) ? orders : [];

  return (
    <section className="orders-panel" aria-labelledby="orders-panel-title">
      <h3 id="orders-panel-title">我的訂單</h3>
      {items.length === 0 ? (
        <p className="muted">目前沒有訂單。付款後若頁面重新整理，可在這裡查詢訂單狀態。</p>
      ) : (
        <ul className="orders-list">
          {items.map((order) => {
            const status = STATUS_LABEL[order.status] || order.status;
            const plan = PLAN_LABEL[order.plan_id] || order.plan_id;
            return (
              <li key={order.id} className="orders-item">
                <div>
                  <p className="orders-id">訂單 {String(order.id || "").slice(0, 8)}</p>
                  <p className="muted">
                    {plan} · {status}
                    {order.job_missing ? " · 原文件已不存在" : ""}
                  </p>
                  {order.fulfillment_note ? <p className="muted">{order.fulfillment_note}</p> : null}
                </div>
                {order.can_rebind ? (
                  job ? (
                    <button
                      className="btn btn-primary"
                      type="button"
                      disabled={Boolean(payBusy)}
                      onClick={() => onBindOrder(order.id)}
                    >
                      套用到目前文件
                    </button>
                  ) : (
                    <p className="muted">請先上傳並開啟一份文件，再把未使用的單次修復權益套用到該文件。</p>
                  )
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
