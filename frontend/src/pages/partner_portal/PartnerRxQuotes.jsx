/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { toast } from "sonner";
import { Plus, Trash, House, Package, Tag, Truck, CheckCircle, Gear, ChartBar, Coins, Lightning, FileText, Storefront, Cube, ArrowSquareOut, Receipt } from "@phosphor-icons/react";
import { PartnerShell, Stat, Panel, QuickAction, Money } from "../../components/partner/PartnerShell";
import { useCareDash } from "./PartnerCare";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

function QuoteEditor({ rx, onDone }) {
  const [items, setItems] = useState((rx.quote?.items || rx.items || []).map((i) => ({ name: i.name, qty: i.qty || 1, unit_price: i.unit_price || 0, state: i.state || "ok", original: i.original || i.name })));
  const [fee, setFee] = useState(rx.quote?.delivery_fee || 0);
  const [note, setNote] = useState("");
  const set = (n, k, v) => setItems((l) => l.map((x, j) => (j === n ? { ...x, [k]: v } : x)));
  const total = items.filter((i) => i.state !== "unavailable").reduce((a, i) => a + i.qty * i.unit_price, 0) + +fee;
  const send = async () => {
    try { await partnerApi.post(`/service-partners/me/care/prescriptions/${rx.id}/quote`, { items, delivery_fee: +fee, note: note || null }); toast.success("Quote sent to the patient"); onDone(); }
    catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  return (
    <div className="space-y-2 mt-3" data-testid={`quote-editor-${rx.id}`}>
      {items.map((i, n) => (
        <div key={n} className={`grid grid-cols-12 gap-1 text-xs ${i.state === "substituted" ? "bg-amber-50" : ""}`}>
          <input value={i.name} onChange={(e) => set(n, "name", e.target.value)} className="col-span-4 p-1.5 border rounded" data-testid={`q-name-${n}`} />
          <input type="number" value={i.qty} onChange={(e) => set(n, "qty", +e.target.value)} className="col-span-2 p-1.5 border rounded" data-testid={`q-qty-${n}`} />
          <input type="number" value={i.unit_price} onChange={(e) => set(n, "unit_price", +e.target.value)} placeholder="₹/unit" className="col-span-2 p-1.5 border rounded" data-testid={`q-price-${n}`} />
          <select value={i.state} onChange={(e) => set(n, "state", e.target.value)} className="col-span-3 p-1.5 border rounded" data-testid={`q-state-${n}`}>
            <option value="ok">Available</option><option value="substituted">Substitute</option><option value="unavailable">Unavailable</option>
          </select>
          <button onClick={() => setItems((l) => l.filter((_, j) => j !== n))} className="col-span-1 text-[#999]" data-testid={`q-del-${n}`}><Trash size={14} /></button>
        </div>
      ))}
      <button onClick={() => setItems([...items, { name: "", qty: 1, unit_price: 0, state: "ok" }])} className="text-xs text-[#DC2626] inline-flex items-center gap-1" data-testid="q-add"><Plus size={12} /> Add item</button>
      <div className="flex gap-2 items-center text-xs">
        <label>Delivery fee ₹ <input type="number" value={fee} onChange={(e) => setFee(e.target.value)} className="w-20 p-1.5 border rounded" data-testid="q-fee" /></label>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note to patient" className="flex-1 p-1.5 border rounded" data-testid="q-note" />
      </div>
      <button onClick={send} className="w-full py-2.5 rounded-full bg-[#DC2626] text-white text-sm font-medium" data-testid={`q-send-${rx.id}`}>Send quote · ₹{total.toFixed(2)}</button>
    </div>
  );
}


export const SalesChart = ({ data, testid }) => (
  <div className="h-56" data-testid={testid}>
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={(data || []).map((x) => ({ ...x, d: x.date.slice(8) + " " + new Date(x.date).toLocaleString("en", { month: "short" }) }))}>
        <CartesianGrid stroke="#F3F4F6" vertical={false} /><XAxis dataKey="d" fontSize={11} /><YAxis fontSize={11} width={40} allowDecimals={false} /><Tooltip />
        <Line type="linear" dataKey="value" stroke="#E11D2A" strokeWidth={2.5} dot={{ r: 4, fill: "#E11D2A" }} />
      </LineChart>
    </ResponsiveContainer>
  </div>
);

const TABS = [["new", "New", ["submitted", "reviewing"]], ["quoted", "Quotation Sent", ["quoted"]], ["ordered", "Ordered", ["ordered"]], ["all", "All", null]];

/** /service-partner/rx-quotes — pharmacy partner dashboard: prescription orders → edit & quote. */
export default function PartnerRxQuotes() {
  const nav = useNavigate();
  const [d] = useCareDash();
  const [rows, setRows] = useState(null);
  const [tab, setTab] = useState("new");
  const [sel, setSel] = useState(null);
  const [edit, setEdit] = useState(false);
  const load = () => partnerApi.get("/service-partners/me/care/prescriptions").then((r) => setRows(r.data.prescriptions)).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { load(); }, []);
  const list = (rows || []).filter((r) => { const t = TABS.find((x) => x[0] === tab)[2]; return !t || t.includes(r.status); });
  const cur = (rows || []).find((r) => r.id === sel) || list[0];
  const st = d?.stats || {};
  const navItems = [{ to: "/service-partner/rx-quotes", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/orders", label: "Order Management", icon: Package, noActive: true },
    { to: "/service-partner/listings", label: "Inventory", icon: Cube, noActive: true }, { to: "/service-partner/dashboard", label: "Settings", icon: Gear, noActive: true }];
  const count = (t) => (rows || []).filter((r) => !t[2] || t[2].includes(r.status)).length;
  return (
    <PartnerShell sub="Pharmacy Partner Portal" nav={navItems} title={d?.partner?.name || "Pharmacy"} subtitle={`Pharmacy Partner${d?.partner?.address ? ` • ${d.partner.address}` : ""}`} testid="partner-rx-quotes">
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 mb-5">
        <Stat icon={Package} label="New Orders" value={st.new} tone="red" testid="pstat-new" onClick={() => setTab("new")} />
        <Stat icon={Tag} label="Pending Quotations" value={st.quoted} tone="blue" testid="pstat-quoted" onClick={() => setTab("quoted")} />
        <Stat icon={Storefront} label="Accepted Orders" value={st.accepted} tone="amber" testid="pstat-accepted" />
        <Stat icon={Gear} label="Preparing Orders" value={st.preparing} tone="violet" testid="pstat-preparing" />
        <Stat icon={Truck} label="Out for Delivery" value={st.out_for_delivery} tone="green" testid="pstat-delivery" />
        <Stat icon={CheckCircle} label="Completed Orders" value={st.completed} tone="pink" testid="pstat-completed" />
      </div>
      <div className="grid xl:grid-cols-[1fr_400px] gap-4 mb-4">
        <Panel title="Orders" icon={Package} testid="rx-orders-panel">
          <div className="flex gap-1 border-b mb-2 overflow-x-auto">
            {TABS.map((t) => <button key={t[0]} onClick={() => setTab(t[0])} className={`px-4 py-2.5 text-sm whitespace-nowrap border-b-2 ${tab === t[0] ? "border-[#E11D2A] text-[#E11D2A] font-semibold" : "border-transparent"}`} data-testid={`rx-tab-${t[0]}`}>{t[1]} ({count(t)})</button>)}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-[#374151]"><tr><th className="p-2">Order ID</th><th>Patient Name</th><th>Prescription</th><th>Order Type</th><th>Value</th><th>Requested On</th><th className="text-right pr-2">Action</th></tr></thead>
              <tbody>
                {list.map((rx) => (
                  <tr key={rx.id} className={`border-t cursor-pointer ${cur?.id === rx.id ? "bg-[#FFF7F7]" : ""}`} onClick={() => { setSel(rx.id); setEdit(false); }} data-testid={`rxq-${rx.id}`}>
                    <td className="p-2 font-semibold">{rx.rx_no}</td><td>{rx.patient_name}</td>
                    <td><span className="text-[#E11D2A] inline-flex items-center gap-1"><FileText size={14} /> {rx.files?.length ? `${rx.files.length} file(s)` : rx.erx_id ? "e-Rx" : "View"}</span></td>
                    <td>{rx.fulfilment === "pickup" ? <span className="px-2 py-0.5 rounded-md bg-[#EFF6FF] text-[#2563EB] text-xs">Store Pickup</span> : <span className="px-2 py-0.5 rounded-md bg-[#FFF1F2] text-[#E11D2A] text-xs">Home Delivery</span>}</td>
                    <td>{rx.quote ? `₹${rx.quote.total}` : "—"}</td><td className="text-xs">{new Date(rx.updated_at || rx.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
                    <td className="text-right pr-2">{["submitted", "reviewing", "quoted"].includes(rx.status) ? <button onClick={(e) => { e.stopPropagation(); setSel(rx.id); setEdit(true); }} className="px-3 py-1 rounded-lg border border-[#E11D2A] text-[#E11D2A] text-xs font-semibold" data-testid={`rxq-edit-${rx.id}`}>{rx.quote ? "Edit quote" : "Quote"}</button> : <span className="text-xs capitalize">{rx.order_no || rx.status}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows && list.length === 0 && <div className="text-sm text-[#9CA3AF] py-6 text-center" data-testid="rxq-empty">No prescription orders here.</div>}
          </div>
        </Panel>
        <Panel title="Order Snapshot" icon={Receipt} extra={cur && <span className="px-2 py-1 rounded-lg border text-xs">{cur.rx_no}</span>} testid="rx-snapshot">
          {!cur ? <div className="text-sm text-[#9CA3AF]">Select an order.</div> : <>
            <div className="flex items-center justify-between"><div><div className="font-semibold">{cur.patient_name}</div><div className="text-xs text-[#6B7280]">Dr. {String(cur.doctor_name || "—").replace(/^Dr\.?\s*/, "")}</div></div>
              <span className="px-2.5 py-1 rounded-lg bg-[#F0FDF4] text-[#16A34A] text-xs font-semibold capitalize">{cur.status === "submitted" ? "New Request" : cur.status}</span></div>
            <div className="text-sm mt-3 space-y-2">
              <div className="flex justify-between"><span>Delivery Type</span><b>{cur.fulfilment === "pickup" ? "Store Pickup" : "Home Delivery"}</b></div>
              {cur.fulfilment !== "pickup" && <div className="text-xs text-[#6B7280]">{cur.delivery_address}</div>}
              <div className="flex justify-between"><span>Items</span><b>{(cur.quote?.items || cur.items || []).length} medicines</b></div>
              {(cur.items || []).length > 0 && <div className="text-xs">{cur.items.map((i) => `${i.name} × ${i.qty || 1}`).join(", ")}</div>}
              {cur.quote && <div className="flex justify-between"><span>Quoted value</span><b>₹{cur.quote.total}</b></div>}
            </div>
            {edit ? <QuoteEditor rx={cur} onDone={() => { setEdit(false); load(); }} />
              : ["submitted", "reviewing", "quoted"].includes(cur.status) && <button onClick={() => setEdit(true)} className="mt-4 w-full h-12 rounded-xl bg-[#E11D2A] text-white font-semibold" data-testid="rx-create-quote">{cur.quote ? "Edit Quotation" : "Create Quotation"} →</button>}
          </>}
        </Panel>
      </div>
      <div className="grid lg:grid-cols-3 gap-4">
        <Panel title="Sales Overview (Last 7 Days)" icon={ChartBar}><SalesChart data={d?.sales_trend} testid="pharmacy-sales-chart" /></Panel>
        <Panel title="Earnings (This Month)" icon={Coins}><Money e={d?.earnings} testid="pharmacy-earnings" /></Panel>
        <Panel title="Quick Actions" icon={Lightning}>
          <div className="grid grid-cols-2 gap-2">
            <QuickAction icon={Plus} label="Add Medicine" to="/service-partner/listings" testid="pqa-add" />
            <QuickAction icon={Cube} label="Update Stock" to="/service-partner/listings" testid="pqa-stock" />
            <QuickAction icon={Package} label="Order Management" onClick={() => nav("/service-partner/orders")} testid="pqa-orders" />
            <QuickAction icon={ArrowSquareOut} label="View Settlements" to="/service-partner/dashboard" testid="pqa-settle" />
          </div>
        </Panel>
      </div>
    </PartnerShell>
  );
}
