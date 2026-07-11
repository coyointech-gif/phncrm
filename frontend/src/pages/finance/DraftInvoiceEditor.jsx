import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import {
  X, PencilSimple, CheckCircle, Package, User, ArrowRight, Receipt, Warning,
} from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { extraChargeLabel } from "../../lib/labels";

/**
 * Draft Invoice Editor — bottom-sheet modal used by InvoicesPending.
 *
 * Lets office staff:
 *   · Adjust weights per included waste type
 *   · Toggle extra charges
 *   · Edit distance / notes
 *   · Save changes (server re-runs _calc_items → quota + excess + GST all
 *     recompute deterministically)
 *   · Approve & finalize in one click
 */
export default function DraftInvoiceEditor({ invoiceId, onClose, onSaved }) {
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [ctx, setCtx] = useState(null);
  const [weights, setWeights] = useState({}); // waste_type_id -> string kg
  const [extras, setExtras] = useState([]);
  const [distance, setDistance] = useState(0);
  const [notes, setNotes] = useState("");
  // Iter 48 — live preview totals (recomputed server-side, debounced).
  const [preview, setPreview] = useState(null); // {subtotal, gst_amount, gst_rate, total, delta_total}
  const [previewing, setPreviewing] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const r = await api.get(`/finance/draft-invoices/${invoiceId}`);
        if (!alive) return;
        setCtx(r.data);
        // Prefill weights from server response (only CHARGE lines editable
        // here; PAY lines are shown but stay computed).
        const w = {};
        for (const line of r.data.current_waste_lines || []) {
          w[line.waste_type_id] = String(line.quantity_kg || "");
        }
        setWeights(w);
        setExtras(r.data.current_extra_charge_ids || []);
        setDistance(Number(r.data.current_distance_km || 0));
        setNotes(r.data.invoice?.field_notes || "");
      } catch (e) {
        toast.error(formatApiError(e));
        onClose();
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; };
  }, [invoiceId, onClose]);

  const inv = ctx?.invoice;
  const included = ctx?.included_types || [];

  const payload = useMemo(() => ({
    waste_lines: Object.entries(weights)
      .map(([wt, kg]) => ({ waste_type_id: wt, quantity_kg: Number(kg || 0) }))
      .filter((l) => l.quantity_kg > 0),
    product_lines: [],
    extra_charge_ids: extras,
    distance_km: Number(distance || 0),
    notes: notes || null,
  }), [weights, extras, distance, notes]);

  // Iter 48 · Debounced live preview.
  useEffect(() => {
    if (loading) return;
    setPreviewing(true);
    const t = setTimeout(() => {
      api.post(`/finance/draft-invoices/${invoiceId}/preview`, payload)
        .then((r) => setPreview(r.data))
        .catch(() => { /* keep last preview */ })
        .finally(() => setPreviewing(false));
    }, 350);
    return () => { clearTimeout(t); setPreviewing(false); };
  }, [payload, invoiceId, loading]);

  const save = async (approve = false) => {
    setBusy(true);
    try {
      await api.put(`/finance/draft-invoices/${invoiceId}`, payload);
      if (approve) {
        await api.post(`/finance/draft-invoices/${invoiceId}/finalize`, { notes: notes || null });
        toast.success(`Invoice ${inv.invoice_no} finalized`);
      } else {
        toast.success("Draft updated");
      }
      onSaved?.();
      onClose();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-end sm:items-center justify-center p-0 sm:p-4"
          onClick={onClose} data-testid="draft-editor-modal">
      <div className="bg-white w-full sm:max-w-lg sm:rounded-lg rounded-t-2xl max-h-[92vh] overflow-hidden flex flex-col"
            onClick={(e) => e.stopPropagation()}>
        <div className="p-5 border-b border-[#E5E2D9] flex items-start justify-between shrink-0">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">Edit draft invoice</div>
            <div className="font-heading text-lg inline-flex items-center gap-1.5">
              <PencilSimple size={16} /> {inv?.invoice_no || "…"}
            </div>
          </div>
          <button onClick={onClose} className="p-1.5 rounded hover:bg-[#F7F6F2]" data-testid="draft-editor-close">
            <X size={16} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {loading && <div className="text-sm text-[#8A8780]">Loading draft…</div>}

          {!loading && ctx && (
            <>
              {/* Customer + package (read-only) */}
              <div className="bg-[#F7F6F2] rounded-md p-3 space-y-1" data-testid="draft-editor-customer">
                <div className="flex items-center gap-2 text-sm font-heading">
                  <User size={14} className="text-[#2D5A27]" />
                  {inv?.customer?.name || inv?.customer_name || "—"}
                </div>
                {inv?.customer?.phone && (
                  <div className="text-[11px] text-[#5C5A55] font-mono">{inv.customer.phone}</div>
                )}
                {ctx.package && (
                  <div className="text-[11px] text-[#2D5A27]">
                    <Package size={10} className="inline -mt-0.5 mr-0.5"/>
                    Package: <strong>{ctx.package.name}</strong>
                    {ctx.package.price ? <span className="text-[#8A8780]"> · ₹{ctx.package.price}</span> : null}
                  </div>
                )}
              </div>

              {/* Field bag codes (read-only info) */}
              {(inv?.field_bag_codes || []).length > 0 && (
                <div className="text-[11px]" data-testid="draft-editor-bags">
                  <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] mb-1">
                    Field bags · {inv.field_bag_codes.length}
                  </div>
                  <div className="font-mono text-[#5C5A55] max-h-16 overflow-y-auto bg-[#F7F6F2] rounded p-2">
                    {inv.field_bag_codes.slice(0, 20).join(", ")}
                    {inv.field_bag_codes.length > 20 && ` +${inv.field_bag_codes.length - 20} more`}
                  </div>
                </div>
              )}

              {/* Waste weights */}
              <div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] mb-2">
                  Adjust weights (kg)
                </div>
                {included.length === 0 && (
                  <div className="text-[11px] text-[#C25D38] bg-[#F9EDE7] rounded p-2 inline-flex items-center gap-1.5">
                    <Warning size={12} />Package has no included waste categories.
                  </div>
                )}
                {included.map((it) => (
                  <div key={it.waste_type_id} className="flex items-center gap-3 py-1.5 border-b border-[#F0EDE4] last:border-b-0" data-testid={`draft-line-${it.waste_type_id}`}>
                    <div className="flex-1 min-w-0">
                      <div className="text-sm font-medium truncate">{it.waste_name}</div>
                      <div className="text-[10px] text-[#8A8780]">
                        {it.category} · {it.transaction_type === "PAY" ? "we pay ₹" : "customer pays ₹"}{it.customer_rate}/kg
                      </div>
                    </div>
                    <div className="w-24">
                      <input inputMode="decimal" value={weights[it.waste_type_id] ?? ""}
                              onChange={(e) => setWeights((w) => ({ ...w, [it.waste_type_id]: e.target.value }))}
                              placeholder="0.0"
                              data-testid={`draft-weight-${it.waste_type_id}`}
                              className="w-full h-10 px-2 border border-[#E5E2D9] rounded text-sm font-mono text-right"/>
                    </div>
                  </div>
                ))}
              </div>

              {/* Extras */}
              {(ctx.extra_charges || []).length > 0 && (
                <div>
                  <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] mb-2">Extra charges</div>
                  <div className="space-y-1.5">
                    {ctx.extra_charges.map((x) => (
                      <label key={x.id} className="flex items-center gap-2 text-xs cursor-pointer">
                        <input type="checkbox" checked={extras.includes(x.id)}
                                onChange={(e) => setExtras(
                                  e.target.checked ? [...extras, x.id]
                                    : extras.filter((y) => y !== x.id),
                                )}
                                data-testid={`draft-extra-${x.id}`}
                                className="w-4 h-4 accent-[#2D5A27]"/>
                        <span className="flex-1 truncate">{extraChargeLabel(x)}</span>
                        <span className="text-[#8A8780] font-mono">₹{x.amount}</span>
                      </label>
                    ))}
                  </div>
                </div>
              )}

              {/* Distance */}
              <div className="flex items-center gap-3">
                <label className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] flex-1">
                  Distance (km)
                </label>
                <input inputMode="decimal" value={distance}
                        onChange={(e) => setDistance(e.target.value)}
                        data-testid="draft-distance"
                        className="w-24 h-10 px-2 border border-[#E5E2D9] rounded text-sm font-mono text-right"/>
              </div>

              {/* Notes */}
              <div>
                <label className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] block mb-1">Office notes</label>
                <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
                           data-testid="draft-notes"
                           placeholder="Reason for edit / adjustments…"
                           className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
              </div>

              {/* Live preview totals — recomputed by the server as weights /
                  extras change. Falls back to the invoice's current total
                  when the preview hasn't come back yet. */}
              <div className="bg-[#0F1F0C] text-white rounded-md p-3 space-y-1" data-testid="draft-editor-preview">
                <div className="flex items-baseline justify-between">
                  <div className="text-[10px] uppercase tracking-[0.18em] opacity-70">
                    Live total {previewing && <span className="ml-1 opacity-50">…</span>}
                  </div>
                  <div className="font-heading text-xl">₹{Number((preview?.total ?? inv?.total) || 0).toFixed(2)}</div>
                </div>
                <div className="flex items-baseline justify-between text-[10px] opacity-70">
                  <span>Subtotal · GST</span>
                  <span className="font-mono">
                    ₹{Number((preview?.subtotal ?? inv?.subtotal) || 0).toFixed(2)}
                    {" · "}
                    ₹{Number((preview?.gst_amount ?? inv?.gst_amount) || 0).toFixed(2)}
                    {" (" + Number(preview?.gst_rate ?? inv?.gst_rate ?? 0) + "%)"}
                  </span>
                </div>
                {preview && preview.delta_total !== 0 && (
                  <div className={`flex items-baseline justify-between text-[11px] pt-1 border-t border-white/10 ${
                    preview.delta_total > 0 ? "text-[#F9E4B7]" : "text-[#D4E0D1]"
                  }`}>
                    <span className="opacity-80">Change vs original</span>
                    <span className="font-mono">
                      {preview.delta_total > 0 ? "+" : ""}₹{Number(preview.delta_total).toFixed(2)}
                    </span>
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        <div className="p-5 border-t border-[#E5E2D9] shrink-0 space-y-2">
          <button onClick={() => save(true)} disabled={busy || loading}
                   data-testid="draft-save-approve"
                   className="w-full h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <CheckCircle size={14} weight="fill"/>
            {busy ? "Saving…" : "Save & approve"}
            <ArrowRight size={12} weight="bold" />
          </button>
          <button onClick={() => save(false)} disabled={busy || loading}
                   data-testid="draft-save"
                   className="w-full h-11 border border-[#E5E2D9] hover:bg-[#F7F6F2] disabled:opacity-60 rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <Receipt size={14}/>
            {busy ? "Saving…" : "Save changes only"}
          </button>
        </div>
      </div>
    </div>
  );
}
