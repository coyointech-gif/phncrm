/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, Plus, Trash } from "@phosphor-icons/react";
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

/** /service-partner/rx-quotes — pharmacy: incoming prescription orders → edit & quote. */
export default function PartnerRxQuotes() {
  const [rows, setRows] = useState(null);
  const [open, setOpen] = useState(null);
  const load = () => partnerApi.get("/service-partners/me/care/prescriptions").then((r) => setRows(r.data.prescriptions)).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { load(); }, []);
  return (
    <div className="min-h-screen bg-[#FAF7F5] font-body" data-testid="partner-rx-quotes">
      <div className="max-w-3xl mx-auto px-4 py-5">
        <Link to="/service-partner/dashboard" className="text-sm inline-flex items-center gap-1" data-testid="rxq-back"><ArrowLeft size={14} /> Back</Link>
        <h1 className="text-2xl font-semibold mt-3">Prescription orders</h1>
        <div className="mt-4 space-y-3">
          {(rows || []).map((rx) => (
            <div key={rx.id} className="rounded-2xl bg-white border p-4" data-testid={`rxq-${rx.id}`}>
              <div className="flex justify-between text-sm"><b>{rx.rx_no} · {rx.patient_name}</b><span className="text-xs px-2 py-0.5 rounded-full bg-[#F4F4F5] capitalize">{rx.status}</span></div>
              <div className="text-xs text-[#666]">Dr. {String(rx.doctor_name || "").replace(/^Dr\.?\s*/, "")} · {rx.fulfilment === "pickup" ? "Pickup at store" : `Delivery: ${rx.delivery_address || "—"}`}{rx.files?.length ? ` · ${rx.files.length} file(s) uploaded` : ""}</div>
              {rx.items?.length > 0 && <div className="text-xs mt-1">Prescribed: {rx.items.map((i) => `${i.name} × ${i.qty}`).join(", ")}</div>}
              {rx.quote && <div className="text-xs mt-1">Quoted ₹{rx.quote.total}{rx.order_no ? ` · Order ${rx.order_no}` : ""}</div>}
              {["submitted", "reviewing", "quoted"].includes(rx.status) && (
                open === rx.id ? <QuoteEditor rx={rx} onDone={() => { setOpen(null); load(); }} />
                  : <button onClick={() => setOpen(rx.id)} className="mt-2 text-sm text-[#DC2626] underline" data-testid={`rxq-edit-${rx.id}`}>{rx.quote ? "Edit quote" : "Edit items & quote"}</button>
              )}
            </div>
          ))}
          {rows && rows.length === 0 && <div className="text-sm text-[#666]" data-testid="rxq-empty">No prescription orders yet.</div>}
        </div>
      </div>
    </div>
  );
}
