import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, Trash, PencilSimple, Users, Eye, EyeSlash, Power } from "@phosphor-icons/react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../components/ui/dialog";
import { Switch } from "../../components/ui/switch";
import { api, formatApiError } from "../../lib/api";
import CustomerPicker from "../../components/membership/CustomerPicker";
import { AreaPicker } from "../../components/booking/AreaPicker";
import { locationsRes } from "../../lib/locations";
import { HC, inr, inp, BENEFIT_KINDS, BENEFIT_ICONS, benefitIcon, PlanArt } from "../../components/membership/hc";

const EMPTY = { name: "", short_desc: "", description: "", fee: 99, discounted_fee: null, duration_days: null, capacity: null, terms: "", tier: 1,
  image_url: "", banner_url: "", autopay_enabled: true, manual_enabled: true, popup_message: "",
  tagline: "", card_label: "", coverage: "", badge: "", theme: "green", transferable: false, highlights: [],
  targeting: { mode: "all", waste_type_ids: [], waste_match: "any", ward_ids: [], zone_ids: [], lsgd_ids: [], district_ids: [], state_ids: [], customer_types: [],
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

const BenefitRow = ({ b, i, services, onChange, onRemove }) => {
  const up = (k, v) => onChange({ ...b, [k]: v });
  const Icon = benefitIcon(b);
  const needsValue = ["percent", "fixed", "member_price"].includes(b.kind);
  return (
    <div className="rounded-xl border border-[#E3EAE5] p-3 space-y-2" data-testid={`benefit-row-${i}`}>
      <div className="grid grid-cols-[44px_170px_1fr_32px] gap-2 items-center">
        <span className="w-11 h-10 rounded-lg grid place-items-center" style={{ background: HC.soft, color: HC.deep }}><Icon size={20} /></span>
        <select value={b.kind} onChange={(e) => up("kind", e.target.value)} className={inp} data-testid={`benefit-kind-${i}`}>
          {Object.entries(BENEFIT_KINDS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <input className={inp} placeholder={b.kind === "custom" ? "Benefit title, e.g. Birthday Celebration Privileges" : "Label shown to customers"} value={b.label}
          onChange={(e) => up("label", e.target.value)} data-testid={`benefit-label-${i}`} />
        <button type="button" onClick={onRemove} className="text-[#B4141F]" data-testid={`benefit-remove-${i}`}><Trash size={16} /></button>
      </div>
      <textarea rows={2} className={`${inp} h-auto py-2 ${b.kind === "custom" && !(b.description || "").trim() ? "border-[#C9A227]" : ""}`}
        placeholder={b.kind === "custom" ? "Describe this benefit (required), e.g. Access to celebration equipment, karaoke & party setup" : "Short description shown on the plan details (optional)"}
        value={b.description || ""} onChange={(e) => up("description", e.target.value)} data-testid={`benefit-desc-${i}`} />
      <div className="flex flex-wrap gap-2 items-center">
        <select value={b.icon || ""} onChange={(e) => up("icon", e.target.value || null)} className={`${inp} w-36`} data-testid={`benefit-icon-${i}`}>
          <option value="">Auto icon</option>{Object.keys(BENEFIT_ICONS).map((k) => <option key={k} value={k}>{k}</option>)}</select>
        {needsValue && <input className={`${inp} w-28`} type="number" placeholder="Value" value={b.value ?? ""} onChange={(e) => up("value", e.target.value)} data-testid={`benefit-value-${i}`} />}
        <input className={`${inp} w-28`} type="number" placeholder="Uses / month" value={b.monthly_limit ?? ""} onChange={(e) => up("monthly_limit", e.target.value)} data-testid={`benefit-limit-${i}`} />
        {b.kind !== "custom" && <select value={b.item_ref || ""} onChange={(e) => up("item_ref", e.target.value || null)} className={`${inp} w-56`} data-testid={`benefit-item-${i}`}>
          <option value="">Any included service</option>{services.map((s) => <option key={s.ref_id} value={s.ref_id}>{s.name}</option>)}</select>}
      </div>
    </div>
  );
};

const PlanDialog = ({ plan, cat, area, onClose, onSaved }) => {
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
      highlights: (f.highlights || []).map((x) => x.trim()).filter(Boolean),
      duration_days: f.duration_days ? Number(f.duration_days) : null, capacity: f.capacity ? Number(f.capacity) : null, tier: Number(f.tier) || 1,
      benefits: f.benefits.map((b) => ({ ...b, value: b.value === "" || b.value == null ? null : Number(b.value), monthly_limit: b.monthly_limit ? Number(b.monthly_limit) : null })) };
    ["id", "tenant_id", "code", "status", "published", "created_at", "created_by", "updated_at", "updated_by", "version", "active_members", "published_at"].forEach((k) => delete body[k]);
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
            <div className="grid sm:grid-cols-2 gap-3">
              <input className={inp} placeholder='Tagline, e.g. "For your entire family"' value={f.tagline || ""} onChange={(e) => set("tagline", e.target.value)} data-testid="plan-tagline" />
              <input className={inp} placeholder='Card label, e.g. "FAMILY"' maxLength={20} value={f.card_label || ""} onChange={(e) => set("card_label", e.target.value)} data-testid="plan-card-label" />
              <input className={inp} placeholder='Coverage, e.g. "2 Adults + 2 Children"' value={f.coverage || ""} onChange={(e) => set("coverage", e.target.value)} data-testid="plan-coverage" />
              <input className={inp} placeholder='Badge, e.g. "Most Popular" (optional)' value={f.badge || ""} onChange={(e) => set("badge", e.target.value)} data-testid="plan-badge" />
              <input className={`${inp} sm:col-span-2`} placeholder="Plan highlights, comma separated (max 6), e.g. For the entire family, Exclusive member offers" value={(f.highlights || []).join(", ")}
                onChange={(e) => set("highlights", e.target.value.split(",").map((x) => x.trimStart()).slice(0, 6))} data-testid="plan-highlights" />
            </div>
            <div className="flex flex-wrap items-center gap-4 text-sm">
              <span className="text-xs text-[#5C5A55]">Card style</span>
              {[["green", "Emerald"], ["gold", "Gold"]].map(([k, l]) => (
                <button type="button" key={k} onClick={() => set("theme", k)} data-testid={`plan-theme-${k}`}
                  className={`h-9 px-4 rounded-full text-sm font-semibold border-2 ${f.theme === k ? "border-[#0E6B43]" : "border-transparent"}`}
                  style={{ background: k === "gold" ? HC.goldSoft : "#E8F5EE", color: HC.deep }}>{l}</button>))}
              <label className="inline-flex items-center gap-2"><Switch checked={!!f.transferable} onCheckedChange={(v) => set("transferable", v)} data-testid="plan-transferable" />Transferable</label>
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
              <AreaPicker value={t} onChange={(v) => setF((x) => ({ ...x, targeting: { ...x.targeting, ...v } }))} locations={area.locations} zones={area.zones} />
              <div className="grid sm:grid-cols-2 gap-3 text-xs font-semibold text-[#5C5A55]">
                <div>Existing package<Chips items={cat.packages} value={t.package_ids} onChange={(v) => setT("package_ids", v)} testid="target-packages" /></div>
                <div>Customer type<Chips items={["residential", "commercial", "institution", "clinic"].map((x) => ({ id: x, name: x }))} value={t.customer_types} onChange={(v) => setT("customer_types", v)} testid="target-types" /></div>
              </div>
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <select value={t.customer_kind} onChange={(e) => setT("customer_kind", e.target.value)} className={`${inp} max-w-[200px]`} data-testid="target-kind">
                  <option value="all">New + existing</option><option value="new">New customers only</option><option value="existing">Existing customers only</option></select>
                {t.customer_kind !== "all" && <label className="text-xs">New = joined within <input type="number" value={t.new_within_days} onChange={(e) => setT("new_within_days", Number(e.target.value))} className="w-16 h-8 border rounded px-1" /> days</label>}
                <label className="inline-flex items-center gap-2 text-xs"><Switch checked={t.only_selected} onCheckedChange={(v) => setT("only_selected", v)} data-testid="target-only-selected" />Only the selected customers</label>
              </div>
              <CustomerPicker value={t.include_customer_ids} onChange={(v) => setT("include_customer_ids", v)} placeholder="Add selected customers — search name or phone" testid="target-include" />
            </>}
            <CustomerPicker value={t.exclude_customer_ids} onChange={(v) => setT("exclude_customer_ids", v)} placeholder="Exclude customers — search name or phone" testid="target-exclude" />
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
            {f.benefits.map((b, i) => <BenefitRow key={b.id || i} b={b} i={i} services={f.services}
              onChange={(nb) => set("benefits", f.benefits.map((x, j) => (j === i ? nb : x)))} onRemove={() => set("benefits", f.benefits.filter((_, j) => j !== i))} />)}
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

const PILL = {
  live: ["Published", "bg-[#E8F5EE] text-[#0E6B43]"], hidden: ["Active · not published", "bg-[#FEF4DC] text-[#7A5A11]"],
  paused: ["Inactive", "bg-[#EEF0F4] text-[#5C5A55]"], draft: ["Draft", "bg-[#EEF0F4] text-[#5C5A55]"], archived: ["Archived", "bg-[#F4F4F4] text-[#8A8780]"],
};
const stateOf = (p) => (p.status === "active" ? (p.published === false ? "hidden" : "live") : p.status);

const PlanRow = ({ p, elig, onEdit, onPreview, onStatus }) => {
  const st = stateOf(p);
  const btn = "h-9 px-3 rounded-lg border text-xs font-semibold inline-flex items-center gap-1.5";
  return (
    <div className="rounded-2xl border border-[#E3EAE5] bg-white p-4 flex flex-col md:flex-row gap-4" data-testid={`plan-card-${p.id}`}>
      <PlanArt label={p.card_label || p.name} className="w-full md:w-56 shrink-0" />
      <div className="flex-1 min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="font-heading text-xl text-[#0A4D31]">{p.name}</div>
          <span className={`text-[11px] font-semibold px-2.5 py-0.5 rounded-full ${PILL[st][1]}`} data-testid={`plan-status-${p.id}`}>{PILL[st][0]}</span>
          {p.badge && <span className="text-[11px] font-semibold px-2.5 py-0.5 rounded-full" style={{ background: HC.goldSoft, color: "#6B5200" }}>{p.badge}</span>}
          <span className="text-xs text-[#6B6A66] ml-auto">{p.code} · tier {p.tier} · v{p.version}</span>
        </div>
        <div className="text-sm text-[#3A3936]">{p.tagline || p.short_desc}</div>
        <div className="flex flex-wrap items-center gap-4 text-sm">
          <b className="text-lg" style={{ color: HC.green }}>{p.discounted_fee ? <><s className="text-[#8A8780] text-sm mr-1">{inr(p.fee)}</s>{inr(p.discounted_fee)}</> : inr(p.fee)}</b>
          <span className="text-xs text-[#6B6A66] inline-flex items-center gap-1"><Users size={13} />{p.active_members} active members</span>
          <span className="text-xs text-[#6B6A66]">{p.targeting?.mode === "all" ? "All customers" : "Targeted customers"} · {(p.benefits || []).length} benefits</span>
        </div>
        {elig && <div className="text-xs bg-[#E8F5EE] rounded p-2" data-testid={`plan-eligible-${p.id}`}>≈ {elig.approx_total} matching customers · e.g. {elig.sample.slice(0, 3).map((c) => c.name).join(", ") || "none"}</div>}
        <div className="flex flex-wrap gap-1.5 pt-1">
          <button onClick={onEdit} className={btn} data-testid={`plan-edit-${p.id}`}><PencilSimple size={13} />Edit</button>
          <button onClick={onPreview} className={btn} data-testid={`plan-preview-${p.id}`}><Users size={13} />Who's eligible</button>
          {p.status !== "archived" && (p.status === "active"
            ? <button onClick={() => onStatus({ status: "paused" })} className={btn} data-testid={`plan-inactive-${p.id}`}><Power size={13} />Make inactive</button>
            : <button onClick={() => onStatus({ status: "active" })} className={btn} data-testid={`plan-active-${p.id}`}><Power size={13} />Make active</button>)}
          {p.status !== "archived" && (st === "live"
            ? <button onClick={() => onStatus({ published: false })} className={btn} data-testid={`plan-unpublish-${p.id}`}><EyeSlash size={13} />Unpublish</button>
            : <button onClick={() => onStatus({ published: true })} className={`${btn} text-white border-transparent`} style={{ background: HC.green }} data-testid={`plan-publish-${p.id}`}><Eye size={13} />Publish</button>)}
          {p.status !== "archived" && <button onClick={() => onStatus({ status: "archived" })} className={`${btn} text-[#8A8780]`} data-testid={`plan-archive-${p.id}`}>Archive</button>}
        </div>
      </div>
    </div>
  );
};

export default function PlanManager() {
  const [plans, setPlans] = useState(null);
  const [cat, setCat] = useState(null);
  const [edit, setEdit] = useState(null);
  const [elig, setElig] = useState({});
  const [area, setArea] = useState({ locations: [], zones: [] });
  const [showArch, setShowArch] = useState(false);
  const load = () => api.get("/membership/plans").then((r) => setPlans(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); api.get("/membership/catalogue").then((r) => setCat(r.data)).catch(() => {});
    Promise.all([locationsRes(), api.get("/zones").catch(() => ({ data: [] }))]).then(([l, z]) => setArea({ locations: l.data, zones: z.data })); }, []);
  const status = (p, body) => api.post(`/membership/plans/${p.id}/status`, body).then((r) => { toast.success(r.data.published ? "Plan is live for customers" : `Plan ${r.data.status === "paused" ? "inactive" : r.data.status}`); load(); }).catch((e) => toast.error(formatApiError(e)));
  const preview = (p) => api.get(`/membership/plans/${p.id}/eligible`).then((r) => setElig((x) => ({ ...x, [p.id]: r.data }))).catch((e) => toast.error(formatApiError(e)));
  if (!plans || !cat) return <div className="p-10 text-center text-[#8A8780]">Loading…</div>;
  return (
    <div className="space-y-4" data-testid="plan-manager">
      <div className="flex justify-end"><button onClick={() => setEdit({})} className="h-10 px-4 rounded-lg text-white font-semibold inline-flex items-center gap-2" style={{ background: HC.green }} data-testid="plan-new"><Plus size={16} />New plan</button></div>
      {plans.length === 0 && <div className="rounded-xl border border-dashed p-10 text-center text-[#8A8780]">No membership plans yet.</div>}
      <p className="text-xs text-[#6B6A66]">Active plans can be assigned by staff. Only <b>published</b> plans appear in the customer app. Inactive plans stop new joins; existing members keep their benefits.</p>
      <div className="space-y-3">
        {plans.filter((p) => showArch || p.status !== "archived").map((p) => <PlanRow key={p.id} p={p} elig={elig[p.id]} onEdit={() => setEdit(p)} onPreview={() => preview(p)} onStatus={(b) => status(p, b)} />)}
      </div>
      {plans.some((p) => p.status === "archived") && <button onClick={() => setShowArch(!showArch)} className="text-sm font-semibold text-[#0E6B43]" data-testid="plan-toggle-archived">
        {showArch ? "Hide archived plans" : `Show archived plans (${plans.filter((p) => p.status === "archived").length})`}</button>}
      {edit && <PlanDialog plan={edit.id ? edit : null} cat={cat} area={area} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
    </div>
  );
}
