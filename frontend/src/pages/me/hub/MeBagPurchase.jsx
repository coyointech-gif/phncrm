import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  ShieldCheck, SealCheck, Stack, Truck, Biohazard, Trash, Info, ShoppingCartSimple, ArrowRight, CheckCircle, Copy,
} from "@phosphor-icons/react";
import { custApi, formatErr } from "../../../lib/customerApi";
import { BMW_PALETTE, GEN_PALETTE, QTY_OPTIONS, BAG_REQUEST_ACK_VERSION, BagAckDeclaration } from "../MeDashboard";
import { BackLink, FeatureStrip, ArtImage, ART } from "./HubUI";

const BAG_INFO = {
  yellow: { img: "bag_yellow", note: "Anatomical /\nInfectious Waste" }, blue: { img: "bag_blue", note: "Glassware,\nMetallic Waste" },
  red: { img: "bag_red", note: "Contaminated\nPlastics (Recyclable)" }, white: { img: "bag_sharps", note: "Needles, Blades &\nOther Sharps", label: "Sharps Box" },
  black: { img: "bag_black", note: "General dry\nwaste" }, grey: { img: "bag_grey", note: "General mixed\nwaste" },
};
const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const Radio = ({ on }) => (
  <span className={`w-5 h-5 rounded-full border-2 flex items-center justify-center shrink-0 ${on ? "border-[#E11D2E]" : "border-[#9CA3AF]"}`}>
    {on && <span className="w-2.5 h-2.5 rounded-full bg-[#E11D2E]"/>}</span>
);
const H = ({ children, extra }) => (
  <div className="px-4 mt-5 mb-2 flex items-center"><h2 className="flex-1 font-display font-black text-[17px] text-[#0B1340]">{children}</h2>{extra}</div>
);

/** /me/hygiene/bags — buy CPCB colour-coded QR bags (same API as the old bag request form). */
export default function MeBagPurchase() {
  const nav = useNavigate();
  const [f, setF] = useState({ waste_category: "BMW", colour_code: "yellow", quantity: 10, notes: "", acknowledged: true, payment_mode: "online" });
  const [pricing, setPricing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [ack, setAck] = useState(false);
  const [guide, setGuide] = useState(false);
  const [result, setResult] = useState(null);
  const [checking, setChecking] = useState(false);
  const palette = f.waste_category === "BMW" ? BMW_PALETTE : GEN_PALETTE;

  useEffect(() => {
    if (!palette.some((c) => c.v === f.colour_code)) setF((s) => ({ ...s, colour_code: palette[0].v }));
  }, [palette, f.colour_code]);
  useEffect(() => {
    let off = false;
    custApi.get("/me/bag-requests/pricing", { params: { waste_category: f.waste_category, colour_code: f.colour_code, quantity: f.quantity } })
      .then((r) => { if (!off) setPricing(r.data); }).catch(() => { if (!off) setPricing(null); });
    return () => { off = true; };
  }, [f.waste_category, f.colour_code, f.quantity]);

  const submit = async () => {
    if (!f.acknowledged) return toast.error("Please accept the acknowledgement to continue.");
    setBusy(true);
    try {
      const r = await custApi.post("/me/bag-requests", { ...f, acknowledgement_version: BAG_REQUEST_ACK_VERSION });
      setResult(r.data);
      if (f.payment_mode === "online" && r.data.payment_link_url) {
        window.open(r.data.payment_link_url, "_blank", "noopener,noreferrer");
        toast.success("Opened payment page — complete payment to finish.");
      } else toast.success(`Request ${r.data.request_no || "submitted"} — pay on delivery.`);
    } catch (e) { toast.error(formatErr(e) || "Could not place the order"); }
    setBusy(false);
  };
  const refresh = async () => {
    setChecking(true);
    try {
      const r = await custApi.post(`/me/bag-requests/${result.id}/refresh-payment`);
      if (r.data.payment_status === "paid") { toast.success("Payment confirmed"); setResult((s) => ({ ...s, payment_status: "paid" })); }
      else if (["expired", "cancelled"].includes(r.data.rzp_status)) { toast.error("Payment not completed — order not placed"); setResult((s) => ({ ...s, status: "payment_failed" })); }
      else toast.info("Not paid yet — try again in a moment.");
    } catch (e) { toast.error(formatErr(e) || "Could not refresh"); }
    setChecking(false);
  };

  if (result) {
    const paid = result.payment_status === "paid";
    const online = f.payment_mode === "online";
    return (
      <div className="font-body pb-8" data-testid="bag-buy-result">
        <BackLink to="/me/hygiene" label="Biohazard Bag Purchase" testid="bag-buy-back"/>
        <div className="mx-4 mt-4 rounded-[24px] bg-white border border-[#F3F4F6] shadow-[0_10px_30px_rgba(17,24,39,0.08)] p-5 text-center">
          <div className={`w-16 h-16 mx-auto rounded-full flex items-center justify-center ${paid || !online ? "bg-[#ECFDF5]" : "bg-[#FFF7ED]"}`}>
            <CheckCircle size={34} weight="fill" className={paid || !online ? "text-[#16A34A]" : "text-[#F59E0B]"}/></div>
          <div className="mt-3 font-display font-black text-[21px] text-[#0B1340]">
            {!online ? "Order placed" : paid ? "Payment received" : result.status === "payment_failed" ? "Payment not completed" : "Complete your payment"}</div>
          <p className="text-[13px] text-[#4B5563] mt-1">{!online ? "Pay when the bags are delivered." : paid ? "Our team will approve and schedule delivery." : result.prepay_required ? "Your order is sent to our team only after payment succeeds." : "Pay via UPI, card, wallet or net banking."}</p>
          {result.request_no && (
            <button type="button" onClick={() => { navigator.clipboard?.writeText(result.request_no); toast.success("Copied"); }} data-testid="bag-buy-request-no"
                    className="mt-4 inline-flex items-center gap-2 rounded-full bg-[#FFF1F2] px-4 py-1.5 font-mono text-[14px] text-[#E11D2E]">{result.request_no}<Copy size={14}/></button>
          )}
          <div className="mt-4 text-[14px] flex justify-between border-t border-[#F3F4F6] pt-3"><span className="text-[#6B7280]">Total</span><b data-testid="bag-buy-result-total">{inr(result.total_amount)}</b></div>
          {result.delivery_pin && (
            <div className="mt-3 rounded-2xl bg-[#FFFBEB] border border-[#FDE68A] p-3" data-testid="bag-buy-pin">
              <div className="text-[11px] uppercase tracking-[0.18em] text-[#92400E] font-bold">Delivery PIN</div>
              <div className="font-mono text-[26px] font-bold tracking-[0.35em] text-[#0B1340]">{result.delivery_pin}</div>
              <div className="text-[11px] text-[#92400E]">Share it with the delivery staff at handover.</div>
            </div>
          )}
          {online && !paid && result.payment_link_url && result.status !== "payment_failed" && (
            <div className="mt-4 grid grid-cols-2 gap-2">
              <a href={result.payment_link_url} target="_blank" rel="noopener noreferrer" data-testid="bag-buy-open-pay"
                 className="h-11 rounded-full bg-[#E11D2E] text-white text-[13px] font-semibold inline-flex items-center justify-center">Open payment</a>
              <button type="button" onClick={refresh} disabled={checking} data-testid="bag-buy-refresh"
                      className="h-11 rounded-full border border-[#E11D2E] text-[#E11D2E] text-[13px] font-semibold">{checking ? "Checking…" : "I've paid — refresh"}</button>
            </div>
          )}
          <div className="mt-4 flex gap-2">
            <button type="button" onClick={() => { setResult(null); setAck(false); }} className="flex-1 h-11 rounded-full border border-[#E5E7EB] text-[13px] font-semibold" data-testid="bag-buy-another">Buy more</button>
            <button type="button" onClick={() => nav("/me/hygiene")} className="flex-1 h-11 rounded-full bg-[#0B1340] text-white text-[13px] font-semibold" data-testid="bag-buy-done">Done</button>
          </div>
        </div>
      </div>
    );
  }

  const cat = f.waste_category === "BMW" ? "Biomedical (BMW)" : "General";
  const colour = palette.find((c) => c.v === f.colour_code);
  const colourLabel = BAG_INFO[f.colour_code]?.label || `${colour?.label || ""} Bags`;
  return (
    <div className="font-body pb-8" data-testid="me-bag-purchase">
      <BackLink to="/me/hygiene" label="Biohazard Bag Purchase" testid="bag-buy-back"/>
      <section className="relative px-5 pt-3 min-h-[170px] overflow-hidden" data-testid="bag-buy-hero">
        <ArtImage src={ART("bags_hero")} className="absolute right-2 top-1 w-[44%] h-[150px]"/>
        <div className="relative w-[56%]">
          <h1 className="font-display font-black text-[24px] leading-[1.08] text-[#0B1340]">Buy CPCB-Compliant <span className="text-[#E11D2E]">Biohazard Bags</span></h1>
          <p className="mt-2 text-[12px] text-[#374151]">Colour-coded, durable and leak-proof bags for safe biomedical waste disposal.</p>
        </div>
      </section>
      <FeatureStrip testid="bag-buy-features" items={[
        { icon: ShieldCheck, label: "CPCB\nCompliant" }, { icon: SealCheck, label: "QR-Coded\n(Traceable)" },
        { icon: Stack, label: "Leak-Proof &\nDurable" }, { icon: Truck, label: "Doorstep\nDelivery" }]}/>

      <H>Select Waste Category</H>
      <div className="px-4 grid grid-cols-2 gap-2" data-testid="bag-buy-category">
        {[{ v: "BMW", l: "Biomedical (BMW)", s: "For healthcare and clinical waste", icon: Biohazard }, { v: "GENERAL", l: "General", s: "For non-hazardous waste", icon: Trash }].map((o) => {
          const on = f.waste_category === o.v;
          return (
            <button key={o.v} type="button" onClick={() => setF((s) => {
                      const pal = o.v === "BMW" ? BMW_PALETTE : GEN_PALETTE;
                      return { ...s, waste_category: o.v, colour_code: pal.some((c) => c.v === s.colour_code) ? s.colour_code : pal[0].v };
                    })} data-testid={`bag-buy-cat-${o.v.toLowerCase()}`}
                    className={`text-left rounded-2xl border p-3 flex items-start gap-2 transition-colors ${on ? "border-[#E11D2E] bg-[#FFF5F5]" : "border-[#F3F4F6] bg-white shadow-[0_4px_14px_rgba(17,24,39,0.05)]"}`}>
              <o.icon size={28} className="text-[#E11D2E] shrink-0"/>
              <span className="flex-1 min-w-0"><span className="block text-[14px] font-bold text-[#0B1340]">{o.l}</span><span className="block text-[11px] text-[#4B5563] leading-tight">{o.s}</span></span>
              <Radio on={on}/>
            </button>
          );
        })}
      </div>

      <H extra={<button type="button" onClick={() => setGuide((g) => !g)} data-testid="bag-buy-guide-btn" aria-label="Colour guide"><Info size={22} className="text-[#E11D2E]"/></button>}>
        Choose Bag / Container <span className="text-[12px] font-bold text-[#4B5563]">(CPCB Coding)</span></H>
      {guide && (
        <div className="mx-4 mb-2 rounded-2xl bg-[#F9FAFB] p-3 text-[12px] text-[#374151] space-y-0.5" data-testid="bag-buy-guide">
          <div><b>Yellow</b> — anatomical, soiled & infectious waste</div><div><b>Red</b> — contaminated recyclable plastics</div>
          <div><b>Blue</b> — glassware & metallic implants</div><div><b>White box</b> — needles, blades & sharps</div>
        </div>
      )}
      <div className={`px-4 grid ${palette.length > 2 ? "grid-cols-4" : "grid-cols-2"} gap-2`} data-testid="bag-buy-colours">
        {palette.map((c) => {
          const info = BAG_INFO[c.v] || {};
          const on = f.colour_code === c.v;
          return (
            <button key={c.v} type="button" onClick={() => setF((s) => ({ ...s, colour_code: c.v }))} data-testid={`bag-buy-colour-${c.v}`}
                    className={`relative rounded-2xl border p-2 pt-6 flex flex-col items-center text-center transition-colors ${on ? "border-[#E11D2E] bg-[#FFF5F5]" : "border-[#F3F4F6] bg-white shadow-[0_4px_14px_rgba(17,24,39,0.05)]"}`}>
              <span className="absolute left-2 top-2"><Radio on={on}/></span>
              {info.img ? <img src={ART(info.img)} alt="" className="h-14 object-contain"/> : <span className="w-12 h-12 rounded-xl" style={{ background: c.swatch }}/>}
              <span className="mt-1 text-[13px] font-bold text-[#0B1340]">{info.label || c.label}</span>
              <span className="text-[10px] leading-tight text-[#4B5563] whitespace-pre-line">{info.note}</span>
            </button>
          );
        })}
      </div>

      <H>Select Quantity</H>
      <div className="px-4 grid grid-cols-4 gap-2" data-testid="bag-buy-qty">
        {QTY_OPTIONS.map((q) => (
          <button key={q} type="button" onClick={() => setF((s) => ({ ...s, quantity: q }))} data-testid={`bag-buy-qty-${q}`}
                  className={`h-11 rounded-xl text-[14px] font-semibold border transition-colors ${f.quantity === q ? "bg-[#E11D2E] border-[#E11D2E] text-white" : "bg-white border-[#E5E7EB] text-[#0B1340]"}`}>{q} Bags</button>
        ))}
      </div>

      <div className="px-4 mt-4">
        <div className="text-[13px] font-bold text-[#0B1340] mb-1">Notes (Optional)</div>
        <textarea rows={2} value={f.notes} onChange={(e) => setF((s) => ({ ...s, notes: e.target.value }))} data-testid="bag-buy-notes"
                  placeholder="Add any specific requirements (e.g., size, thickness, delivery timing)…"
                  className="w-full rounded-2xl border border-[#E5E7EB] px-3 py-2 text-[13px] outline-none focus:border-[#E11D2E]"/>
      </div>

      <div className="mx-4 mt-3 rounded-2xl bg-white border border-[#F3F4F6] shadow-[0_6px_20px_rgba(17,24,39,0.06)] p-3 flex items-center gap-3" data-testid="bag-buy-summary">
        <ShoppingCartSimple size={36} className="text-[#E11D2E] shrink-0"/>
        <div className="flex-1 min-w-0">
          <div className="font-display font-black text-[15px] text-[#0B1340]">Order Summary</div>
          <div className="text-[12px] text-[#374151] truncate">{cat} · {colourLabel}</div>
          <div className="text-[12px] text-[#374151]">Quantity: {f.quantity} bags × {pricing ? inr(pricing.unit_price) : "…"}</div>
        </div>
        <div className="text-right pl-3 border-l border-[#FECDD3]">
          <div className="text-[11px] font-semibold text-[#0B1340]">Total Amount</div>
          <div className="font-display font-black text-[20px] text-[#E11D2E]" data-testid="bag-buy-total">{pricing ? inr(pricing.total) : "—"}</div>
        </div>
      </div>

      <H>Payment</H>
      <div className="px-4 space-y-2" data-testid="bag-buy-payment">
        {/* Bags are prepaid (backend accepts only online payment). */}
        {[["online", "Pay Online", "(UPI · Cards · Wallets · Net Banking)"]].map(([v, l, s]) => (
          <button key={v} type="button" onClick={() => setF((x) => ({ ...x, payment_mode: v }))} data-testid={`bag-buy-pay-${v}`}
                  className={`w-full text-left rounded-xl border px-3 py-3 flex items-center gap-3 ${f.payment_mode === v ? "border-[#E11D2E] bg-[#FFF5F5]" : "border-[#E5E7EB] bg-white"}`}>
            <Radio on={f.payment_mode === v}/><span className="text-[14px]"><b className="text-[#0B1340]">{l}</b> <span className="text-[12px] text-[#4B5563]">{s}</span></span>
          </button>
        ))}
        <div className="rounded-xl border border-[#E5E7EB] bg-white px-3 py-3">
          <label className="flex items-start gap-3 text-[13px] text-[#0B1340]">
            <input type="checkbox" checked={f.acknowledged} onChange={(e) => setF((s) => ({ ...s, acknowledged: e.target.checked }))}
                   className="mt-0.5 w-5 h-5 accent-[#E11D2E]" data-testid="bag-buy-ack"/>
            <span>I accept the <b>QR-Coded Bag Purchase & Delivery Acknowledgement</b>.{" "}
              <button type="button" onClick={() => setAck((a) => !a)} className="text-[#E11D2E] underline font-semibold" data-testid="bag-buy-ack-more">{ack ? "Hide" : "Read more"}</button></span>
          </label>
          {ack && <BagAckDeclaration/>}
        </div>
      </div>

      <div className="px-4 mt-4">
        <button type="button" onClick={submit} disabled={busy || !f.acknowledged || !pricing} data-testid="bag-buy-submit"
                className="w-full h-[54px] rounded-full bg-[#E11D2E] hover:bg-[#C8102E] text-white font-bold text-[16px] shadow-[0_10px_24px_rgba(225,29,46,0.28)] disabled:opacity-50 inline-flex items-center justify-center gap-2">
          <ShoppingCartSimple size={20}/>{busy ? "Placing order…" : f.payment_mode === "online" ? `Pay ${pricing ? inr(pricing.total) : ""} & Place Order` : "Place Order"}<ArrowRight size={18} weight="bold"/>
        </button>
        <Link to="/me/hygiene" className="block text-center mt-3 text-[12px] text-[#6B7280]" data-testid="bag-buy-history">See my bag orders</Link>
      </div>
    </div>
  );
}
