import React, { useEffect, useMemo, useState } from "react";
import { StaffDuesDialog } from "./StaffDuesDialog";
import { toast } from "sonner";
import { FileCsv, FilePdf } from "@phosphor-icons/react";
import { api, formatApiError } from "../../../lib/api";
import { SortableTable } from "./SortableTable";
import { plainPdf } from "./pdf";
import { toParams, inr, num, saveBlob } from "./iaUtils";

const GROUPS = [["bill_field_staff", "Field staff on bill"], ["bill_creator", "Bill created by"],
  ["resp_field_staff", "Responsible field staff"], ["resp_office_staff", "Responsible office staff"]];
const FILTERS = [["field_staff_id", "bill_field_staff", "All field staff on bill"], ["created_by_id", "bill_creator", "All bill creators"],
  ["resp_field_id", "resp_field_staff", "All responsible field staff"], ["resp_office_id", "resp_office_staff", "All responsible office staff"]];
const due = (r) => <span className={r.due > 0 ? "text-[#B42828] font-semibold" : ""}>{inr(r.due)}</span>;
const money = (k, label) => ({ key: k, label, align: "right", render: (r) => (k === "due" ? due(r) : inr(r[k])), text: (r) => inr(r[k]) });

const custCols = [
  { key: "customer_code", label: "Code" }, { key: "customer_name", label: "Customer" }, { key: "phone", label: "Phone" },
  { key: "resp_office_staff", label: "Resp. office staff" }, { key: "resp_field_staff", label: "Resp. field staff" },
  { key: "bill_creators", label: "Bill created by" }, { key: "bill_field_staff", label: "Field staff on bill" },
  { key: "invoices", label: "Invoices", align: "right" }, money("billed", "Billed ₹"), money("collected", "Collected ₹"), money("due", "Due ₹"),
];
const staffCols = [
  { key: "staff", label: "Staff" }, { key: "role", label: "Role" }, { key: "customers", label: "Customers", align: "right" },
  { key: "invoices", label: "Invoices", align: "right" }, money("billed", "Billed ₹"), money("collected", "Collected ₹"), money("due", "Due ₹"),
  { key: "collection_pct", label: "Collected %", align: "right", render: (r) => `${r.collection_pct}%`, text: (r) => `${r.collection_pct}%` },
];
const sel = "h-9 px-2 rounded-md border border-[#E5E2D9] bg-white text-xs";

export function StaffBillingTab({ f }) {
  const [x, setX] = useState({ group_by: "bill_field_staff", due_only: false, min_due: "" });
  const [d, setD] = useState(null);
  const [duesFor, setDuesFor] = useState(null);
  const sCols = useMemo(() => staffCols.map(c => c.key !== "due" ? c : {
    ...c, render: (r) => r.due > 0 ? (
      <button onClick={(e) => { e.stopPropagation(); setDuesFor(r); }} data-testid={`sb-staff-due-${r.staff_key}`}
              className="text-[#B42828] font-semibold underline decoration-dotted hover:decoration-solid" title="Open collection list">
        {inr(r.due)}
      </button>) : inr(r.due),
  }), []);
  const params = { ...toParams(f), ...Object.fromEntries(Object.entries(x).filter(([, v]) => v !== "" && v !== false)) };
  useEffect(() => {
    api.get("/finance/invoice-analytics/staff-billing", { params, timeout: 60000 }).then(r => setD(r.data)).catch(e => toast.error(formatApiError(e)));
  }, [JSON.stringify(params)]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k) => (e) => setX(p => ({ ...p, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const csv = async (kind) => {
    try {
      const r = await api.get(`/finance/invoice-analytics/staff-billing/${kind}.csv`, { params, responseType: "blob", timeout: 60000 });
      saveBlob(r.data, `staff-billing_${kind}_${x.group_by}_${f.from}_to_${f.to}.csv`);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  const gLabel = GROUPS.find(g => g[0] === x.group_by)[1];
  const pdf = (kind) => plainPdf(kind === "staff"
    ? { title: `Staff-wise billing - ${gLabel}`, columns: staffCols, rows: d.staff, foot: { staff: "TOTAL", ...d.totals }, f }
    : { title: "Staff billing - Customer dues", columns: custCols, rows: d.customers, foot: { customer_code: "TOTAL", ...d.totals }, f });
  const btn = "h-9 px-3 rounded-md border border-[#E5E2D9] bg-white text-xs inline-flex items-center gap-1 hover:border-[#1A1A1A]";
  return (
    <div className="space-y-4" data-testid="ia-staff-billing">
      {duesFor && <StaffDuesDialog staffRow={duesFor} params={params} f={f} onClose={() => setDuesFor(null)}/>}
      <div className="bg-white border border-[#E5E2D9] rounded-md p-3 flex flex-wrap gap-2 items-center">
        <select value={x.group_by} onChange={set("group_by")} className={sel} data-testid="sb-group-by">
          {GROUPS.map(([k, l]) => <option key={k} value={k}>Group by: {l}</option>)}</select>
        {FILTERS.map(([k, opt, all]) => (
          <select key={k} value={x[k] || ""} onChange={set(k)} className={sel} data-testid={`sb-filter-${k}`}>
            <option value="">{all}</option>{(d?.options?.[opt] || []).map(o => <option key={o.id} value={o.id}>{o.name}</option>)}</select>))}
        <label className="text-xs flex items-center gap-1">Due ≥ ₹<input type="number" min="0" value={x.min_due} onChange={set("min_due")} className={`${sel} w-24`} data-testid="sb-min-due" /></label>
        <label className="text-xs flex items-center gap-1"><input type="checkbox" checked={x.due_only} onChange={set("due_only")} data-testid="sb-due-only" /> Only customers with dues</label>
        <button className="text-xs underline text-[#D23247]" onClick={() => setX({ group_by: x.group_by, due_only: false, min_due: "" })} data-testid="sb-reset">Reset</button>
      </div>
      {!d ? <div className="py-10 text-center text-sm text-[#8A8780]">Loading…</div> : (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-2" data-testid="sb-totals">
            {[["Customers", num(d.totals.customers)], ["Invoices", num(d.totals.invoices)], ["Billed", inr(d.totals.billed)],
              ["Collected", inr(d.totals.collected)], ["Due", inr(d.totals.due)]].map(([l, v]) => (
              <div key={l} data-testid={`sb-total-${l.toLowerCase()}`}
                   onClick={l === "Due" && d.totals.due > 0 ? () => setDuesFor({ staff: "All staff", staff_key: "__all__" }) : undefined}
                   className={`bg-white border border-[#E5E2D9] rounded-md px-3 py-2 ${l === "Due" && d.totals.due > 0 ? "cursor-pointer hover:border-[#B42828]" : ""}`}>
                <div className="text-[9px] uppercase tracking-[0.2em] text-[#8A8780]">{l}</div><div className="font-heading text-lg font-semibold">{v}</div></div>))}
          </div>
          <Block title={`Billed vs collected · ${gLabel}`} note="Collected = paid amount on bills dated in the selected range (Invoice Analytics invoice-date rule, drafts excluded)."
                 onCsv={() => csv("staff")} onPdf={() => pdf("staff")} btn={btn} id="staff">
            <SortableTable testid="sb-staff-table" columns={sCols} rows={d.staff} rowKey={r => r.staff_key || r.staff} footer={{ staff: "TOTAL", staff_key: "__all__", ...d.totals }}
                           initialSort={{ key: "billed", dir: "desc" }} />
          </Block>
          <Block title="Customer list · dues" onCsv={() => csv("customers")} onPdf={() => pdf("customers")} btn={btn} id="customers">
            <SortableTable testid="sb-customer-table" columns={custCols} rows={d.customers} rowKey={r => r.customer_id}
                           footer={{ customer_code: "TOTAL", ...d.totals }} initialSort={{ key: "due", dir: "desc" }} />
          </Block>
        </>
      )}
    </div>
  );
}

function Block({ title, note, onCsv, onPdf, btn, id, children }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 flex-wrap">
        <div className="font-heading text-base font-semibold">{title}</div>
        <div className="ml-auto flex gap-2">
          <button className={btn} onClick={onCsv} data-testid={`sb-${id}-csv`}><FileCsv size={13} />CSV</button>
          <button className={btn} onClick={onPdf} data-testid={`sb-${id}-pdf`}><FilePdf size={13} />PDF</button>
        </div>
      </div>
      {note && <p className="text-[11px] text-[#8A8780]">{note}</p>}
      <div className="overflow-x-auto max-w-full">{children}</div>
    </div>
  );
}
