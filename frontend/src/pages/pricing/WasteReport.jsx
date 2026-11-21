import React, { useEffect, useMemo, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { MultiPick } from "../../components/admin/MultiPick";
import { WasteCustomersDialog } from "./WasteCustomersDialog";
import { toast } from "sonner";
import {
  FilePdf, FileCsv, Receipt, Coin, Leaf, TrendUp,
} from "@phosphor-icons/react";
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid, Legend,
} from "recharts";

const PERIODS = [
  { key: "daily", label: "Today" },
  { key: "weekly", label: "Last 7 days" },
  { key: "monthly", label: "This month" },
  { key: "yearly", label: "This year" },
  { key: "custom", label: "Custom range" },
];

const money = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const kg = (n) => `${Number(n || 0).toFixed(1)} kg`;

const StatCard = ({ icon: Icon, label, value, tone = "neutral" }) => (
  <div className={`border rounded-md p-5 ${
    tone === "positive" ? "bg-[#D4E0D1]/30 border-[#D4E0D1]"
    : tone === "negative" ? "bg-[#F4C7B9]/30 border-[#F4C7B9]"
    : "bg-white border-[#E5E2D9]"
  }`}>
    <div className="flex items-center gap-2 mb-3 text-[10px] uppercase tracking-[0.22em] text-[#5C5A55]">
      <Icon size={14} weight="duotone" />{label}
    </div>
    <div className={`font-heading text-2xl ${tone === "negative" ? "text-[#7A2E18]" : "text-[#1A1A1A]"}`}>{value}</div>
  </div>
);

const EMPTY_FLT = { states: [], districts: [], lsgds: [], zones: [], wards: [], field_staff: [] };

function QtyCell({ v, cls = "", onClick, testid }) {
  const n = Number(v || 0);
  return (
    <td className={`px-5 py-3 text-right font-mono ${cls}`}>
      {n > 0 ? <button onClick={onClick} data-testid={testid} className="underline decoration-dotted underline-offset-4 hover:bg-[#F0F7EE] rounded px-1">{n.toFixed(1)}</button> : n.toFixed(1)}
    </td>
  );
}

const under = (list, parents) => (parents.length ? list.filter(o => parents.includes(o.parent_id)) : list);

function WasteFilterBar({ opts, flt, setFlt, basis, setBasis }) {
  if (!opts) return null;
  return <WasteFilterBarInner opts={opts} flt={flt} setFlt={setFlt} basis={basis} setBasis={setBasis}/>;
}

function WasteFilterBarInner({ opts, flt, setFlt, basis, setBasis }) {
  const set = (k) => (v) => setFlt(f => ({ ...f, [k]: v }));
  const districts = under(opts.districts, flt.states);
  const lsgds = under(opts.lsgds, flt.districts.length ? flt.districts : districts.map(d => d.id).filter(() => flt.states.length));
  const lsgdScope = flt.lsgds.length ? flt.lsgds : (flt.states.length || flt.districts.length ? lsgds.map(l => l.id) : []);
  const wards = under(opts.wards, lsgdScope);
  const zones = under(opts.zones, lsgdScope);
  const any = Object.values(flt).some(v => v.length);
  const allowed = { districts, lsgds, wards, zones };
  const stale = Object.entries(allowed).some(([k, list]) => flt[k].some(id => !list.find(o => o.id === id)));
  useEffect(() => {
    if (!stale) return;
    setFlt(f => {
      const n = { ...f };
      Object.entries(allowed).forEach(([k, list]) => { n[k] = f[k].filter(id => list.find(o => o.id === id)); });
      return n;
    });
  }, [stale]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="flex flex-wrap items-center gap-2 mt-3 pt-3 border-t border-[#F0ECE3]" data-testid="wr-filters">
      <div className="inline-flex rounded-md border border-[#E5E2D9] overflow-hidden text-xs mr-1">
        {[["invoice", "Invoice date"], ["service", "Service date"]].map(([k, l]) => (
          <button key={k} onClick={() => setBasis(k)} data-testid={`wr-basis-${k}`}
                  className={`h-9 px-3 ${basis === k ? "bg-[#2D5A27] text-white" : "bg-white text-[#5C5A55]"}`}>{l}</button>
        ))}
      </div>
      <MultiPick label="State" options={opts.states} value={flt.states} onChange={set("states")} testid="wr-f-states"/>
      <MultiPick label="District" options={districts} value={flt.districts} onChange={set("districts")} testid="wr-f-districts"/>
      <MultiPick label="LSGD" options={lsgds} value={flt.lsgds} onChange={set("lsgds")} testid="wr-f-lsgds"/>
      <MultiPick label="Health zone" options={zones} value={flt.zones} onChange={set("zones")} testid="wr-f-zones"/>
      <MultiPick label="Ward" options={wards} value={flt.wards} onChange={set("wards")} testid="wr-f-wards"/>
      <MultiPick label="Field staff on bill" options={opts.field_staff} value={flt.field_staff} onChange={set("field_staff")} testid="wr-f-staff"/>
      {any && <button onClick={() => setFlt(EMPTY_FLT)} data-testid="wr-f-clear" className="h-9 px-3 text-xs text-[#7A2E18] hover:underline">Clear filters</button>}
    </div>
  );
}

export default function WasteReport() {
  const [period, setPeriod] = useState("monthly");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [direction, setDirection] = useState("all"); // all | incoming | outgoing
  const [basis, setBasis] = useState("invoice");
  const [opts, setOpts] = useState(null);
  const [flt, setFlt] = useState(EMPTY_FLT);
  const [drill, setDrill] = useState(null);
  useEffect(() => { api.get("/waste-types/report/filter-options").then(r => setOpts(r.data)).catch(() => {}); }, []);

  const params = useMemo(() => {
    const p = { period, date_basis: basis };
    if (period === "custom" && fromDate && toDate) {
      p.from_ = fromDate;
      p.to = toDate;
    }
    Object.entries(flt).forEach(([k, v]) => { if (v.length) p[k] = v.join(","); });
    return p;
  }, [period, fromDate, toDate, basis, flt]);

  const load = async () => {
    setBusy(true);
    try {
      const r = await api.get("/waste-types/report", { params });
      setData(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };

  useEffect(() => { load(); /* eslint-disable-next-line */ }, [JSON.stringify(params)]);

  const downloadReport = async (fmt) => {
    try {
      const r = await api.get(`/waste-types/report.${fmt}`, {
        params, responseType: "blob",
      });
      const url = URL.createObjectURL(new Blob([r.data], {
        type: fmt === "pdf" ? "application/pdf" : "text/csv",
      }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `waste_report_${period}_${(data?.from || "").slice(0, 10)}.${fmt}`;
      document.body.appendChild(a); a.click(); a.remove();
      URL.revokeObjectURL(url);
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const filteredRows = useMemo(() => {
    if (!data?.rows) return [];
    if (direction === "charge") return data.rows.filter((r) => (r.charge_kg ?? 0) > 0);
    if (direction === "pay") return data.rows.filter((r) => (r.pay_kg ?? 0) > 0);
    return data.rows.filter((r) => (r.billed_kg ?? r.incoming_kg ?? 0) > 0);
  }, [data, direction]);

  const chartData = useMemo(
    () => filteredRows.slice(0, 12).map((r) => ({
      name: r.waste_name.length > 14 ? r.waste_name.slice(0, 13) + "…" : r.waste_name,
      Charges: r.charge_kg ?? 0,
      Payment: r.pay_kg ?? 0,
      Profit: r.profit,
    })),
    [filteredRows],
  );

  const totals = data?.totals || {};

  return (
    <AppShell
      title="Waste Reports"
      subtitle="Service & Pricing · Based on invoices"
      actions={
        <div className="flex items-center gap-2">
          <button data-testid="wr-csv" onClick={() => downloadReport("csv")}
                  className="inline-flex items-center gap-2 h-10 px-4 border border-[#E5E2D9] hover:bg-[#F7F6F2] rounded-md text-sm">
            <FileCsv size={14} /> CSV
          </button>
          <button data-testid="wr-pdf" onClick={() => downloadReport("pdf")}
                  className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm">
            <FilePdf size={14} /> PDF
          </button>
        </div>
      }
    >
      {/* Filters */}
      <div className="bg-white border border-[#E5E2D9] rounded-md p-4 mb-6">
        <div className="flex flex-wrap items-center gap-2">
          {PERIODS.map((p) => (
            <button key={p.key} data-testid={`wr-period-${p.key}`}
                    onClick={() => setPeriod(p.key)}
                    className={`h-9 px-4 rounded-md text-sm border ${
                      period === p.key ? "bg-[#D4E0D1] border-[#2D5A27] text-[#1A3317]" : "border-[#E5E2D9] text-[#5C5A55]"
                    }`}>{p.label}</button>
          ))}
          {period === "custom" && (
            <div className="flex items-center gap-2 ml-2">
              <input type="date" data-testid="wr-from" value={fromDate} onChange={(e) => setFromDate(e.target.value)}
                     className="h-9 px-3 border border-[#E5E2D9] rounded-md text-sm" />
              <span className="text-[#8A8780]">→</span>
              <input type="date" data-testid="wr-to" value={toDate} onChange={(e) => setToDate(e.target.value)}
                     className="h-9 px-3 border border-[#E5E2D9] rounded-md text-sm" />
            </div>
          )}
          <div className="ml-auto flex items-center gap-1 text-xs">
            {[["all", "All"], ["charge", "Charges"], ["pay", "Payment"]].map(([d, label]) => (
              <button key={d} data-testid={`wr-dir-${d}`} onClick={() => setDirection(d)}
                      className={`h-8 px-3 rounded-md border ${
                        direction === d ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "border-[#E5E2D9] text-[#5C5A55]"
                      }`}>{label}</button>
            ))}
          </div>
        </div>
        <WasteFilterBar opts={opts} flt={flt} setFlt={setFlt} basis={basis} setBasis={setBasis}/>
        {data?.from && (
          <div className="text-[11px] text-[#8A8780] mt-3" data-testid="waste-report-basis">
            {(data.from || "").slice(0, 10)} → {(data.to || "").slice(0, 10)} · by {data.date_basis} ·
            {" "}{totals.all_invoices ?? 0} invoices worth {money(totals.invoiced_amount)} in this period.
            Revenue below counts only per-kg waste lines; package fees and covered waste (₹0 lines) are in the invoice total, not here.
          </div>
        )}
      </div>

      {/* Summary cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
        <StatCard icon={Receipt} label="Billed" value={kg(totals.billed_kg ?? totals.incoming_kg)} />
        <StatCard icon={Receipt} label="Invoices with waste" value={`${totals.invoices ?? 0} of ${totals.all_invoices ?? 0}`} />
        <StatCard icon={Coin} label="Revenue" value={money(totals.revenue)} />
        <StatCard icon={TrendUp} label="Profit" value={money(totals.profit)}
                  tone={totals.profit >= 0 ? "positive" : "negative"} />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-6">
        {/* Chart */}
        <div className="md:col-span-2 bg-white border border-[#E5E2D9] rounded-md p-5">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780] mb-4">
            Charges vs Customer Payment (kg) — top 12
          </div>
          {chartData.length === 0 ? (
            <div className="h-60 flex items-center justify-center text-sm text-[#8A8780]">No invoices in this range.</div>
          ) : (
            <ResponsiveContainer width="100%" height={280}>
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#5C5A55" }} />
                <YAxis tick={{ fontSize: 11, fill: "#5C5A55" }} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: "12px" }} />
                <Bar dataKey="Charges" fill="#2D5A27" />
                <Bar dataKey="Payment" fill="#C25D38" />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
        {/* CO2 */}
        <div className="bg-white border border-[#E5E2D9] rounded-md p-5 flex flex-col justify-between">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780] mb-2">Environmental impact</div>
            <div className="flex items-center gap-2 mb-4">
              <Leaf size={20} color="#2D5A27" weight="duotone" />
              <div className="font-heading text-3xl text-[#2D5A27]">{kg(totals.co2_saved_kg)}</div>
            </div>
            <div className="text-xs text-[#5C5A55]">CO₂ emissions avoided based on each waste type's CO₂ factor × billed weight from invoices in this period.</div>
          </div>
          <div className="pt-4 mt-4 border-t border-[#E5E2D9] text-xs text-[#5C5A55]">
            Cost: <span className="font-mono text-[#1A1A1A]">{money(totals.cost)}</span>
          </div>
        </div>
      </div>

      {drill && <WasteCustomersDialog target={drill} params={params} onClose={() => setDrill(null)}/>}
      <div className="text-[11px] text-[#8A8780] mb-2">Click any quantity to see the billed customers behind it.</div>
      {/* Rows table */}
      <div className="bg-white border border-[#E5E2D9] rounded-md overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="wr-table">
            <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <tr>
                <th className="px-5 py-3 text-left">Waste</th>
                <th className="px-5 py-3 text-left">Type · Txn</th>
                <th className="px-5 py-3 text-right">Billed kg</th>
                <th className="px-5 py-3 text-right">Charge kg</th>
                <th className="px-5 py-3 text-right">Pay kg</th>
                <th className="px-5 py-3 text-right">Invoices</th>
                <th className="px-5 py-3 text-right">Revenue</th>
                <th className="px-5 py-3 text-right">Cost</th>
                <th className="px-5 py-3 text-right">Profit</th>
              </tr>
            </thead>
            <tbody>
              {busy && <tr><td colSpan={9} className="px-6 py-10 text-center text-sm text-[#8A8780]">Loading…</td></tr>}
              {!busy && filteredRows.length === 0 && (
                <tr><td colSpan={9} className="px-6 py-10 text-center text-sm text-[#8A8780]">No invoices in this range.</td></tr>
              )}
              {filteredRows.map((r, i) => (
                <tr key={r.waste_type_id} className={i % 2 ? "bg-[#FAFAF7]" : "bg-white"}>
                  <td className="px-5 py-3">
                    <div className="font-medium">{r.waste_name}</div>
                    <div className="text-[11px] text-[#8A8780]">{r.category}{r.subcategory ? ` · ${r.subcategory}` : ""}</div>
                  </td>
                  <td className="px-5 py-3">
                    <span className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">{r.type}</span>
                    <span className={`ml-2 px-2 py-0.5 text-[10px] uppercase rounded ${r.transaction_type === "PAY" ? "bg-[#C25D38]/15 text-[#7A2E18]" : "bg-[#2D5A27]/15 text-[#1A3317]"}`}>
                      {r.transaction_type}
                    </span>
                  </td>
                  <QtyCell v={r.billed_kg} onClick={() => setDrill({ id: r.waste_type_id, txn: "all" })} testid={`wr-qty-all-${r.waste_type_id}`}/>
                  <QtyCell v={r.charge_kg} cls="text-[#2D5A27]" onClick={() => setDrill({ id: r.waste_type_id, txn: "charge" })} testid={`wr-qty-charge-${r.waste_type_id}`}/>
                  <QtyCell v={r.pay_kg} cls="text-[#7A2E18]" onClick={() => setDrill({ id: r.waste_type_id, txn: "pay" })} testid={`wr-qty-pay-${r.waste_type_id}`}/>
                  <td className="px-5 py-3 text-right font-mono">{r.invoice_count ?? 0}</td>
                  <td className="px-5 py-3 text-right font-mono">{money(r.revenue)}</td>
                  <td className="px-5 py-3 text-right font-mono">{money(r.cost)}</td>
                  <td className={`px-5 py-3 text-right font-mono font-semibold ${r.profit >= 0 ? "text-[#2D5A27]" : "text-[#C25D38]"}`}>
                    {money(r.profit)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </AppShell>
  );
}
