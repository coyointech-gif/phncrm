import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { dmyhm } from "../../lib/dates";

const thisMonth = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};

const Kpi = ({ label, v, testid }) => (
  <div className="p-4 rounded-md border border-[#E5E2D9] bg-white" data-testid={testid}>
    <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">{label}</div>
    <div className="text-2xl font-light tabular-nums mt-1">{v}</div>
  </div>
);

export default function DeletionReportTab() {
  const [month, setMonth] = useState(thisMonth());
  const [data, setData] = useState(null);
  useEffect(() => {
    setData(null);
    api.get("/finance/pending/deletion-report", { params: { month } })
      .then(r => setData(r.data)).catch(e => toast.error(formatApiError(e)));
  }, [month]);

  return (
    <div data-testid="ip-deletion-report">
      <div className="flex items-center gap-3 mb-4">
        <label className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Month</label>
        <input type="month" value={month} onChange={e => e.target.value && setMonth(e.target.value)}
               data-testid="ip-report-month" className="h-9 px-2 border border-[#E5E2D9] rounded-md text-sm"/>
      </div>
      {!data ? <div className="text-sm text-[#8A8780]">Loading…</div> : (
        <>
          <div className="grid grid-cols-3 gap-3 mb-5">
            <Kpi label="Drafts deleted" v={data.totals.drafts} testid="ip-report-drafts"/>
            <Kpi label="Service requests deleted" v={data.totals.service_requests} testid="ip-report-srs"/>
            <Kpi label="Restored since" v={data.totals.restored} testid="ip-report-restored"/>
          </div>
          <div className="bg-white border border-[#E5E2D9] rounded-md overflow-x-auto">
            {data.rows.length === 0 ? <div className="p-10 text-center text-sm text-[#8A8780]">No deletions in this month.</div> : (
              <table className="w-full text-sm" data-testid="ip-report-table">
                <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
                  <tr>{["When", "Type", "Reference", "Customer", "Amount", "Reason", "Deleted by", "Status"].map(h => <th key={h} className="text-left px-4 py-2.5">{h}</th>)}</tr>
                </thead>
                <tbody>
                  {data.rows.map(r => (
                    <tr key={r.id} className="border-t border-[#F0ECE3]" data-testid={`ip-report-row-${r.id}`}>
                      <td className="px-4 py-3 text-[11px] whitespace-nowrap">{dmyhm(r.at)}</td>
                      <td className="px-4 py-3 text-[11px]">{r.kind === "draft" ? "Draft invoice" : "Service request"}</td>
                      <td className="px-4 py-3 font-mono text-[11px] text-[#2D5A27]">{r.ref}</td>
                      <td className="px-4 py-3 text-[12px]">{r.customer_name || "—"}</td>
                      <td className="px-4 py-3 font-mono text-[12px]">{r.amount != null ? `₹${Number(r.amount).toFixed(2)}` : "—"}</td>
                      <td className="px-4 py-3 text-[11px] text-[#5C5A55] max-w-[260px]">{r.reason || "—"}</td>
                      <td className="px-4 py-3 text-[11px]">{r.deleted_by}</td>
                      <td className="px-4 py-3 text-[11px]">
                        {r.restored_at ? <span className="text-[#2D5A27]">Restored {dmyhm(r.restored_at)} by {r.restored_by}</span>
                          : <span className={r.permanent ? "text-[#C25D38]" : "text-[#8A8780]"}>{r.permanent ? "Permanently deleted" : "Deleted"}</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </div>
  );
}
