import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Crown, Gift, Receipt, ClockCounterClockwise } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { HC, inr, dmy, inp, StatusPill, MemberCard, benefitText } from "./hc";

const ACTIONS = {
  assign: "Assign membership", complimentary: "Grant complimentary", change: "Change / upgrade plan", renew: "Renew", extend: "Extend validity",
  special_price: "Apply special price", record_payment: "Record manual payment", suspend: "Suspend", resume: "Resume", cancel: "Cancel membership",
  redeem: "Record benefit use", override: "Eligibility override",
};

/** Membership & Subscription section on Customer 360 with every admin action (each one is audited server-side). */
export default function CustomerMembership({ customerId }) {
  const [d, setD] = useState(null);
  const [act, setAct] = useState("");
  const [f, setF] = useState({});
  const [busy, setBusy] = useState(false);
  const load = () => api.get(`/membership/customers/${customerId}`).then((r) => setD(r.data)).catch(() => setD({ error: true }));
  useEffect(() => { load(); }, [customerId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d || d.error) return null;
  const m = d.live;
  const avail = m ? ["change", "renew", "extend", "special_price", "record_payment", m.status === "suspended" ? "resume" : "suspend", "redeem", "cancel", "override"]
    : ["assign", "complimentary", "override"];
  const submit = async () => {
    setBusy(true);
    const body = { action: act, ...f };
    ["fee", "amount", "days"].forEach((k) => { if (body[k] === "" || body[k] == null) delete body[k]; else body[k] = Number(body[k]); });
    if (act === "override") body.allow = f.allow === "" || f.allow == null ? null : f.allow === "yes";
    try { await api.post(`/membership/customers/${customerId}/action`, body); toast.success(`${ACTIONS[act]} — done`); setAct(""); setF({}); load(); window.dispatchEvent(new Event("hc-membership-changed")); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const plansFor = act === "override" ? d.plans : d.plans.filter((p) => p.status === "active");
  const needPlan = ["assign", "complimentary", "change", "override"].includes(act);
  return (
    <section className="rounded-2xl border border-[#D9E9DF] bg-white p-5" data-testid="customer-membership">
      <div className="flex items-center gap-2 mb-4"><Crown size={22} weight="fill" style={{ color: HC.gold }} />
        <h3 className="font-heading text-xl text-[#0A4D31]">Membership & Subscription</h3>
        {m && <StatusPill s={m.status} testid="cm-status" />}</div>
      <div className="grid lg:grid-cols-[340px_1fr] gap-5">
        <div className="space-y-3">
          {m ? <MemberCard name={m.plan_snapshot?.name} memberNo={m.member_no} expiry={m.expiry_at} fee={m.fee} testid="cm-card" />
            : <div className="rounded-2xl border border-dashed border-[#B9D7C5] p-6 text-center text-[#5C5A55]" data-testid="cm-none">No membership yet.</div>}
          <select className={inp} value={act} onChange={(e) => { setAct(e.target.value); setF({}); }} data-testid="cm-action">
            <option value="">Choose an action…</option>{avail.map((a) => <option key={a} value={a}>{ACTIONS[a]}</option>)}</select>
          {act && (
            <div className="rounded-xl bg-[#F4F8F5] p-3 space-y-2" data-testid="cm-action-form">
              {needPlan && <select className={inp} value={f.plan_id || ""} onChange={(e) => setF({ ...f, plan_id: e.target.value })} data-testid="cm-plan">
                <option value="">Pick plan…</option>{plansFor.map((p) => <option key={p.id} value={p.id}>{p.name} · {inr(p.fee)}{p.eligible ? "" : " (not eligible)"}</option>)}</select>}
              {act === "override" && <select className={inp} value={f.allow ?? ""} onChange={(e) => setF({ ...f, allow: e.target.value })} data-testid="cm-allow">
                <option value="">Clear override</option><option value="yes">Always eligible</option><option value="no">Never eligible</option></select>}
              {["assign", "change", "special_price"].includes(act) && <input type="number" className={inp} placeholder="Customer-specific fee (blank = standard)" value={f.fee ?? ""} onChange={(e) => setF({ ...f, fee: e.target.value })} data-testid="cm-fee" />}
              {["assign", "complimentary", "extend"].includes(act) && <input type="number" className={inp} placeholder={act === "extend" ? "Extra days" : "Custom validity days (blank = cycle)"} value={f.days ?? ""} onChange={(e) => setF({ ...f, days: e.target.value })} data-testid="cm-days" />}
              {["assign", "complimentary"].includes(act) && <input type="date" className={inp} value={f.start_date || ""} onChange={(e) => setF({ ...f, start_date: e.target.value })} data-testid="cm-start" />}
              {["assign", "renew", "record_payment"].includes(act) && <>
                <select className={inp} value={f.method || ""} onChange={(e) => setF({ ...f, method: e.target.value || undefined })} data-testid="cm-method">
                  <option value="">{act === "assign" ? "No payment yet (customer pays in app)" : "Payment method…"}</option>{["cash", "upi", "card", "bank", "cheque", "other"].map((x) => <option key={x} value={x}>{x.toUpperCase()}</option>)}</select>
                {f.method && <><input type="number" className={inp} placeholder="Amount received" value={f.amount ?? ""} onChange={(e) => setF({ ...f, amount: e.target.value })} data-testid="cm-amount" />
                  <input className={inp} placeholder="Payment reference" value={f.reference || ""} onChange={(e) => setF({ ...f, reference: e.target.value })} data-testid="cm-ref" /></>}</>}
              {act === "redeem" && <select className={inp} value={f.benefit_id || ""} onChange={(e) => setF({ ...f, benefit_id: e.target.value })} data-testid="cm-benefit">
                <option value="">Pick benefit…</option>{(m?.plan_snapshot?.benefits || []).map((b) => <option key={b.id} value={b.id}>{benefitText(b)}</option>)}</select>}
              <input className={inp} placeholder="Note (saved in audit)" value={f.note || ""} onChange={(e) => setF({ ...f, note: e.target.value })} data-testid="cm-note" />
              <button onClick={submit} disabled={busy} className="w-full h-10 rounded-lg text-white font-semibold disabled:opacity-50" style={{ background: act === "cancel" || act === "suspend" ? "#B4141F" : HC.green }} data-testid="cm-submit">{busy ? "Saving…" : ACTIONS[act]}</button>
            </div>)}
        </div>
        <div className="space-y-4 text-[15px]">
          {m && <div className="grid sm:grid-cols-3 gap-x-6 gap-y-2" data-testid="cm-facts">
            {[["Membership ID", m.member_no], ["Standard fee", inr(m.standard_fee)], ["Customer fee", inr(m.fee)], ["Activated", dmy(m.start_at)], ["Expiry", dmy(m.expiry_at)],
              ["Next renewal", m.cancel_at_period_end ? "Cancels at expiry" : dmy(m.next_renewal_at)], ["Payment method", (m.payment_method || "").replace("razorpay_autopay", "AutoPay")],
              ["AutoPay mandate", m.autopay?.status || "Not set up"], ["Override by", m.fee_override_by_name || "—"]].map(([k, v]) => (
              <div key={k}><div className="text-xs text-[#6B6A66]">{k}</div><div className="font-medium text-[#1A1A1A]">{v || "—"}</div></div>))}</div>}
          {m && <div><div className="text-sm font-semibold text-[#0A4D31] flex items-center gap-1 mb-1"><Gift size={16} />Benefits ({(m.plan_snapshot?.benefits || []).length}) · used {d.usage.length}</div>
            <div className="flex flex-wrap gap-1.5">{(m.plan_snapshot?.benefits || []).map((b) => <span key={b.id} className="text-xs px-2 py-1 rounded-full" style={{ background: HC.soft, color: HC.deep }}>{benefitText(b)}</span>)}
              {!(m.plan_snapshot?.benefits || []).length && <span className="text-xs text-[#8A8780]">Membership access only</span>}</div></div>}
          <div><div className="text-sm font-semibold text-[#0A4D31] flex items-center gap-1 mb-1"><Receipt size={16} />Payment history</div>
            {d.payments.length === 0 ? <div className="text-xs text-[#8A8780]">No payments.</div> : (
              <div className="max-h-40 overflow-y-auto text-sm divide-y" data-testid="cm-payments">{d.payments.map((p) => (
                <div key={p.id} className="py-1.5 flex gap-2"><span className="text-xs text-[#6B6A66] w-24">{dmy(p.created_at)}</span><span className="flex-1">{p.plan_name} · {p.kind} · {p.method}</span>
                  <b className={p.status === "paid" ? "" : "text-[#B4141F]"}>{inr(p.amount)}</b></div>))}</div>)}</div>
          <div><div className="text-sm font-semibold text-[#0A4D31] flex items-center gap-1 mb-1"><ClockCounterClockwise size={16} />Subscription history</div>
            <div className="max-h-44 overflow-y-auto text-xs divide-y" data-testid="cm-history">{d.history.flatMap((h) => (h.history || []).map((e, i) => ({ ...e, plan: h.plan_snapshot?.name, k: `${h.id}-${i}` })))
              .sort((a, b) => (a.at < b.at ? 1 : -1)).map((e) => <div key={e.k} className="py-1"><b>{e.action.replace(/_/g, " ")}</b> · {e.plan} · {new Date(e.at).toLocaleString("en-IN")} · {e.by_name}{e.note ? ` — ${e.note}` : ""}</div>)}
              {d.history.length === 0 && <div className="text-[#8A8780]">—</div>}</div></div>
        </div>
      </div>
    </section>
  );
}
