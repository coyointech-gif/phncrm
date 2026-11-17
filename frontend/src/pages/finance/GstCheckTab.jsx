import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Wrench } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { dmy } from "../../lib/dates";

const money = (v) => `${Number(v) < 0 ? "-" : ""}₹${Math.abs(Number(v || 0)).toFixed(2)}`;

const Table = ({ rows, testid }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-md overflow-x-auto">
    {rows.length === 0 ? <div className="p-8 text-center text-sm text-[#8A8780]">No mismatches found.</div> : (
      <table className="w-full text-sm" data-testid={testid}>
        <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
          <tr>{["Invoice #", "Date", "Customer", "Field staff", "Status", "Old GST", "Correct GST", "Old total", "Correct total", "Difference"].map(h => <th key={h} className="text-left px-4 py-2.5 whitespace-nowrap">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.id} className="border-t border-[#F0ECE3]" data-testid={`gst-row-${r.id}`}>
              <td className="px-4 py-2.5 font-mono text-[11px] text-[#2D5A27]">{r.invoice_no}</td>
              <td className="px-4 py-2.5 text-[11px]">{dmy(r.date)}</td>
              <td className="px-4 py-2.5 text-[12px]">{r.customer_name || "—"}</td>
              <td className="px-4 py-2.5 text-[11px]">{r.field_staff_name || "—"}</td>
              <td className="px-4 py-2.5 text-[11px] uppercase">{r.payment_status}</td>
              <td className="px-4 py-2.5 font-mono text-[12px]">{money(r.old_gst)}</td>
              <td className="px-4 py-2.5 font-mono text-[12px]">{money(r.correct_gst)}</td>
              <td className="px-4 py-2.5 font-mono text-[12px]">{money(r.old_total)}</td>
              <td className="px-4 py-2.5 font-mono text-[12px] font-semibold">{money(r.correct_total)}</td>
              <td className={`px-4 py-2.5 font-mono text-[12px] ${r.delta < 0 ? "text-[#2D5A27]" : "text-[#C25D38]"}`}>{r.delta > 0 ? "+" : ""}{money(r.delta)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    )}
  </div>
);

export default function GstCheckTab({ onChanged }) {
  const [drafts, setDrafts] = useState(null);
  const [issued, setIssued] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = () => {
    api.get("/finance/gst-fix/drafts").then(r => setDrafts(r.data)).catch(e => toast.error(formatApiError(e)));
    api.get("/finance/gst-fix/issued-check").then(r => setIssued(r.data)).catch(e => toast.error(formatApiError(e)));
  };
  useEffect(() => { load(); }, []);

  const apply = async () => {
    if (!window.confirm(`Recalculate GST on ${drafts.rows.length} pending draft(s)? Weights, items and extras stay the same.`)) return;
    setBusy(true);
    try {
      const r = await api.post("/finance/gst-fix/drafts/apply");
      toast.success(`${r.data.fixed} draft(s) corrected`);
      load(); onChanged();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };

  return (
    <div data-testid="gst-check-tab" className="space-y-8">
      <section>
        <div className="flex items-end gap-3 mb-3">
          <div>
            <div className="font-heading text-lg">Pending drafts with wrong GST</div>
            <div className="text-[12px] text-[#5C5A55]">Made in the field staff app with the old GST formula (18% on everything except the package).</div>
          </div>
          {drafts?.rows.length > 0 && (
            <button onClick={apply} disabled={busy} data-testid="gst-fix-drafts-apply"
                    className="ml-auto h-9 px-4 inline-flex items-center gap-2 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm">
              <Wrench size={14}/>{busy ? "Fixing…" : `Recalculate ${drafts.rows.length} draft(s)`}
            </button>
          )}
        </div>
        {drafts?.skipped_discount > 0 && <div className="text-[11px] text-[#C25D38] mb-2" data-testid="gst-drafts-skipped">{drafts.skipped_discount} draft(s) with a discount were not checked — open and save them in the editor.</div>}
        {!drafts ? <div className="text-sm text-[#8A8780] animate-pulse">Checking…</div> : <Table rows={drafts.rows} testid="gst-drafts-table"/>}
      </section>
      <section>
        <div className="font-heading text-lg">Approved / paid field-staff bills (check only)</div>
        <div className="text-[12px] text-[#5C5A55] mb-3">
          {issued ? `Latest ${issued.scanned} bills checked · ${issued.rows.length} differ (${issued.paid_count} already paid) · total difference ${money(issued.total_delta)}${issued.skipped_discount ? ` · ${issued.skipped_discount} with discount not checked` : ""}. Nothing is changed here.` : <span className="animate-pulse">Checking… this can take a few seconds</span>}
        </div>
        {issued && <Table rows={issued.rows} testid="gst-issued-table"/>}
      </section>
    </div>
  );
}
