import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Receipt, Plus, Minus, Trash, Printer, Image as ImageIcon, Prohibit, MagnifyingGlass } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { DatePick, istToday } from "../../components/partner/DatePick";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { MasterSearch } from "./PartnerStock";

const inp = "h-9 px-2 rounded-lg border border-[#E5E7EB] text-sm text-[#111827]";
const rs = (n) => `₹${(+n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const GST = [0, 5, 12, 18];
const blank = { name: "", qty: 1, unit_price: 0, discount_pct: 0, gst_pct: 0 };
const openPdf = async (url) => {
  const w = window.open("", "_blank");
  try { const { data } = await partnerApi.get(url, { responseType: "blob" }); const u = URL.createObjectURL(data); if (w) w.location.href = u; else window.location.assign(u); }
  catch { if (w) w.close(); toast.error("Couldn't open the PDF"); }
};
const sharePdf = async (b) => {
  try {
    const { data } = await partnerApi.get(`/service-partners/me/pos/bills/${b.id}/pdf`, { responseType: "blob" });
    const file = new File([data], `${b.bill_no}.pdf`, { type: "application/pdf" });
    if (navigator.canShare && navigator.canShare({ files: [file] })) { await navigator.share({ files: [file], title: `Bill ${b.bill_no}` }); return; }
    const a = document.createElement("a"); a.href = URL.createObjectURL(file); a.download = file.name; a.click();
    toast.success("Bill downloaded — attach it on WhatsApp or email");
  } catch (e) { if (e?.name !== "AbortError") toast.error("Couldn't share the bill"); }
};

const LabPicker = ({ onPick }) => {
  const [tests, setTests] = useState([]);
  useEffect(() => { partnerApi.get("/service-partners/me/lab/tests").then((r) => setTests(r.data.tests || r.data || [])).catch(() => {}); }, []);
  return (
    <select value="" onChange={(e) => { const t = tests.find((x) => x.id === e.target.value); if (t) onPick(t); }} className={`${inp} w-full`} data-testid="pos-lab-pick">
      <option value="">Add a test from your list…</option>{tests.map((t) => <option key={t.id} value={t.id}>{t.name} · ₹{t.price}</option>)}
    </select>
  );
};

const Branding = () => {
  const [b, setB] = useState(null);
  const load = () => partnerApi.get("/service-partners/me/branding").then((r) => setB(r.data)).catch(() => {});
  useEffect(() => { load(); }, []);
  const up = async (f) => {
    if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    try { await partnerApi.post("/service-partners/me/logo", fd); toast.success("Logo updated — it now appears on your bills, prescriptions and reports"); load(); } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  if (!b) return null;
  return (
    <Panel title="Logo & branding" icon={ImageIcon} testid="pos-branding">
      <div className="px-5 pb-4 text-sm space-y-2">
        {b.has_logo && <img src={`${process.env.REACT_APP_BACKEND_URL}/api/public/partner-logo/${b.partner_id}?v=${b.logo_v || ""}`} alt="Your logo" className="h-12 object-contain" data-testid="pos-logo-preview" />}
        <div className="text-[#4B5563]">Plan: <b data-testid="pos-brand-mode">{b.mode === "partner_footer" ? "Premium — your logo, Rescigo footer" : "Standard — your logo + Rescigo Health logo"}</b></div>
        <div className="text-xs text-[#6B7280]">{b.has_logo ? "Your logo is set." : "No logo yet — your business name is printed instead."} GSTIN: {b.gst_no || "not set (ask Rescigo to add it)"}</div>
        <label className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg bg-[#0B2B66] text-white text-xs cursor-pointer">Upload logo (PNG/JPG, under 2 MB)
          <input type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={(e) => up(e.target.files?.[0])} data-testid="pos-logo-upload" /></label>
      </div>
    </Panel>
  );
};

export default function PartnerBilling() {
  const [kind, setKind] = useState(null);
  const [lines, setLines] = useState([]);
  const [cust, setCust] = useState({ customer_name: "", customer_phone: "", doctor_name: "" });
  const [pay, setPay] = useState("cash");
  const [busy, setBusy] = useState(false);
  const [day, setDay] = useState(istToday());
  const [q, setQ] = useState("");
  const [reg, setReg] = useState(null);
  useEffect(() => { partnerApi.get("/service-partners/me").then((r) => setKind(r.data.partner?.subcategory)).catch(() => {}); }, []);
  const load = () => partnerApi.get("/service-partners/me/pos/bills", { params: { day, q: q || undefined } }).then((r) => setReg(r.data)).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [day, q]); // eslint-disable-line react-hooks/exhaustive-deps
  const upd = (i, p) => setLines(lines.map((l, j) => (j === i ? { ...l, ...p } : l)));
  const addMed = async (m) => {
    let pr = {};
    try { pr = (await partnerApi.get("/service-partners/me/rx-fill/price", { params: { medicine_id: m.id } })).data; } catch { /* manual price */ }
    setLines((ls) => [...ls, { ...blank, name: m.strength && !m.name.includes(m.strength.split(" ")[0]) ? `${m.name} ${m.strength}` : m.name, medicine_id: m.id, unit_price: pr.unit_price || 0, gst_pct: 12, stock: pr.in_stock }]);
  };
  const row = (l) => { const a = l.qty * l.unit_price * (1 - l.discount_pct / 100); return a; };
  const total = Math.round(lines.reduce((s, l) => s + row(l), 0));
  const save = async (print) => {
    if (!lines.length) return toast.error("Add at least one item");
    if (lines.some((l) => !l.name.trim() || !(+l.qty > 0))) return toast.error("Every item needs a name and quantity");
    setBusy(true);
    try {
      const { data } = await partnerApi.post("/service-partners/me/pos/bills", { ...cust, payment_method: pay,
        items: lines.map((l) => ({ name: l.name, medicine_id: l.medicine_id || null, test_id: l.test_id || null, qty: +l.qty, unit_price: +l.unit_price, discount_pct: +l.discount_pct || 0, gst_pct: +l.gst_pct || 0 })) });
      toast.success(`Bill ${data.bill_no} saved · ${rs(data.total)}`);
      setLines([]); setCust({ customer_name: "", customer_phone: "", doctor_name: "" }); setDay(istToday()); load();
      if (print) openPdf(`/service-partners/me/pos/bills/${data.id}/pdf`);
    } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); }
  };
  const voidBill = async (b) => {
    const reason = window.prompt(`Why are you cancelling ${b.bill_no}?`);
    if (!reason) return;
    try { await partnerApi.post(`/service-partners/me/pos/bills/${b.id}/void`, { reason }); toast.success("Bill cancelled and stock restored"); load(); } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const s = reg?.summary;
  return (
    <AutoShell title="Billing Counter" subtitle="Make GST bills for walk-in customers, print or share them, and keep a daily sales register." testid="partner-billing">
      <div className="grid xl:grid-cols-[1fr_340px] gap-4">
        <Panel title="New bill" icon={Receipt} testid="pos-new">
          <div className="px-5 pb-5 space-y-3">
            <div className="grid sm:grid-cols-3 gap-2">
              <input value={cust.customer_name} onChange={(e) => setCust({ ...cust, customer_name: e.target.value })} placeholder="Customer name (optional)" className={inp} data-testid="pos-cust-name" />
              <input value={cust.customer_phone} onChange={(e) => setCust({ ...cust, customer_phone: e.target.value })} placeholder="Mobile (optional)" className={inp} data-testid="pos-cust-phone" />
              <input value={cust.doctor_name} onChange={(e) => setCust({ ...cust, doctor_name: e.target.value })} placeholder="Prescribing doctor (optional)" className={inp} data-testid="pos-doctor" />
            </div>
            {kind === "pharmacy" && <MasterSearch cat="medicines" onPick={addMed} testid="pos-med-search" placeholder="Add medicine — search brand, generic or barcode" />}
            {kind === "lab" && <LabPicker onPick={(t) => setLines((ls) => [...ls, { ...blank, name: t.name, test_id: t.id, unit_price: t.price || 0 }])} />}
            <div className="space-y-2" data-testid="pos-lines">
              {lines.map((l, i) => (
                <div key={i} className="flex flex-wrap items-center gap-2 border rounded-xl p-2" data-testid={`pos-line-${i}`}>
                  <input value={l.name} onChange={(e) => upd(i, { name: e.target.value })} placeholder="Item name" className={`${inp} flex-1 min-w-[160px] font-semibold`} data-testid={`pos-name-${i}`} />
                  {l.stock != null && <span className={`text-xs ${l.stock > 0 ? "text-[#6B7280]" : "text-[#DC2626]"}`}>{l.stock} in stock</span>}
                  <div className="flex items-center border rounded-lg">
                    <button type="button" onClick={() => upd(i, { qty: Math.max(1, l.qty - 1) })} className="w-8 h-9 grid place-items-center" aria-label="Less" data-testid={`pos-minus-${i}`}><Minus size={13} /></button>
                    <input value={l.qty} onChange={(e) => upd(i, { qty: e.target.value.replace(/[^\d.]/g, "") })} className="w-11 text-center text-sm outline-none" aria-label="Quantity" data-testid={`pos-qty-${i}`} />
                    <button type="button" onClick={() => upd(i, { qty: +l.qty + 1 })} className="w-8 h-9 grid place-items-center" aria-label="More" data-testid={`pos-plus-${i}`}><Plus size={13} /></button>
                  </div>
                  <label className="text-xs text-[#6B7280]">₹<input type="number" min={0} value={l.unit_price} onChange={(e) => upd(i, { unit_price: e.target.value })} className={`${inp} w-20 ml-1`} aria-label="Price incl. GST" data-testid={`pos-price-${i}`} /></label>
                  <label className="text-xs text-[#6B7280]">Disc %<input type="number" min={0} max={100} value={l.discount_pct} onChange={(e) => upd(i, { discount_pct: e.target.value })} className={`${inp} w-14 ml-1`} data-testid={`pos-disc-${i}`} /></label>
                  <select value={l.gst_pct} onChange={(e) => upd(i, { gst_pct: +e.target.value })} className={inp} aria-label="GST" data-testid={`pos-gst-${i}`}>{GST.map((g) => <option key={g} value={g}>GST {g}%</option>)}</select>
                  <span className="w-20 text-right text-sm font-semibold">{rs(row(l))}</span>
                  <button type="button" onClick={() => setLines(lines.filter((_, j) => j !== i))} aria-label="Remove" data-testid={`pos-remove-${i}`}><Trash size={16} className="text-[#DC2626]" /></button>
                </div>))}
              <button type="button" onClick={() => setLines([...lines, { ...blank }])} className="h-9 px-3 rounded-lg border text-sm font-semibold inline-flex items-center gap-1" data-testid="pos-add-custom"><Plus size={14} />Add other item / service</button>
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t pt-3">
              {["cash", "upi", "card"].map((k) => <button key={k} type="button" onClick={() => setPay(k)} className={`h-9 px-4 rounded-full border text-sm font-semibold uppercase ${pay === k ? "bg-[#0B2B66] text-white" : ""}`} data-testid={`pos-pay-${k}`}>{k}</button>)}
              <div className="ml-auto text-sm">Total (incl. GST) <b className="text-xl ml-1" data-testid="pos-total">{rs(total)}</b></div>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" disabled={busy} onClick={() => save(false)} className="h-10 px-4 rounded-xl border font-semibold disabled:opacity-50" data-testid="pos-save">Save bill</button>
              <button type="button" disabled={busy} onClick={() => save(true)} className="h-10 px-5 rounded-xl bg-[#E11D2A] text-white font-semibold inline-flex items-center gap-1 disabled:opacity-50" data-testid="pos-save-print"><Printer size={16} />Save & print</button>
            </div>
          </div>
        </Panel>
        <div className="space-y-4">
          <Panel title="Today's register" icon={Receipt} testid="pos-summary">
            {s && <div className="px-5 pb-4 text-sm space-y-1.5">
              {[["Bills", s.count], ["Cash", rs(s.cash)], ["UPI", rs(s.upi)], ["Card", rs(s.card)], ["Discounts given", rs(s.discount)], ["GST collected", rs(s.gst)], ["Cancelled bills", s.voided]].map(([l, v]) => (
                <div key={l} className="flex justify-between"><span className="text-[#4B5563]">{l}</span><b>{v}</b></div>))}
              <div className="flex justify-between border-t pt-2 font-bold"><span>Total sales</span><span data-testid="pos-day-total">{rs(s.total)}</span></div>
            </div>}
          </Panel>
          <Branding />
        </div>
      </div>
      <Panel title={`Sales register (${reg?.bills.length || 0})`} icon={Receipt} testid="pos-register" className="mt-4"
        extra={<div className="flex items-center gap-2"><DatePick value={day} onChange={(v) => v && setDay(v)} testid="pos-date" past />
          <div className="relative"><MagnifyingGlass size={14} className="absolute left-2.5 top-3 text-[#9CA3AF]" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Bill no, name or mobile" className={`${inp} h-10 pl-8`} data-testid="pos-search" /></div></div>}>
        <div className="overflow-x-auto px-2 pb-3">
          <table className="w-full text-sm"><thead className="text-xs text-[#6B7280]"><tr>{["Bill", "Time", "Customer", "Items", "Paid by", "Total", ""].map((h) => <th key={h} className="text-left px-3 py-2">{h}</th>)}</tr></thead>
            <tbody>
              {(reg?.bills || []).map((b) => (
                <tr key={b.id} className={`border-t ${b.status === "void" ? "opacity-50" : ""}`} data-testid={`pos-bill-${b.bill_no}`}>
                  <td className="px-3 py-2 font-semibold">{b.bill_no}{b.status === "void" && <span className="ml-1 text-xs text-[#DC2626]">CANCELLED</span>}</td>
                  <td className="px-3">{new Date(b.created_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</td>
                  <td className="px-3">{b.customer_name}{b.customer_phone && <div className="text-xs text-[#6B7280]">{b.customer_phone}</div>}</td>
                  <td className="px-3">{b.items.length}</td><td className="px-3 uppercase">{b.payment_method}</td><td className="px-3 font-semibold">{rs(b.total)}</td>
                  <td className="px-3 whitespace-nowrap">
                    <button type="button" onClick={() => openPdf(`/service-partners/me/pos/bills/${b.id}/pdf`)} className="text-xs font-semibold text-[#2563EB] mr-3" data-testid={`pos-pdf-${b.bill_no}`}>PDF</button>
                    <button type="button" onClick={() => sharePdf(b)} className="text-xs font-semibold text-[#16A34A] mr-3" data-testid={`pos-share-${b.bill_no}`}>Share</button>
                    {b.status === "paid" && <button type="button" onClick={() => voidBill(b)} className="text-xs font-semibold text-[#DC2626] inline-flex items-center gap-0.5" data-testid={`pos-void-${b.bill_no}`}><Prohibit size={12} />Cancel</button>}
                  </td>
                </tr>))}
              {reg && !reg.bills.length && <tr><td colSpan={7} className="text-center py-8 text-[#9CA3AF]" data-testid="pos-empty">No bills on this day.</td></tr>}
            </tbody></table>
        </div>
      </Panel>
    </AutoShell>
  );
}
