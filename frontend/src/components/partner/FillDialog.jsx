import React, { useState } from "react";
import { toast } from "sonner";
import { Minus, Plus, Trash, DeviceMobile, Storefront } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { MasterSearch } from "../../pages/partner_portal/PartnerStock";

const inp = "h-9 px-2 rounded-lg border border-[#E5E7EB] text-sm";
const rs = (n) => `₹${(+n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const label = (m) => (m.strength && !m.name.toLowerCase().includes(m.strength.split(" ")[0].toLowerCase()) ? `${m.name} ${m.strength}` : m.name);

export const FillDialog = ({ rx, onClose, onDone }) => {
  const [lines, setLines] = useState(rx.items.map((m) => ({ name: label(m), medicine_id: m.medicine_id || null, qty: m.qty || 1, unit_price: m.unit_price || 0, in_stock: m.in_stock, dose: m.dose })));
  const [mode, setMode] = useState("app");
  const [ful, setFul] = useState("pickup");
  const [addr, setAddr] = useState("");
  const [fee, setFee] = useState(0);
  const [pay, setPay] = useState("cash");
  const [busy, setBusy] = useState(false);
  const upd = (i, p) => setLines(lines.map((l, j) => (j === i ? { ...l, ...p } : l)));
  const sub = lines.reduce((s, l) => s + (+l.qty || 0) * (+l.unit_price || 0), 0);
  const total = sub + (ful === "delivery" ? +fee || 0 : 0);
  const add = async (m) => {
    let pr = { unit_price: 0, in_stock: null };
    try { pr = (await partnerApi.get("/service-partners/me/rx-fill/price", { params: { medicine_id: m.id } })).data; } catch { /* price stays blank */ }
    setLines((ls) => [...ls, { name: label(m), medicine_id: m.id, qty: 1, unit_price: pr.unit_price || 0, in_stock: pr.in_stock }]);
  };
  const send = async () => {
    if (!lines.length) return toast.error("Add at least one medicine");
    if (lines.some((l) => !(+l.unit_price > 0))) return toast.error("Set a price for every medicine");
    setBusy(true);
    try {
      const r = await partnerApi.post(`/service-partners/me/rx-fill/${rx.id}`, { mode, fulfilment: mode === "counter" ? "pickup" : ful, delivery_address: addr || null, delivery_fee: +fee || 0, payment_method: pay,
        items: lines.map((l) => ({ name: l.name, medicine_id: l.medicine_id, qty: +l.qty, unit_price: +l.unit_price })) });
      toast.success(mode === "app" ? `Sent to the patient's app for ${rs(r.data.total)} — they confirm and pay there` : `Counter sale ${r.data.order.order_no} recorded · ${rs(r.data.order.total)} paid`);
      onDone();
    } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" data-testid="rxf-dialog">
      <div className="bg-white rounded-2xl w-full max-w-2xl max-h-[92vh] overflow-y-auto p-5 space-y-4">
        <div><div className="text-lg font-bold">Fill prescription {rx.rx_no}</div><div className="text-sm text-[#6B7280]">Adjust quantities and prices, add or remove medicines, then choose how the patient pays.</div></div>
        <div className="space-y-2" data-testid="rxf-lines">
          {lines.map((l, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2 border rounded-xl p-2" data-testid={`rxf-line-${i}`}>
              <div className="flex-1 min-w-[160px]"><div className="text-sm font-semibold">{l.name}</div>
                <div className="text-xs text-[#6B7280]">{l.dose ? `${l.dose} · ` : ""}{l.in_stock == null ? "Stock unknown" : l.in_stock > 0 ? `${l.in_stock} in stock` : <span className="text-[#DC2626]">Out of stock</span>}</div></div>
              <div className="flex items-center border rounded-lg">
                <button type="button" onClick={() => upd(i, { qty: Math.max(1, l.qty - 1) })} className="w-8 h-9 grid place-items-center" aria-label="Less" data-testid={`rxf-minus-${i}`}><Minus size={14} /></button>
                <input value={l.qty} onChange={(e) => upd(i, { qty: e.target.value.replace(/\D/g, "") })} onBlur={() => upd(i, { qty: Math.max(1, +l.qty || 1) })} className="w-12 text-center text-sm outline-none" aria-label="Quantity" data-testid={`rxf-qty-${i}`} />
                <button type="button" onClick={() => upd(i, { qty: +l.qty + 1 })} className="w-8 h-9 grid place-items-center" aria-label="More" data-testid={`rxf-plus-${i}`}><Plus size={14} /></button>
              </div>
              <label className="text-xs text-[#6B7280] flex items-center gap-1">₹<input type="number" min={0} value={l.unit_price} onChange={(e) => upd(i, { unit_price: e.target.value })} className={`${inp} w-24 text-[#111827] font-semibold ${+l.unit_price > 0 ? "" : "border-[#F59E0B] bg-[#FFFBEB]"}`} aria-label="Unit price" data-testid={`rxf-price-${i}`} /></label>
              <div className="w-20 text-right text-sm font-semibold">{rs(l.qty * l.unit_price)}</div>
              <button type="button" onClick={() => setLines(lines.filter((_, j) => j !== i))} aria-label="Remove" data-testid={`rxf-remove-${i}`}><Trash size={16} className="text-[#DC2626]" /></button>
            </div>
          ))}
          <MasterSearch cat="medicines" onPick={add} testid="rxf-add-search" placeholder="Add another medicine from the Rescigo master" />
        </div>
        <div className="grid sm:grid-cols-2 gap-2" data-testid="rxf-mode">
          {[["app", DeviceMobile, "Patient confirms & pays in app", "They get a notification with this price"], ["counter", Storefront, "Counter sale, paid now", "Record cash, UPI or card payment at the shop"]].map(([k, I, t, s]) => (
            <button key={k} type="button" onClick={() => setMode(k)} className={`text-left rounded-xl border-2 p-3 transition-colors ${mode === k ? "border-[#E11D2A] bg-[#FEF2F2]" : "border-[#E5E7EB]"}`} data-testid={`rxf-mode-${k}`}>
              <I size={20} className="text-[#E11D2A]" /><div className="text-sm font-semibold mt-1">{t}</div><div className="text-xs text-[#6B7280]">{s}</div></button>))}
        </div>
        {mode === "app" ? (
          <div className="flex flex-wrap gap-2 items-center">
            {["pickup", "delivery"].map((k) => <button key={k} type="button" onClick={() => setFul(k)} className={`h-9 px-4 rounded-full border text-sm font-semibold capitalize ${ful === k ? "bg-[#0B2B66] text-white" : ""}`} data-testid={`rxf-ful-${k}`}>{k === "pickup" ? "Pickup at store" : "Home delivery"}</button>)}
            {ful === "delivery" && <><input value={addr} onChange={(e) => setAddr(e.target.value)} placeholder="Delivery address" className={`${inp} flex-1 min-w-[200px]`} data-testid="rxf-address" />
              <input type="number" min={0} value={fee} onChange={(e) => setFee(e.target.value)} className={`${inp} w-24`} aria-label="Delivery fee" data-testid="rxf-fee" /></>}
          </div>
        ) : (
          <div className="flex gap-2">{["cash", "upi", "card"].map((k) => <button key={k} type="button" onClick={() => setPay(k)} className={`h-9 px-4 rounded-full border text-sm font-semibold uppercase ${pay === k ? "bg-[#0B2B66] text-white" : ""}`} data-testid={`rxf-pay-${k}`}>{k}</button>)}</div>
        )}
        <div className="flex items-center justify-between border-t pt-3">
          <div className="text-sm">Total <b className="text-lg ml-1" data-testid="rxf-total">{rs(total)}</b></div>
          <div className="flex gap-2"><button type="button" onClick={onClose} className="h-10 px-4 rounded-xl border" data-testid="rxf-cancel">Cancel</button>
            <button type="button" disabled={busy || !lines.length} onClick={send} className="h-10 px-5 rounded-xl bg-[#E11D2A] text-white font-semibold disabled:opacity-50" data-testid="rxf-submit">{busy ? "Saving…" : mode === "app" ? "Send price to patient" : "Record sale"}</button></div>
        </div>
      </div>
    </div>
  );
};
