import React, { useState } from "react";
import { api } from "./api.js";

export const INQUIRY_TYPES = [
  { value: "custom_school", label: "客製學校格式" },
  { value: "department_license", label: "系所團體授權" },
  { value: "other", label: "其他合作" },
];

export const INQUIRY_LIMITS = {
  school_name: 80,
  contact_name: 40,
  email: 120,
  headcount: 40,
  details: 1000,
};

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

const EMPTY = {
  request_type: "custom_school",
  school_name: "",
  contact_name: "",
  email: "",
  headcount: "",
  details: "",
  website: "",
};

export function validateInquiryForm(values) {
  const errors = {};
  if (!INQUIRY_TYPES.some((item) => item.value === values.request_type)) errors.request_type = "請選擇需求類型";
  if (!String(values.school_name || "").trim()) errors.school_name = "請填寫學校／系所名稱";
  else if (values.school_name.trim().length > INQUIRY_LIMITS.school_name) errors.school_name = "學校／系所名稱請勿超過 80 字";
  if (!String(values.contact_name || "").trim()) errors.contact_name = "請填寫聯絡人姓名";
  else if (values.contact_name.trim().length > INQUIRY_LIMITS.contact_name) errors.contact_name = "聯絡人姓名請勿超過 40 字";
  const email = String(values.email || "").trim();
  if (!email) errors.email = "請填寫 Email";
  else if (!EMAIL_RE.test(email) || email.length > INQUIRY_LIMITS.email) errors.email = "Email 格式不正確";
  if (String(values.headcount || "").trim().length > INQUIRY_LIMITS.headcount) errors.headcount = "預估人數請勿超過 40 字";
  if (String(values.details || "").trim().length > INQUIRY_LIMITS.details) errors.details = "需求說明請勿超過 1000 字";
  return errors;
}

export function buildInquiryMailto(values) {
  const typeLabel = (INQUIRY_TYPES.find((item) => item.value === values.request_type) || {}).label || "";
  const subject = `論文格式健檢詢價：${typeLabel}${values.school_name ? `（${values.school_name.trim()}）` : ""}`;
  const body = [
    `需求類型：${typeLabel}`,
    `學校／系所名稱：${String(values.school_name || "").trim()}`,
    `聯絡人姓名：${String(values.contact_name || "").trim()}`,
    `Email：${String(values.email || "").trim()}`,
    `預估人數：${String(values.headcount || "").trim()}`,
    `需求說明：${String(values.details || "").trim()}`,
  ].join("\n");
  return `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

export default function PricingInquiryForm() {
  const [values, setValues] = useState(EMPTY);
  const [errors, setErrors] = useState({});
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");

  const update = (key) => (event) => {
    const next = event.target.value;
    setValues((prev) => ({ ...prev, [key]: next }));
  };

  async function onSubmit(event) {
    event.preventDefault();
    const found = validateInquiryForm(values);
    setErrors(found);
    if (Object.keys(found).length) {
      setStatus("invalid");
      setMessage("請先修正標示的欄位。");
      return;
    }
    setStatus("sending");
    setMessage("");
    try {
      const data = await api("/api/pricing/inquiries", {
        method: "POST",
        body: JSON.stringify({
          request_type: values.request_type,
          school_name: values.school_name.trim(),
          contact_name: values.contact_name.trim(),
          email: values.email.trim(),
          headcount: values.headcount.trim(),
          details: values.details.trim(),
          website: values.website,
        }),
      });
      setStatus("sent");
      setMessage((data && data.message) || "已收到你的詢價需求，我們會依你留下的 Email 與你聯繫。");
      setValues(EMPTY);
    } catch (err) {
      if (err && err.status && err.status < 500 && err.status !== 408) {
        setStatus("rejected");
        setMessage(err.message || "送出失敗，請檢查欄位後再試一次。");
        return;
      }
      setStatus("fallback");
      setMessage("目前無法連線送出，你可以改用 Email 寄出以下內容，或稍後再試。");
    }
  }

  const fieldError = (key) =>
    errors[key] ? (
      <p className="inquiry-error" id={`inquiry-${key}-error`} role="alert">
        {errors[key]}
      </p>
    ) : null;

  return (
    <section className="landing-block pricing-inquiry" id="pricing-inquiry" aria-labelledby="pricing-inquiry-title">
      <h2 id="pricing-inquiry-title">客製學校格式／系所團體授權詢價</h2>
      <p className="landing-block-lead">
        需要其他學校或系所的格式預設，或想為整個系所申請團體授權？留下需求與聯絡方式，我們會依你留下的 Email 回覆。
      </p>
      <form className="inquiry-form" onSubmit={onSubmit} noValidate data-testid="pricing-inquiry-form">
        <label className="field-label" htmlFor="inquiry-type">需求類型</label>
        <select id="inquiry-type" value={values.request_type} onChange={update("request_type")} aria-invalid={Boolean(errors.request_type)}>
          {INQUIRY_TYPES.map((item) => (
            <option key={item.value} value={item.value}>{item.label}</option>
          ))}
        </select>
        {fieldError("request_type")}

        <label className="field-label" htmlFor="inquiry-school">學校／系所名稱（必填）</label>
        <input id="inquiry-school" type="text" maxLength={INQUIRY_LIMITS.school_name} value={values.school_name} onChange={update("school_name")} autoComplete="organization" aria-invalid={Boolean(errors.school_name)} />
        {fieldError("school_name")}

        <div className="inquiry-grid">
          <div>
            <label className="field-label" htmlFor="inquiry-name">聯絡人姓名（必填）</label>
            <input id="inquiry-name" type="text" maxLength={INQUIRY_LIMITS.contact_name} value={values.contact_name} onChange={update("contact_name")} autoComplete="name" aria-invalid={Boolean(errors.contact_name)} />
            {fieldError("contact_name")}
          </div>
          <div>
            <label className="field-label" htmlFor="inquiry-email">Email（必填）</label>
            <input id="inquiry-email" type="email" maxLength={INQUIRY_LIMITS.email} value={values.email} onChange={update("email")} autoComplete="email" aria-invalid={Boolean(errors.email)} />
            {fieldError("email")}
          </div>
        </div>

        <label className="field-label" htmlFor="inquiry-headcount">預估人數（選填）</label>
        <input id="inquiry-headcount" type="text" maxLength={INQUIRY_LIMITS.headcount} value={values.headcount} onChange={update("headcount")} aria-invalid={Boolean(errors.headcount)} />
        {fieldError("headcount")}

        <label className="field-label" htmlFor="inquiry-details">需求說明（選填，最多 1000 字）</label>
        <textarea id="inquiry-details" rows={4} maxLength={INQUIRY_LIMITS.details} value={values.details} onChange={update("details")} aria-invalid={Boolean(errors.details)} />
        {fieldError("details")}

        <div className="inquiry-hp" aria-hidden="true">
          <label htmlFor="inquiry-website">網站</label>
          <input id="inquiry-website" type="text" tabIndex={-1} autoComplete="off" value={values.website} onChange={update("website")} />
        </div>

        <div className="inquiry-actions">
          <button className="btn btn-accent" type="submit" disabled={status === "sending"}>
            {status === "sending" ? "送出中…" : "送出詢價需求"}
          </button>
        </div>
        {message ? (
          <p className={`inquiry-status ${status === "sent" ? "is-success" : "is-error"}`} role="status" data-inquiry-status={status}>
            {message}
          </p>
        ) : null}
        {status === "fallback" ? (
          <p className="inquiry-fallback">
            <a href={buildInquiryMailto(values)} data-inquiry-mailto="1">改用 Email 寄出詢價內容</a>
          </p>
        ) : null}
      </form>
    </section>
  );
}
