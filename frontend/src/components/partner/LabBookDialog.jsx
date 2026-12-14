import React, { useState } from "react";
import { toast } from "sonner";
import { format } from "date-fns";
import { Trash, DeviceMobile, Storefront, House, Buildings, Plus } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { DatePick } from "./DatePick";

const inp = "h-9 px-2 rounded-lg border border-[#E5E7EB] text-sm text-[#111827]";
const rs = (n) => `₹${(+n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const TIMES = ["07:00", "07:30", "08:00", "08:30", "09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "14:00", "15:00", "16:00", "17:00", "18:00"];

const Pick = ({ opts, val, set, testid }) => (
  <div className="grid sm:grid-cols-2 gap-2">
    {opts.map(([k, I, t, s]) => (
      <button key={k} type="button" onClick={() => set(k)} className={`text-left rounded-xl border-2 p-3 transition-colors ${val === k ? "border-[#E11D2A] bg-[#FEF2F2]" : "border-[#E5E7EB]"}`} data-testid={`${testid}-${k}`}>
        <I size={20} className="text-[#E11D2A]" /><div className="text-sm font-semibold mt-1">{t}</div><div className="text-xs text-[#6B7280]">{s}</div></button>))}
  </div>
);

export const LabBookDialog = ({ rx, onClose, onDone }) => {
  const [tests, setTests] = useState(rx.items.map((t) => ({ name: t.catalog_name || t.name, test_id: t.test_id, price: t.price || 0, home_fee: t.home_fee || 0, matched: !!t.test_id, prep: t.prep_notes })));
  const [mode, setMode] = useState("app");
  const [visit, setVisit] = useState("walk_in");
  const [date, setDate] = useState(format(new Date(), "yyyy-MM-dd"));
  const [time, setTime] = useState("08:00");
  const [addr, setAddr] = useState(rx.address || "");
  const [fee, setFee] = useState(Math.max(0, ...rx.items.map((t) => t.home_fee || 0)));
  const [pay, setPay] = useState("cash");
  const [extra, setExtra] = useState("");
  const [busy, setBusy] = useState(false);
  const total = tests.reduce((s, t) => s + (+t.price || 0), 0) + (visit === "home" ? +fee || 0 : 0);
  const send = async () => {
    if (!tests.length) return toast.error("Keep at least one test");
    if (tests.some((t) => !(+t.price > 0))) return toast.error("Set a price for every test");
    setBusy(true);
    try {
      const r = await partnerApi.post(`/service-partners/me/lab-book/${rx.id}`, { mode, visit_type: visit, slot_date: date, slot_time: time, address: addr || null, home_fee: +fee || 0, payment_method: pay,
        tests: tests.map((t) => ({ name: t.name, test_id: t.test_id || null, price: +t.price })) });
      toast.success(mode === "app" ? `Booked ${r.data.no} — patient pays ${rs(r.data.amount)} in the app` : `Booked ${r.data.no} · ${rs(r.data.amount)} paid by ${pay.toUpperCase()}`);
      onDone();
    } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" data-testid="lb-dialog">
      <div className="bg-white rounded-2xl w-full max-w-2xl max-h-[92vh] overflow-y-auto p-5 space-y-4">
        <div><div className="text-lg font-bold">Book tests from {rx.rx_no}</div><div className="text-sm text-[#6B7280]">Prices come from your lab test list. Adjust, remove or add tests, pick a slot and how the patient pays.</div></div>
        <div className="space-y-2" data-testid="lb-tests">
          {tests.map((t, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2 border rounded-xl p-2" data-testid={`lb-test-${i}`}>
              <div className="flex-1 min-w-[180px]"><div className="text-sm font-semibold">{t.name}</div>
                <div className="text-xs text-[#6B7280]">{t.matched ? (t.prep || "In your test list") : <span className="text-[#B45309]">Not in your test list — enter a price</span>}</div></div>
              <label className="text-xs text-[#6B7280] flex items-center gap-1">₹<input type="number" min={0} value={t.price} onChange={(e) => setTests(tests.map((x, j) => (j === i ? { ...x, price: e.target.value } : x)))}
                className={`${inp} w-24 font-semibold ${+t.price > 0 ? "" : "border-[#F59E0B] bg-[#FFFBEB]"}`} aria-label="Test price" data-testid={`lb-price-${i}`} /></label>
              <button type="button" onClick={() => setTests(tests.filter((_, j) => j !== i))} aria-label="Remove test" data-testid={`lb-remove-${i}`}><Trash size={16} className="text-[#DC2626]" /></button>
            </div>))}
          <div className="flex gap-2"><input value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="Add another test" className={`${inp} flex-1 min-w-0`} data-testid="lb-add-name" />
            <button type="button" disabled={extra.trim().length < 2} onClick={() => { setTests([...tests, { name: extra.trim(), test_id: null, price: 0, matched: false }]); setExtra(""); }} className="h-9 px-3 shrink-0 rounded-lg bg-[#0B2B66] text-white disabled:opacity-50" aria-label="Add test" data-testid="lb-add"><Plus size={16} /></button></div>
        </div>
        <Pick testid="lb-visit" val={visit} set={setVisit} opts={[["walk_in", Buildings, "Visit the lab", "Patient comes in for the sample"], ["home", House, "Home sample collection", "Your phlebotomist visits the patient"]]} />
        <div className="flex flex-wrap gap-2 items-center">
          <DatePick value={date} onChange={(v) => v && setDate(v)} testid="lb-date" />
          <select value={time} onChange={(e) => setTime(e.target.value)} className={`${inp} h-10`} aria-label="Slot time" data-testid="lb-time">{TIMES.map((x) => <option key={x}>{x}</option>)}</select>
          {visit === "home" && <><input value={addr} onChange={(e) => setAddr(e.target.value)} placeholder="Collection address" className={`${inp} h-10 flex-1 min-w-[200px]`} data-testid="lb-address" />
            <label className="text-xs text-[#6B7280] flex items-center gap-1">Home fee ₹<input type="number" min={0} value={fee} onChange={(e) => setFee(e.target.value)} className={`${inp} w-20`} data-testid="lb-fee" /></label></>}
        </div>
        <Pick testid="lb-mode" val={mode} set={setMode} opts={[["app", DeviceMobile, "Patient confirms & pays in app", "They get a notification to pay"], ["counter", Storefront, "Paid at the lab counter", "Record cash, UPI or card now"]]} />
        {mode === "counter" && <div className="flex gap-2">{["cash", "upi", "card"].map((k) => <button key={k} type="button" onClick={() => setPay(k)} className={`h-9 px-4 rounded-full border text-sm font-semibold uppercase ${pay === k ? "bg-[#0B2B66] text-white" : ""}`} data-testid={`lb-pay-${k}`}>{k}</button>)}</div>}
        <div className="flex items-center justify-between border-t pt-3">
          <div className="text-sm">Total <b className="text-lg ml-1" data-testid="lb-total">{rs(total)}</b></div>
          <div className="flex gap-2"><button type="button" onClick={onClose} className="h-10 px-4 rounded-xl border" data-testid="lb-cancel">Cancel</button>
            <button type="button" disabled={busy || !tests.length} onClick={send} className="h-10 px-5 rounded-xl bg-[#E11D2A] text-white font-semibold disabled:opacity-50" data-testid="lb-submit">{busy ? "Booking…" : "Book test slot"}</button></div>
        </div>
      </div>
    </div>
  );
};
