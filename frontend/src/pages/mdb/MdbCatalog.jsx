import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Plus, MagnifyingGlass, ArrowLeft, Warning } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { Btn, StatusBadge, inputCls, label } from "../../components/mdb/MdbKit";
import { RecordPanel } from "../../components/mdb/RecordPanel";

let _schema = null;
export const loadSchema = async () => (_schema ||= (await api.get("/mdb/schema")).data);

function RecallDialog({ onClose }) {
  const [f, setF] = useState({ medicine_id: "", batches: "", reason: "" });
  const [meds, setMeds] = useState([]);
  useEffect(() => { api.get("/mdb/c/medicines/options").then((r) => setMeds(r.data)); }, []);
  const go = async () => {
    if (!window.confirm(f.batches ? "Recall these batches everywhere?" : "Recall this medicine and block every batch everywhere?")) return;
    try {
      const r = await api.post("/mdb/recalls", { ...f, batches: f.batches.split(",").map((x) => x.trim()).filter(Boolean) });
      toast.success(`${r.data.batches_blocked} batch(es) blocked from sale`); onClose(true);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/30 flex items-center justify-center p-4" data-testid="recall-dialog">
      <div className="bg-white rounded-xl p-5 w-full max-w-md space-y-3">
        <h3 className="font-bold text-[#B91C1C] flex items-center gap-2"><Warning size={18} />Medicine recall</h3>
        <select value={f.medicine_id} onChange={(e) => setF({ ...f, medicine_id: e.target.value })} className={inputCls} data-testid="recall-medicine"><option value="">Select medicine</option>{meds.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select>
        <input value={f.batches} onChange={(e) => setF({ ...f, batches: e.target.value })} placeholder="Batch numbers, comma separated (empty = whole product)" className={inputCls} data-testid="recall-batches" />
        <input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} placeholder="Reason / CDSCO alert reference" className={inputCls} data-testid="recall-reason" />
        <div className="flex gap-2 justify-end"><Btn tone="ghost" onClick={() => onClose(false)} data-testid="recall-cancel">Cancel</Btn><Btn onClick={go} disabled={!f.medicine_id || f.reason.length < 3} data-testid="recall-confirm">Recall</Btn></div>
      </div>
    </div>
  );
}

export default function MdbCatalog() {
  const { cat } = useParams();
  const { user } = useAuth();
  const [schema, setSchema] = useState(_schema);
  const [data, setData] = useState({ items: [], total: 0 });
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(null);
  const [recall, setRecall] = useState(false);
  const canWrite = ["superadmin", "admin"].includes(user?.role);
  useEffect(() => { loadSchema().then(setSchema); }, []);
  const load = () => api.get(`/mdb/c/${cat}`, { params: { q: q || undefined, status: status || undefined, page } }).then((r) => setData(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [cat, q, status, page]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!schema) return <AppShell title="Master Database"><div className="p-6 text-sm">Loading…</div></AppShell>;
  const def = schema.catalogs[cat];
  if (!def) return <AppShell title="Master Database"><div className="p-6 text-sm">Unknown catalog.</div></AppShell>;
  const cols = def.fields.filter((f) => !["code", "name", "description"].includes(f.k) && !["textarea", "refs", "ref"].includes(f.type)).slice(0, 3);
  const pages = Math.max(1, Math.ceil(data.total / 50));
  return (
    <AppShell title={def.label} subtitle={`Master Database · ${def.group}`}
      actions={<div className="flex gap-2">
        <Link to="/master-db"><Btn tone="ghost" data-testid="catalog-back"><ArrowLeft size={14} />Control Centre</Btn></Link>
        {canWrite && cat === "medicines" && <Btn tone="danger" onClick={() => setRecall(true)} data-testid="catalog-recall"><Warning size={14} />Recall</Btn>}
        {canWrite && <Btn onClick={() => setOpen("new")} data-testid="catalog-new"><Plus size={14} />New record</Btn>}
      </div>}>
      <div className="flex flex-wrap gap-2 mb-3" data-testid={`catalog-${cat}`}>
        <div className="relative flex-1 min-w-[220px] max-w-md">
          <MagnifyingGlass size={14} className="absolute left-2.5 top-2.5 text-[#9CA3AF]" />
          <input value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} placeholder="Search name, code, barcode, manufacturer" className={`${inputCls} pl-8`} data-testid="catalog-search" />
        </div>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} className={`${inputCls} w-40`} data-testid="catalog-status-filter">
          <option value="">All statuses</option>{schema.statuses.map((s) => <option key={s} value={s}>{label(s)}</option>)}
        </select>
        <div className="text-[12px] text-[#6B7280] self-center" data-testid="catalog-total">{data.total} record(s)</div>
      </div>
      <div className="bg-white rounded-xl border border-[#E5E7EB] overflow-x-auto">
        <table className="w-full text-[13px]">
          <thead className="bg-[#F8FAFC] text-[11px] uppercase tracking-wide text-[#475569]">
            <tr><th className="text-left px-3 py-2">Code</th><th className="text-left px-3 py-2">Name</th>{cols.map((c) => <th key={c.k} className="text-left px-3 py-2">{c.label}</th>)}<th className="text-left px-3 py-2">Status</th><th className="text-left px-3 py-2">Ver.</th><th className="text-left px-3 py-2">Verified</th></tr>
          </thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={r.id} onClick={() => setOpen(r)} className="border-t border-[#F1F5F9] hover:bg-[#FEF2F2] cursor-pointer" data-testid={`catalog-row-${r.code}`}>
                <td className="px-3 py-2 font-mono text-[11.5px] text-[#475569]">{r.code}</td>
                <td className="px-3 py-2 font-semibold text-[#14213D]">{r.name}{r.submitted_by_partner && <span className="ml-1.5 text-[10.5px] text-[#C2410C]">partner submission</span>}</td>
                {cols.map((c) => <td key={c.k} className="px-3 py-2 text-[#374151]">{Array.isArray(r[c.k]) ? r[c.k].map(label).join(", ") : typeof r[c.k] === "boolean" ? (r[c.k] ? "Yes" : "No") : c.type === "select" ? label(r[c.k]) : r[c.k] ?? "—"}</td>)}
                <td className="px-3 py-2"><StatusBadge s={cat === "medicines" && r.market_status === "recalled" ? "recalled" : r.status} /></td>
                <td className="px-3 py-2 text-[#6B7280]">v{r.version}</td>
                <td className="px-3 py-2">{r.last_verified_at ? new Date(r.last_verified_at).toLocaleDateString("en-IN") : r.needs_verification ? <StatusBadge s="pending" text="Needs check" /> : "—"}</td>
              </tr>
            ))}
            {!data.items.length && <tr><td colSpan={cols.length + 5} className="px-3 py-8 text-center text-[#6B7280]">No records match.</td></tr>}
          </tbody>
        </table>
      </div>
      {pages > 1 && <div className="flex gap-2 mt-3 items-center text-[12px]">
        <Btn tone="ghost" disabled={page <= 1} onClick={() => setPage(page - 1)} data-testid="catalog-prev">Prev</Btn><span>Page {page} / {pages}</span><Btn tone="ghost" disabled={page >= pages} onClick={() => setPage(page + 1)} data-testid="catalog-next">Next</Btn>
      </div>}
      {open && <RecordPanel key={open === "new" ? "new" : open.id + open.version + open.status} cat={cat} schema={schema} rec={open === "new" ? null : open} canWrite={canWrite}
        onClose={() => setOpen(null)} onSaved={() => { setOpen(null); load(); }} />}
      {recall && <RecallDialog onClose={(ok) => { setRecall(false); if (ok) load(); }} />}
    </AppShell>
  );
}
