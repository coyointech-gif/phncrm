import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, Trash, PencilSimple, Users, Crown } from "@phosphor-icons/react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../components/ui/dialog";
import { Switch } from "../../components/ui/switch";
import { api, formatApiError } from "../../lib/api";
import { HC, inr, inp, StatusPill, BENEFIT_KINDS, benefitText } from "../../components/membership/hc";

const EMPTY = { name: "", short_desc: "", description: "", fee: 99, discounted_fee: null, duration_days: null, capacity: null, terms: "", tier: 1,
  image_url: "", banner_url: "", autopay_enabled: true, manual_enabled: true, popup_message: "",
  targeting: { mode: "all", waste_type_ids: [], waste_match: "any", ward_ids: [], zone_ids: [], lsgd_ids: [], district_ids: [], customer_types: [],
    package_ids: [], customer_kind: "all", new_within_days: 30, include_customer_ids: [], exclude_customer_ids: [], only_selected: false },
  services: [], benefits: [] };

const Chips = ({ items, value, onChange, testid }) => (
  <div className="flex flex-wrap gap-1.5 max-h-40 overflow-y-auto" data-testid={testid}>
    {items.map((i) => {
      const on = value.includes(i.id);
      return (
        <button type="button" key={i.id} onClick={() => onChange(on ? value.filter((x) => x !== i.id) : [...value, i.id])}
          className={`px-2.5 py-1 rounded-full text-xs border transition-colors ${on ? "bg-[#0E6B43] text-white border-[#0E6B43]" : "bg-white border-[#DCE3DE] hover:border-[#0E6B43]"}`}>{i.name}</button>
      );
    })}
  </div>
);

const Sec = ({ title, children }) => <section className="rounded-xl border border-[#E3EAE5] p-4 space-y-3"><div className="font-heading text-[#0A4D31]">{title}</div>{children}</section>;
const ids = (s) => s.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);

const PlanDialog = ({ plan, cat, onClose, onSaved }) => {
  const [f, setF] = useState(() => ({ ...EMPTY, ...plan, targeting: { ...EMPTY.targeting, ...(plan?.targeting || {}) } }));
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const setT = (k, v) => setF((x) => ({ ...x, targeting: { ...x.targeting, [k]: v } }));
  const t = f.targeting;
  const toggleSvc = (kind, it, vertical) => {
    const has = f.services.some((s) => s.ref_id === it.id && s.kind === kind);
    set("services", has ? f.services.filter((s) => !(s.ref_id === it.id && s.kind === kind)) : [...f.services, { kind, ref_id: it.id, name: it.name, vertical }]);
  };
  const svcIds = (kind) => f.services.filter((s) => s.kind === kind).map((s) => s.ref_id);
  const save = async () => {
    setBusy(true);
    const body = { ...f, fee: Number(f.fee), discounted_fee: f.discounted_fee === "" || f.discounted_fee == null ? null : Number(f.discounted_fee),
      duration_days: f.duration_days ? Number(f.duration_days) : null, capacity: f.capacity ? Number(f.capacity) : null, tier: Number(f.tier) || 1,
      benefits: f.benefits.map((b) => ({ ...b, value: b.value === "" || b.value == null ? null : Number(b.value), monthly_limit: b.monthly_limit ? Number(b.monthly_limit) : null })) };
    ["id", "tenant_id", "code", "status", "created_at", "created_by", "updated_at", "updated_by", "version", "active_members", "published_at"].forEach((k) => delete body[k]);
    try { const r = plan?.id ? await api.put(`/membership/plans/${plan.id}`, body) : await api.post("/membership/plans", body); toast.success("Plan saved"); onSaved(r.data); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto" data-testid="plan-dialog">
        <DialogHeader><DialogTitle>{plan?.id ? `Edit ${plan.name}` : "New membership plan"}</DialogTitle></DialogHeader>
        <div className="space-y-4">
          <Sec title="Plan information">
            <div className="grid sm:grid-cols-2 gap-3">
              <input className={inp} placeholder="Membership name" value={f.name} onChange={(e) => set("name", e.target.value)} data-testid="plan-name" />
              <input className={inp} placeholder="Short description" value={f.short_desc || ""} onChange={(e) => set("short_desc", e.target.value)} data-testid="plan-short" />
              <label className="text-xs text-[#5C5A55]">Monthly fee (₹)<input type="number" className={inp} value={f.fee} onChange={(e) => set("fee", e.target.value)} data-testid="plan-fee" /></label>
              <label className="text-xs text-[#5C5A55]">Special discounted fee (optional)<input type="number" className={inp} value={f.discounted_fee ?? ""} onChange={(e) => set("discounted_fee", e.target.value)} data-testid="plan-discount" /></label>
              <label className="text-xs text-[#5C5A55]">Duration (days, blank = billing cycle)<input type="number" className={inp} value={f.duration_days ?? ""} onChange={(e) => set("duration_days", e.target.value)} data-testid="plan-duration" /></label>
              <label className="text-xs text-[#5C5A55]">Tier (higher = upgrade)<input type="number" className={inp} value={f.tier} onChange={(e) => set("tier", e.target.value)} data-testid="plan-tier" /></label>
              <label className="text-xs text-[#5C5A55]">Max members (optional)<input type="number" className={inp} value={f.capacity ?? ""} onChange={(e) => set("capacity", e.target.value)} data-testid="plan-capacity" /></label>
              <input className={inp} placeholder="Logo / image URL" value={f.image_url || ""} onChange={(e) => set("image_url", e.target.value)} data-testid="plan-image" />
              <input className={`${inp} sm:col-span-2`} placeholder="Banner URL" value={f.banner_url || ""} onChange={(e) => set("banner_url", e.target.value)} data-testid="plan-banner" />
            </div>
            <textarea rows={3} className={`${inp} h-auto py-2`} placeholder="Detailed description" value={f.description || ""} onChange={(e) => set("description", e.target.value)} data-testid="plan-desc" />
            <textarea rows={3} className={`${inp} h-auto py-2`} placeholder="Terms and conditions" value={f.terms || ""} onChange={(e) => set("terms", e.target.value)} data-testid="plan-terms" />
            <div className="flex flex-wrap gap-5 text-sm">
              <label className="inline-flex items-center gap-2"><Switch checked={f.autopay_enabled} onCheckedChange={(v) => set("autopay_enabled", v)} data-testid="plan-autopay" />AutoPay</label>
              <label className="inline-flex items-center gap-2"><Switch checked={f.manual_enabled} onCheckedChange={(v) => set("manual_enabled", v)} data-testid="plan-manual" />Manual payment</label>
            </div>
          </Sec>
          <Sec title="Customer eligibility & targeting">
            <div className="flex gap-2">
              {[["all", "All customers"], ["rules", "Targeted"]].map(([k, l]) => (
                <button type="button" key={k} onClick={() => setT("mode", k)} data-testid={`target-mode-${k}`}
                  className={`h-9 px-4 rounded-full text-sm font-semibold ${t.mode === k ? "bg-[#0E6B43] text-white" : "border border-[#DCE3DE]"}`}>{l}</button>))}
            </div>
            {t.mode === "rules" && <>
              <div className="text-xs font-semibold text-[#5C5A55]">Primary waste category
                <select value={t.waste_match} onChange={(e) => setT("waste_match", e.target.value)} className="ml-2 h-7 border rounded text-xs" data-testid="target-waste-match">
                  <option value="any">matches any</option><option value="all">has all</option></select></div>
              <Chips items={cat.waste_types} value={t.waste_type_ids} onChange={(v) => setT("waste_type_ids", v)} testid="target-waste" />
              <div className="grid sm:grid-cols-2 gap-3 text-xs font-semibold text-[#5C5A55]">
                <div>Wards<Chips items={cat.wards} value={t.ward_ids} onChange={(v) => setT("ward_ids", v)} testid="target-wards" /></div>
                <div>Health zones<Chips items={cat.zones} value={t.zone_ids} onChange={(v) => setT("zone_ids", v)} testid="target-zones" /></div>
                <div>Existing package<Chips items={cat.packages} value={t.package_ids} onChange={(v) => setT("package_ids", v)} testid="target-packages" /></div>
                <div>Customer type<Chips items={["residential", "commercial", "institution", "clinic"].map((x) => ({ id: x, name: x }))} value={t.customer_types} onChange={(v) => setT("customer_types", v)} testid="target-types" /></div>
              </div>
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <select value={t.customer_kind} onChange={(e) => setT("customer_kind", e.target.value)} className={`${inp} max-w-[200px]`} data-testid="target-kind">
                  <option value="all">New + existing</option><option value="new">New customers only</option><option value="existing">Existing customers only</option></select>
                {t.customer_kind !== "all" && <label className="text-xs">New = joined within <input type="number" value={t.new_within_days} onChange={(e) => setT("new_within_days", Number(e.target.value))} className="w-16 h-8 border rounded px-1" /> days</label>}
                <label className="inline-flex items-center gap-2 text-xs"><Switch checked={t.only_selected} onCheckedChange={(v) => setT("only_selected", v)} data-testid="target-only-selected" />Only the selected customers</label>
              </div>
              <input className={inp} placeholder="Selected customer IDs (comma separated)" value={t.include_customer_ids.join(", ")} onChange={(e) => setT("include_customer_ids", ids(e.target.value))} data-testid="target-include" />
            </>}
            <input className={inp} placeholder="Exclude customer IDs (comma separated)" value={t.exclude_customer_ids.join(", ")} onChange={(e) => setT("exclude_customer_ids", ids(e.target.value))} data-testid="target-exclude" />
            <input className={inp} placeholder="Popup message for this plan (optional)" value={f.popup_message || ""} onChange={(e) => set("popup_message", e.target.value)} data-testid="plan-popup-msg" />
          </Sec>
          <Sec title="Included services & packages">
            <div className="text-xs font-semibold text-[#5C5A55]">Hygiene — service categories</div>
            <Chips items={cat.service_categories} value={svcIds("service_category")} onChange={(v) => { const it = cat.service_categories.find((x) => v.includes(x.id) !== svcIds("service_category").includes(x.id)); it && toggleSvc("service_category", it, "hygiene"); }} testid="svc-categories" />
            <div className="text-xs font-semibold text-[#5C5A55]">Hygiene — packages</div>
            <Chips items={cat.packages} value={svcIds("package")} onChange={(v) => { const it = cat.packages.find((x) => v.includes(x.id) !== svcIds("package").includes(x.id)); it && toggleSvc("package", it, "hygiene"); }} testid="svc-packages" />
            <div className="text-xs font-semibold text-[#5C5A55]">Health services</div>
            <Chips items={cat.health_services} value={svcIds("health_service")} onChange={(v) => { const it = cat.health_services.find((x) => v.includes(x.id) !== svcIds("health_service").includes(x.id)); it && toggleSvc("health_service", it, "health"); }} testid="svc-health" />
          </Sec>
          <Sec title="Membership benefits">
            <p className="text-xs text-[#6B6A66]">Optional — a plan can go live with membership access only. Nothing is free unless you add it here.</p>
            {f.benefits.map((b, i) => (
              <div key={b.id || i} className="grid grid-cols-[150px_1fr_90px_90px_150px_32px] gap-2 items-center" data-testid={`benefit-row-${i}`}>
                <select value={b.kind} onChange={(e) => set("benefits", f.benefits.map((x, j) => j === i ? { ...x, kind: e.target.value } : x))} className={inp}>
                  {Object.entries(BENEFIT_KINDS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
                <input className={inp} placeholder="Label shown to customers" value={b.label} onChange={(e) => set("benefits", f.benefits.map((x, j) => j === i ? { ...x, label: e.target.value } : x))} data-testid={`benefit-label-${i}`} />
                <input className={inp} type="number" placeholder="Value" value={b.value ?? ""} onChange={(e) => set("benefits", f.benefits.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} data-testid={`benefit-value-${i}`} />
                <input className={inp} type="number" placeholder="/month" value={b.monthly_limit ?? ""} onChange={(e) => set("benefits", f.benefits.map((x, j) => j === i ? { ...x, monthly_limit: e.target.value } : x))} />
                <select value={b.item_ref || ""} onChange={(e) => set("benefits", f.benefits.map((x, j) => j === i ? { ...x, item_ref: e.target.value || null } : x))} className={inp}>
                  <option value="">Any included service</option>{f.services.map((s) => <option key={s.ref_id} value={s.ref_id}>{s.name}</option>)}</select>
                <button type="button" onClick={() => set("benefits", f.benefits.filter((_, j) => j !== i))} className="text-[#B4141F]"><Trash size={16} /></button>
              </div>))}
            <button type="button" onClick={() => set("benefits", [...f.benefits, { kind: "percent", label: "", value: 10 }])} data-testid="benefit-add"
              className="h-9 px-3 rounded-lg border border-dashed border-[#0E6B43] text-[#0E6B43] text-sm inline-flex items-center gap-1"><Plus size={14} />Add benefit</button>
          </Sec>
          <div className="flex justify-end gap-2">
            <button onClick={onClose} className="h-10 px-4 rounded-lg border">Cancel</button>
            <button onClick={save} disabled={busy} className="h-10 px-5 rounded-lg text-white font-semibold disabled:opacity-50" style={{ background: HC.green }} data-testid="plan-save">{busy ? "Saving…" : "Save plan"}</button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
};

export default function PlanManager() {
  const [plans, setPlans] = useState(null);
  const [cat, setCat] = useState(null);
  const [edit, setEdit] = useState(null);
  const [elig, setElig] = useState({});
  const load = () => api.get("/membership/plans").then((r) => setPlans(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); api.get("/membership/catalogue").then((r) => setCat(r.data)).catch(() => {}); }, []);
  const status = (p, s) => api.post(`/membership/plans/${p.id}/status`, { status: s }).then(() => { toast.success(`Plan ${s}`); load(); }).catch((e) => toast.error(formatApiError(e)));
  const preview = (p) => api.get(`/membership/plans/${p.id}/eligible`).then((r) => setElig((x) => ({ ...x, [p.id]: r.data }))).catch((e) => toast.error(formatApiError(e)));
  if (!plans || !cat) return <div className="p-10 text-center text-[#8A8780]">Loading…</div>;
  return (
    <div className="space-y-4" data-testid="plan-manager">
      <div className="flex justify-end"><button onClick={() => setEdit({})} className="h-10 px-4 rounded-lg text-white font-semibold inline-flex items-center gap-2" style={{ background: HC.green }} data-testid="plan-new"><Plus size={16} />New plan</button></div>
      {plans.length === 0 && <div className="rounded-xl border border-dashed p-10 text-center text-[#8A8780]">No membership plans yet.</div>}
      <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">
        {plans.map((p) => (
          <div key={p.id} className="rounded-2xl border border-[#E3EAE5] bg-white overflow-hidden" data-testid={`plan-card-${p.id}`}>
            <div className="p-4 text-white" style={{ background: `linear-gradient(135deg, ${HC.deep}, ${HC.green})` }}>
              <div className="flex items-center gap-2 text-[11px] text-[#F4DE97] uppercase tracking-[0.18em]"><Crown size={14} weight="fill" />{p.code} · tier {p.tier}</div>
              <div className="font-heading text-xl mt-1">{p.name}</div>
              <div className="mt-1 text-lg">{p.discounted_fee ? <><s className="text-white/60 text-sm mr-1">{inr(p.fee)}</s>{inr(p.discounted_fee)}</> : inr(p.fee)}<span className="text-white/60 text-sm"> / month</span></div>
            </div>
            <div className="p-4 space-y-2 text-sm">
              <div className="flex items-center gap-2"><StatusPill s={p.status} testid={`plan-status-${p.id}`} /><span className="text-xs text-[#6B6A66] inline-flex items-center gap-1"><Users size={13} />{p.active_members} active</span>
                <span className="text-xs text-[#6B6A66] ml-auto">{p.targeting?.mode === "all" ? "All customers" : "Targeted"} · v{p.version}</span></div>
              {(p.benefits || []).slice(0, 3).map((b) => <div key={b.id} className="text-xs text-[#0A4D31]">• {benefitText(b)}</div>)}
              {elig[p.id] && <div className="text-xs bg-[#E8F5EE] rounded p-2" data-testid={`plan-eligible-${p.id}`}>≈ {elig[p.id].approx_total} matching customers · e.g. {elig[p.id].sample.slice(0, 3).map((c) => c.name).join(", ") || "none"}</div>}
              <div className="flex flex-wrap gap-1.5 pt-1">
                <button onClick={() => setEdit(p)} className="h-8 px-3 rounded-md border text-xs inline-flex items-center gap-1" data-testid={`plan-edit-${p.id}`}><PencilSimple size={12} />Edit</button>
                <button onClick={() => preview(p)} className="h-8 px-3 rounded-md border text-xs" data-testid={`plan-preview-${p.id}`}>Who's eligible</button>
                {p.status !== "active" && <button onClick={() => status(p, "active")} className="h-8 px-3 rounded-md text-xs text-white" style={{ background: HC.green }} data-testid={`plan-publish-${p.id}`}>Publish</button>}
                {p.status === "active" && <button onClick={() => status(p, "paused")} className="h-8 px-3 rounded-md border text-xs" data-testid={`plan-pause-${p.id}`}>Pause</button>}
                {p.status !== "archived" && <button onClick={() => status(p, "archived")} className="h-8 px-3 rounded-md border text-xs text-[#8A8780]" data-testid={`plan-archive-${p.id}`}>Archive</button>}
              </div>
            </div>
          </div>))}
      </div>
      {edit && <PlanDialog plan={edit.id ? edit : null} cat={cat} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
    </div>
  );
}
