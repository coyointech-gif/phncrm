import React, { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../../lib/api";
import { saveBlob } from "../../finance/invoice-analytics/iaUtils";
import ReportViewer from "./ReportViewer";

const pill = "h-8 px-3 rounded-full text-xs border border-[#E5E7EB] bg-white hover:border-[#D71920] disabled:opacity-40";
const STATUS = { sent: "text-[#17845B]", failed: "text-[#D71920]", retrying: "text-[#B45309]", queued: "text-[#717782]", sending: "text-[#717782]" };

export async function download(r, fmt) {
  try {
    const res = await api.get(`/mgmt-reports/${r.id}/${fmt}`, { responseType: "blob", timeout: 120000 });
    saveBlob(res.data, `rescigo_${r.kind}_${r.period_date}_r${r.revision || 1}.${fmt}`);
  } catch (e) { toast.error(formatApiError(e)); }
}

function Generate({ isSuper, onDone }) {
  const [busy, setBusy] = useState("");
  const run = async (kind, mode) => {
    setBusy(kind + mode);
    try {
      const { data } = await api.post("/mgmt-reports/generate", { kind, send: mode === "send", preview: mode === "preview" });
      for (let i = 0; i < 90; i++) {
        await new Promise(r => setTimeout(r, 2000));
        const j = (await api.get(`/mgmt-reports/jobs/${data.job_id}`)).data;
        if (j.status === "done") { toast.success(mode === "send" ? "Report generated and queued for email" : "Report ready"); onDone(j.report_id); return; }
        if (j.status === "failed") { toast.error(`Generation failed: ${j.error}`); return; }
      }
      toast.error("Still generating — check history in a minute");
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(""); }
  };
  if (!isSuper) return <p className="text-xs text-[#717782]">Only Superadmin can generate or resend reports.</p>;
  return (
    <div className="flex flex-wrap gap-2 items-center" data-testid="mr-generate">
      {["morning", "evening"].map(k => (
        <React.Fragment key={k}>
          <button className={pill} disabled={!!busy} onClick={() => run(k, "preview")} data-testid={`mr-preview-${k}`}>{busy === k + "preview" ? "Building…" : `Preview ${k}`}</button>
          <button className={`${pill} !bg-[#D71920] !text-white !border-[#D71920]`} disabled={!!busy} onClick={() => run(k, "send")} data-testid={`mr-send-${k}`}>
            {busy === k + "send" ? "Generating…" : `Generate & email ${k}`}</button>
        </React.Fragment>
      ))}
      <span className="text-[11px] text-[#717782]">AI insights add ~30s.</span>
    </div>
  );
}

export default function HistoryTab({ isSuper }) {
  const [rows, setRows] = useState([]);
  const [kind, setKind] = useState("");
  const [previews, setPreviews] = useState(false);
  const [open, setOpen] = useState(null);
  const [failed, setFailed] = useState([]);
  const load = useCallback(() => {
    api.get("/mgmt-reports", { params: { ...(kind ? { kind } : {}), include_previews: previews } }).then(r => setRows(r.data.reports)).catch(e => toast.error(formatApiError(e)));
    api.get("/mgmt-reports/deliveries", { params: { status: "failed" } }).then(r => setFailed(r.data.deliveries)).catch(() => {});
  }, [kind, previews]);
  useEffect(() => { load(); }, [load]);
  const resend = async (r) => {
    try { await api.post(`/mgmt-reports/${r.id}/resend`); toast.success("Queued for all recipients"); setTimeout(load, 4000); } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div className="space-y-4">
      <div className="bg-white border border-[#E5E7EB] rounded-2xl p-4 space-y-3">
        <Generate isSuper={isSuper} onDone={(id) => { load(); setOpen(id); }} />
        <div className="flex gap-3 items-center text-xs">
          <select value={kind} onChange={e => setKind(e.target.value)} className="h-8 px-2 rounded-lg border border-[#E5E7EB]" data-testid="mr-filter-kind">
            <option value="">All reports</option><option value="morning">Morning</option><option value="evening">Evening</option></select>
          <label className="flex items-center gap-1"><input type="checkbox" checked={previews} onChange={e => setPreviews(e.target.checked)} data-testid="mr-filter-previews" /> Show previews</label>
          <button onClick={load} className="underline text-[#D71920]" data-testid="mr-refresh">Refresh</button>
        </div>
      </div>
      {failed.length > 0 && (
        <div className="bg-[#FEF2F2] border border-[#FECACA] rounded-2xl p-4 text-xs" data-testid="mr-failed-log">
          <div className="font-bold text-[#D71920] mb-1">Failed deliveries ({failed.length})</div>
          {failed.slice(0, 8).map(d => <div key={d.id}>{d.created_at?.slice(0, 16).replace("T", " ")} · {d.recipient} · {d.attempts} attempts · {d.error}</div>)}
        </div>
      )}
      <div className="bg-white border border-[#E5E7EB] rounded-2xl overflow-x-auto">
        <table className="w-full text-xs" data-testid="mr-history-table">
          <thead className="bg-[#F7F8FA] text-[#717782]"><tr>{["Report", "Period", "Generated", "Trigger", "Revision", "AI", "Warnings", "Delivery", ""].map(h => <th key={h} className="p-2 text-left">{h}</th>)}</tr></thead>
          <tbody>
            {rows.map(r => (
              <tr key={r.id} className="border-t border-[#F1F2F4]" data-testid={`mr-row-${r.id}`}>
                <td className="p-2 font-semibold">{r.kind === "morning" ? "Morning report" : "Evening debrief"}{r.preview && <span className="ml-1 px-1.5 rounded bg-[#F7F8FA] text-[#717782]">Preview</span>}{r.provisional && <span className="ml-1 text-[10px] text-[#B45309]">provisional</span>}</td>
                <td className="p-2">{r.period_date}</td>
                <td className="p-2">{r.generated_at?.slice(0, 16).replace("T", " ")}</td>
                <td className="p-2">{r.trigger}</td>
                <td className="p-2">{r.revision > 1 ? <span className="text-[#D71920] font-bold" data-testid={`mr-revised-${r.id}`}>Rev {r.revision}</span> : "1"}</td>
                <td className="p-2">{r.ai_status}</td>
                <td className="p-2">{r.warning_count || 0}</td>
                <td className="p-2">{Object.entries(r.delivery || {}).map(([s, n]) => <span key={s} className={`mr-2 ${STATUS[s] || ""}`}>{n} {s}</span>)}{!Object.keys(r.delivery || {}).length && "—"}</td>
                <td className="p-2 whitespace-nowrap space-x-2">
                  <button className="underline text-[#D71920]" onClick={() => setOpen(r.id)} data-testid={`mr-view-${r.id}`}>View</button>
                  <button className="underline" onClick={() => download(r, "pdf")} data-testid={`mr-pdf-${r.id}`}>PDF</button>
                  <button className="underline" onClick={() => download(r, "csv")} data-testid={`mr-csv-${r.id}`}>CSV</button>
                  {isSuper && !r.preview && <button className="underline" onClick={() => resend(r)} data-testid={`mr-resend-${r.id}`}>Resend</button>}
                </td>
              </tr>))}
            {!rows.length && <tr><td colSpan={9} className="p-6 text-center italic text-[#717782]">No reports yet — the first one is emailed at the next scheduled time.</td></tr>}
          </tbody>
        </table>
      </div>
      {open && <ReportViewer id={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
