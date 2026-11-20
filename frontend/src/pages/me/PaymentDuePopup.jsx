import React, { useEffect, useState } from "react";
import { custApi } from "../../lib/customerApi";
import { dmy } from "../../lib/dates";

export default function PaymentDuePopup() {
  const [p, setP] = useState(null);
  useEffect(() => {
    custApi.get("/me/popups").then(r => setP((r.data?.popups || [])[0] || null)).catch(() => {});
  }, []);
  if (!p) return null;
  if (p.kind === "sr_scheduled") return <SrScheduledPopup p={p} onClose={() => { custApi.post(`/me/popups/${p.id}/dismiss`, { action: "later" }).catch(() => {}); setP(null); }}/>;
  const close = (action) => { custApi.post(`/me/popups/${p.id}/dismiss`, { action }).catch(() => {}); setP(null); };
  const first = p.invoices?.[0];
  const isWallet = p.kind === "wallet_debit";
  const showPay = first && (!isWallet || Number(p.balance_due) > 0);
  return (
    <div className="fixed inset-0 z-[90] bg-black/50 flex items-end sm:items-center justify-center p-4" data-testid="me-payment-popup">
      <div className="bg-white rounded-3xl w-full max-w-sm p-6 space-y-4 shadow-2xl">
        <div className={`text-[11px] uppercase tracking-[0.2em] font-bold ${isWallet ? "text-[#2D5A27]" : "text-[#D71920]"}`}>{p.title}</div>
        <div className="text-3xl font-extrabold text-[#171A21]" data-testid="me-payment-popup-amount">₹{Number(p.amount || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}</div>
        <p className="text-sm text-[#555]">{p.body}</p>
        <div className="divide-y divide-[#F1F1F1] text-sm">
          {(p.invoices || []).map(i => (
            <a key={i.invoice_no} href={i.ebill_url} target="_blank" rel="noreferrer" className="flex justify-between py-2" data-testid={`me-payment-popup-bill-${i.invoice_no}`}>
              <span>{i.invoice_no}<span className="block text-[11px] text-[#8A8780]">{dmy(i.date)}</span></span><b>{isWallet ? (Number(i.due) > 0 ? `Due ₹${Number(i.due).toLocaleString("en-IN")}` : "Paid") : `₹${Number(i.due).toLocaleString("en-IN")}`}</b>
            </a>))}
        </div>
        <div className="flex gap-2">
          <button onClick={() => close("later")} className="flex-1 h-11 rounded-full border border-[#E5E2D9] text-sm font-semibold" data-testid="me-payment-popup-later">{isWallet && !showPay ? "OK" : "Later"}</button>
          {showPay && <a href={first.ebill_url} target="_blank" rel="noreferrer" onClick={() => close("pay")}
            className="flex-1 h-11 rounded-full bg-[#D71920] text-white text-sm font-bold flex items-center justify-center" data-testid="me-payment-popup-pay">{isWallet ? "Pay balance" : "Pay now"}</a>}
        </div>
      </div>
    </div>
  );
}

function SrScheduledPopup({ p, onClose }) {
  return (
    <div className="fixed inset-0 z-[90] bg-black/50 flex items-end sm:items-center justify-center p-4" data-testid="me-sr-scheduled-popup">
      <div className="bg-white rounded-3xl w-full max-w-sm p-6 space-y-3 shadow-2xl">
        <div className="text-[11px] uppercase tracking-[0.2em] font-bold text-[#2D5A27]">{p.title}</div>
        <div className="text-2xl font-extrabold text-[#171A21]" data-testid="me-sr-scheduled-date">{dmy(p.date)}{p.eta ? ` · ~${p.eta}` : ""}</div>
        <p className="text-sm text-[#555]">{p.body}</p>
        <button onClick={onClose} className="w-full h-11 rounded-full bg-[#2D5A27] text-white text-sm font-bold" data-testid="me-sr-scheduled-ok">OK</button>
      </div>
    </div>
  );
}
