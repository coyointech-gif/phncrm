import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Pill, Plus, Warning, DownloadSimple, MagnifyingGlass, X } from "@phosphor-icons/react";
import { AutoShell, Panel, Stat } from "../../components/partner/PartnerShell";
import { partnerApi } from "../../lib/partnerApi";
import { formatApiError } from "../../lib/api";
import { Btn, Field, StatusBadge, Countdown, inputCls, label, downloadFile, RefPicker } from "../../components/mdb/MdbKit";

const fetcher = (cat) => partnerApi.get(`/service-partners/me/mdb/c/${cat}`);
const BLANK = { batch: "", mfg_date: "", exp_date: "", qty: "", purchase_rate: "", selling_rate: "", mrp: "", location: "", supplier: "", invoice_ref: "", reorder_level: "", list_for_sale: true };

export function MasterSearch({ cat, onPick, testid, placeholder }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState([]);
  useEffect(() => {
    if (q.length < 2) { setRes([]); return; }
    const t = setTimeout(() => partnerApi.get(`/service-partners/me/mdb/c/${cat}`, { params: { q } }).then((r) => setRes(r.data)), 250);
    return () => clearTimeout(t);
  }, [q, cat]);
  return (
    <div className="relative" data-testid={testid}>
      <MagnifyingGlass size={15} className="absolute left-3 top-3 text-[#9CA3AF]" />
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={placeholder} className={`${inputCls} h-10 pl-9`} data-testid={`${testid}-input`} />
      {res.length > 0 && (
        <div className="absolute z-40 mt-1 w-full bg-white border border-[#E5E7EB] rounded-xl shadow-xl max-h-72 overflow-auto">
          {res.map((m) => (
            <button type="button" key={m.id} onClick={() => { onPick(m); setQ(""); setRes([]); }} className="w-full text-left px-3 py-2 hover:bg-[#FEF2F2] border-b border-[#F3F4F6]" data-testid={`${testid}-opt-${m.code}`}>
              <div className="text-[13.5px] font-semibold text-[#111827]">{m.name} {m.strength || m.model || ""} {m.status === "pending" && <StatusBadge s="pending" text="Awaiting approval" />}</div>
              <div className="text-[11.5px] text-[#6B7280]">{[m.manufacturer || m.brand, m.form && label(m.form), m.pack, m.schedule && `Sch ${m.schedule}`, m.barcode].filter(Boolean).join(" · ")}</div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function SuggestDialog({ cat, fields, onClose }) {
  const [f, setF] = useState({});
  const send = async () => {
    try { await partnerApi.post(`/service-partners/me/mdb/c/${cat}/suggest`, f); toast.success("Sent to Rescigo for approval"); onClose(); } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/30 grid place-items-center p-4" data-testid="suggest-dialog">
      <div className="bg-white rounded-2xl p-5 w-full max-w-lg space-y-3">
        <div className="flex items-center"><h3 className="font-bold text-[#111827] flex-1">Can't find it? Submit for approval</h3><button type="button" onClick={onClose} aria-label="Close" data-testid="suggest-close"><X size={18} /></button></div>
        <p className="text-[12px] text-[#6B7280]">Rescigo checks every new entry before it joins the master, so nobody creates duplicates.</p>
        <div className="grid grid-cols-2 gap-2">
          {fields.map(([k, l, type, opts]) => (
            <Field key={k} label={l}>{type === "ref" || type === "ref1" ? <RefPicker cat={opts} multi={type === "ref"} value={f[k]} onChange={(x) => setF({ ...f, [k]: x })} fetcher={fetcher} testid={`suggest-${k}`} />
              : type === "select" ? <select value={f[k] || ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={inputCls} data-testid={`suggest-${k}`}><option value="">—</option>{opts.map((o) => <option key={o} value={o}>{label(o)}</option>)}</select>
              : <input value={f[k] || ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={inputCls} data-testid={`suggest-${k}`} />}</Field>
          ))}
        </div>
        <div className="flex justify-end"><Btn onClick={send} data-testid="suggest-send">Submit</Btn></div>
      </div>
    </div>
  );
}

const MED_FIELDS = [["name", "Brand name"], ["generic_ids", "Generic(s)", "ref", "generics"], ["manufacturer", "Manufacturer"], ["form", "Form", "select", ["tablet", "capsule", "syrup", "suspension", "injection", "drops", "ointment", "cream", "gel", "inhaler", "powder", "sachet", "other"]],
  ["strength", "Strength"], ["pack", "Pack size"], ["schedule", "Schedule", "select", ["H", "H1", "X", "G", "NRx", "OTC", "none"]], ["barcode", "Barcode"]];

export default function PartnerStock() {
  const [rows, setRows] = useState([]);
  const [rep, setRep] = useState(null);
  const [med, setMed] = useState(null);
  const [f, setF] = useState(BLANK);
  const [suggest, setSuggest] = useState(false);
  const [filter, setFilter] = useState("");
  const load = () => {
    partnerApi.get("/service-partners/me/mdb/stock", { params: { status: filter || undefined } }).then((r) => setRows(r.data)).catch((e) => toast.error(formatApiError(e)));
    partnerApi.get("/service-partners/me/mdb/stock/report").then((r) => setRep(r.data)).catch(() => {});
  };
  useEffect(() => { load(); }, [filter]); // eslint-disable-line react-hooks/exhaustive-deps
  const add = async () => {
    const num = (x) => (x === "" ? null : Number(x));
    try {
      await partnerApi.post("/service-partners/me/mdb/stock", { ...f, medicine_id: med.id, qty: num(f.qty) ?? 0, purchase_rate: num(f.purchase_rate), selling_rate: num(f.selling_rate), mrp: num(f.mrp), reorder_level: num(f.reorder_level), mfg_date: f.mfg_date || null });
      toast.success("Batch added"); setMed(null); setF(BLANK); load();
    } catch (e) { toast.error(formatApiError(e)); }
  };
  const dispense = async (b) => {
    const n = parseInt(window.prompt(`Dispense how many from batch ${b.batch}?`) || "", 10);
    if (!n) return;
    try { await partnerApi.post(`/service-partners/me/mdb/stock/${b.id}/dispense`, { qty: n }); toast.success("Dispensed"); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const quar = async (b, action) => {
    const reason = action === "quarantine" ? window.prompt("Why quarantine this batch?") : "Released after check";
    if (!reason) return;
    try { await partnerApi.post(`/service-partners/me/mdb/stock/${b.id}/quarantine`, { action, reason }); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const inp = (k, l, type = "text", req) => <Field label={l} required={req}><input type={type} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={inputCls} data-testid={`stock-${k}`} /></Field>;
  const s = rep?.summary || {};
  return (
    <AutoShell title="Medicine stock" subtitle="Search the Rescigo medicine master, then add your own batch details" testid="partner-stock">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-5">
        <Stat icon={Pill} label="Batches" value={s.batches} tone="blue" testid="stock-stat-batches" />
        <Stat icon={Pill} label="Saleable units" value={s.saleable_units} tone="green" testid="stock-stat-units" />
        <Stat icon={Warning} label="Near expiry (90d)" value={s.near_expiry} tone="amber" testid="stock-stat-near" onClick={() => setFilter("")} />
        <Stat icon={Warning} label="Blocked batches" value={rep?.blocked?.length} tone="red" testid="stock-stat-blocked" />
      </div>
      <Panel title="Add a batch" icon={Plus} extra={<Btn tone="ghost" onClick={() => setSuggest(true)} data-testid="stock-suggest">Medicine not listed?</Btn>}>
        {!med ? <MasterSearch cat="medicines" onPick={(m) => m.status === "active" ? setMed(m) : toast.error("This medicine is waiting for approval")} testid="stock-med-search" placeholder="Search by brand, generic name or barcode" /> : (
          <div>
            <div className="rounded-xl bg-[#F8FAFC] p-3 mb-3 flex items-start gap-3" data-testid="stock-picked">
              <div className="flex-1 text-[13px]"><div className="font-bold text-[#111827]">{med.name} {med.strength}</div>
                <div className="text-[#6B7280]">{[med.manufacturer, label(med.form), med.pack, med.schedule && `Schedule ${med.schedule}`, med.rx_required && "Prescription required", med.cold_chain && "Cold chain"].filter(Boolean).join(" · ")}</div>
                <div className="text-[11px] text-[#9CA3AF]">Master details are read-only{med.mrp ? ` · reference MRP ₹${med.mrp}` : ""}</div></div>
              <button type="button" onClick={() => setMed(null)} aria-label="Change medicine" data-testid="stock-unpick"><X size={16} /></button>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {inp("batch", "Batch no.", "text", true)}{inp("mfg_date", "Mfg date", "date")}{inp("exp_date", "Expiry date", "date", true)}{inp("qty", "Quantity", "number", true)}
              {inp("purchase_rate", "Purchase rate ₹", "number")}{inp("selling_rate", "Selling rate ₹", "number", true)}{inp("mrp", "MRP ₹", "number", true)}{inp("reorder_level", "Reorder level", "number")}
              {inp("location", "Storage location")}{inp("supplier", "Supplier")}{inp("invoice_ref", "Invoice ref")}
              <label className="flex items-center gap-2 text-[13px] self-end pb-2"><input type="checkbox" checked={f.list_for_sale} onChange={(e) => setF({ ...f, list_for_sale: e.target.checked })} data-testid="stock-list-for-sale" />List in my shop</label>
            </div>
            <Btn className="mt-3" onClick={add} disabled={!f.batch || !f.exp_date || f.selling_rate === "" || f.mrp === ""} data-testid="stock-add">Add batch</Btn>
          </div>
        )}
      </Panel>
      <Panel title="Batch stock" icon={Pill} className="mt-5" extra={<div className="flex gap-2">
        <select value={filter} onChange={(e) => setFilter(e.target.value)} className={`${inputCls} w-36`} data-testid="stock-filter"><option value="">All batches</option>{["active", "quarantine", "expired", "recalled"].map((x) => <option key={x} value={x}>{label(x)}</option>)}</select>
        <Btn tone="ghost" onClick={() => downloadFile(partnerApi, "/service-partners/me/mdb/stock/report?fmt=csv", "batch-stock.csv")} data-testid="stock-export"><DownloadSimple size={14} />CSV</Btn></div>}>
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="text-[11px] uppercase text-[#6B7280]"><tr>{["Medicine", "Batch", "Expiry", "Qty", "MRP / Sell", "Location", "Status", ""].map((h) => <th key={h} className="text-left py-2 pr-3">{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((b) => (
                <tr key={b.id} className="border-t border-[#F3F4F6]" data-testid={`stock-row-${b.batch}`}>
                  <td className="py-2 pr-3 font-semibold">{b.medicine_name} <span className="text-[#6B7280] font-normal">{b.strength}</span></td>
                  <td className="pr-3 font-mono text-[12px]">{b.batch}</td><td className="pr-3">{b.exp_date}<br /><Countdown date={b.exp_date} testid={`stock-days-${b.batch}`} /></td>
                  <td className="pr-3">{b.qty}{b.low && <span className="ml-1 text-[11px] text-[#C2410C]">low</span>}</td><td className="pr-3">₹{b.mrp} / ₹{b.selling_rate}</td><td className="pr-3">{b.location || "—"}</td>
                  <td className="pr-3"><StatusBadge s={b.days_left < 0 && b.status === "active" ? "expired" : b.status} testid={`stock-status-${b.batch}`} /></td>
                  <td className="whitespace-nowrap">
                    {b.saleable && <Btn tone="ghost" className="h-7 mr-1" onClick={() => dispense(b)} data-testid={`stock-dispense-${b.batch}`}>Dispense</Btn>}
                    {b.status === "active" && <Btn tone="danger" className="h-7" onClick={() => quar(b, "quarantine")} data-testid={`stock-quarantine-${b.batch}`}>Quarantine</Btn>}
                    {b.status === "quarantine" && <Btn tone="ghost" className="h-7" onClick={() => quar(b, "release")} data-testid={`stock-release-${b.batch}`}>Release</Btn>}
                  </td>
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={8} className="py-6 text-center text-[#6B7280]">No batches yet.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="text-[11.5px] text-[#6B7280] mt-2">Expired and recalled batches are blocked from sale everywhere in Rescigo. Alerts arrive 180, 90, 60 and 30 days before expiry.</p>
      </Panel>
      {suggest && <SuggestDialog cat="medicines" fields={MED_FIELDS} onClose={() => setSuggest(false)} />}
    </AutoShell>
  );
}
