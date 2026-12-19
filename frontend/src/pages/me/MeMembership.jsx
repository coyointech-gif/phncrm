import React, { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Crown, Gift, ArrowsClockwise, Receipt, SealCheck, ArrowRight, ArrowLeft, CaretRight, CalendarCheck, UsersThree, ShieldCheck, Star, SealPercent, Sparkle } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { openRazorpay } from "../../lib/razorpay";
import { HC, inr, dmy, StatusPill, MemberCard, benefitText, benefitIcon, benefitTitle, PlanArt, GIFT_ART } from "../../components/membership/hc";

const err = (e) => e?.response?.data?.detail || e?.message || "Something went wrong";

const pay = async (cfg, desc) => {
  const r = await openRazorpay({ ...cfg, name: "Rescigo Happiness Club", description: desc, theme: HC.green });
  const v = await custApi.post("/me/membership/verify", {
    membership_id: cfg.membership_id, razorpay_payment_id: r.razorpay_payment_id, razorpay_signature: r.razorpay_signature,
    razorpay_order_id: r.razorpay_order_id, razorpay_subscription_id: r.razorpay_subscription_id,
  });
  return v.data;
};

const per = (p, policy) => (p.duration_days ? `/ ${p.duration_days} days` : (policy?.billing_cycle_days && policy.billing_cycle_days !== 30 ? `/ ${policy.billing_cycle_days} days` : "/ month"));
const isGold = (p) => p.theme === "gold";
const joinLabel = (p) => (p.switch === "upgrade" ? "Upgrade to" : p.switch === "downgrade" ? "Switch to" : "Join");

const Feature = ({ b }) => {
  const I = benefitIcon(b);
  return (
    <div className="flex flex-col items-center text-center gap-1 px-1 min-w-0">
      <I size={26} style={{ color: HC.deep }} />
      <span className="text-[11px] sm:text-[12px] leading-tight text-[#1F2A24] line-clamp-2 break-words">{b.label}</span>
    </div>
  );
};

const PlanCard = ({ p, policy, current, onOpen, onJoin }) => {
  const gold = isGold(p);
  const feats = (p.benefits || []).slice(0, 4);
  return (
    <div role="button" tabIndex={0} onClick={() => onOpen(p)} onKeyDown={(e) => e.key === "Enter" && onOpen(p)}
      className="relative rounded-[28px] border-2 p-4 sm:p-5 cursor-pointer transition-transform duration-200 hover:-translate-y-0.5 active:scale-[0.99]"
      style={{ borderColor: gold ? "#E2C46B" : "#D3E6DA", background: gold ? "linear-gradient(180deg,#FFFBEF,#FFF4D6)" : "linear-gradient(180deg,#F7FBF8,#EEF6F1)" }}
      data-testid={`hc-plan-${p.id}`}>
      {(p.badge || current) && <span className="absolute -top-3 right-5 inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-bold shadow"
        style={{ background: current ? HC.green : "linear-gradient(90deg,#F4DE97,#E0B941)", color: current ? "#fff" : HC.deep }} data-testid={`hc-badge-${p.id}`}>
        <Crown size={13} weight="fill" />{current ? "Your plan" : p.badge}</span>}
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] gap-4 items-center">
        <PlanArt label={p.card_label || p.name} />
        <div className="min-w-0">
          <div className="text-xl sm:text-2xl font-extrabold leading-tight" style={{ color: HC.deep }} data-testid={`hc-plan-name-${p.id}`}>{p.name}</div>
          {(p.tagline || p.short_desc) && <span className="inline-block mt-1.5 px-3 py-1 rounded-full text-xs sm:text-sm" style={{ background: gold ? "#F6EBC4" : "#DDEFE3", color: "#1F3A2C" }}>{p.tagline || p.short_desc}</span>}
          <div className="mt-2 flex items-baseline gap-1.5 flex-wrap">
            <span className="text-3xl sm:text-4xl font-extrabold" style={{ color: HC.deep }}>{inr(p.list_fee)}</span>
            <span className="text-sm text-[#3A3936]">{per(p, policy)}</span>
            {p.discounted_fee != null && p.discounted_fee < p.fee && <span className="line-through text-xs text-[#8A8780]">{inr(p.fee)}</span>}
          </div>
        </div>
      </div>
      {feats.length > 0 && <div className="grid mt-4 divide-x divide-[#D9E3DC]" style={{ gridTemplateColumns: `repeat(${feats.length}, minmax(0,1fr))` }}>
        {feats.map((b) => <Feature key={b.id} b={b} />)}</div>}
      {p.quote && <div className="mt-3 text-xs rounded-xl p-2 text-center" style={{ background: HC.goldSoft, color: "#6B5200" }}>Pay {inr(p.quote.payable)} today ({inr(p.quote.credit)} credit from your current plan)</div>}
      {onJoin && <button onClick={(e) => { e.stopPropagation(); onJoin(p); }} data-testid={`hc-pick-${p.id}`}
        className="mt-4 w-full h-12 sm:h-14 rounded-full font-bold text-base sm:text-lg inline-flex items-center justify-center gap-2 shadow-md"
        style={gold ? { background: "linear-gradient(90deg,#F2D27A,#D9A92E)", color: HC.deep } : { background: HC.deep, color: "#fff" }}>
        {joinLabel(p)} {p.name.replace(/^Happiness\s+/i, "")} Plan <ArrowRight size={18} weight="bold" /></button>}
    </div>
  );
};

const Hero = ({ kicker = "Rescigo Happiness Club", title, sub, onBack }) => (
  <div className="relative overflow-hidden rounded-[28px] text-white min-h-[170px]" style={{ background: HC.deep }} data-testid="hc-hero">
    <img src={GIFT_ART} alt="" className="absolute right-0 top-0 h-full w-[48%] object-cover" style={{ maskImage: "linear-gradient(90deg,transparent,#000 45%)", WebkitMaskImage: "linear-gradient(90deg,transparent,#000 45%)" }} />
    <div className={`relative p-5 sm:p-7 max-w-[64%] ${onBack ? "pb-12" : ""}`}>
      {onBack && <button onClick={onBack} className="mb-2 inline-flex items-center gap-1 text-sm text-white/85" data-testid="hc-back"><ArrowLeft size={16} />Back</button>}
      <div className="flex items-center gap-2 text-[11px] sm:text-xs font-semibold uppercase tracking-[0.22em]" style={{ color: "#F1CB5A" }}><Crown size={16} weight="fill" />{kicker}</div>
      <h1 className="text-3xl sm:text-4xl font-extrabold leading-[1.05] mt-2">{title}</h1>
      {sub && <p className="text-white/85 text-sm sm:text-base mt-2">{sub}</p>}
    </div>
  </div>
);

const Fact = ({ icon: I, title, value, testid }) => (
  <div className="flex flex-col items-center text-center gap-1 px-1" data-testid={testid}>
    <I size={28} style={{ color: HC.deep }} /><span className="text-sm text-[#1F2A24]">{title}</span><span className="text-xs sm:text-sm font-semibold text-[#3A3936]">{value}</span>
  </div>
);

const BenefitLine = ({ b, i }) => {
  const [open, setOpen] = useState(false);
  const I = benefitIcon(b);
  return (
    <button onClick={() => setOpen(!open)} className="w-full text-left flex items-start gap-4 py-3.5 border-b border-[#E6ECE8] last:border-0" data-testid={`hc-benefit-${i}`}>
      <span className="w-12 h-12 rounded-2xl grid place-items-center shrink-0" style={{ background: "#EAF4EE", color: HC.deep }}><I size={24} /></span>
      <span className="flex-1 min-w-0">
        <span className="block font-bold text-[15px] sm:text-base text-[#13241B]">{benefitTitle(b)}</span>
        {b.description && <span className={`text-sm text-[#4A4A45] ${open ? "block" : "line-clamp-1"}`}>{b.description}</span>}
        {open && b.monthly_limit && <span className="block text-xs mt-1" style={{ color: HC.green }}>Up to {b.monthly_limit} use(s) every month</span>}
      </span>
      <CaretRight size={20} className={`mt-3 text-[#13241B] transition-transform ${open ? "rotate-90" : ""}`} />
    </button>
  );
};

const PlanDetail = ({ p, policy, current, onBack, onJoin }) => {
  const days = p.duration_days || policy.billing_cycle_days || 30;
  const renew = [p.manual_enabled !== false && policy.manual_renew_enabled && "Manual", p.autopay_enabled !== false && policy.auto_renew_enabled && "AutoPay"].filter(Boolean).join(" or ") || "Manual";
  const highlights = (p.highlights || []).length ? p.highlights : [`${days} Days Validity`, p.coverage, (p.benefits || []).length ? `${p.benefits.length} member benefits` : null].filter(Boolean);
  const HL = [CalendarCheck, UsersThree, SealPercent, Star, Gift, Sparkle];
  const gold = isGold(p);
  return (
    <div className="max-w-3xl mx-auto px-3 sm:px-4 py-4 pb-28" data-testid="hc-plan-detail">
      <Hero title={p.name} sub="Plan Details" onBack={onBack} />
      <div className="-mt-6 relative rounded-t-[32px] bg-white px-4 sm:px-6 pt-6 pb-4 shadow-[0_-8px_24px_-16px_rgba(0,0,0,0.25)]">
        <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] gap-4 items-center">
          <PlanArt label={p.card_label || p.name} testid="hc-detail-card" />
          <div className="min-w-0">
            <div className="flex items-baseline gap-1.5 flex-wrap"><span className="text-4xl sm:text-5xl font-extrabold" style={{ color: HC.deep }} data-testid="hc-detail-price">{inr(p.list_fee)}</span>
              <span className="text-base sm:text-xl text-[#3A3936]">{per(p, policy)}</span></div>
            {p.discounted_fee != null && p.discounted_fee < p.fee && <div className="text-xs text-[#8A8780]">Regular <s>{inr(p.fee)}</s></div>}
            {(p.tagline || p.short_desc) && <div className="mt-2 flex items-center gap-3 rounded-2xl px-3 py-2.5" style={{ background: gold ? "#FBF3D9" : "#EAF4EE" }}>
              <UsersThree size={28} style={{ color: HC.deep }} className="shrink-0" />
              <div className="min-w-0"><div className="font-bold text-sm sm:text-base" style={{ color: HC.deep }}>{p.card_label ? `${p.card_label[0]}${p.card_label.slice(1).toLowerCase()} Membership` : "Membership"}</div>
                <div className="text-xs sm:text-sm text-[#3A3936]">{p.tagline || p.short_desc}</div></div></div>}
          </div>
        </div>
        <div className="grid grid-cols-4 mt-6 divide-x divide-[#E1E8E3]" data-testid="hc-facts">
          <Fact icon={CalendarCheck} title="Validity" value={`${days} Days`} testid="hc-fact-validity" />
          <Fact icon={UsersThree} title="Coverage" value={p.coverage || "Account holder"} testid="hc-fact-coverage" />
          <Fact icon={ArrowsClockwise} title="Renewal" value={renew} testid="hc-fact-renewal" />
          <Fact icon={ShieldCheck} title="Membership" value={p.transferable ? "Transferable" : "Non-transferable"} testid="hc-fact-transfer" />
        </div>
        <div className="flex items-center gap-4 mt-7 mb-1"><span className="flex-1 h-px" style={{ background: HC.green }} />
          <h2 className="text-xl sm:text-2xl font-extrabold" style={{ color: HC.deep }}>Membership Benefits</h2><span className="flex-1 h-px" style={{ background: HC.green }} /></div>
        <div data-testid="hc-benefits">{(p.benefits || []).map((b, i) => <BenefitLine key={b.id} b={b} i={i} />)}
          {(p.services || []).map((s, i) => <BenefitLine key={s.ref_id} i={`svc-${i}`} b={{ kind: "free", icon: s.vertical === "health" ? "health" : "truck", label: s.name, description: "Included with your membership" }} />)}
          {!(p.benefits || []).length && !(p.services || []).length && <div className="py-6 text-center text-sm text-[#6B6A66]">Member access to the Happiness Club.</div>}</div>
        {p.description && <p className="text-sm text-[#3A3936] mt-3 whitespace-pre-line" data-testid="hc-detail-desc">{p.description}</p>}
        {highlights.length > 0 && <div className="mt-5 rounded-3xl bg-[#F5F8F6] p-4 flex items-center gap-2" data-testid="hc-highlights">
          <div className="flex items-center gap-2 pr-3 border-r border-[#DCE5DF] shrink-0"><Star size={26} weight="fill" style={{ color: HC.deep }} /><span className="font-extrabold text-lg leading-tight" style={{ color: HC.deep }}>Plan<br />Highlights</span></div>
          {highlights.map((h, i) => { const I = HL[i % HL.length]; return <div key={h} className="flex flex-col items-center text-center min-w-0 flex-1"><I size={26} style={{ color: HC.deep }} /><span className="text-xs sm:text-sm mt-1">{h}</span></div>; })}
        </div>}
        {p.terms && <details className="mt-4 text-sm" data-testid="hc-detail-terms"><summary className="cursor-pointer font-semibold" style={{ color: HC.deep }}>Terms & conditions</summary>
          <p className="mt-2 text-xs text-[#5C5A55] whitespace-pre-line">{p.terms}</p></details>}
      </div>
      <div className="fixed bottom-[84px] left-1/2 -translate-x-1/2 w-full max-w-[460px] pl-4 pr-[76px] z-40 pointer-events-none">
        <div className="pointer-events-auto">
          {current ? <div className="h-14 rounded-full grid place-items-center font-bold text-white shadow-lg" style={{ background: HC.green }} data-testid="hc-detail-current">This is your current plan</div>
            : onJoin ? <button onClick={() => onJoin(p)} data-testid="hc-detail-join"
              className="w-full h-14 rounded-full font-extrabold text-base inline-flex items-center justify-center gap-2 shadow-lg"
              style={{ background: "linear-gradient(90deg,#F2D27A,#D9A92E)", color: HC.deep }}>{joinLabel(p)} {p.name} Plan <ArrowRight size={20} weight="bold" /></button>
            : <div className="h-14 rounded-full grid place-items-center text-sm bg-white border shadow" data-testid="hc-detail-na">Not available for switching</div>}
        </div>
      </div>
    </div>
  );
};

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
  const [sp, setSp] = useSearchParams();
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
  const plans = d.plans;
  const canJoin = (p) => !(live && m.plan_id === p.id) && !(live && !p.switch);
  const viewId = sp.get("view") || sp.get("plan");
  const open = (p) => { setSp({ view: p.id }); window.scrollTo(0, 0); };
  const viewing = viewId && plans.find((p) => p.id === viewId);
  if (viewing) return (
    <>
      <PlanDetail p={viewing} policy={d.policy} current={live && m.plan_id === viewing.id} onBack={() => setSp({})} onJoin={canJoin(viewing) ? onPick : null} />
      {pick && <JoinSheet plan={pick} policy={d.policy} onClose={() => setPick(null)} onDone={() => { setPick(null); setSp({}); setDone(true); }} />}
    </>
  );
  return (
    <div className="max-w-3xl mx-auto px-3 sm:px-4 py-4 space-y-6 pb-24" data-testid="me-membership-page">
      <Hero title={live ? "My Happiness Club" : <>Join the<br />Happiness Club</>}
        sub={live ? "Manage your plan, AutoPay and benefits." : "Member prices, priority pickups and more — every month."} />
      {m && <MyMembership m={m} d={d} reload={load} />}
      {plans.length > 0 && <div>
        <h2 className="text-2xl sm:text-3xl font-extrabold" style={{ color: HC.deep }}>{live ? "Other plans for you" : "Choose Your Membership Plan"}</h2>
        <p className="text-[#3A3936] mt-1 mb-5">Simple plans for you and your family. Tap a plan to see full details.</p>
        <div className="space-y-6" data-testid="hc-plans">
          {plans.map((p) => <PlanCard key={p.id} p={p} policy={d.policy} current={live && m.plan_id === p.id} onOpen={open} onJoin={canJoin(p) ? onPick : null} />)}</div></div>}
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
