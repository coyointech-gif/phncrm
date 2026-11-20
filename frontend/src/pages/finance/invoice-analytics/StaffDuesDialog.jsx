import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { X, FilePdf, Printer, MapPin, Phone } from "@phosphor-icons/react";
import { api, formatApiError } from "../../../lib/api";
import { dmy } from "../../../lib/dates";
import { inr } from "./iaUtils";
import { collectionSheetPdf, mapUrl, payAllUrl, collectionCsv } from "./collectionPdf";

const SORTS = {
  area: ["LSGD, then ward", (a, b) => a.lsgd.localeCompare(b.lsgd) || a.ward.localeCompare(b.ward) || b.due - a.due],
  due: ["Highest due first", (a, b) => b.due - a.due],
  oldest: ["Oldest bill first", (a, b) => (a.oldest || "").localeCompare(b.oldest || "")],
  name: ["Customer name A–Z", (a, b) => a.name.localeCompare(b.name)],
};

export function StaffDuesDialog({ staffRow, params, f, onClose }) {
  const [d, setD] = useState(null);
  const [sort, setSort] = useState("area");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api.get("/finance/invoice-analytics/staff-billing/dues", { params: { ...params, staff_key: staffRow.staff_key }, timeout: 60000 })
      .then(r => setD(r.data)).catch(e => toast.error(formatApiError(e)));
  }, [staffRow.staff_key]); // eslint-disable-line react-hooks/exhaustive-deps
  const list = useMemo(() => (d ? [...d.customers].sort(SORTS[sort][1]) : []), [d, sort]);
  const pdf = async (print) => {
    const win = print ? window.open("", "_blank") : false;
    if (win) win.document.write("<p style='font-family:sans-serif'>Preparing collection sheet…</p>");
    setBusy(true);
    try { await collectionSheetPdf(d, list, f, win); } catch (e) {
      console.error("collection sheet", e); // eslint-disable-line no-console
      if (win) win.close();
      toast.error(`Could not create the PDF: ${e?.message || e}`);
    } finally { setBusy(false); }
  };
  const btn = "h-8 px-3 inline-flex items-center gap-1.5 rounded-md text-xs font-medium disabled:opacity-50";

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose} data-testid="sb-dues-dialog">
      <div className="bg-white w-full max-w-4xl rounded-lg max-h-[90vh] flex flex-col" onClick={e => e.stopPropagation()}>
        <div className="px-5 py-4 border-b border-[#E5E2D9] flex flex-wrap items-center gap-3">
          <div className="flex-1 min-w-[200px]">
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Payment collection list</div>
            <div className="font-heading text-lg" data-testid="sb-dues-staff">{staffRow.staff_key === "__all__" ? "All staff" : staffRow.staff}</div>
            {d && <div className="text-[11px] text-[#5C5A55]" data-testid="sb-dues-summary">
              {d.totals.customers} customers · {d.totals.bills} bills · due <b className="text-[#B42828]">{inr(d.totals.due)}</b> · wallets <b className="text-[#2D5A27]">{inr(d.totals.wallet)}</b>
            </div>}
          </div>
          <select value={sort} onChange={e => setSort(e.target.value)} className="h-8 border border-[#E5E2D9] rounded-md text-xs px-2" data-testid="sb-dues-sort">
            {Object.entries(SORTS).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}
          </select>
          <button onClick={() => pdf(false)} disabled={!d || busy || !list.length} className={`${btn} bg-[#D23247] text-white`} data-testid="sb-dues-pdf"><FilePdf size={13}/>PDF</button>
          <button onClick={() => collectionCsv(d, list, f)} disabled={!d || !list.length} className={`${btn} border border-[#2D5A27] text-[#2D5A27]`} data-testid="sb-dues-csv">CSV</button>
          <button onClick={() => pdf(true)} disabled={!d || busy || !list.length} className={`${btn} border border-[#1A1A1A]`} data-testid="sb-dues-print"><Printer size={13}/>Print</button>
          <button onClick={onClose} className="p-1.5 rounded hover:bg-[#F7F6F2]" data-testid="sb-dues-close"><X size={14}/></button>
        </div>
        <div className="overflow-y-auto p-4 space-y-3">
          {!d ? <div className="text-sm text-[#8A8780]">Loading…</div> : list.length === 0 ? (
            <div className="text-center text-sm text-[#8A8780] p-8" data-testid="sb-dues-empty">No unpaid bills for this staff in the selected dates.</div>
          ) : list.map(c => (
            <div key={c.customer_id} className="border border-[#E5E2D9] rounded-md" data-testid={`sb-dues-cust-${c.customer_id}`}>
              <div className="px-4 py-3 bg-[#F7F6F2] flex flex-wrap gap-x-6 gap-y-1 items-start">
                <div className="flex-1 min-w-[220px]">
                  <div className="font-medium text-sm">{c.name} <span className="text-[10px] text-[#8A8780] font-mono">{c.customer_code}</span></div>
                  <div className="text-[11px] text-[#5C5A55] flex items-center gap-1"><Phone size={10}/>{c.phone ? <a href={`tel:${c.phone}`} className="underline">{c.phone}</a> : "—"}{c.alt_phone ? ` / ${c.alt_phone}` : ""}</div>
                  <div className="text-[11px] text-[#5C5A55]">{c.lsgd || "—"} · Ward {c.ward || "—"}</div>
                  {c.field_staff_names?.length > 0 && <div className="text-[11px] text-[#5C5A55]">Field staff: {c.field_staff_names.join(", ")}</div>}
                  <div className="text-[11px] text-[#5C5A55]">{[c.address, c.landmark].filter(Boolean).join(", ") || "—"}</div>
                  <a href={mapUrl(c)} target="_blank" rel="noreferrer" className="text-[11px] text-[#1A73E8] inline-flex items-center gap-1" data-testid={`sb-dues-map-${c.customer_id}`}><MapPin size={10}/>Open in Maps</a>
                </div>
                <div className="text-right text-[12px]">
                  <div>Total due <b className="text-[#B42828]" data-testid={`sb-dues-due-${c.customer_id}`}>{inr(c.due)}</b></div>
                  <div>Wallet <b className="text-[#2D5A27]">{inr(c.wallet_balance)}</b></div>
                  <div className="text-[#8A8780]">{c.bills.length} bill{c.bills.length === 1 ? "" : "s"}</div>
                  {c.pay_token && <a href={payAllUrl(c)} target="_blank" rel="noreferrer" className="text-[11px] text-[#1A73E8] underline" data-testid={`sb-dues-payall-${c.customer_id}`}>Pay-all link</a>}
                </div>
              </div>
              <table className="w-full text-[12px]">
                <thead className="text-[10px] uppercase tracking-[0.15em] text-[#5C5A55]">
                  <tr><th className="text-left px-4 py-1.5">Invoice</th><th className="text-left px-4">Invoice date</th><th className="text-left px-4">Service date</th><th className="text-left px-4">Field staff</th><th className="text-right px-4">Bill total</th><th className="text-right px-4">Due</th></tr>
                </thead>
                <tbody>
                  {c.bills.map(b => (
                    <tr key={b.id} className="border-t border-[#F0ECE3]">
                      <td className="px-4 py-1.5 font-mono text-[11px] text-[#2D5A27]">{b.invoice_no}</td>
                      <td className="px-4">{dmy(b.date)}</td><td className="px-4">{dmy(b.service_date)}</td>
                      <td className="px-4 text-[11px]">{b.field_staff || "—"}</td>
                      <td className="px-4 text-right font-mono">{inr(b.total)}</td>
                      <td className="px-4 text-right font-mono font-semibold text-[#B42828]">{inr(b.due)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
