import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ShoppingCartSimple, Minus, Plus, Trash, Storefront, ArrowRight, Package } from "@phosphor-icons/react";
import { custApi, formatErr } from "../../../lib/customerApi";
import { useCustAuth } from "../../../lib/customerAuth";
import { openRazorpay } from "../../../lib/razorpay";
import { cart, useCart } from "../../../lib/cart";
import { SavedPlacesBar } from "../../../components/SavedPlaces";
import RxUploadSheet, { RxThumb } from "../../../components/RxUploadSheet";

const lineAmount = (p, qty, days) => {
  if (p.type !== "rental") return (p.price ?? 0) * qty;
  let rate = p.daily_rate || 0;
  if (days >= 30 && p.monthly_rate) rate = (Math.floor(days / 30) * p.monthly_rate + (days % 30) * (p.daily_rate || 0)) / days;
  else if (days >= 7 && p.weekly_rate) rate = (Math.floor(days / 7) * p.weekly_rate + (days % 7) * (p.daily_rate || 0)) / days;
  return rate * days * qty;
};
const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** Bottom-nav Checkout: one cart across partners, one order per partner. */
export default function MeCheckout() {
  const { lines } = useCart();
  const { customer } = useCustAuth();
  const nav = useNavigate();
  const [addr, setAddr] = useState({ address: customer?.address || "", latitude: customer?.latitude, longitude: customer?.longitude });
  const [phone, setPhone] = useState("");
  const [notes, setNotes] = useState("");
  const [days, setDays] = useState(1);
  const [payment, setPayment] = useState("online");
  const [busy, setBusy] = useState(false);
  const [rxCfg, setRxCfg] = useState({ enabled: false, required_for_rx_items: false });
  const [myRx, setMyRx] = useState([]);
  const [rxId, setRxId] = useState(null);
  const [rxSheet, setRxSheet] = useState(false);
  useEffect(() => {
    custApi.get("/me/prescriptions/settings").then((r) => {
      setRxCfg(r.data);
      if (r.data.enabled) custApi.get("/me/prescriptions").then((x) => setMyRx((x.data.prescriptions || []).filter((p) => ["submitted", "reviewing", "quoted"].includes(p.status)).slice(0, 6))).catch(() => {});
    }).catch(() => {});
  }, []);

  const groups = Object.values(lines.reduce((acc, l) => {
    const k = l.product.partner_id;
    (acc[k] = acc[k] || { id: k, name: l.product.partner_name || "Partner", lines: [] }).lines.push(l);
    return acc;
  }, {}));
  const hasRental = lines.some((l) => l.product.type === "rental");
  const sub = lines.reduce((s, l) => s + lineAmount(l.product, l.qty, days), 0);
  const deposit = lines.reduce((s, l) => s + (l.product.type === "rental" ? (l.product.deposit || 0) * l.qty : 0), 0);

  const isPharma = (p) => p.subcategory === "pharmacy" || p.product_category === "prescription";
  const rxItems = lines.filter((l) => l.product.product_category === "prescription");
  const showRx = rxCfg.enabled && lines.some((l) => isPharma(l.product));
  const rxMissing = rxCfg.enabled && rxCfg.required_for_rx_items && rxItems.length > 0 && !rxId;
  const place = async () => {
    if (!addr.address?.trim() || addr.address.trim().length < 4) return toast.error("Add a delivery address");
    if (rxMissing) return toast.error("Your cart has prescription medicines — attach your prescription first");
    setBusy(true);
    const placed = [];
    try {
      for (const g of groups) {
        const r = await custApi.post("/me/orders", {
          partner_id: g.id,
          items: g.lines.map((l) => ({ product_id: l.product.id, qty: l.qty, rental_days: l.product.type === "rental" ? days : null })),
          delivery_address: addr.address.trim(), delivery_phone: phone.trim() || null,
          customer_notes: notes.trim() || null, payment_method: payment,
          prescription_id: rxId && g.lines.some((l) => isPharma(l.product)) ? rxId : null,
        });
        placed.push(r.data);
        cart.removePartner(g.id);
        if (payment === "online") {
          const cfg = (await custApi.post(`/me/orders/${r.data.id}/checkout`)).data;
          if (!cfg.key_id) { toast.error("Online payment isn't set up yet — order saved; pay on delivery."); continue; }
          try {
            const res = await openRazorpay(cfg);
            await custApi.post(`/me/orders/${r.data.id}/verify-payment`, { razorpay_order_id: res.razorpay_order_id, razorpay_payment_id: res.razorpay_payment_id, razorpay_signature: res.razorpay_signature });
          } catch (e) {
            toast(e.message || `Payment for ${g.name} not completed — pay later from My Orders.`, { duration: 6000 });
          }
        }
      }
      toast.success(placed.length > 1 ? `${placed.length} orders placed` : `Order placed · ${placed[0]?.order_no || ""}`);
      nav("/me/orders");
    } catch (e) {
      toast.error(formatErr(e));
      if (placed.length) nav("/me/orders");
    }
    setBusy(false);
  };

  if (!lines.length) {
    return (
      <div className="px-6 pt-16 text-center font-body" data-testid="checkout-empty">
        <div className="w-20 h-20 mx-auto rounded-full bg-[#FFF1F2] flex items-center justify-center"><ShoppingCartSimple size={38} className="text-[#E11D2E]"/></div>
        <h1 className="mt-4 font-display font-black text-[22px] text-[#0B1340]">Your cart is empty</h1>
        <p className="mt-1 text-[13px] text-[#4B5563]">Add medicines, supplies or rental equipment to check out.</p>
        <div className="mt-5 flex flex-col gap-2 max-w-[260px] mx-auto">
          <Link to="/me/pharmacy" data-testid="checkout-go-pharmacy" className="h-11 rounded-full bg-[#E11D2E] text-white font-semibold inline-flex items-center justify-center gap-1.5">Browse Pharmacy <ArrowRight size={16}/></Link>
          <Link to="/me/care-store" data-testid="checkout-go-store" className="h-11 rounded-full border border-[#E11D2E] text-[#E11D2E] font-semibold inline-flex items-center justify-center">Visit Care Store</Link>
          <Link to="/me/orders" className="text-[13px] text-[#6B7280] mt-1" data-testid="checkout-my-orders">View my orders</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="font-body pb-8" data-testid="me-checkout">
      <div className="px-5 pt-5"><h1 className="font-display font-black text-[26px] text-[#0B1340]">Check<span className="text-[#E11D2E]">out</span></h1>
        <p className="text-[13px] text-[#4B5563]">{lines.length} item{lines.length > 1 ? "s" : ""}{groups.length > 1 ? ` from ${groups.length} partners — one order each` : ""}</p></div>

      <div className="px-4 mt-4 space-y-3">
        {groups.map((g) => (
          <section key={g.id} className="rounded-[22px] bg-white border border-[#F3F4F6] shadow-[0_6px_20px_rgba(17,24,39,0.06)] p-3" data-testid={`checkout-group-${g.id}`}>
            <div className="flex items-center gap-2 text-[13px] font-bold text-[#0B1340] mb-2"><Storefront size={16} className="text-[#E11D2E]"/>{g.name}</div>
            {g.lines.map(({ product: p, qty }) => (
              <div key={p.id} className="flex items-center gap-3 py-2 border-t border-[#F3F4F6] first:border-0" data-testid={`checkout-line-${p.id}`}>
                <div className="w-12 h-12 rounded-xl bg-[#FFF5F5] flex items-center justify-center shrink-0 overflow-hidden">
                  {p.image_url ? <img src={p.image_url} alt="" className="max-w-full max-h-full object-contain"/> : <Package size={22} className="text-[#FCA5A5]"/>}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="text-[13px] font-semibold text-[#0B1340] truncate">{p.name}</div>
                  <div className="text-[12px] text-[#E11D2E] font-bold">{inr(lineAmount(p, qty, days))}</div>
                </div>
                <div className="flex items-center rounded-full border border-[#E5E7EB]">
                  <button type="button" onClick={() => cart.setQty(p.id, qty - 1)} className="w-8 h-8 flex items-center justify-center" data-testid={`checkout-minus-${p.id}`}>
                    {qty === 1 ? <Trash size={14} className="text-[#E11D2E]"/> : <Minus size={14}/>}</button>
                  <span className="w-6 text-center text-[13px] font-bold" data-testid={`checkout-qty-${p.id}`}>{qty}</span>
                  <button type="button" disabled={p.stock != null && qty >= p.stock} onClick={() => cart.setQty(p.id, qty + 1)} className="w-8 h-8 flex items-center justify-center disabled:opacity-30" data-testid={`checkout-plus-${p.id}`}><Plus size={14}/></button>
                </div>
              </div>
            ))}
          </section>
        ))}
      </div>

      {showRx && (
        <section className={`mx-4 mt-4 rounded-[22px] border p-4 ${rxMissing ? "border-[#FECACA] bg-[#FFF5F5]" : "border-[#F3F4F6] bg-white"}`} data-testid="checkout-rx">
          <div className="flex items-center">
            <div className="flex-1 text-[14px] font-bold text-[#0B1340]">Prescription{rxItems.length > 0 && rxCfg.required_for_rx_items ? <span className="text-[#E11D2E]"> · required</span> : <span className="text-[#6B7280] font-normal"> · optional</span>}</div>
            <button type="button" onClick={() => setRxSheet(true)} className="text-[13px] font-semibold text-[#E11D2E]" data-testid="checkout-rx-upload">+ Upload new</button>
          </div>
          {rxItems.length > 0 && <div className="text-[12px] text-[#7A2E18] mt-0.5">{rxItems.map((l) => l.product.name).join(", ")} need{rxItems.length === 1 ? "s" : ""} a doctor's prescription.</div>}
          <div className="mt-2 flex gap-2 overflow-x-auto" data-testid="checkout-rx-list">
            {myRx.map((rx) => (
              <button key={rx.id} type="button" onClick={() => setRxId(rxId === rx.id ? null : rx.id)} data-testid={`checkout-rx-${rx.id}`}
                      className={`shrink-0 w-[150px] text-left rounded-xl border-2 p-2 flex gap-2 ${rxId === rx.id ? "border-[#E11D2E] bg-[#FFF1F2]" : "border-[#E5E7EB] bg-white"}`}>
                <RxThumb rx={rx} className="w-10 h-10 rounded-lg shrink-0"/>
                <span className="min-w-0"><span className="block text-[12px] font-semibold truncate">{rx.patient_name}</span>
                  <span className="block text-[10.5px] text-[#6B7280] truncate">{rx.doctor_name} · {rx.rx_no}</span></span>
              </button>
            ))}
            {!myRx.length && <div className="text-[12px] text-[#6B7280]">No prescriptions yet — upload a photo or take one with the camera.</div>}
          </div>
        </section>
      )}
      {rxSheet && <RxUploadSheet mode="order" onClose={() => setRxSheet(false)} onDone={(rx) => { setRxSheet(false); setMyRx((a) => [rx, ...a]); setRxId(rx.id); }}/>}

      <section className="mx-4 mt-4 rounded-[22px] bg-white border border-[#F3F4F6] shadow-[0_6px_20px_rgba(17,24,39,0.06)] p-4 space-y-3">
        <div className="text-[14px] font-bold text-[#0B1340]">Delivery</div>
        <SavedPlacesBar value={addr} testidPrefix="checkout-addr" onPick={(p) => setAddr({ address: p.address || p.name, latitude: p.latitude, longitude: p.longitude })}/>
        <textarea rows={2} value={addr.address || ""} onChange={(e) => setAddr((a) => ({ ...a, address: e.target.value }))} placeholder="Door no, street, city, pincode"
                  data-testid="checkout-address" className="w-full rounded-xl border border-[#E5E7EB] px-3 py-2 text-[14px] outline-none focus:border-[#E11D2E] resize-none"/>
        <div className="grid grid-cols-2 gap-2">
          <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="Contact phone (optional)" data-testid="checkout-phone"
                 className="h-10 rounded-xl border border-[#E5E7EB] px-3 text-[13px] outline-none focus:border-[#E11D2E]"/>
          <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Notes" data-testid="checkout-notes"
                 className="h-10 rounded-xl border border-[#E5E7EB] px-3 text-[13px] outline-none focus:border-[#E11D2E]"/>
        </div>
        {hasRental && (
          <label className="flex items-center gap-3 text-[13px]">Rental days
            <input type="number" min="1" value={days} onChange={(e) => setDays(Math.max(1, Number(e.target.value) || 1))} data-testid="checkout-days"
                   className="w-20 h-9 rounded-xl border border-[#E5E7EB] px-3 outline-none focus:border-[#E11D2E]"/></label>
        )}
        <div className="grid grid-cols-2 gap-2" data-testid="checkout-payment">
          {[["online", "Pay online", "UPI · Card · Netbanking"], ["cod", "Cash on delivery", "Pay when it arrives"]].map(([k, t, s]) => (
            <button key={k} type="button" onClick={() => setPayment(k)} data-testid={`checkout-pay-${k}`}
                    className={`text-left rounded-xl border p-3 transition-colors ${payment === k ? "border-[#E11D2E] bg-[#FFF1F2]" : "border-[#E5E7EB]"}`}>
              <div className="text-[13px] font-bold text-[#0B1340]">{t}</div><div className="text-[11px] text-[#6B7280]">{s}</div>
            </button>
          ))}
        </div>
      </section>

      <section className="mx-4 mt-4 rounded-[22px] bg-[#FFF5F5] p-4 text-[13px] space-y-1" data-testid="checkout-summary">
        <div className="flex justify-between"><span>Items{hasRental ? ` · ${days} rental day(s)` : ""}</span><span>{inr(sub)}</span></div>
        {deposit > 0 && <div className="flex justify-between text-[#6B7280]"><span>Refundable deposit</span><span>{inr(deposit)}</span></div>}
        <div className="flex justify-between pt-1.5 border-t border-[#FBD5D9] font-bold text-[15px] text-[#0B1340]"><span>Total</span><span data-testid="checkout-total">{inr(sub + deposit)}</span></div>
      </section>

      <div className="px-4 mt-4">
        <button type="button" onClick={place} disabled={busy} data-testid="checkout-place"
                className="w-full h-[54px] rounded-full bg-[#E11D2E] hover:bg-[#C8102E] text-white font-bold text-[16px] shadow-[0_10px_24px_rgba(225,29,46,0.28)] disabled:opacity-60 inline-flex items-center justify-center gap-2">
          {busy ? "Placing order…" : payment === "online" ? `Pay ${inr(sub + deposit)}` : "Place order"} <ArrowRight size={18} weight="bold"/>
        </button>
      </div>
    </div>
  );
}
