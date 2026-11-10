import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../../lib/api";

const inp = "h-9 px-3 rounded-lg border border-[#E5E7EB] text-sm bg-white disabled:bg-[#F7F8FA]";

function Row({ label, children }) {
  return <label className="grid sm:grid-cols-[220px_1fr] gap-2 items-center text-sm"><span className="text-[#717782]">{label}</span><div>{children}</div></label>;
}

export default function SettingsTab({ isSuper }) {
  const [s, setS] = useState(null);
  const [emails, setEmails] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    api.get("/mgmt-reports/settings").then(r => { setS(r.data); setEmails(r.data.recipients.join(", ")); }).catch(e => toast.error(formatApiError(e)));
  }, []);
  if (!s) return <p className="text-sm text-[#717782]">Loading…</p>;
  const set = (k, v) => setS(p => ({ ...p, [k]: v }));
  const save = async () => {
    const list = emails.split(/[\s,;]+/).filter(Boolean);
    const bad = list.filter(x => !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(x));
    if (!list.length || bad.length) { toast.error(bad.length ? `Not a valid email: ${bad.join(", ")}` : "Add at least one recipient"); return; }
    if (list.length > 10) { toast.error("Up to 10 recipients"); return; }
    if (!/^https:\/\/[A-Za-z0-9.-]+(:\d+)?\/?$/.test(s.base_url)) { toast.error("Dashboard link must start with https:// and be a plain domain, e.g. https://www.rescigo.in"); return; }
    setSaving(true);
    try {
      const { modules_registry, tenant_id, ...body } = s;
      const r = await api.put("/mgmt-reports/settings", { ...body, recipients: list });
      setS(p => ({ ...p, ...r.data })); setEmails(r.data.recipients.join(", ")); toast.success("Settings saved");
    } catch (e) { toast.error(formatApiError(e)); } finally { setSaving(false); }
  };
  const ro = !isSuper;
  return (
    <div className="bg-white border border-[#E5E7EB] rounded-2xl p-5 space-y-4 max-w-3xl" data-testid="mr-settings">
      {ro && <p className="text-xs text-[#B45309]">View only — Superadmin permission is required to change settings.</p>}
      {["morning", "evening"].map(k => (
        <Row key={k} label={k === "morning" ? "Morning report (yesterday)" : "Evening debrief (today so far)"}>
          <div className="flex items-center gap-3">
            <input type="checkbox" disabled={ro} checked={s[`${k}_enabled`]} onChange={e => set(`${k}_enabled`, e.target.checked)} data-testid={`mr-${k}-enabled`} />
            <input type="time" step="900" disabled={ro} value={s[`${k}_time`]} onChange={e => set(`${k}_time`, e.target.value)} className={inp} data-testid={`mr-${k}-time`} />
            <span className="text-[11px] text-[#717782]">IST · checked every 15 min</span>
          </div>
        </Row>
      ))}
      <Row label="Recipients (comma separated)">
        <textarea disabled={ro} value={emails} onChange={e => setEmails(e.target.value)} rows={2} className={`${inp} w-full h-auto py-2`} data-testid="mr-recipients" />
      </Row>
      <Row label="Report sections">
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {s.modules_registry.map(m => (
            <label key={m.key} className="flex items-center gap-1 text-xs">
              <input type="checkbox" disabled={ro} checked={s.modules[m.key] !== false} onChange={e => set("modules", { ...s.modules, [m.key]: e.target.checked })} data-testid={`mr-module-${m.key}`} />{m.title}
            </label>))}
        </div>
      </Row>
      <Row label="AI management insights">
        <label className="flex items-center gap-2 text-xs"><input type="checkbox" disabled={ro} checked={s.ai_enabled} onChange={e => set("ai_enabled", e.target.checked)} data-testid="mr-ai-enabled" />
          Claude Opus 5.5 · evidence-checked against report figures</label>
      </Row>
      <Row label="AI focus (optional)">
        <input disabled={ro} maxLength={300} value={s.ai_focus} onChange={e => set("ai_focus", e.target.value)} placeholder="e.g. prioritise collection backlog and unpaid invoices" className={`${inp} w-full`} data-testid="mr-ai-focus" />
      </Row>
      <Row label="Email attachments">
        <div className="flex gap-4 text-xs">
          <label className="flex items-center gap-1"><input type="checkbox" disabled={ro} checked={s.attach_pdf} onChange={e => set("attach_pdf", e.target.checked)} data-testid="mr-attach-pdf" /> Detailed PDF</label>
          <label className="flex items-center gap-1"><input type="checkbox" disabled={ro} checked={s.attach_csv} onChange={e => set("attach_csv", e.target.checked)} data-testid="mr-attach-csv" /> CSV export</label>
        </div>
      </Row>
      <Row label="Dashboard link base (https)">
        <input disabled={ro} value={s.base_url} onChange={e => set("base_url", e.target.value)} className={`${inp} w-full`} data-testid="mr-base-url" />
      </Row>
      {isSuper && <button onClick={save} disabled={saving} className="h-10 px-6 rounded-full bg-[#D71920] text-white text-sm font-semibold disabled:opacity-50" data-testid="mr-settings-save">{saving ? "Saving…" : "Save settings"}</button>}
    </div>
  );
}
