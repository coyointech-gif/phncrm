import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, DownloadSimple, UploadSimple, FileZip, CheckCircle, XCircle } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { Btn, StatusBadge, inputCls, label, downloadFile } from "../../components/mdb/MdbKit";

function Preview({ id, onDone, canApprove }) {
  const [imp, setImp] = useState(null);
  const [tab, setTab] = useState("accepted");
  const [busy, setBusy] = useState(false);
  const load = () => api.get(`/mdb/import/${id}`).then((r) => setImp(r.data));
  useEffect(() => { load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!imp) return null;
  const rows = imp.rows.filter((r) => (tab === "accepted" ? r.accepted : !r.accepted));
  const approve = async () => {
    setBusy(true);
    try { const r = await api.post(`/mdb/import/${id}/approve`); toast.success(`Saved ${r.data.summary.saved} row(s)${r.data.summary.failed ? `, ${r.data.summary.failed} failed` : ""}`); load(); onDone(); } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const discard = async () => { try { await api.post(`/mdb/import/${id}/discard`); toast.success("Discarded"); load(); onDone(); } catch (e) { toast.error(formatApiError(e)); } };
  const s = imp.summary;
  return (
    <section className="bg-white border border-[#E5E7EB] rounded-xl p-4" data-testid="import-preview">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <h3 className="font-bold text-[#14213D] text-[15px] flex-1">{label(imp.catalog)} · {imp.filename} <StatusBadge s={imp.status} testid="import-status" /></h3>
        <Btn tone="ghost" onClick={() => downloadFile(api, `/mdb/import/${id}/report.csv`, `import-report-${id.slice(0, 8)}.csv`)} data-testid="import-report"><DownloadSimple size={14} />Report</Btn>
        {imp.status === "preview" && <>
          <Btn tone="danger" onClick={discard} data-testid="import-discard">Discard</Btn>
          {canApprove ? <Btn tone="green" onClick={approve} disabled={busy || !s.accepted} data-testid="import-approve">Approve & save {s.accepted} row(s)</Btn>
            : <span className="text-[12px] text-[#6B7280]">Waiting for Super Admin approval</span>}
        </>}
      </div>
      <div className="grid grid-cols-3 md:grid-cols-6 gap-2 mb-3 text-center text-[12px]" data-testid="import-summary">
        {[["Rows", s.rows], ["Accepted", s.accepted], ["Rejected", s.rejected], ["New", s.inserts], ["Updates", s.updates], ["Regulatory", s.regulatory_changes]].map(([l, n]) => (
          <div key={l} className="rounded-lg bg-[#F8FAFC] py-2"><div className="text-[#6B7280]">{l}</div><div className="text-lg font-extrabold text-[#14213D]" data-testid={`import-sum-${l.toLowerCase()}`}>{n ?? 0}</div></div>
        ))}
      </div>
      <div className="flex gap-2 mb-2">
        <Btn tone={tab === "accepted" ? "navy" : "ghost"} onClick={() => setTab("accepted")} data-testid="import-tab-accepted"><CheckCircle size={14} />Accepted</Btn>
        <Btn tone={tab === "rejected" ? "navy" : "ghost"} onClick={() => setTab("rejected")} data-testid="import-tab-rejected"><XCircle size={14} />Rejected</Btn>
      </div>
      <div className="max-h-[420px] overflow-auto border border-[#F1F5F9] rounded-lg">
        <table className="w-full text-[12.5px]">
          <thead className="bg-[#F8FAFC] text-[11px] uppercase text-[#475569] sticky top-0"><tr><th className="px-2 py-1.5 text-left">Row</th><th className="px-2 py-1.5 text-left">Action</th><th className="px-2 py-1.5 text-left">Record</th><th className="px-2 py-1.5 text-left">{tab === "accepted" ? "Changes / result" : "Problems"}</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-t border-[#F1F5F9] align-top" data-testid={`import-row-${r.row_no}`}>
                <td className="px-2 py-1.5">{r.row_no}</td><td className="px-2 py-1.5"><StatusBadge s={r.action === "insert" ? "active" : "pending"} text={label(r.action)} /></td>
                <td className="px-2 py-1.5">{r.data?.name || r.data?.legal_name || r.data?.batch || r.data?.serial_no || r.key}</td>
                <td className="px-2 py-1.5">
                  {tab === "rejected" ? <span className="text-[#B91C1C]">{r.errors.join("; ")}</span> : <>
                    {r.diff && Object.entries(r.diff).map(([k, d]) => <div key={k}>{label(k)}: <s className="text-[#B91C1C]">{String(d.from ?? "—")}</s> → <b>{String(d.to ?? "—")}</b>{r.regulatory_changes.includes(k) && <span className="ml-1 text-[#C2410C]">(needs 2nd approval)</span>}</div>)}
                    {r.result && <div className="text-[#166534]">{r.result}</div>}
                  </>}
                </td>
              </tr>
            ))}
            {!rows.length && <tr><td colSpan={4} className="text-center py-6 text-[#6B7280]">No rows.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function MdbImport() {
  const { user } = useAuth();
  const [cats, setCats] = useState({});
  const [cat, setCat] = useState("medicines");
  const [mode, setMode] = useState("insert");
  const [file, setFile] = useState(null);
  const [hist, setHist] = useState([]);
  const [current, setCurrent] = useState(null);
  const [busy, setBusy] = useState(false);
  const loadHist = () => api.get("/mdb/imports").then((r) => setHist(r.data));
  useEffect(() => { api.get("/mdb/import/catalogs").then((r) => setCats(r.data)); loadHist(); }, []);
  const upload = async () => {
    const fd = new FormData();
    fd.append("file", file);
    setBusy(true);
    try { const r = await api.post(`/mdb/import/${cat}`, fd, { params: { mode } }); setCurrent(r.data.id); toast.success("Checked — review the preview"); loadHist(); } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const phase2 = cats[cat]?.phase2;
  return (
    <AppShell title="CSV Import Centre" subtitle="Master Database" actions={<Link to="/master-db"><Btn tone="ghost" data-testid="import-back"><ArrowLeft size={14} />Control Centre</Btn></Link>}>
      <div className="space-y-5" data-testid="mdb-import">
        <section className="bg-white border border-[#E5E7EB] rounded-xl p-4">
          <div className="grid md:grid-cols-4 gap-3 items-end">
            <label className="block text-[12px] font-semibold">Catalog
              <select value={cat} onChange={(e) => setCat(e.target.value)} className={`${inputCls} mt-1`} data-testid="import-catalog">
                {Object.entries(cats).map(([k, v]) => <option key={k} value={k}>{v.group} · {v.label}</option>)}
              </select></label>
            <label className="block text-[12px] font-semibold">Mode
              <select value={mode} onChange={(e) => setMode(e.target.value)} className={`${inputCls} mt-1`} data-testid="import-mode">
                <option value="insert">Insert new only</option><option value="update">Update existing only</option><option value="upsert">Upsert (review changes)</option>
              </select></label>
            <label className="block text-[12px] font-semibold">CSV file
              <input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] || null)} className="mt-1 block w-full text-[12px]" data-testid="import-file" /></label>
            <Btn onClick={upload} disabled={!file || busy || phase2} data-testid="import-upload"><UploadSimple size={14} />{busy ? "Checking…" : "Upload & check"}</Btn>
          </div>
          {phase2 && <div className="mt-2 text-[12px] text-[#C2410C]" data-testid="import-phase2-note">This template is ready now; its import opens in phase 2.</div>}
          <div className="flex flex-wrap gap-2 mt-3">
            <Btn tone="ghost" onClick={() => downloadFile(api, `/mdb/import/templates/${cat}.csv`, `rescigo-${cat}-template.csv`)} data-testid="import-template"><DownloadSimple size={14} />Template for {cats[cat]?.label || cat}</Btn>
            <Btn tone="ghost" onClick={() => downloadFile(api, "/mdb/import/template-pack.zip", "rescigo-master-templates.zip")} data-testid="import-pack"><FileZip size={14} />All templates + guide</Btn>
          </div>
          <p className="text-[11.5px] text-[#6B7280] mt-2">Sample rows are marked MOCK and are rejected if left in. Medicines and equipment arrive as Pending; regulatory changes always need a second approval.</p>
        </section>
        {current && <Preview id={current} canApprove={user?.role === "superadmin"} onDone={loadHist} />}
        <section className="bg-white border border-[#E5E7EB] rounded-xl p-4" data-testid="import-history">
          <h3 className="font-bold text-[#14213D] text-[15px] mb-2">Import history</h3>
          {hist.length === 0 ? <div className="text-[13px] text-[#6B7280]">No imports yet.</div> : (
            <table className="w-full text-[12.5px]"><tbody>
              {hist.map((h) => (
                <tr key={h.id} className="border-t border-[#F1F5F9] hover:bg-[#F8FAFC] cursor-pointer" onClick={() => setCurrent(h.id)} data-testid={`import-hist-${h.id}`}>
                  <td className="py-1.5">{new Date(h.created_at).toLocaleString("en-IN")}</td><td>{label(h.catalog)}</td><td className="text-[#6B7280]">{h.filename}</td><td>{label(h.mode)}</td>
                  <td>{h.summary.accepted}/{h.summary.rows} accepted{h.summary.saved !== undefined ? ` · ${h.summary.saved} saved` : ""}</td><td><StatusBadge s={h.status} /></td><td className="text-[#6B7280]">{h.uploaded_by}</td>
                </tr>
              ))}
            </tbody></table>
          )}
        </section>
      </div>
    </AppShell>
  );
}
