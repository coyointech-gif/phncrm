import React, { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Users, Storefront, HandPointing, UploadSimple, X } from "@phosphor-icons/react";
import AppShell from "../../../components/layout/AppShell";
import { api, formatApiError } from "../../../lib/api";
import { useAuth } from "../../../lib/auth";
import WaTabs, { IS_SUPER, usable } from "./WaTabs";
import { BlankMapper, slotCount, mappingReady, renderPreview, PhonePreview } from "../../../components/whatsapp/BlankMapper";

const FIELDS = ["customer_name", "first_name", "customer_id", "mr_no", "due_amount", "bill_count", "company"];
const LABELS = { customer_name: "Name", first_name: "First name", customer_id: "Customer ID", mr_no: "MR number", due_amount: "Total due (₹)", bill_count: "Unpaid bills", company: "Rescigo Health" };
const EMPTY = { package_ids: [], plan_status: null, state_id: null, district_id: null, lsgd_id: null, zone_id: null, ward_ids: [], has_dues: false, due_min: null, overdue_days: null };
const sel = "w-full border border-[#E5E2D9] rounded-md px-2.5 py-2 text-sm bg-white";
const Card = ({ n, title, children }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-lg p-5" data-testid={`wa-step-${n}`}>
    <div className="flex items-center gap-2 mb-4"><span className="w-6 h-6 rounded-full bg-[#0B2B66] text-white text-xs flex items-center justify-center font-bold">{n}</span><span className="font-heading text-lg">{title}</span></div>
    {children}
  </div>
);

const Picker = ({ picked, setPicked }) => {
  const [q, setQ] = useState(""); const [rows, setRows] = useState([]);
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return; }
    const t = setTimeout(() => api.get("/crm/whatsapp/contacts/search", { params: { q } }).then(r => setRows(r.data || [])), 300);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="space-y-2">
      <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search a customer or partner to add" data-testid="wa-pick-search" className={sel}/>
      {rows.length > 0 && <div className="border border-[#E5E2D9] rounded-md max-h-40 overflow-y-auto">
        {rows.map(r => <button key={r.id} data-testid={`wa-pick-add-${r.id}`} onClick={() => { if (!picked.some(p => p.id === r.id)) setPicked([...picked, { kind: r.kind, id: r.id, name: r.name }]); }}
          className="w-full text-left px-3 py-1.5 text-sm hover:bg-[#F7F6F2]">{r.name} <span className="text-xs text-[#8A8780]">· {r.kind} · {r.phone}</span></button>)}
      </div>}
      <div className="flex flex-wrap gap-1.5">{picked.map(p => (
        <span key={p.id} className="inline-flex items-center gap-1 text-xs bg-[#E8EEF9] text-[#0B2B66] px-2 py-1 rounded-full">{p.name}
          <button onClick={() => setPicked(picked.filter(x => x.id !== p.id))} data-testid={`wa-pick-remove-${p.id}`}><X size={11}/></button></span>))}</div>
    </div>
  );
};

const LocationFilters = ({ f, setF, locs, zones }) => {
  const of = (type, parent) => locs.filter(l => l.type === type && (!parent || l.parent_id === parent));
  const wards = of("ward", f.lsgd_id);
  return (
    <div className="grid sm:grid-cols-2 gap-3">
      <select value={f.state_id || ""} onChange={e => setF({ ...f, state_id: e.target.value || null, district_id: null, lsgd_id: null, ward_ids: [] })} data-testid="wa-f-state" className={sel}>
        <option value="">Any state</option>{of("state").map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select>
      <select value={f.district_id || ""} onChange={e => setF({ ...f, district_id: e.target.value || null, lsgd_id: null, ward_ids: [] })} data-testid="wa-f-district" className={sel}>
        <option value="">Any district</option>{of("district", f.state_id).map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select>
      <select value={f.lsgd_id || ""} onChange={e => setF({ ...f, lsgd_id: e.target.value || null, ward_ids: [] })} data-testid="wa-f-lsgd" className={sel}>
        <option value="">Any local body (LSGD)</option>{of("lsgd", f.district_id).map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select>
      <select value={f.zone_id || ""} onChange={e => setF({ ...f, zone_id: e.target.value || null })} data-testid="wa-f-zone" className={sel}>
        <option value="">Any health zone</option>{zones.map(z => <option key={z.id} value={z.id}>{z.name}</option>)}</select>
      <div className="sm:col-span-2">
        <div className="text-xs text-[#5C5A55] mb-1">Wards {f.lsgd_id ? "" : "(pick a local body to narrow the list)"}</div>
        <div className="max-h-32 overflow-y-auto border border-[#E5E2D9] rounded-md p-2 flex flex-wrap gap-1.5" data-testid="wa-f-wards">
          {wards.slice(0, 300).map(w => {
            const on = f.ward_ids.includes(w.id);
            return <button key={w.id} onClick={() => setF({ ...f, ward_ids: on ? f.ward_ids.filter(x => x !== w.id) : [...f.ward_ids, w.id] })} data-testid={`wa-f-ward-${w.id}`}
              className={`text-[11px] px-2 py-1 rounded-full transition-colors ${on ? "bg-[#0B2B66] text-white" : "bg-[#F0EEE6] hover:bg-[#E5E2D9]"}`}>{w.name}</button>;
          })}
        </div>
      </div>
    </div>
  );
};

const PlanDueFilters = ({ f, setF, pkgs }) => (
  <div className="grid sm:grid-cols-2 gap-3">
    <div className="sm:col-span-2 flex flex-wrap gap-1.5" data-testid="wa-f-plans">
      {pkgs.map(p => { const on = f.package_ids.includes(p.id); return (
        <button key={p.id} onClick={() => setF({ ...f, package_ids: on ? f.package_ids.filter(x => x !== p.id) : [...f.package_ids, p.id] })} data-testid={`wa-f-plan-${p.id}`}
          className={`text-xs px-2.5 py-1 rounded-full transition-colors ${on ? "bg-[#2D5A27] text-white" : "bg-[#F0EEE6] hover:bg-[#E5E2D9]"}`}>{p.name}</button>); })}
    </div>
    <select value={f.plan_status || ""} onChange={e => setF({ ...f, plan_status: e.target.value || null })} data-testid="wa-f-plan-status" className={sel}>
      <option value="">Active or expired</option><option value="active">Active only</option><option value="expired">Expired / inactive only</option></select>
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.has_dues} onChange={e => setF({ ...f, has_dues: e.target.checked })} data-testid="wa-f-has-dues"/>Has payment dues</label>
    <input type="number" min={0} value={f.due_min ?? ""} onChange={e => setF({ ...f, due_min: e.target.value === "" ? null : Number(e.target.value) })} placeholder="Due above ₹" data-testid="wa-f-due-min" className={sel}/>
    <input type="number" min={1} value={f.overdue_days ?? ""} onChange={e => setF({ ...f, overdue_days: e.target.value === "" ? null : Number(e.target.value) })} placeholder="Overdue more than N days" data-testid="wa-f-overdue" className={sel}/>
  </div>
);

export default function WaBroadcastNew() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [opts, setOpts] = useState({ packages: [], locations: [], health_zones: [], partner_types: [] });
  const [kind, setKind] = useState("customers");
  const [ptypes, setPtypes] = useState([]);
  const [picked, setPicked] = useState([]);
  const [f, setF] = useState(EMPTY);
  const [count, setCount] = useState(null);
  const [tpls, setTpls] = useState([]);
  const [tid, setTid] = useState("");
  const [mapping, setMapping] = useState([]);
  const [att, setAtt] = useState(null);
  const [name, setName] = useState("");
  const [when, setWhen] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get("/crm/whatsapp/broadcasts/options").then(r => setOpts(r.data)).catch(() => {});
    api.get("/crm/whatsapp/templates").then(r => setTpls((r.data || []).filter(usable))).catch(() => {});
  }, []);
  const audience = useMemo(() => ({ kind, partner_types: ptypes, picked: picked.map(({ kind: k, id }) => ({ kind: k, id })), filters: f }), [kind, ptypes, picked, f]);
  useEffect(() => {
    setCount(null);
    const t = setTimeout(() => api.post("/crm/whatsapp/broadcasts/audience", audience).then(r => setCount(r.data.count)).catch(() => setCount(0)), 400);
    return () => clearTimeout(t);
  }, [audience]);
  const tpl = tpls.find(t => t.id === tid);
  const upload = async (file) => {
    const fd = new FormData(); fd.append("file", file);
    try { const r = await api.post("/crm/whatsapp/broadcasts/upload", fd); setAtt(r.data); toast.success("File attached"); } catch (e) { toast.error(formatApiError(e)); }
  };
  const submit = async () => {
    setBusy(true);
    try {
      const r = await api.post("/crm/whatsapp/broadcasts", { name, audience, template_id: tid, mapping, doc_url: att?.url || null, doc_name: att?.name || null, schedule_at: when || null });
      toast.success(r.data.status === "pending_approval" ? "Submitted — waiting for superadmin approval" : r.data.status === "scheduled" ? "Scheduled" : "Sending now");
      nav(`/crm/whatsapp/broadcasts/${r.data.id}`);
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const ready = name.trim().length >= 2 && tid && count > 0 && mappingReady(slotCount(tpl), mapping);
  const KINDS = [["customers", "Customers", Users], ["partners", "Partners", Storefront], ["picked", "Hand-pick people", HandPointing]];
  return (
    <AppShell title="WhatsApp CRM" subtitle="New broadcast">
      <WaTabs/>
      <div className="grid lg:grid-cols-[1fr_300px] gap-5">
        <div className="space-y-4">
          <Card n={1} title="Pick an audience">
            <div className="grid grid-cols-3 gap-2">
              {KINDS.map(([k, l, I]) => <button key={k} onClick={() => setKind(k)} data-testid={`wa-aud-${k}`}
                className={`p-3 rounded-lg border text-sm flex flex-col items-center gap-1 transition-colors ${kind === k ? "border-[#0B2B66] bg-[#E8EEF9] text-[#0B2B66]" : "border-[#E5E2D9] hover:border-[#0B2B66]"}`}><I size={20}/>{l}</button>)}
            </div>
            {kind === "partners" && <div className="flex flex-wrap gap-1.5 mt-3" data-testid="wa-aud-partner-types">
              {opts.partner_types.map(t => { const on = ptypes.includes(t); return <button key={t} onClick={() => setPtypes(on ? ptypes.filter(x => x !== t) : [...ptypes, t])} data-testid={`wa-ptype-${t}`}
                className={`text-xs px-2.5 py-1 rounded-full capitalize ${on ? "bg-[#0B2B66] text-white" : "bg-[#F0EEE6]"}`}>{t.replace("_", " ")}</button>; })}
              <span className="text-[11px] text-[#8A8780] self-center">{ptypes.length ? "" : "All partner types"}</span>
            </div>}
            {kind === "picked" && <div className="mt-3"><Picker picked={picked} setPicked={setPicked}/></div>}
          </Card>
          {kind === "customers" && <Card n={2} title="Filter">
            <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">Plan & dues</div>
            <PlanDueFilters f={f} setF={setF} pkgs={opts.packages}/>
            <div className="text-xs uppercase tracking-wider text-[#8A8780] mt-5 mb-2">Location</div>
            <LocationFilters f={f} setF={setF} locs={opts.locations} zones={opts.health_zones}/>
            <button onClick={() => setF(EMPTY)} data-testid="wa-f-clear" className="mt-3 text-xs text-[#0B2B66] underline">Clear filters</button>
          </Card>}
          <Card n={kind === "customers" ? 3 : 2} title="Message">
            <select value={tid} onChange={e => { setTid(e.target.value); setMapping([]); }} data-testid="wa-bc-template" className={sel}>
              <option value="">Choose an approved template…</option>{tpls.map(t => <option key={t.id} value={t.id}>{t.name} · {t.category}</option>)}</select>
            {tpl && <div className="mt-3"><BlankMapper count={slotCount(tpl)} extras={tpl.extras} body={tpl.var_count || 0} mapping={mapping} setMapping={setMapping} fields={FIELDS} labels={LABELS} testPrefix="wa-bc-blank"/></div>}
            {tpl && tpl.header_type !== "none" && <label className="mt-3 inline-flex items-center gap-1.5 text-xs px-3 py-2 rounded-full border border-[#E5E2D9] cursor-pointer hover:border-[#0B2B66]" data-testid="wa-bc-attach">
              <UploadSimple size={13}/>{att ? `Attached: ${att.name}` : "Attach a PDF or image (optional)"}
              <input type="file" accept="application/pdf,image/*" className="hidden" onChange={e => e.target.files[0] && upload(e.target.files[0])} data-testid="wa-bc-attach-input"/></label>}
          </Card>
          <Card n={kind === "customers" ? 4 : 3} title="Send">
            <input value={name} onChange={e => setName(e.target.value)} placeholder="Broadcast name, e.g. Ward 12 dues reminder" data-testid="wa-bc-name" className={sel}/>
            <div className="flex flex-wrap items-center gap-3 mt-3 text-sm">
              <label className="flex items-center gap-1.5"><input type="radio" checked={!when} onChange={() => setWhen("")} data-testid="wa-bc-now"/>Send now</label>
              <label className="flex items-center gap-1.5"><input type="radio" checked={!!when} onChange={() => setWhen(new Date(Date.now() + 3600e3 + 19800e3).toISOString().slice(0, 16))} data-testid="wa-bc-schedule"/>Schedule (India time)</label>
              {when && <input type="datetime-local" value={when} onChange={e => setWhen(e.target.value)} data-testid="wa-bc-when" className="border border-[#E5E2D9] rounded-md px-2 py-1.5 text-sm"/>}
            </div>
            {!IS_SUPER(user) && <p className="text-xs text-[#7A5A11] bg-[#FFF7E0] rounded-md px-3 py-2 mt-3">Your broadcast goes to the superadmin for approval before anything is sent.</p>}
            <button disabled={!ready || busy} onClick={submit} data-testid="wa-bc-submit" className="mt-4 w-full py-3 rounded-md bg-[#0B2B66] text-white text-sm font-medium disabled:opacity-50 hover:bg-[#08214F] transition-colors">
              {busy ? "Saving…" : IS_SUPER(user) ? (when ? "Schedule broadcast" : "Send broadcast now") : "Submit for approval"}</button>
          </Card>
        </div>
        <div className="space-y-4 lg:sticky lg:top-4 h-fit">
          <div className="bg-[#0B2B66] text-white rounded-lg p-5" data-testid="wa-bc-count-card">
            <div className="text-[11px] uppercase tracking-[0.18em] opacity-70">Recipients</div>
            <div className="font-heading text-5xl mt-1" data-testid="wa-bc-count">{count === null ? "…" : count}</div>
            <div className="text-xs opacity-70 mt-1">People who replied STOP are left out automatically</div>
          </div>
          <PhonePreview text={tpl ? renderPreview(tpl.body, mapping, LABELS) : ""} attachment={att?.name} testid="wa-bc-preview"/>
        </div>
      </div>
    </AppShell>
  );
}
