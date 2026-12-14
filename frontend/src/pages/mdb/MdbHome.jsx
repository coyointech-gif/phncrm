import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Database, ShieldCheck, UploadSimple, ClockCounterClockwise, Warning, ArrowRight, LinkSimple, Gear } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { Btn, StatusBadge, inputCls, label } from "../../components/mdb/MdbKit";

const Tile = ({ c }) => (
  <Link to={`/master-db/c/${c.key}`} className="group bg-white rounded-xl border border-[#E5E7EB] p-4 hover:border-[#E11D2A] hover:shadow-md transition-all" data-testid={`mdb-tile-${c.key}`}>
    <div className="flex items-start justify-between"><div className="text-[13px] font-semibold text-[#14213D]">{c.label}</div><ArrowRight size={14} className="text-[#9CA3AF] group-hover:text-[#E11D2A]" /></div>
    <div className="text-3xl font-extrabold text-[#111827] mt-1" data-testid={`mdb-tile-${c.key}-total`}>{c.total}</div>
    <div className="flex flex-wrap gap-1 mt-2">
      {Object.entries(c.by_status).map(([s, n]) => <StatusBadge key={s} s={s} text={`${label(s)} ${n}`} />)}
      {c.needs_verification > 0 && <StatusBadge s="pending" text={`Needs verification ${c.needs_verification}`} />}
    </div>
  </Link>
);

function SettingsCard() {
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/mdb/settings").then((r) => setS(r.data)); }, []);
  if (!s) return null;
  const save = async () => {
    try { setS((await api.put("/mdb/settings", s)).data); toast.success("Settings saved"); } catch (e) { toast.error(formatApiError(e)); }
  };
  const list = (k) => (
    <input value={(s[k] || []).join(", ")} onChange={(e) => setS({ ...s, [k]: e.target.value.split(",").map((x) => parseInt(x, 10)).filter((x) => x > 0) })} className={inputCls} data-testid={`mdb-setting-${k}`} />
  );
  return (
    <section className="bg-white rounded-xl border border-[#E5E7EB] p-4" data-testid="mdb-settings">
      <div className="flex items-center gap-2 mb-3"><Gear size={18} /><h3 className="font-bold text-[#14213D] text-[15px]">Expiry rules</h3></div>
      <div className="space-y-3 text-[13px]">
        <div><div className="font-semibold mb-1">Medicine batch alerts (days before expiry)</div>{list("expiry_alert_days")}</div>
        <div><div className="font-semibold mb-1">Document renewal reminders (days)</div>{list("doc_reminder_days")}</div>
        <label className="flex items-center gap-2"><input type="checkbox" checked={!!s.suspend_on_licence_expiry} onChange={(e) => setS({ ...s, suspend_on_licence_expiry: e.target.checked })} data-testid="mdb-setting-suspend" />
          Suspend a partner when a required licence expires</label>
        <Btn onClick={save} data-testid="mdb-settings-save">Save rules</Btn>
      </div>
    </section>
  );
}

export default function MdbHome() {
  const { user } = useAuth();
  const [d, setD] = useState(null);
  const load = () => api.get("/mdb/dashboard").then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);
  const link = async () => {
    try { const r = await api.post("/mdb/link-partners"); toast.success(`${r.data.linked} partner(s) linked`); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const groups = d ? [...new Set(d.cards.map((c) => c.group))] : [];
  const sa = user?.role === "superadmin";
  const M = ({ k, t }) => <div className="flex justify-between py-1.5 border-b border-[#F3F4F6] text-[13px]"><span className="text-[#374151]">{t}</span><span className={`font-bold ${d.missing[k] ? "text-[#C2410C]" : "text-[#166534]"}`} data-testid={`mdb-missing-${k}`}>{d.missing[k]}</span></div>;
  return (
    <AppShell title="Master Database" subtitle="Healthcare catalog"
      actions={<div className="flex gap-2">
        {user?.role !== "compliance_officer" && <Link to="/master-db/import"><Btn tone="ghost" data-testid="mdb-goto-import"><UploadSimple size={15} />Import Centre</Btn></Link>}
        <Link to="/master-db/compliance"><Btn tone="navy" data-testid="mdb-goto-compliance"><ShieldCheck size={15} />Verification queue</Btn></Link>
      </div>}>
      {!d ? <div className="p-6 text-sm text-[#6B7280]">Loading…</div> : (
        <div className="space-y-6" data-testid="mdb-home">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {[["Pending regulatory changes", d.pending_changes, "/master-db/approvals", "mdb-kpi-changes"], ["Partner submissions", d.partner_submissions, "/master-db/approvals", "mdb-kpi-submissions"],
              ["Documents under review", d.docs_under_review, "/master-db/compliance", "mdb-kpi-docs"], ["Stakeholders verified", d.stakeholders.verified || 0, "/master-db/stakeholders", "mdb-kpi-verified"]].map(([t, n, to, id]) => (
              <Link key={id} to={to} className="rounded-xl p-4 bg-[#14213D] text-white hover:bg-[#1C2D52] transition-colors" data-testid={id}>
                <div className="text-[12px] text-white/70">{t}</div><div className="text-3xl font-extrabold mt-1">{n}</div>
              </Link>
            ))}
          </div>
          {groups.map((g) => (
            <div key={g}>
              <h2 className="text-[12px] font-bold tracking-[0.12em] uppercase text-[#E11D2A] mb-2 flex items-center gap-1.5"><Database size={14} />{g}</h2>
              <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-4 gap-3">{d.cards.filter((c) => c.group === g).map((c) => <Tile key={c.key} c={c} />)}</div>
            </div>
          ))}
          <div className="grid md:grid-cols-3 gap-4">
            <section className="bg-white rounded-xl border border-[#E5E7EB] p-4" data-testid="mdb-missing">
              <div className="flex items-center gap-2 mb-2"><Warning size={18} className="text-[#C2410C]" /><h3 className="font-bold text-[#14213D] text-[15px]">Missing data</h3></div>
              <M k="medicines_without_schedule" t="Medicines without schedule" /><M k="medicines_without_barcode" t="Medicines without barcode" />
              <M k="specialities_without_department" t="Specialities without department" /><M k="equipment_without_risk_class" t="Equipment without risk class" />
              <M k="stakeholders_incomplete" t="Stakeholders with incomplete profiles" />
              <div className="mt-3 flex gap-2 flex-wrap">
                <Link to="/master-db/stakeholders"><Btn tone="ghost" data-testid="mdb-goto-stakeholders">Stakeholder registry</Btn></Link>
                <Link to="/master-db/map"><Btn tone="ghost" data-testid="mdb-goto-map">Partner map</Btn></Link>
                {sa && <Btn tone="ghost" onClick={link} data-testid="mdb-link-partners"><LinkSimple size={14} />Link existing partners</Btn>}
              </div>
            </section>
            <section className="bg-white rounded-xl border border-[#E5E7EB] p-4" data-testid="mdb-recent-imports">
              <div className="flex items-center gap-2 mb-2"><ClockCounterClockwise size={18} /><h3 className="font-bold text-[#14213D] text-[15px]">Recent imports</h3></div>
              {d.recent_imports.length === 0 ? <div className="text-[13px] text-[#6B7280]">No imports yet.</div> : d.recent_imports.map((i) => (
                <div key={i.id} className="flex items-center justify-between py-1.5 border-b border-[#F3F4F6] text-[13px]">
                  <span>{label(i.catalog)} · <span className="text-[#6B7280]">{i.filename}</span></span><StatusBadge s={i.status} />
                </div>
              ))}
            </section>
            {sa && <SettingsCard />}
          </div>
          <p className="text-[11.5px] text-[#6B7280]">Pre-loaded structure is Rescigo's own working classification, not an official government classification. Example medicines stay Draft until verified; nothing here is a complete Indian medicine catalog.</p>
        </div>
      )}
    </AppShell>
  );
}
