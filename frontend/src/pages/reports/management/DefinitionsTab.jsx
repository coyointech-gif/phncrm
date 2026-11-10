import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../../lib/api";

export default function DefinitionsTab() {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/mgmt-reports/definitions").then(r => setD(r.data)).catch(e => toast.error(formatApiError(e))); }, []);
  if (!d) return <p className="text-sm text-[#717782]">Loading…</p>;
  const rec = d.reconciliation;
  return (
    <div className="space-y-4 max-w-4xl" data-testid="mr-definitions">
      <div className={`rounded-2xl p-4 border text-sm ${rec.status === "ok" ? "bg-[#ECFDF5] border-[#A7F3D0]" : "bg-[#FFFBEB] border-[#FDE68A]"}`} data-testid="mr-recon-status">
        <b>Reconciliation status: {rec.status}</b>
        {rec.report && <span className="text-xs text-[#717782]"> · latest {rec.report.kind} report {rec.report.period_date}</span>}
        {(rec.report?.warnings || []).map(w => <div key={w} className="text-xs mt-1">• {w}</div>)}
      </div>
      <div className="bg-white border border-[#E5E7EB] rounded-2xl p-5">
        <div className="text-xs text-[#717782] mb-3">Definitions version <b>{d.version}</b> · shared with Invoice Analytics and Waste Reports</div>
        <dl className="space-y-3">
          {Object.entries(d.definitions).map(([k, v]) => (
            <div key={k} data-testid={`mr-def-${k}`}><dt className="text-xs font-bold uppercase tracking-wide text-[#D71920]">{k.replace(/_/g, " ")}</dt><dd className="text-sm">{v}</dd></div>
          ))}
        </dl>
      </div>
      <div className="bg-white border border-[#E5E7EB] rounded-2xl p-5 text-sm">
        <b>Report sections (module registry)</b>
        <ol className="list-decimal pl-5 mt-2 space-y-0.5">{d.modules.map(m => <li key={m.key}>{m.title} <span className="text-[11px] text-[#717782]">({m.key})</span></li>)}</ol>
      </div>
    </div>
  );
}
