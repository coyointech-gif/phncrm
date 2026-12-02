import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { Switch } from "../../components/ui/switch";

const GST_RATES = [0, 5, 12, 18];
const money = (n) => `₹${Number(n || 0).toFixed(2)}`;

export const gstPreview = (price, rate, inclusive) => {
  const p = Number(price) || 0;
  if (inclusive) {
    const tax = rate ? p - p / (1 + rate / 100) : 0;
    return `${money(p)} incl. ${rate}% GST (${money(tax)} GST)`;
  }
  const tax = (p * rate) / 100;
  return `${money(p)} + ${rate}% GST = ${money(p + tax)} (${money(tax)} GST)`;
};

export function GstCostFields({ v, set, count }) {
  const lbl = "block text-[10px] uppercase tracking-[0.16em] text-[#5C5A55] mb-1";
  const inp = "w-full h-10 px-3 border border-[#E5E2D9] rounded text-sm font-mono bg-white";
  return (
    <div className="md:col-span-2 grid grid-cols-1 md:grid-cols-3 gap-3 p-3 rounded-md bg-[#F7F6F2]" data-testid="qr-gst-cost-fields">
      <label>
        <span className={lbl}>GST %</span>
        <select value={v.gst_rate} onChange={(e) => set("gst_rate", Number(e.target.value))} className={inp} data-testid="qr-gst-rate">
          {GST_RATES.map((r) => <option key={r} value={r}>{r}%</option>)}
        </select>
      </label>
      <div>
        <span className={lbl}>Price and GST</span>
        <div className="grid grid-cols-2 gap-1">
          {[[true, "Includes GST"], [false, "Excludes GST"]].map(([val, t]) => (
            <button type="button" key={t} onClick={() => set("gst_inclusive", val)} data-testid={`qr-gst-${val ? "incl" : "excl"}`}
                    className={`h-10 rounded border text-xs font-semibold ${v.gst_inclusive === val ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "bg-white border-[#E5E2D9]"}`}>{t}</button>
          ))}
        </div>
      </div>
      <label>
        <span className={lbl}>Cost per bag (₹) · purchase</span>
        <input type="number" min="0" step="0.01" value={v.cost_per_bag} onChange={(e) => set("cost_per_bag", Number(e.target.value))}
               className={inp} data-testid="qr-cost-per-bag"/>
      </label>
      <div className="md:col-span-3 text-[11px] text-[#5C5A55]" data-testid="qr-gst-preview">
        Customer pays per bag: <b className="text-[#1A1A1A]">{gstPreview(v.price_per_bag, v.gst_rate, v.gst_inclusive)}</b>
        {Number(v.cost_per_bag) > 0 && count ? <> · Expense posted: <b className="text-[#7A2E18]">{money(v.cost_per_bag * count)}</b></> : null}
      </div>
    </div>
  );
}

export function BatchFinanceDialog({ batch, onClose, onSaved }) {
  const [v, setV] = useState({
    price_per_bag: batch.price_per_bag, gst_rate: batch.gst_rate ?? 18,
    gst_inclusive: batch.gst_inclusive ?? true, cost_per_bag: batch.cost_per_bag || 0,
  });
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await api.patch(`/qr-batches/${batch.id}/finance`, {
        gst_rate: v.gst_rate, gst_inclusive: v.gst_inclusive, cost_per_bag: Number(v.cost_per_bag) || 0,
      });
      toast.success("Batch GST / cost saved"); onSaved();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" data-testid="qr-batch-finance-dialog">
      <div className="bg-white rounded-lg w-full max-w-2xl p-5 space-y-4">
        <div className="text-sm font-semibold">{batch.label} · GST and purchase cost</div>
        <GstCostFields v={v} set={(k, val) => setV((s) => ({ ...s, [k]: val }))} count={batch.count}/>
        <div className="text-[11px] text-[#5C5A55]">Applies to bills made from now on. Issued bills keep their amounts. The cost updates this batch's single Expenses entry.</div>
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className="h-9 px-4 rounded border border-[#E5E2D9] text-sm" data-testid="qr-batch-finance-cancel">Cancel</button>
          <button onClick={save} disabled={busy} className="h-9 px-4 rounded bg-[#2D5A27] text-white text-sm font-semibold disabled:opacity-50"
                  data-testid="qr-batch-finance-save">{busy ? "Saving…" : "Save"}</button>
        </div>
      </div>
    </div>
  );
}

export function QrSettingsTab() {
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/qr-settings").then((r) => setS(r.data)).catch((e) => toast.error(formatApiError(e))); }, []);
  const toggle = async (on) => {
    try { const r = await api.put("/qr-settings", { require_prepaid_bag_request: on }); setS(r.data); toast.success("Setting saved"); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  if (!s) return <div className="text-sm text-[#8A8780]">Loading…</div>;
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md p-5 max-w-2xl" data-testid="qr-settings-card">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="text-sm font-semibold">Customers must pay online before a bag request is placed</div>
          <div className="text-xs text-[#5C5A55] mt-1">
            ON: the request reaches the office only after Razorpay confirms payment. Cancelled or failed payments create no request.
            OFF: the request is placed straight away and payment can follow.
          </div>
        </div>
        <Switch checked={s.require_prepaid_bag_request} onCheckedChange={toggle} data-testid="qr-settings-prepay-switch"/>
      </div>
    </div>
  );
}

export function ManualDeliverDialog({ ids, staff, onClose, onDone }) {
  const [kind, setKind] = useState("field_staff");
  const [who, setWho] = useState("");
  const [date, setDate] = useState(() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; });
  const [note, setNote] = useState("");
  const [partners, setPartners] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (kind === "delivery_partner" && !partners.length) {
      api.get("/qr-stock/holders?kind=delivery").then((r) => setPartners(r.data || [])).catch((e) => toast.error(formatApiError(e)));
    }
  }, [kind, partners.length]);
  const list = kind === "field_staff" ? staff : partners;
  const go = async () => {
    if (!who || !date || note.trim().length < 3) { toast.error("Delivery date, delivered by and a note are required"); return; }
    setBusy(true);
    try {
      const r = await api.post("/delivery-challans/bulk-mark-delivered", {
        challan_ids: ids, delivery_date: date, delivered_by_kind: kind, delivered_by_id: who, note: note.trim(),
      });
      toast.success(`${r.data.delivered.length} challan(s) marked delivered`
        + (r.data.skipped.length ? ` · skipped ${r.data.skipped.join(", ")}` : ""));
      onDone();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const inp = "w-full h-10 px-3 border border-[#E5E2D9] rounded text-sm bg-white";
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" data-testid="qr-manual-deliver-dialog">
      <div className="bg-white rounded-lg w-full max-w-md p-5 space-y-3">
        <div className="text-sm font-semibold">Mark {ids.length} challan(s) delivered</div>
        <div className="text-[11px] text-[#5C5A55]">For deliveries done without the app. Bags move to each customer as delivered.</div>
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} className={inp} data-testid="qr-manual-deliver-date"/>
        <div className="grid grid-cols-2 gap-2">
          <select value={kind} onChange={(e) => { setKind(e.target.value); setWho(""); }} className={inp} data-testid="qr-manual-deliver-kind">
            <option value="field_staff">Field staff</option><option value="delivery_partner">Delivery partner</option>
          </select>
          <select value={who} onChange={(e) => setWho(e.target.value)} className={inp} data-testid="qr-manual-deliver-by">
            <option value="">Delivered by…</option>
            {list.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </div>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={300}
                  placeholder="Note, e.g. delivered without app update" className="w-full px-3 py-2 border border-[#E5E2D9] rounded text-sm"
                  data-testid="qr-manual-deliver-note"/>
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className="h-9 px-4 rounded border border-[#E5E2D9] text-sm" data-testid="qr-manual-deliver-cancel">Cancel</button>
          <button onClick={go} disabled={busy} className="h-9 px-4 rounded bg-[#2D5A27] text-white text-sm font-semibold disabled:opacity-50"
                  data-testid="qr-manual-deliver-confirm">{busy ? "Saving…" : "Confirm delivered"}</button>
        </div>
      </div>
    </div>
  );
}
