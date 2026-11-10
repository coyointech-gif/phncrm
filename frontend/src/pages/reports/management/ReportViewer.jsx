import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../../lib/api";
import { download } from "./HistoryTab";

export default function ReportViewer({ id, onClose }) {
  const [r, setR] = useState(null);
  const [del, setDel] = useState([]);
  useEffect(() => {
    api.get(`/mgmt-reports/${id}`).then(x => setR(x.data)).catch(e => toast.error(formatApiError(e)));
    api.get("/mgmt-reports/deliveries", { params: { report_id: id } }).then(x => setDel(x.data.deliveries)).catch(() => {});
  }, [id]);
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-stretch justify-end" onClick={onClose} data-testid="mr-viewer">
      <div className="bg-[#F7F8FA] w-full max-w-4xl h-full overflow-y-auto p-4 space-y-3" onClick={e => e.stopPropagation()}>
        <div className="flex items-center gap-2">
          <div className="font-bold text-sm flex-1">{r ? `${r.kind === "morning" ? "Morning report" : "Evening debrief"} · ${r.period_date} · revision ${r.revision}` : "Loading…"}</div>
          {r && <button className="h-8 px-3 rounded-full text-xs border bg-white" onClick={() => download(r, "pdf")} data-testid="mr-viewer-pdf">PDF</button>}
          {r && <button className="h-8 px-3 rounded-full text-xs border bg-white" onClick={() => download(r, "csv")} data-testid="mr-viewer-csv">CSV</button>}
          <button className="h-8 px-3 rounded-full text-xs bg-[#171A21] text-white" onClick={onClose} data-testid="mr-viewer-close">Close</button>
        </div>
        {r && (
          <div className="grid sm:grid-cols-3 gap-2 text-[11px] bg-white rounded-xl p-3 border border-[#E5E7EB]" data-testid="mr-viewer-meta">
            <div>Period: <b>{r.periods.day.start.slice(0, 16)} → {r.periods.day.end.slice(0, 16)}</b></div>
            <div>Scheduled cutoff: <b>{r.scheduled_cutoff.slice(0, 16)}</b></div>
            <div>Data extracted: <b>{r.extracted_at.slice(0, 19)}</b></div>
            <div>Definitions: <b>{r.definitions_version}</b></div>
            <div>Trigger: <b>{r.trigger}</b>{r.preview && " (preview)"}</div>
            <div>AI: <b>{r.ai?.status}</b>{r.ai?.dropped_unverified ? ` · ${r.ai.dropped_unverified} unverified insight(s) removed` : ""}</div>
            {r.revised && <div className="sm:col-span-3 text-[#D71920]" data-testid="mr-viewer-changes">Revised: {r.changes.map(c => `${c.metric} ${c.before ?? "—"} → ${c.after ?? "—"}`).join(" · ")}</div>}
            {r.warnings?.length > 0 && <div className="sm:col-span-3 text-[#B45309]" data-testid="mr-viewer-warnings">Reconciliation: {r.warnings.join(" · ")}</div>}
          </div>
        )}
        {del.length > 0 && (
          <div className="bg-white rounded-xl p-3 border border-[#E5E7EB] text-[11px]" data-testid="mr-viewer-deliveries">
            {del.map(d => <div key={d.id}>{d.recipient} · <b>{d.status}</b> · {d.attempts} attempt(s){d.attachments_sent === false ? " · sent without attachment" : ""}{d.error ? ` · ${d.error}` : ""}</div>)}
          </div>
        )}
        {r && <iframe title="report" srcDoc={r.html} sandbox="" className="w-full h-[75vh] rounded-xl border border-[#E5E7EB] bg-white" data-testid="mr-viewer-frame" />}
      </div>
    </div>
  );
}
