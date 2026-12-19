import React, { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Crown, Check, Gift, ArrowsClockwise, Receipt, SealCheck, CaretLeft } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { openRazorpay } from "../../lib/razorpay";
import { HC, inr, dmy, StatusPill, MemberCard, benefitText } from "../../components/membership/hc";

const err = (e) => e?.response?.data?.detail || e?.message || "Something went wrong";

const pay = async (cfg, desc) => {
  const r = await openRazorpay({ ...cfg, name: "Rescigo Happiness Club", description: desc, theme: HC.green });
  const v = await custApi.post("/me/membership/verify", {
    membership_id: cfg.membership_id, razorpay_payment_id: r.razorpay_payment_id, razorpay_signature: r.razorpay_signature,
    razorpay_order_id: r.razorpay_order_id, razorpay_subscription_id: r.razorpay_subscription_id,
  });
  return v.data;
};

const PlanCard = ({ p, current, onPick }) => (
  <div className="rounded-3xl border-2 bg-white overflow-hidden" style={{ borderColor: current ? HC.gold : "#E3EAE5" }} data-testid={`hc-plan-${p.id}`}>
    {p.banner_url && <img src={p.banner_url} alt="" className="w-full h-28 object-cover" />}
    <div className="p-5 space-y-3">
      <div className="flex items-center gap-2"><Crown size={22} weight="fill" style={{ color: HC.gold }} />
        <div className="font-extrabold text-lg text-[#0A4D31] flex-1">{p.name}</div>{current && <StatusPill s="active" />}</div>
      {p.short_desc && <p className="text-sm text-[#5C5A55]">{p.short_desc}</p>}
      <div className="flex items-baseline gap-2"><span className="text-3xl font-extrabold" style={{ color: HC.green }}>{inr(p.list_fee)}</span>
        {p.discounted_fee != null && p.discounted_fee < p.fee && <span className="line-through text-[#8A8780]">{inr(p.fee)}</span>}<span className="text-sm text-[#6B6A66]">/ month</span></div>
      <ul className="space-y-1.5 text-sm">{(p.benefits || []).map((b) => <li key={b.id} className="flex gap-2"><Check size={16} weight="bold" style={{ color: HC.green }} className="mt-0.5 shrink-0" />{benefitText(b)}</li>)}
        {(p.services || []).map((s) => <li key={s.ref_id || s.name} className="flex gap-2 text-[#3A3936]"><Gift size={16} style={{ color: HC.gold }} className="mt-0.5 shrink-0" />{s.name}</li>)}</ul>
      {p.quote && <div className="text-xs rounded-xl p-2" style={{ background: HC.goldSoft, color: "#6B5200" }}>Pay {inr(p.quote.payable)} today (₹{p.quote.credit} credit from your current plan)</div>}
      {onPick && <button onClick={() => onPick(p)} className="w-full h-12 rounded-full font-bold text-white" style={{ background: HC.green }} data-testid={`hc-pick-${p.id}`}>
        {p.switch === "upgrade" ? "Upgrade" : p.switch === "downgrade" ? "Switch plan" : "Join this plan"}</button>}
    </div>
  </div>
);

const JoinSheet = ({ plan, policy, onClose, onDone }) => {
  const [method, setMethod] = useState(plan.autopay_enabled !== false && policy.auto_renew_enabled ? "autopay" : "manual");
  const [ok, setOk] = useState(false);
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      const r = await custApi.post("/me/membership/join", { plan_id: plan.id, method, accept_terms: ok });
      if (r.data.activated) return onDone();
      const v = await pay(r.data, plan.name);
      onDone(v);
    } catch (e) { toast.error(err(e)); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-[90] bg-black/50 flex items-end sm:items-center justify-center p-4" data-testid="hc-join-sheet">
      <div className="bg-white rounded-3xl w-full max-w-md p-6 space-y-4">
        <div className="text-lg font-extrabold text-[#0A4D31]">Join {plan.name}</div>
        <div className="space-y-2">{[["autopay", "AutoPay every month", "Approve once with UPI AutoPay / card mandate. Cancel any time.", plan.autopay_enabled !== false && policy.auto_renew_enabled],
          ["manual", "Pay this month only", "Renew manually each month from this page.", plan.manual_enabled !== false]].filter((x) => x[3]).map(([k, t, s]) => (
          <button key={k} onClick={() => setMethod(k)} className="w-full text-left rounded-2xl border-2 p-3" style={{ borderColor: method === k ? HC.green : "#E3EAE5" }} data-testid={`hc-method-${k}`}>
            <div className="font-semibold">{t}</div><div className="text-xs text-[#6B6A66]">{s}</div></button>))}</div>
        <div className="text-xs text-[#5C5A55] max-h-28 overflow-y-auto rounded-xl bg-[#F6F8F6] p-3 whitespace-pre-line" data-testid="hc-terms">
          {plan.terms || "Membership benefits apply only while your membership is active."}{policy.cancellation_policy ? `\n\nCancellation: ${policy.cancellation_policy}` : ""}{policy.refund_policy ? `\nRefunds: ${policy.refund_policy}` : ""}</div>
        <label className="flex gap-2 text-sm items-start"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} className="mt-1" data-testid="hc-accept" />I accept the membership terms{method === "autopay" ? " and authorise monthly AutoPay" : ""}.</label>
        <div className="flex gap-2">
          <button onClick={onClose} className="flex-1 h-12 rounded-full border text-sm font-semibold" data-testid="hc-join-cancel">Cancel</button>
          <button onClick={go} disabled={!ok || busy} className="flex-1 h-12 rounded-full font-bold disabled:opacity-50" style={{ background: HC.gold, color: HC.deep }} data-testid="hc-join-pay">{busy ? "Please wait…" : `Pay ${inr(plan.list_fee)}`}</button>
        </div>
      </div>
    </div>
  );
};

const MyMembership = ({ m, d, reload }) => {
  const [busy, setBusy] = useState("");
  const run = async (k, fn) => { setBusy(k); try { await fn(); reload(); } catch (e) { toast.error(err(e)); } finally { setBusy(""); } };
  const renew = () => run("renew", async () => { const r = await custApi.post("/me/membership/renew"); await pay(r.data, "Renewal"); toast.success("Membership renewed"); });
  const autopay = (action) => run("autopay", async () => {
    const r = await custApi.post("/me/membership/autopay", { action });
    if (action === "setup") { await pay(r.data, "AutoPay setup"); toast.success("AutoPay is on"); } else toast.success("AutoPay turned off");
  });
  const cancel = () => { if (!window.confirm("Cancel your membership? Benefits stay until the current validity ends.")) return;
    run("cancel", async () => { await custApi.post("/me/membership/cancel", {}); toast.success("Membership will end at expiry"); }); };
  const apOn = ["authenticated", "active"].includes(m.autopay_status);
  return (
    <div className="space-y-4" data-testid="hc-my-membership">
      <MemberCard name={m.plan_snapshot?.name} memberNo={m.member_no} status={m.status} expiry={m.expiry_at} fee={m.fee} testid="hc-card" />
      <div className="grid grid-cols-2 gap-3 text-sm">
        {[["Started", dmy(m.start_at)], ["Next renewal", m.cancel_at_period_end ? "Ends at expiry" : dmy(m.next_renewal_at || m.expiry_at)], ["Payment", apOn ? "AutoPay on" : "Manual"], ["Benefits used", d.benefits_used.length]].map(([k, v]) => (
          <div key={k} className="rounded-2xl bg-white border border-[#E3EAE5] p-3"><div className="text-xs text-[#6B6A66]">{k}</div><div className="font-bold text-[#0A4D31]">{v}</div></div>))}
      </div>
      {m.status === "pending_payment" && <div className="rounded-2xl p-3 text-sm" style={{ background: HC.goldSoft, color: "#6B5200" }} data-testid="hc-pending">Your membership is waiting for payment. Choose a plan below to complete it.</div>}
      <div className="flex flex-wrap gap-2">
        {d.policy.manual_renew_enabled && m.status !== "pending_payment" && !apOn && !m.cancel_at_period_end && <button onClick={renew} disabled={!!busy} className="h-11 px-4 rounded-full font-bold text-white inline-flex items-center gap-1.5" style={{ background: HC.green }} data-testid="hc-renew"><ArrowsClockwise size={16} />{busy === "renew" ? "…" : "Renew now"}</button>}
        {d.policy.auto_renew_enabled && m.status !== "pending_payment" && (apOn || !m.cancel_at_period_end) && (apOn
          ? <button onClick={() => autopay("cancel")} disabled={!!busy} className="h-11 px-4 rounded-full border font-semibold" data-testid="hc-autopay-off">Turn off AutoPay</button>
          : <button onClick={() => autopay("setup")} disabled={!!busy} className="h-11 px-4 rounded-full font-bold" style={{ background: HC.gold, color: HC.deep }} data-testid="hc-autopay-on">Turn on AutoPay</button>)}
        {!m.cancel_at_period_end && <button onClick={cancel} disabled={!!busy} className="h-11 px-4 rounded-full border border-[#F3C7C7] text-[#B4141F] font-semibold" data-testid="hc-cancel">Cancel membership</button>}
      </div>
      <section className="rounded-2xl bg-white border border-[#E3EAE5] p-4"><div className="font-bold text-[#0A4D31] mb-2 flex items-center gap-1.5"><Gift size={18} />Your benefits</div>
        <ul className="space-y-1.5 text-sm">{(m.plan_snapshot?.benefits || []).map((b) => <li key={b.id} className="flex gap-2"><SealCheck size={16} weight="fill" style={{ color: HC.gold }} />{benefitText(b)}</li>)}
          {!(m.plan_snapshot?.benefits || []).length && <li className="text-[#8A8780]">Member access</li>}</ul></section>
      <section className="rounded-2xl bg-white border border-[#E3EAE5] p-4"><div className="font-bold text-[#0A4D31] mb-2 flex items-center gap-1.5"><Receipt size={18} />Payment history</div>
        {d.payments.length === 0 ? <div className="text-sm text-[#8A8780]">No payments yet.</div> : d.payments.map((p, i) => (
          <div key={i} className="flex justify-between text-sm py-1.5 border-t first:border-0" data-testid={`hc-pay-${i}`}><span>{dmy(p.created_at)} · {p.kind}</span><b>{inr(p.amount)}</b></div>))}</section>
    </div>
  );
};

export default function MeMembership() {
  const [d, setD] = useState(null);
  const [pick, setPick] = useState(null);
  const [done, setDone] = useState(false);
  const [sp] = useSearchParams();
  const load = () => custApi.get("/me/membership").then((r) => setD(r.data)).catch((e) => toast.error(err(e)));
  useEffect(() => { load(); }, []);
  if (!d) return <div className="p-10 text-center text-[#8A8780]">Loading…</div>;
  const m = d.membership;
  const live = m && m.status !== "pending_payment";
  const onPick = async (p) => {
    if (!p.switch) return setPick(p);
    if (!window.confirm(p.switch === "upgrade" ? `Upgrade to ${p.name}? You pay ${inr(p.quote?.payable)} now.` : `Switch to ${p.name}?`)) return;
    try {
      const r = await custApi.post("/me/membership/upgrade", { plan_id: p.id });
      if (!r.data.activated) await pay(r.data, `Upgrade to ${p.name}`);
      toast.success("Plan changed"); load();
    } catch (e) { toast.error(err(e)); }
  };
  if (done) return (
    <div className="max-w-md mx-auto p-6 text-center space-y-4" data-testid="hc-success">
      <div className="w-20 h-20 rounded-full mx-auto grid place-items-center" style={{ background: HC.goldSoft }}><Crown size={42} weight="fill" style={{ color: HC.gold }} /></div>
      <div className="text-2xl font-extrabold text-[#0A4D31]">Welcome to the Happiness Club!</div>
      <p className="text-sm text-[#5C5A55]">Your membership is being activated. It shows here as soon as the payment is confirmed.</p>
      <button onClick={() => { setDone(false); load(); }} className="h-12 px-6 rounded-full font-bold text-white" style={{ background: HC.green }} data-testid="hc-success-view">View my membership</button>
    </div>);
  const plans = [...d.plans].sort((a, b) => (a.id === sp.get("plan") ? -1 : b.id === sp.get("plan") ? 1 : 0));
  return (
    <div className="max-w-5xl mx-auto px-4 py-5 space-y-5" data-testid="me-membership-page">
      <div className="rounded-3xl p-6 text-white" style={{ background: `linear-gradient(135deg, ${HC.deep}, ${HC.green})` }}>
        <button onClick={() => window.history.back()} className="text-white/80 text-sm inline-flex items-center gap-1 mb-2" data-testid="hc-back"><CaretLeft size={14} />Back</button>
        <div className="flex items-center gap-2 text-[11px] uppercase tracking-[0.22em]" style={{ color: HC.goldSoft }}><Crown size={16} weight="fill" />Rescigo Happiness Club</div>
        <h1 className="text-3xl font-extrabold mt-1">{live ? "My membership" : "Join the Happiness Club"}</h1>
        <p className="text-white/80 text-sm mt-1">{live ? "Manage your plan, AutoPay and benefits." : "Member prices, priority pickups and more — every month."}</p>
      </div>
      {m && <MyMembership m={m} d={d} reload={load} />}
      {plans.length > 0 && <div><div className="font-bold text-[#0A4D31] mb-3">{live ? "Other plans for you" : "Plans available for you"}</div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4" data-testid="hc-plans">
          {plans.map((p) => <PlanCard key={p.id} p={p} current={live && m.plan_id === p.id} onPick={live && m.plan_id === p.id ? null : (live && !p.switch ? null : onPick)} />)}</div></div>}
      {!m && plans.length === 0 && <div className="rounded-2xl bg-white border p-8 text-center text-[#6B6A66]" data-testid="hc-no-plans">No membership plans are open for your account right now.</div>}
      {pick && <JoinSheet plan={pick} policy={d.policy} onClose={() => setPick(null)} onDone={() => { setPick(null); setDone(true); }} />}
    </div>
  );
}

/** Compact membership status strip for the customer profile. */
export const MembershipStrip = () => {
  const [m, setM] = useState(undefined);
  useEffect(() => { custApi.get("/me/membership").then((r) => setM(r.data.membership || (r.data.plans.length ? null : false))).catch(() => setM(false)); }, []);
  if (m === undefined || m === false) return null;
  return (
    <a href="/me/membership" className="flex items-center gap-3 rounded-3xl p-4 text-white" style={{ background: `linear-gradient(135deg, ${HC.deep}, ${HC.green})` }} data-testid="mp-membership-strip">
      <Crown size={28} weight="fill" style={{ color: HC.gold }} />
      <span className="flex-1 min-w-0"><span className="block text-[11px] uppercase tracking-[0.2em]" style={{ color: HC.goldSoft }}>Happiness Club</span>
        <span className="block font-bold truncate">{m ? `${m.plan_snapshot?.name} · valid till ${dmy(m.expiry_at)}` : "Become a member — see plans"}</span></span>
      {m && <StatusPill s={m.status} />}
    </a>
  );
};
