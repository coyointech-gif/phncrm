import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Storefront, MapPin, Star } from "@phosphor-icons/react";
import { custApi, formatErr } from "../../lib/customerApi";
import { openRazorpay } from "../../lib/razorpay";

async function payOrder(o) {
  const chk = await custApi.post(`/me/orders/${o.id}/checkout`);
  if (!chk.data.key_id) throw new Error("Online payment not configured — choose pay at store / on delivery");
  const r = await openRazorpay(chk.data);
  await custApi.post(`/me/orders/${o.id}/verify-payment`, r);
}

function PharmacyPicker({ rx, onSent }) {
  const [q, setQ] = useState("");
  const [list, setList] = useState([]);
  const [pick, setPick] = useState(null);
  const [mode, setMode] = useState("pickup");
  const [addr, setAddr] = useState("");
  useEffect(() => {
    const go = (lat, lng) => custApi.get("/me/care/pharmacies", { params: { q, lat, lng } }).then((r) => setList(r.data.pharmacies)).catch(() => {});
    const id = setTimeout(() => navigator.geolocation?.getCurrentPosition((p) => go(p.coords.latitude, p.coords.longitude), () => go(), { timeout: 4000 }) ?? go(), 300);
    return () => clearTimeout(id);
  }, [q]);
  const send = async () => {
    try {
      await custApi.post(`/me/care/prescriptions/${rx.id}/send`, { partner_id: pick, fulfilment: mode, address: mode === "delivery" ? addr : null });
      toast.success("Sent — the pharmacy will confirm items and price"); onSent();
    } catch (e) { toast.error(formatErr(e)); }
  };
  return (
    <div className="space-y-3" data-testid="pharmacy-picker">
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search pharmacy by name" className="w-full p-3 rounded-xl border text-sm" data-testid="pharmacy-search" />
      <div className="max-h-64 overflow-y-auto space-y-2">
        {list.map((p) => (
          <button key={p.id} type="button" onClick={() => setPick(p.id)} data-testid={`pharmacy-${p.id}`}
                  className={`w-full text-left p-3 rounded-xl border flex gap-3 ${pick === p.id ? "border-[#DC2626] bg-[#FDECEC]" : "bg-white"}`}>
            <Storefront size={22} className="text-[#DC2626] shrink-0" />
            <div className="min-w-0"><div className="text-sm font-medium">{p.name}</div>
              <div className="text-xs text-[#666] truncate"><MapPin size={11} className="inline" /> {p.km != null ? `${p.km} km · ` : ""}{p.address || ""} {p.rating_avg ? <><Star size={11} weight="fill" className="inline text-amber-500" /> {p.rating_avg}</> : null}</div></div>
          </button>
        ))}
        {list.length === 0 && <div className="text-xs text-[#999]">No pharmacies found.</div>}
      </div>
      <div className="flex gap-2">
        {[["pickup", "Pickup at store"], ["delivery", "Home delivery"]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setMode(k)} data-testid={`fulfil-${k}`}
                  className={`flex-1 py-2 rounded-full text-sm border ${mode === k ? "bg-[#DC2626] text-white border-[#DC2626]" : "bg-white"}`}>{l}</button>
        ))}
      </div>
      {mode === "delivery" && <textarea value={addr} onChange={(e) => setAddr(e.target.value)} rows={2} placeholder="Delivery address" className="w-full p-3 rounded-xl border text-sm" data-testid="delivery-address" />}
      <button disabled={!pick} onClick={send} className="w-full py-3 rounded-full bg-[#DC2626] text-white font-medium disabled:opacity-40" data-testid="send-to-pharmacy-btn">Send to pharmacy</button>
    </div>
  );
}

function QuoteView({ rx, onDone }) {
  const nav = useNavigate();
  const [pm, setPm] = useState("online");
  const q = rx.quote;
  const accept = async () => {
    try {
      const { data: o } = await custApi.post(`/me/care/prescriptions/${rx.id}/accept`, { payment_method: pm });
      if (pm === "online") await payOrder(o).catch((e) => toast.error(`${e?.response?.data?.detail || e.message} — pay later from My orders`));
      toast.success(`Order ${o.order_no} placed`); onDone(); nav("/me/orders");
    } catch (e) { toast.error(formatErr(e)); }
  };
  return (
    <div data-testid="quote-view">
      <div className="text-sm font-medium mb-2">Quote from {rx.partner_name}</div>
      <div className="rounded-xl border divide-y text-sm">
        {(q.items || []).map((i, n) => (
          <div key={n} className={`p-2.5 flex justify-between ${i.state === "substituted" ? "bg-amber-50" : ""}`} data-testid={`quote-line-${n}`}>
            <div className={i.state === "unavailable" ? "line-through text-[#999]" : ""}>
              {i.name} × {i.qty}
              {i.state === "substituted" && <div className="text-[11px] text-amber-700">Substitute for {i.original || "prescribed item"}</div>}
              {i.state === "unavailable" && <div className="text-[11px] no-underline">Not available</div>}
            </div>
            <div>{i.state === "unavailable" ? "—" : `₹${(i.qty * i.unit_price).toFixed(2)}`}</div>
          </div>
        ))}
        {q.delivery_fee > 0 && <div className="p-2.5 flex justify-between"><span>Delivery</span><span>₹{q.delivery_fee}</span></div>}
        <div className="p-2.5 flex justify-between font-semibold"><span>Total</span><span data-testid="quote-total">₹{q.total}</span></div>
      </div>
      {q.note && <div className="text-xs text-[#666] mt-2">Note: {q.note}</div>}
      <div className="flex gap-2 mt-3">
        {[["online", "Pay online"], ["cod", rx.fulfilment === "pickup" ? "Pay at store" : "Pay on delivery"]].map(([k, l]) => (
          <button key={k} type="button" onClick={() => setPm(k)} data-testid={`quote-pay-${k}`} className={`flex-1 py-2 rounded-full text-sm border ${pm === k ? "border-[#DC2626] bg-[#FDECEC]" : "bg-white"}`}>{l}</button>
        ))}
      </div>
      <button onClick={accept} className="mt-3 w-full py-3.5 rounded-full bg-[#DC2626] text-white font-semibold" data-testid="quote-accept-btn">Accept & pay ₹{q.total}</button>
    </div>
  );
}

/** Prescription → pharmacy → quote → accept & pay. Used by e-prescriptions and uploaded prescriptions. */
export const RxOrderPanel = ({ rid }) => {
  const [rx, setRx] = useState(null);
  const load = () => custApi.get(`/me/care/prescriptions/${rid}`).then((r) => setRx(r.data)).catch(() => {});
  useEffect(() => { load(); }, [rid]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rx) return null;
  return (
    <div className="rounded-2xl bg-white border p-4" data-testid="rx-order-panel">
      <div className="text-xs uppercase tracking-widest text-[#999] mb-2">Order medicines · {rx.rx_no}</div>
      {rx.status === "quoted" && rx.quote && !rx.partner_id ? <><div className="text-sm mb-3" data-testid="rx-quote-ops">Health Ops quoted <b>₹{rx.quote.total}</b>. Choose where to collect it:</div><PharmacyPicker rx={rx} onSent={load} /></>
        : ["draft", "rejected"].includes(rx.status) || (rx.status === "submitted" && !rx.partner_id) ? <PharmacyPicker rx={rx} onSent={load} />
        : rx.status === "quoted" && rx.quote ? <QuoteView rx={rx} onDone={load} />
        : <div className="text-sm" data-testid="rx-order-status">
            {rx.order_no ? <>Ordered · <b>{rx.order_no}</b></> : <>Waiting for <b>{rx.partner_name || "the pharmacy"}</b> to confirm items and price…</>}
          </div>}
    </div>
  );
};
