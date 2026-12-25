import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { PaperPlaneTilt, Users, Clock } from "@phosphor-icons/react";
import { Switch } from "../ui/switch";
import { api, formatApiError } from "../../lib/api";
import { AreaPicker } from "../booking/AreaPicker";
import CustomerPicker from "../membership/CustomerPicker";
import { locationsRes } from "../../lib/locations";
import { PhonePreview, Chips, Field, inp } from "./bcui";

const KINDS = [["offer", "Offer"], ["promo", "Promotion"], ["ad", "Ad"], ["info", "Announcement"]];
const TEMPLATES = [
  { kind: "offer", title: "Flat 20% off this week", body: "Book any hygiene service before Sunday and save 20%. Tap to book now.", link: "/me/hygiene" },
  { kind: "promo", title: "New: home lab tests", body: "Get blood tests done at home with reports on your phone. Tap to book a slot.", link: "/me/health" },
  { kind: "info", title: "Holiday pickup schedule", body: "Pickups on the festival day move to the next day. Thank you for keeping Kerala clean!", link: "/me/notifications" },
];
const EMPTY_T = { mode: "all", audience: "phone", state_ids: [], district_ids: [], lsgd_ids: [], zone_ids: [], ward_ids: [], package_ids: [],
  waste_type_ids: [], waste_match: "any", customer_types: [], customer_kind: "all", new_within_days: 30, members_only: false,
  include_customer_ids: [], exclude_customer_ids: [], only_selected: false };
const EMPTY = { title: "", body: "", kind: "offer", image_url: "", link: "/me", targeting: EMPTY_T };

export default function Composer({ onSent }) {
  const [f, setF] = useState(EMPTY);
  const [when, setWhen] = useState("");
  const [count, setCount] = useState(null);
  const [busy, setBusy] = useState(false);
  const [area, setArea] = useState({ locations: [], zones: [] });
  const [cat, setCat] = useState({ packages: [], waste_types: [] });
  useEffect(() => {
    Promise.all([locationsRes(), api.get("/zones").catch(() => ({ data: [] }))]).then(([l, z]) => setArea({ locations: l.data, zones: z.data }));
    api.get("/membership/catalogue").then((r) => setCat(r.data)).catch(() => {});
  }, []);
  const t = f.targeting;
  const setT = (k, v) => { setCount(null); setF((x) => ({ ...x, targeting: { ...x.targeting, [k]: v } })); };
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const preview = () => api.post("/crm/push-broadcasts/preview", t).then((r) => setCount(r.data.count)).catch((e) => toast.error(formatApiError(e)));
  const send = async () => {
    if (!f.title.trim() || !f.body.trim()) return toast.error("Add a title and message");
    setBusy(true);
    try {
      await api.post("/crm/push-broadcasts", { ...f, image_url: f.image_url || null, scheduled_at: when ? `${when}:00+05:30` : null });
      toast.success(when ? "Broadcast scheduled" : "Broadcast is sending");
      setF(EMPTY); setWhen(""); setCount(null); onSent?.();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <div className="grid lg:grid-cols-[1fr_320px] gap-6" data-testid="bc-composer">
      <div className="space-y-5">
        <div className="flex flex-wrap gap-2">
          {TEMPLATES.map((tp) => (
            <button key={tp.title} type="button" onClick={() => setF((x) => ({ ...x, ...tp }))} data-testid={`bc-template-${tp.kind}`}
              className="px-3 py-1.5 rounded-full border border-dashed border-[#D6D3CB] text-xs hover:border-[#DC2626] hover:text-[#DC2626] transition-colors">Use: {tp.title}</button>))}
        </div>
        <div className="flex gap-2">{KINDS.map(([k, l]) => (
          <button key={k} type="button" onClick={() => set("kind", k)} data-testid={`bc-kind-${k}`}
            className={`h-9 px-4 rounded-full text-sm font-semibold transition-colors ${f.kind === k ? "bg-[#0B1340] text-white" : "border border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>{l}</button>))}</div>
        <Field label={`Title (${f.title.length}/65)`}><input className={inp} maxLength={65} value={f.title} onChange={(e) => set("title", e.target.value)} data-testid="bc-title"/></Field>
        <Field label={`Message (${f.body.length}/240)`}><textarea rows={3} maxLength={240} className={`${inp} h-auto py-2`} value={f.body} onChange={(e) => set("body", e.target.value)} data-testid="bc-body"/></Field>
        <div className="grid sm:grid-cols-2 gap-3">
          <Field label="Image link (optional, https://)"><input className={inp} value={f.image_url} onChange={(e) => set("image_url", e.target.value)} placeholder="https://…/banner.jpg" data-testid="bc-image"/></Field>
          <Field label="Opens this app page on tap"><input className={inp} value={f.link} onChange={(e) => set("link", e.target.value)} placeholder="/me/hygiene" data-testid="bc-link"/></Field>
        </div>
        <section className="rounded-xl border border-[#E5E2D9] p-4 space-y-3" data-testid="bc-targeting">
          <div className="font-heading text-[#0B1340]">Who receives it</div>
          <div className="flex flex-wrap gap-2">
            {[["all", "All customers"], ["rules", "Targeted"]].map(([k, l]) => (
              <button key={k} type="button" onClick={() => setT("mode", k)} data-testid={`bc-mode-${k}`}
                className={`h-9 px-4 rounded-full text-sm font-semibold ${t.mode === k ? "bg-[#DC2626] text-white" : "border border-[#E5E2D9]"}`}>{l}</button>))}
            <select value={t.audience} onChange={(e) => setT("audience", e.target.value)} className={`${inp} w-auto`} data-testid="bc-audience">
              <option value="phone">Only customers with phone alerts on</option><option value="everyone">Everyone (bell inbox + phone where on)</option></select>
          </div>
          {t.mode === "rules" && <>
            <AreaPicker value={t} onChange={(v) => { setCount(null); setF((x) => ({ ...x, targeting: { ...x.targeting, ...v } })); }} locations={area.locations} zones={area.zones}/>
            <div className="grid sm:grid-cols-2 gap-3 text-xs font-semibold text-[#5C5A55]">
              <div>Package<Chips items={cat.packages || []} value={t.package_ids} onChange={(v) => setT("package_ids", v)} testid="bc-packages"/></div>
              <div>Primary waste category<Chips items={cat.waste_types || []} value={t.waste_type_ids} onChange={(v) => setT("waste_type_ids", v)} testid="bc-waste"/></div>
              <div>Customer type<Chips items={["residential", "commercial", "institution", "clinic"].map((x) => ({ id: x, name: x }))} value={t.customer_types} onChange={(v) => setT("customer_types", v)} testid="bc-types"/></div>
              <div className="space-y-2">
                <select value={t.customer_kind} onChange={(e) => setT("customer_kind", e.target.value)} className={inp} data-testid="bc-kind-filter">
                  <option value="all">New + existing</option><option value="new">{`New customers (last ${t.new_within_days} days)`}</option><option value="existing">Existing customers</option></select>
                <label className="inline-flex items-center gap-2"><Switch checked={t.members_only} onCheckedChange={(v) => setT("members_only", v)} data-testid="bc-members-only"/>Happiness Club members only</label>
              </div>
            </div>
            <label className="inline-flex items-center gap-2 text-xs"><Switch checked={t.only_selected} onCheckedChange={(v) => setT("only_selected", v)} data-testid="bc-only-selected"/>Only the selected customers</label>
            <CustomerPicker value={t.include_customer_ids} onChange={(v) => setT("include_customer_ids", v)} placeholder="Add selected customers — search name or phone" testid="bc-include"/>
          </>}
          <CustomerPicker value={t.exclude_customer_ids} onChange={(v) => setT("exclude_customer_ids", v)} placeholder="Exclude customers — search name or phone" testid="bc-exclude"/>
          <div className="flex items-center gap-3">
            <button type="button" onClick={preview} className="inline-flex items-center gap-2 h-9 px-4 rounded-full border border-[#0B1340] text-sm font-semibold hover:bg-[#F7F6F2]" data-testid="bc-preview-count">
              <Users size={15}/>Count recipients</button>
            {count !== null && <span className="text-sm" data-testid="bc-count"><b>{count}</b> customers will receive this</span>}
          </div>
        </section>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Send later (India time, optional)"><input type="datetime-local" className={inp} value={when} onChange={(e) => setWhen(e.target.value)} data-testid="bc-when"/></Field>
          <button type="button" onClick={send} disabled={busy} data-testid="bc-send"
            className="inline-flex items-center gap-2 h-11 px-6 rounded-full bg-[#DC2626] text-white font-bold text-sm hover:bg-[#B91C1C] disabled:opacity-60 transition-colors">
            {when ? <Clock size={16}/> : <PaperPlaneTilt size={16}/>}{busy ? "Saving…" : when ? "Schedule broadcast" : "Send now"}</button>
        </div>
      </div>
      <PhonePreview title={f.title} body={f.body} image={f.image_url}/>
    </div>
  );
}
