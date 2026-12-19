import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, Play, Trash, DownloadSimple, MagnifyingGlass } from "@phosphor-icons/react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../components/ui/dialog";
import { api, formatApiError } from "../../lib/api";
import { HC, inp, dmy, StatusPill } from "../../components/membership/hc";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
const BLANK = { name: "", plan_ids: [], customer_ids: [], frequency: "weekly", weekdays: [0], service_category_id: "", package_id: "", waste_type_ids: [],
  ward_ids: [], zone_ids: [], route_id: "", staff_id: "", max_pickups: "", effective_from: today(), end_date: "", status: "active" };

const Multi = ({ items, value, onChange, testid }) => (
  <select multiple value={value} onChange={(e) => onChange([...e.target.selectedOptions].map((o) => o.value))} className={`${inp} h-24`} data-testid={testid}>
    {items.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
  </select>
);

const SchedDialog = ({ s, plans, cat, onClose, onSaved }) => {
  const [f, setF] = useState({ ...BLANK, ...s });
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const save = async () => {
    const body = { ...f, max_pickups: f.max_pickups ? Number(f.max_pickups) : null, end_date: f.end_date || null,
      service_category_id: f.service_category_id || null, package_id: f.package_id || null, staff_id: f.staff_id || null, route_id: f.route_id || null,
      customer_ids: typeof f.customer_ids === "string" ? f.customer_ids.split(/[\s,]+/).filter(Boolean) : f.customer_ids };
    ["id", "tenant_id", "created_at", "created_by", "updated_at", "version", "last_run_at", "last_run", "is_deleted"].forEach((k) => delete body[k]);
    try { s?.id ? await api.put(`/membership/schedules/${s.id}`, body) : await api.post("/membership/schedules", body); toast.success("Schedule saved"); onSaved(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto" data-testid="sched-dialog">
        <DialogHeader><DialogTitle>{s?.id ? "Edit member schedule" : "New member collection schedule"}</DialogTitle></DialogHeader>
        <div className="grid sm:grid-cols-2 gap-3 text-xs font-semibold text-[#5C5A55]">
          <label className="sm:col-span-2">Name<input className={inp} value={f.name} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Happiness Plus — Mondays" data-testid="sched-name" /></label>
          <label>Membership plans<Multi items={plans} value={f.plan_ids} onChange={(v) => set("plan_ids", v)} testid="sched-plans" /></label>
          <label>Selected customers (IDs, optional)<textarea className={`${inp} h-24 py-2`} value={Array.isArray(f.customer_ids) ? f.customer_ids.join(", ") : f.customer_ids} onChange={(e) => set("customer_ids", e.target.value)} data-testid="sched-customers" /></label>
          <label>Frequency<select className={inp} value={f.frequency} onChange={(e) => set("frequency", e.target.value)} data-testid="sched-frequency">
            <option value="weekly">Every week</option><option value="biweekly">Every other week</option><option value="monthly">First week of month</option></select></label>
          <div>Collection days<div className="flex gap-1 mt-1">{DAYS.map((d, i) => (
            <button type="button" key={d} onClick={() => set("weekdays", f.weekdays.includes(i) ? f.weekdays.filter((x) => x !== i) : [...f.weekdays, i])} data-testid={`sched-day-${i}`}
              className={`w-10 h-9 rounded-lg text-xs ${f.weekdays.includes(i) ? "bg-[#0E6B43] text-white" : "border"}`}>{d}</button>))}</div></div>
          <label>Service category<select className={inp} value={f.service_category_id || ""} onChange={(e) => set("service_category_id", e.target.value)} data-testid="sched-category">
            <option value="">—</option>{cat.service_categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label>Package<select className={inp} value={f.package_id || ""} onChange={(e) => set("package_id", e.target.value)} data-testid="sched-package">
            <option value="">—</option>{cat.packages.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label>Waste categories<Multi items={cat.waste_types} value={f.waste_type_ids} onChange={(v) => set("waste_type_ids", v)} testid="sched-waste" /></label>
          <label>Wards<Multi items={cat.wards} value={f.ward_ids} onChange={(v) => set("ward_ids", v)} testid="sched-wards" /></label>
          <label>Health zones<Multi items={cat.zones} value={f.zone_ids} onChange={(v) => set("zone_ids", v)} testid="sched-zones" /></label>
          <label>Assigned staff<select className={inp} value={f.staff_id || ""} onChange={(e) => set("staff_id", e.target.value)} data-testid="sched-staff">
            <option value="">Assign later</option>{cat.staff.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label>Max pickups per day<input type="number" className={inp} value={f.max_pickups || ""} onChange={(e) => set("max_pickups", e.target.value)} data-testid="sched-max" /></label>
          <label>Effective from<input type="date" className={inp} value={f.effective_from} onChange={(e) => set("effective_from", e.target.value)} data-testid="sched-from" /></label>
          <label>End date (optional)<input type="date" className={inp} value={f.end_date || ""} onChange={(e) => set("end_date", e.target.value)} data-testid="sched-end" /></label>
          <label>Status<select className={inp} value={f.status} onChange={(e) => set("status", e.target.value)} data-testid="sched-status"><option value="active">Active</option><option value="paused">Paused</option></select></label>
        </div>
        <p className="text-[11px] text-[#6B6A66]">Priority: emergency bookings → member schedule → regular schedule → one-time reschedules. A customer never gets two requests on the same day, and holidays are skipped.</p>
        <div className="flex justify-end gap-2"><button onClick={onClose} className="h-10 px-4 rounded-lg border">Cancel</button>
          <button onClick={save} className="h-10 px-5 rounded-lg text-white font-semibold" style={{ background: HC.green }} data-testid="sched-save">Save schedule</button></div>
      </DialogContent>
    </Dialog>
  );
};

export default function MemberSchedules() {
  const [rows, setRows] = useState(null);
  const [scheds, setScheds] = useState([]);
  const [plans, setPlans] = useState([]);
  const [cat, setCat] = useState(null);
  const [q, setQ] = useState("");
  const [planF, setPlanF] = useState("");
  const [edit, setEdit] = useState(null);
  const [sel, setSel] = useState([]);
  const load = () => {
    api.get("/membership/schedule-customers", { params: { q: q || undefined, plan_id: planF || undefined } }).then((r) => setRows(r.data)).catch((e) => toast.error(formatApiError(e)));
    api.get("/membership/schedules").then((r) => setScheds(r.data)).catch(() => {});
  };
  useEffect(() => { load(); }, [planF]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { api.get("/membership/plans").then((r) => setPlans(r.data)).catch(() => {}); api.get("/membership/catalogue").then((r) => setCat(r.data)).catch(() => {}); }, []);
  const run = (s) => api.post(`/membership/schedules/${s.id}/run`).then((r) => { toast.success(`Created ${r.data.created} · skipped ${r.data.skipped}`); load(); }).catch((e) => toast.error(formatApiError(e)));
  const del = (s) => window.confirm(`Stop and remove "${s.name}"? Existing bookings stay.`) && api.delete(`/membership/schedules/${s.id}`).then(load);
  const exportCsv = () => {
    const list = rows.filter((r) => !sel.length || sel.includes(r.membership_id));
    const cols = ["customer_name", "customer_code", "phone", "plan", "waste", "address", "zone", "ward", "schedule", "expiry_at", "status"];
    const csv = [cols.join(","), ...list.map((r) => cols.map((c) => `"${String(r[c] ?? "").replace(/"/g, '""')}"`).join(","))].join("\n");
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" })); a.download = "subscription-customers.csv"; a.click();
  };
  return (
    <div className="space-y-5" data-testid="member-schedules">
      <section className="rounded-xl border border-[#E3EAE5] bg-white p-4">
        <div className="flex items-center justify-between mb-3"><div className="font-heading text-[#0A4D31]">Member collection schedules</div>
          <button onClick={() => setEdit({})} disabled={!cat} className="h-9 px-3 rounded-lg text-white text-sm inline-flex items-center gap-1" style={{ background: HC.green }} data-testid="sched-new"><Plus size={14} />New schedule</button></div>
        {scheds.length === 0 && <div className="text-sm text-[#8A8780]">No member schedules yet.</div>}
        <div className="grid md:grid-cols-2 gap-3">{scheds.map((s) => (
          <div key={s.id} className="rounded-xl border border-[#E3EAE5] p-3 flex items-start gap-3" data-testid={`sched-card-${s.id}`}>
            <div className="flex-1"><div className="font-semibold">{s.name} <StatusPill s={s.status === "active" ? "active" : "paused"} /></div>
              <div className="text-xs text-[#6B6A66]">{s.frequency} · {(s.weekdays || []).map((d) => DAYS[d]).join(", ")} · from {s.effective_from}{s.end_date ? ` to ${s.end_date}` : ""}</div>
              <div className="text-xs text-[#6B6A66]">{(s.plan_ids || []).map((id) => plans.find((p) => p.id === id)?.name).filter(Boolean).join(", ")}{s.last_run ? ` · last run: ${s.last_run.created} created` : ""}</div></div>
            <button onClick={() => run(s)} className="h-8 px-2 rounded border text-xs inline-flex items-center gap-1" data-testid={`sched-run-${s.id}`}><Play size={12} />Generate 7 days</button>
            <button onClick={() => setEdit(s)} className="h-8 px-2 rounded border text-xs" data-testid={`sched-edit-${s.id}`}>Edit</button>
            <button onClick={() => del(s)} className="h-8 px-2 rounded border text-xs text-[#B4141F]" data-testid={`sched-del-${s.id}`}><Trash size={12} /></button>
          </div>))}</div>
      </section>
      <section className="rounded-xl border border-[#E3EAE5] bg-white">
        <div className="p-3 flex flex-wrap gap-2 items-center border-b">
          <div className="relative"><MagnifyingGlass size={14} className="absolute left-2.5 top-3 text-[#8A8780]" />
            <input className={`${inp} pl-8 w-64`} placeholder="Search name, phone, member ID" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && load()} data-testid="subs-search" /></div>
          <select className={`${inp} w-52`} value={planF} onChange={(e) => setPlanF(e.target.value)} data-testid="subs-plan-filter"><option value="">All plans</option>{plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          <span className="text-xs text-[#6B6A66]">{sel.length ? `${sel.length} selected` : `${rows?.length ?? 0} subscription customers`}</span>
          {sel.length > 0 && cat && <button onClick={() => setEdit({ customer_ids: rows.filter((r) => sel.includes(r.membership_id)).map((r) => r.customer_id) })} className="h-9 px-3 rounded-lg border text-sm" data-testid="subs-bulk-schedule">Schedule selected</button>}
          <button onClick={exportCsv} disabled={!rows?.length} className="ml-auto h-9 px-3 rounded-lg border text-sm inline-flex items-center gap-1" data-testid="subs-export"><DownloadSimple size={14} />Export</button>
        </div>
        <div className="overflow-x-auto"><table className="w-full text-sm" data-testid="subs-table">
          <thead className="bg-[#F4F8F5] text-[11px] uppercase tracking-wider text-[#5C5A55]"><tr>
            <th className="p-2"><input type="checkbox" onChange={(e) => setSel(e.target.checked ? rows.map((r) => r.membership_id) : [])} data-testid="subs-select-all" /></th>
            {["Customer", "Mobile", "Plan", "Primary waste", "Address", "Zone / Ward", "Collection day", "Expiry", "Status"].map((h) => <th key={h} className="p-2 text-left">{h}</th>)}</tr></thead>
          <tbody>{(rows || []).map((r) => (
            <tr key={r.membership_id} className="border-t" data-testid={`subs-row-${r.membership_id}`}>
              <td className="p-2"><input type="checkbox" checked={sel.includes(r.membership_id)} onChange={(e) => setSel(e.target.checked ? [...sel, r.membership_id] : sel.filter((x) => x !== r.membership_id))} /></td>
              <td className="p-2"><div className="font-medium">{r.customer_name}</div><div className="text-xs text-[#8A8780]">{r.customer_code} · {r.member_no}</div></td>
              <td className="p-2 font-mono text-xs">{r.phone}</td><td className="p-2">{r.plan}</td><td className="p-2 text-xs">{r.waste || "—"}</td>
              <td className="p-2 text-xs max-w-[220px] truncate">{r.address}</td><td className="p-2 text-xs">{r.zone || "—"} / {r.ward || "—"}</td>
              <td className="p-2 text-xs">{r.collection_days ? r.collection_days.map((d) => DAYS[d]).join(", ") : <span className="text-[#8A8780]">Regular</span>}</td>
              <td className="p-2 text-xs">{dmy(r.expiry_at)}</td><td className="p-2"><StatusPill s={r.status} /></td></tr>))}
          </tbody></table>
          {rows && rows.length === 0 && <div className="p-8 text-center text-[#8A8780]">No subscription customers yet.</div>}</div>
      </section>
      {edit && cat && <SchedDialog s={edit} plans={plans} cat={cat} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
    </div>
  );
}
