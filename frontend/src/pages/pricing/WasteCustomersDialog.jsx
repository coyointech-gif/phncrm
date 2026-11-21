import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { X, Printer, FileCsv, Columns } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { dmy } from "../../lib/dates";

const money = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const COLS = [
  { k: "customer_name", label: "Customer", on: true },
  { k: "customer_code", label: "Customer ID", on: true },
  { k: "phone", label: "Phone", on: true },
  { k: "address", label: "Address", on: false },
  { k: "lsgd", label: "LSGD", on: true },
  { k: "ward", label: "Ward", on: true },
  { k: "health_zone", label: "Health zone", on: false },
  { k: "field_staff", label: "Field staff (bill)", on: true },
  { k: "billed_by", label: "Billed by", on: true },
  { k: "invoice_nos", label: "Invoice nos", on: false },
  { k: "invoice_count", label: "Bills", on: true, num: true },
  { k: "dates", label: "Dates", on: false, fmt: (v) => (v || "").split(", ").filter(Boolean).map(dmy).join(", ") },
  { k: "qty_kg", label: "Qty (kg)", on: true, num: true, fmt: (v) => Number(v || 0).toFixed(2) },
  { k: "rate", label: "Rate / kg", on: true, num: true, fmt: money },
  { k: "amount", label: "Waste total", on: true, num: true, fmt: money },
  { k: "bill_amount", label: "Bill amount", on: true, num: true, fmt: money },
  { k: "balance_due", label: "Due", on: false, num: true, fmt: money },
  { k: "payment_status", label: "Payment status", on: true },
];
const TOTAL_KEYS = new Set(["invoice_count", "qty_kg", "rate", "amount", "bill_amount", "balance_due"]);
const cell = (c, v) => (c.fmt ? c.fmt(v) : v ?? "");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));

function ColumnPicker({ cols, setCols }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 p-3 bg-[#FBFAF7] border-b border-[#E5E2D9]" data-testid="wrc-columns">
      {COLS.map(c => (
        <label key={c.k} className="inline-flex items-center gap-1.5 text-[11px] cursor-pointer">
          <input type="checkbox" checked={cols.includes(c.k)} data-testid={`wrc-col-${c.k}`}
                 onChange={() => setCols(cs => (cs.includes(c.k) ? cs.filter(x => x !== c.k) : COLS.map(x => x.k).filter(k => cs.includes(k) || k === c.k)))}/>
          {c.label}
        </label>
      ))}
    </div>
  );
}

export function WasteCustomersDialog({ target, params, onClose }) {
  const [data, setData] = useState(null);
  const [cols, setCols] = useState(COLS.filter(c => c.on).map(c => c.k));
  const [showCols, setShowCols] = useState(false);
  useEffect(() => {
    api.get("/waste-types/report/customers", { params: { ...params, waste_type_id: target.id, txn: target.txn } })
      .then(r => setData(r.data)).catch(e => { toast.error(formatApiError(e)); onClose(); });
  }, [target.id, target.txn]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = COLS.filter(c => cols.includes(c.k));
  const title = data ? `${data.waste_name} · ${dmy(data.from)} to ${dmy(data.to)} (${data.date_basis} date)${target.txn !== "all" ? ` · ${target.txn}` : ""}` : "Loading…";
  const totalCell = (c) => (c.k === "customer_name" ? `TOTAL · ${data.totals.customers} customers` : TOTAL_KEYS.has(c.k) ? cell(c, data.totals[c.k]) : "");

  const csv = () => {
    const q = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [shown.map(c => q(c.label)).join(",")]
      .concat(data.rows.map(r => shown.map(c => q(c.num ? r[c.k] : cell(c, r[c.k]))).join(",")))
      .concat([shown.map(c => q(c.k === "customer_name" ? "TOTAL" : TOTAL_KEYS.has(c.k) ? data.totals[c.k] : "")).join(",")]);
    const url = URL.createObjectURL(new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = url; a.download = `waste_customers_${data.waste_name.replace(/\W+/g, "_")}_${data.from}_${data.to}.csv`;
    document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
  };
  const print = () => {
    const w = window.open("", "_blank");
    if (!w) return toast.error("Allow pop-ups to print");
    const th = shown.map(c => `<th${c.num ? ' class="n"' : ""}>${esc(c.label)}</th>`).join("");
    const body = data.rows.map(r => `<tr>${shown.map(c => `<td${c.num ? ' class="n"' : ""}>${esc(cell(c, r[c.k]))}</td>`).join("")}</tr>`).join("");
    const foot = `<tr class="t">${shown.map(c => `<td${c.num ? ' class="n"' : ""}>${esc(totalCell(c))}</td>`).join("")}</tr>`;
    w.document.write(`<html><head><title>${esc(title)}</title><style>body{font:11px sans-serif;margin:16px}h2{font-size:14px;margin:0 0 8px}
      table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:4px 6px;text-align:left;vertical-align:top}th{background:#f3f1ea}
      .n{text-align:right}.t td{font-weight:700;background:#eef6ec}</style></head><body><h2>Rescigo · ${esc(title)}</h2>
      <table><thead><tr>${th}</tr></thead><tbody>${body}${foot}</tbody></table></body></html>`);
    w.document.close(); w.focus(); setTimeout(() => w.print(), 300);
  };

  return (
    <div className="fixed inset-0 z-[80] bg-black/40 flex items-center justify-center p-3" data-testid="waste-customers-dialog">
      <div className="bg-white rounded-lg w-full max-w-[1400px] max-h-[92vh] flex flex-col overflow-hidden shadow-2xl">
        <header className="flex flex-wrap items-center gap-2 px-4 py-3 border-b border-[#E5E2D9]">
          <div className="font-heading text-base text-[#1A1A1A] flex-1 min-w-0 truncate" data-testid="wrc-title">{title}</div>
          <button onClick={() => setShowCols(v => !v)} data-testid="wrc-columns-toggle"
                  className="h-9 px-3 rounded-md border border-[#E5E2D9] text-xs inline-flex items-center gap-1.5 hover:bg-[#F7F6F2]"><Columns size={13}/>Columns</button>
          <button onClick={print} disabled={!data?.rows.length} data-testid="wrc-print"
                  className="h-9 px-3 rounded-md border border-[#E5E2D9] text-xs inline-flex items-center gap-1.5 hover:bg-[#F7F6F2] disabled:opacity-40"><Printer size={13}/>Print / PDF</button>
          <button onClick={csv} disabled={!data?.rows.length} data-testid="wrc-csv"
                  className="h-9 px-3 rounded-md bg-[#2D5A27] text-white text-xs inline-flex items-center gap-1.5 disabled:opacity-40"><FileCsv size={13}/>CSV</button>
          <button onClick={onClose} data-testid="wrc-close" className="h-9 w-9 rounded-md hover:bg-[#F7F6F2] inline-flex items-center justify-center"><X size={16}/></button>
        </header>
        {showCols && <ColumnPicker cols={cols} setCols={setCols}/>}
        <div className="overflow-auto flex-1">
          <table className="w-full text-xs" data-testid="wrc-table">
            <thead className="sticky top-0 bg-[#F7F6F2] text-[10px] uppercase tracking-[0.14em] text-[#5C5A55]">
              <tr>{shown.map(c => <th key={c.k} className={`px-3 py-2 whitespace-nowrap ${c.num ? "text-right" : "text-left"}`}>{c.label}</th>)}</tr>
            </thead>
            <tbody>
              {!data && <tr><td colSpan={shown.length} className="px-4 py-10 text-center text-[#8A8780]">Loading…</td></tr>}
              {data && data.rows.length === 0 && <tr><td colSpan={shown.length} className="px-4 py-10 text-center text-[#8A8780]">No billed customers for this waste type.</td></tr>}
              {data?.rows.map((r, i) => (
                <tr key={r.customer_id || i} className={i % 2 ? "bg-[#FAFAF7]" : ""} data-testid={`wrc-row-${i}`}>
                  {shown.map(c => (
                    <td key={c.k} className={`px-3 py-2 align-top ${c.num ? "text-right font-mono" : ""} ${c.k === "payment_status" ? (r.payment_status === "Paid" ? "text-[#2D5A27] font-semibold" : "text-[#B45309] font-semibold") : ""}`}>
                      {cell(c, r[c.k]) || "—"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
            {data?.rows.length > 0 && (
              <tfoot className="sticky bottom-0 bg-[#EEF6EC] font-semibold" data-testid="wrc-totals">
                <tr>{shown.map(c => <td key={c.k} className={`px-3 py-2 ${c.num ? "text-right font-mono" : ""}`}>{totalCell(c)}</td>)}</tr>
              </tfoot>
            )}
          </table>
        </div>
      </div>
    </div>
  );
}
