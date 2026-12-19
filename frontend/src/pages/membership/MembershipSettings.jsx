import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Switch } from "../../components/ui/switch";
import { api, formatApiError } from "../../lib/api";
import { HC, inp } from "../../components/membership/hc";

const Row = ({ label, children }) => <label className="text-xs font-semibold text-[#5C5A55] block">{label}<div className="mt-1">{children}</div></label>;

export default function MembershipSettings() {
  const [s, setS] = useState(null);
  const [wt, setWt] = useState([]);
  useEffect(() => {
    api.get("/membership/settings").then((r) => setS(r.data)).catch((e) => toast.error(formatApiError(e)));
    api.get("/membership/catalogue").then((r) => setWt(r.data.waste_types)).catch(() => {});
  }, []);
  if (!s) return <div className="p-10 text-center text-[#8A8780]">Loading…</div>;
  const set = (k, v) => setS((x) => ({ ...x, [k]: v }));
  const setP = (k, v) => setS((x) => ({ ...x, popup: { ...x.popup, [k]: v } }));
  const setN = (k, p) => setS((x) => ({ ...x, notifications: { ...x.notifications, [k]: { ...x.notifications[k], ...p } } }));
  const save = async () => {
    const { notify_labels, ...body } = s;
    try { await api.put("/membership/settings", body); toast.success("Settings saved"); } catch (e) { toast.error(formatApiError(e)); }
  };
  const num = (k) => <input type="number" className={inp} value={s[k]} onChange={(e) => set(k, Number(e.target.value))} data-testid={`ms-${k}`} />;
  const sw = (k, l) => <label className="inline-flex items-center gap-2 text-sm"><Switch checked={!!s[k]} onCheckedChange={(v) => set(k, v)} data-testid={`ms-${k}`} />{l}</label>;
  return (
    <div className="grid xl:grid-cols-2 gap-5" data-testid="membership-settings">
      <section className="rounded-xl border border-[#E3EAE5] bg-white p-4 space-y-3">
        <div className="font-heading text-[#0A4D31]">Billing & renewals</div>
        <div className="grid grid-cols-2 gap-3">
          <Row label="Billing"><select className={inp} value={s.billing_mode} onChange={(e) => set("billing_mode", e.target.value)} data-testid="ms-billing_mode">
            <option value="days">Fixed cycle (days)</option><option value="calendar_month">Calendar month</option></select></Row>
          <Row label="Cycle length (days)">{num("billing_cycle_days")}</Row>
          <Row label="Renewal reminder (days before)">{num("reminder_days")}</Row>
          <Row label="Grace period (days)">{num("grace_days")}</Row>
          <Row label="Payment retries">{num("retry_count")}</Row>
          <Row label="Upgrade pricing"><select className={inp} value={s.proration} onChange={(e) => set("proration", e.target.value)} data-testid="ms-proration">
            <option value="credit_remaining">Credit unused days of current plan</option></select></Row>
          <Row label="New benefits apply to"><select className={inp} value={s.benefit_policy} onChange={(e) => set("benefit_policy", e.target.value)} data-testid="ms-benefit_policy">
            <option value="new_members_only">New members only</option><option value="all_members">All current members too</option></select></Row>
          <Row label="Member schedule look-ahead (days)">{num("schedule_lookahead_days")}</Row>
        </div>
        <div className="flex flex-wrap gap-5">{sw("auto_renew_enabled", "AutoPay")}{sw("manual_renew_enabled", "Manual renewal")}{sw("allow_downgrade", "Allow downgrades")}</div>
        <p className="text-[11px] text-[#6B6A66]">Validity starts on the actual activation date: activated 19 Dec → renews 18 Jan with a 30-day cycle.</p>
        <Row label="Cancellation policy"><textarea rows={2} className={`${inp} h-auto py-2`} value={s.cancellation_policy} onChange={(e) => set("cancellation_policy", e.target.value)} data-testid="ms-cancel" /></Row>
        <Row label="Refund policy"><textarea rows={2} className={`${inp} h-auto py-2`} value={s.refund_policy} onChange={(e) => set("refund_policy", e.target.value)} data-testid="ms-refund" /></Row>
      </section>
      <section className="rounded-xl border border-[#E3EAE5] bg-white p-4 space-y-3">
        <div className="flex items-center justify-between"><div className="font-heading text-[#0A4D31]">Promotional popup</div>
          <Switch checked={s.popup.enabled} onCheckedChange={(v) => setP("enabled", v)} data-testid="ms-popup-enabled" /></div>
        <div className="grid grid-cols-2 gap-3">
          <Row label="How often"><select className={inp} value={s.popup.mode} onChange={(e) => setP("mode", e.target.value)} data-testid="ms-popup-mode">
            <option value="once">Once per customer</option><option value="every_n_days">Every few days</option><option value="until_dismissed">Until dismissed</option></select></Row>
          <Row label="Every (days)"><input type="number" className={inp} value={s.popup.every_days} onChange={(e) => setP("every_days", Number(e.target.value))} data-testid="ms-popup-days" /></Row>
          <Row label="Campaign start"><input type="date" className={inp} value={s.popup.start || ""} onChange={(e) => setP("start", e.target.value || null)} data-testid="ms-popup-start" /></Row>
          <Row label="Campaign end"><input type="date" className={inp} value={s.popup.end || ""} onChange={(e) => setP("end", e.target.value || null)} data-testid="ms-popup-end" /></Row>
        </div>
        <Row label="Title"><input className={inp} value={s.popup.title} onChange={(e) => setP("title", e.target.value)} data-testid="ms-popup-title" /></Row>
        <Row label="Message ({min_fee} = lowest plan fee)"><textarea rows={2} className={`${inp} h-auto py-2`} value={s.popup.body} onChange={(e) => setP("body", e.target.value)} data-testid="ms-popup-body" /></Row>
        <div className="text-xs font-semibold text-[#5C5A55]">Message by primary waste (optional)</div>
        <div className="space-y-1.5 max-h-48 overflow-y-auto">{wt.filter((w) => /diaper|pad|sanitary|bmw|medical/i.test(`${w.name} ${w.category}`)).map((w) => (
          <div key={w.id} className="grid grid-cols-[140px_1fr] gap-2 items-center text-xs"><span>{w.name}</span>
            <input className={inp} value={s.popup.by_waste?.[w.id] || ""} onChange={(e) => setP("by_waste", { ...s.popup.by_waste, [w.id]: e.target.value })} data-testid={`ms-popup-waste-${w.id}`} /></div>))}</div>
        <p className="text-[11px] text-[#6B6A66]">Only eligible customers without a membership see it, never more than your chosen frequency.</p>
      </section>
      <section className="rounded-xl border border-[#E3EAE5] bg-white p-4 space-y-2 xl:col-span-2" data-testid="ms-notifications">
        <div className="font-heading text-[#0A4D31]">Member notifications</div>
        <p className="text-xs text-[#6B6A66]">In-app + push. WhatsApp sends only when switched on here and a template is set for "Happiness Club membership" in WhatsApp CRM → Auto messages.</p>
        {Object.entries(s.notifications).map(([k, n]) => (
          <div key={k} className="grid lg:grid-cols-[200px_1fr_1.6fr_auto_auto] gap-2 items-center border-t pt-2" data-testid={`ms-notify-${k}`}>
            <span className="text-sm font-medium">{s.notify_labels[k]}</span>
            <input className={inp} value={n.title} onChange={(e) => setN(k, { title: e.target.value })} />
            <input className={inp} value={n.body} onChange={(e) => setN(k, { body: e.target.value })} />
            <label className="inline-flex items-center gap-1 text-xs"><Switch checked={n.whatsapp} onCheckedChange={(v) => setN(k, { whatsapp: v })} data-testid={`ms-notify-wa-${k}`} />WhatsApp</label>
            <Switch checked={n.enabled} onCheckedChange={(v) => setN(k, { enabled: v })} data-testid={`ms-notify-on-${k}`} />
          </div>))}
      </section>
      <div className="xl:col-span-2 flex justify-end"><button onClick={save} className="h-10 px-6 rounded-lg text-white font-semibold" style={{ background: HC.green }} data-testid="ms-save">Save settings</button></div>
    </div>
  );
}
