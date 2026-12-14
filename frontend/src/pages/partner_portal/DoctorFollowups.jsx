import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { CalendarCheck, CheckCircle, Clock, Warning, ArrowsClockwise, Plus, Stack, Bell, MagnifyingGlass, Trash, XCircle } from "@phosphor-icons/react";
import { AutoShell, Panel, Stat } from "../../components/partner/PartnerShell";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { ReschedDialog } from "../../components/partner/ReschedDialog";
import { DatePick } from "../../components/partner/DatePick";

const STATE = { due_today: ["Due Today", "#B45309", "#FEF3C7"], upcoming: ["Upcoming", "#1D4ED8", "#DBEAFE"], overdue: ["Overdue", "#B91C1C", "#FEE2E2"], completed: ["Completed", "#166534", "#DCFCE7"], missed: ["Missed", "#6B7280", "#F3F4F6"], cancelled: ["Cancelled", "#6B7280", "#F3F4F6"] };
const inp = "h-10 px-3 rounded-xl border border-[#E5E7EB] bg-white text-sm";
const fmt = (d) => (d ? new Date(d.length > 10 ? d : d + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—");

function AddDialog({ plans, onClose }) {
  const [f, setF] = useState({ patient_name: "", phone: "", reason: "", due_date: "", plan_id: "" });
  const send = async () => {
    try { await partnerApi.post("/service-partners/me/care/followups", { ...f, plan_id: f.plan_id || null, due_date: f.due_date || null }); toast.success("Follow-up added"); onClose(true); } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 grid place-items-center p-4" data-testid="fu-dialog">
      <div className="bg-white rounded-2xl p-5 w-full max-w-md space-y-3">
        <h3 className="font-bold text-lg">Add follow-up</h3>
        {[["patient_name", "Patient name"], ["phone", "Mobile (links the patient's app)"], ["reason", "Condition / reason"]].map(([k, l]) => (
          <input key={k} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} placeholder={l} aria-label={l} className={`${inp} w-full`} data-testid={`fu-${k}`} />
        ))}
        <select value={f.plan_id} onChange={(e) => setF({ ...f, plan_id: e.target.value })} className={`${inp} w-full`} data-testid="fu-plan" aria-label="Plan"><option value="">No plan — pick a date</option>{plans.map((p) => <option key={p.id} value={p.id}>{p.name} (every {p.every_days} days)</option>)}</select>
        {!f.plan_id && <DatePick value={f.due_date} onChange={(v) => setF({ ...f, due_date: v })} testid="fu-date" placeholder="Follow-up date" className="w-full" />}
        <div className="flex justify-end gap-2"><button type="button" onClick={() => onClose(false)} className="h-10 px-4 rounded-xl border" data-testid="fu-cancel">Cancel</button>
          <button type="button" onClick={send} className="h-10 px-4 rounded-xl bg-[#E11D2A] text-white font-semibold" data-testid="fu-save">Add follow-up</button></div>
      </div>
    </div>
  );
}

export default function DoctorFollowups() {
  const [d, setD] = useState(null);
  const [tab, setTab] = useState("all");
  const [q, setQ] = useState("");
  const [add, setAdd] = useState(false);
  const [resched, setResched] = useState(null);
  const [plan, setPlan] = useState({ name: "", every_days: 30 });
  const load = () => partnerApi.get("/service-partners/me/care/followups", { params: { tab, q: q || undefined } }).then((r) => setD(r.data)).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [tab, q]); // eslint-disable-line react-hooks/exhaustive-deps
  const act = async (f, status, date) => {
    if (status === "reschedule" && !date) return setResched(f);
    const body = { status, reschedule_date: date };
    try { await partnerApi.post(`/service-partners/me/care/followups/${f.id}/status`, body); setResched(null); if (date) toast.success(`Follow-up moved to ${fmt(date)}`); load(); } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const reminders = async () => { try { await partnerApi.put("/service-partners/me/care/followups/reminders", { enabled: !d.reminders }); setD({ ...d, reminders: !d.reminders }); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const addPlan = async () => { try { await partnerApi.post("/service-partners/me/care/followups/plans", plan); setPlan({ name: "", every_days: 30 }); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const delPlan = async (id) => { try { await partnerApi.delete(`/service-partners/me/care/followups/plans/${id}`); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  if (!d) return <AutoShell title="Follow-up Management" testid="doctor-followups"><div className="text-sm text-[#6B7280]">Loading…</div></AutoShell>;
  const s = d.stats;
  const tabs = [["all", "All Follow-ups"], ["due_today", `Due Today (${s.due_today})`], ["upcoming", `Upcoming (${s.upcoming})`], ["completed", "Completed"], ["overdue", `Overdue (${s.overdue})`], ["missed", `Missed (${s.missed})`]];
  return (
    <AutoShell title="Follow-up Management" subtitle="Track, schedule and manage patient follow-ups, reminders and continuity of care." testid="doctor-followups">
      <div className="flex flex-wrap gap-2 mb-4">{tabs.map(([k, l]) => <button key={k} type="button" onClick={() => setTab(k)} className={`h-11 px-5 rounded-xl text-sm font-semibold border ${tab === k ? "bg-[#E11D2A] text-white border-[#E11D2A]" : "bg-white"}`} data-testid={`fu-tab-${k}`}>{l}</button>)}</div>
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
        <Stat icon={CalendarCheck} label="Total Follow-ups" value={s.total} tone="red" testid="fu-stat-total" />
        <Stat icon={CheckCircle} label="Completed" value={s.completed} tone="green" testid="fu-stat-completed" />
        <Stat icon={CalendarCheck} label="Due Today" value={s.due_today} tone="blue" testid="fu-stat-due" />
        <Stat icon={Clock} label="Upcoming" value={s.upcoming} tone="amber" testid="fu-stat-upcoming" />
        <Stat icon={Warning} label="Overdue" value={s.overdue} tone="red" testid="fu-stat-overdue" />
      </div>
      <div className="grid xl:grid-cols-[1fr_360px] gap-4">
        <Panel title={`Patient Follow-ups (${d.items.length})`} icon={ArrowsClockwise} testid="fu-list"
          extra={<button type="button" onClick={() => setAdd(true)} className="h-10 px-4 rounded-xl border border-[#E11D2A] text-[#E11D2A] text-sm font-semibold inline-flex items-center gap-1" data-testid="fu-add"><Plus size={15} />Add Follow-up</button>}>
          <div className="px-5 pb-3"><div className="relative"><MagnifyingGlass size={16} className="absolute left-3 top-3 text-[#9CA3AF]" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search patient (name, mobile or condition)…" className={`${inp} w-full pl-9`} data-testid="fu-search" /></div></div>
          <div className="overflow-x-auto px-2 pb-3">
            <table className="w-full text-sm"><thead className="text-xs text-[#6B7280]"><tr>{["Patient", "Condition / Reason", "Created", "Follow-up Date", "Status", "Action"].map((h) => <th key={h} className="text-left px-3 py-2">{h}</th>)}</tr></thead>
              <tbody>
                {d.items.map((f) => { const [l, c, b] = STATE[f.state] || STATE.upcoming; return (
                  <tr key={f.id} className="border-t" data-testid={`fu-row-${f.id}`}>
                    <td className="px-3 py-2.5"><div className="font-semibold">{f.patient_name}</div><div className="text-xs text-[#6B7280]">{f.patient_phone || (f.customer_id ? "In app" : "")}</div></td>
                    <td className="px-3">{f.reason}</td><td className="px-3 text-[#6B7280]">{fmt(f.created_at)}</td>
                    <td className="px-3 font-semibold">{fmt(f.due_date)}</td>
                    <td className="px-3"><span className="px-2 py-0.5 rounded-md text-xs font-semibold" style={{ color: c, background: b }} data-testid={`fu-state-${f.id}`}>{l}</span></td>
                    <td className="px-3 whitespace-nowrap">
                      {f.status === "scheduled" && <>
                        {f.patient_phone && <a href={`tel:${f.patient_phone}`} className="text-xs font-semibold mr-2 text-[#111827]" data-testid={`fu-call-${f.id}`}>Call</a>}
                        <button type="button" onClick={() => act(f, "completed")} className="text-xs font-semibold text-[#16A34A] mr-2" data-testid={`fu-done-${f.id}`}>Done</button>
                        <button type="button" onClick={() => act(f, "reschedule")} className="text-xs font-semibold text-[#2563EB] mr-2" data-testid={`fu-resched-${f.id}`}>Reschedule</button>
                        <button type="button" onClick={() => act(f, "missed")} className="text-xs font-semibold text-[#DC2626]" data-testid={`fu-missed-${f.id}`}>Missed</button>
                      </>}
                    </td>
                  </tr>); })}
                {!d.items.length && <tr><td colSpan={6} className="text-center py-8 text-[#9CA3AF]">No follow-ups here. Follow-up dates you set on prescriptions appear automatically.</td></tr>}
              </tbody></table>
          </div>
        </Panel>
        <div className="space-y-4">
          <Panel title="Follow-up Plan Templates" icon={Stack} testid="fu-plans">
            <div className="px-5 pb-4 space-y-2 text-sm">
              {d.plans.map((p) => <div key={p.id} className="flex items-center gap-2 border-b py-1.5" data-testid={`fu-plan-${p.id}`}><span className="flex-1 font-semibold">{p.name}</span><span className="text-[#6B7280]">Every {p.every_days} days</span>
                <button type="button" onClick={() => delPlan(p.id)} aria-label="Delete plan" data-testid={`fu-plan-del-${p.id}`}><Trash size={15} className="text-[#DC2626]" /></button></div>)}
              <div className="flex gap-2 pt-1"><input value={plan.name} onChange={(e) => setPlan({ ...plan, name: e.target.value })} placeholder="Plan name" className={`${inp} flex-1 min-w-0`} data-testid="fu-plan-name" />
                <input type="number" min={1} value={plan.every_days} onChange={(e) => setPlan({ ...plan, every_days: +e.target.value })} className={`${inp} w-16 shrink-0`} aria-label="Every days" data-testid="fu-plan-days" />
                <button type="button" disabled={plan.name.length < 2} onClick={addPlan} className="h-10 px-3 shrink-0 rounded-xl bg-[#E11D2A] text-white disabled:opacity-50" aria-label="Add plan" data-testid="fu-plan-add"><Plus size={16} /></button></div>
            </div>
          </Panel>
          <Panel title="Follow-up Reminders" icon={Bell} testid="fu-reminders" extra={<button type="button" onClick={reminders} aria-pressed={d.reminders} data-testid="fu-reminders-toggle" className={`w-11 h-6 rounded-full relative ${d.reminders ? "bg-[#16A34A]" : "bg-[#D1D5DB]"}`}><span className={`absolute left-0 top-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${d.reminders ? "translate-x-5" : "translate-x-0.5"}`} /></button>}>
            <div className="px-5 pb-4 text-sm text-[#4B5563]">Patients get an app notification the day before and on the day of their follow-up.</div>
          </Panel>
          <Panel title="Follow-up Summary (This Month)" icon={CalendarCheck} testid="fu-summary">
            <div className="px-5 pb-4 grid grid-cols-3 gap-2 text-center">
              {[["Scheduled", d.summary.scheduled, CalendarCheck, "#E11D2A"], ["Completed", d.summary.completed, CheckCircle, "#16A34A"], ["Missed", d.summary.missed, XCircle, "#DC2626"]].map(([l, n, I, c]) => (
                <div key={l} className="rounded-xl bg-[#F9FAFB] py-3"><I size={22} style={{ color: c }} className="mx-auto" /><div className="text-xs mt-1">{l}</div><div className="text-2xl font-extrabold">{n}</div></div>))}
            </div>
          </Panel>
        </div>
      </div>
      {resched && <ReschedDialog item={resched} onClose={() => setResched(null)} onSave={(dt) => act(resched, "reschedule", dt)} />}
      {add && <AddDialog plans={d.plans} onClose={(ok) => { setAdd(false); if (ok) load(); }} />}
    </AutoShell>
  );
}
