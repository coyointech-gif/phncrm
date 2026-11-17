import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { ArrowCounterClockwise, Trash } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { dmy, dmyhm } from "../../lib/dates";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "../../components/ui/alert-dialog";

const Section = ({ title, rows, cols, render, onRestore, kind }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-md overflow-hidden mb-5" data-testid={`ip-deleted-${kind}`}>
    <div className="px-5 py-3 border-b border-[#E5E2D9] text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] flex">
      {title}<span className="ml-auto normal-case tracking-normal text-[#8A8780]">{rows.length} item{rows.length === 1 ? "" : "s"}</span>
    </div>
    {rows.length === 0 ? <div className="p-8 text-center text-sm text-[#8A8780]">Nothing deleted recently.</div> : (
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
            <tr>{cols.map(c => <th key={c} className="text-left px-4 py-2.5">{c}</th>)}<th className="text-left px-4 py-2.5">Deleted</th><th className="text-left px-4 py-2.5">Reason</th><th className="px-4"/></tr>
          </thead>
          <tbody>
            {rows.map(r => (
              <tr key={r.id} className="border-t border-[#F0ECE3]" data-testid={`ip-deleted-row-${r.id}`}>
                {render(r)}
                <td className="px-4 py-3 text-[11px] text-[#5C5A55]">{dmyhm(r.deleted_at)}<div className="text-[#8A8780]">by {r.deleted_by_name || "—"}</div></td>
                <td className="px-4 py-3 text-[11px] text-[#5C5A55] max-w-[240px]">{r.delete_reason || "—"}</td>
                <td className="px-4 py-3 text-right">
                  <button onClick={() => onRestore(kind, r)} data-testid={`ip-restore-${r.id}`}
                          className="h-8 px-3 inline-flex items-center gap-1.5 border border-[#2D5A27] text-[#2D5A27] hover:bg-[#2D5A27]/10 rounded text-[11px] font-medium">
                    <ArrowCounterClockwise size={12}/>Restore
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )}
  </div>
);

export default function RecentlyDeletedTab({ onChanged }) {
  const [data, setData] = useState(null);
  const [pending, setPending] = useState(null);
  const load = () => api.get("/finance/pending/deleted").then(r => setData(r.data)).catch(e => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);

  const restore = async () => {
    const { kind, row } = pending;
    setPending(null);
    try {
      const url = kind === "drafts" ? `/finance/pending/deleted/drafts/${row.id}/restore` : `/finance/pending/deleted/service-requests/${row.id}/restore`;
      await api.post(url);
      toast.success(`${row.invoice_no || row.request_no} restored`);
      load(); onChanged();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  if (!data) return <div className="text-sm text-[#8A8780] p-6">Loading…</div>;
  return (
    <div data-testid="ip-recently-deleted">
      <p className="text-[12px] text-[#5C5A55] mb-4 inline-flex items-center gap-1.5"><Trash size={12}/>Items deleted in the last {data.days} days can be restored. Older items stay in the deletion report only.</p>
      <Section title="Field-staff drafts" kind="drafts" rows={data.drafts} cols={["Invoice #", "Customer", "Total"]}
               onRestore={(kind, row) => setPending({ kind, row })}
               render={r => <>
                 <td className="px-4 py-3 font-mono text-[11px] text-[#2D5A27]">{r.invoice_no}</td>
                 <td className="px-4 py-3 text-[12px]">{r.customer_name || "—"}<div className="text-[10px] text-[#8A8780]">{r.field_staff_name || r.created_by_name || ""}</div></td>
                 <td className="px-4 py-3 font-mono text-[12px]">₹{Number(r.total || 0).toFixed(2)}</td>
               </>}/>
      <Section title="Service requests" kind="srs" rows={data.service_requests} cols={["Request", "Customer", "Completed"]}
               onRestore={(kind, row) => setPending({ kind, row })}
               render={r => <>
                 <td className="px-4 py-3 font-mono text-[11px] text-[#2D5A27]">{r.request_no}</td>
                 <td className="px-4 py-3 text-[12px]">{r.customer_name || "—"}<div className="text-[10px] text-[#8A8780]">{r.customer_code || ""}</div></td>
                 <td className="px-4 py-3 text-[11px]">{dmy(r.completed_at)}</td>
               </>}/>
      <AlertDialog open={!!pending} onOpenChange={o => !o && setPending(null)}>
        <AlertDialogContent data-testid="ip-restore-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Restore {pending?.row.invoice_no || pending?.row.request_no}?</AlertDialogTitle>
            <AlertDialogDescription>
              {pending?.kind === "drafts" ? "The draft goes back to the Field-staff drafts tab and its service request is re-linked." : "The service request goes back to SR-pending invoices."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="ip-restore-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={restore} data-testid="ip-restore-confirm" className="bg-[#2D5A27] hover:bg-[#3A7033]">Restore</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
