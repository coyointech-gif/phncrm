import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Star, CaretDown, CaretUp } from "@phosphor-icons/react";
import { api, formatApiError } from "../lib/api";

const StarsRow = ({ v, size = 12 }) => (
  <span className="inline-flex">{[1, 2, 3, 4, 5].map((i) => (
    <Star key={i} size={size} weight={v >= i ? "fill" : "regular"} className={v >= i ? "text-[#F59E0B]" : "text-[#D9D5C6]"}/>))}</span>
);

/** Tickets page: customer support ratings summary + on/off switch (admins). */
export default function TicketRatingsPanel({ canToggle }) {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = () => api.get("/crm/ticket-ratings/summary").then((r) => setD(r.data)).catch(() => setD(null));
  useEffect(() => { load(); }, []);
  if (!d) return null;
  const toggle = async () => {
    setBusy(true);
    try { await api.put("/crm/ticket-ratings/settings", { enabled: !d.enabled }); toast.success(`Ticket rating turned ${d.enabled ? "off" : "on"}`); await load(); }
    catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <section className="mb-4 rounded-md border border-[#E5E2D9] bg-white" data-testid="ticket-ratings-panel">
      <div className="flex items-center gap-3 px-4 py-3 flex-wrap">
        <button type="button" onClick={() => setOpen((o) => !o)} className="flex items-center gap-3 flex-1 min-w-0 text-left" data-testid="ticket-ratings-expand">
          <span className="font-heading text-base">Support ratings</span>
          {d.count ? (
            <span className="inline-flex items-center gap-1.5 text-sm" data-testid="ticket-ratings-avg">
              <StarsRow v={Math.round(d.avg)} size={14}/><b>{d.avg.toFixed(1)}</b><span className="text-[#8A8780]">· {d.count} rating{d.count > 1 ? "s" : ""}</span>
            </span>
          ) : <span className="text-sm text-[#8A8780]">No ratings yet</span>}
          {d.recent_low.length > 0 && <span className="text-[11px] px-2 py-0.5 rounded bg-[#FEE2E2] text-[#B42318] font-semibold" data-testid="ticket-ratings-low-count">{d.recent_low.length} low</span>}
          {open ? <CaretUp size={14}/> : <CaretDown size={14}/>}
        </button>
        <label className="inline-flex items-center gap-2 text-sm text-[#5C5A55]" title={canToggle ? "" : "Only admins can change this"}>
          Customers can rate closed tickets
          <button type="button" role="switch" aria-checked={d.enabled} onClick={toggle} disabled={!canToggle || busy} data-testid="ticket-ratings-toggle"
                  className={`relative w-11 h-6 rounded-full transition-colors disabled:opacity-50 ${d.enabled ? "bg-[#2D5A27]" : "bg-[#D9D5C6]"}`}>
            <span className={`absolute top-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${d.enabled ? "translate-x-5" : "translate-x-0.5"}`}/>
          </button>
          <span className="text-xs font-semibold w-6" data-testid="ticket-ratings-state">{d.enabled ? "On" : "Off"}</span>
        </label>
      </div>
      {open && (
        <div className="border-t border-[#E5E2D9] px-4 py-3 grid md:grid-cols-3 gap-4 text-sm" data-testid="ticket-ratings-detail">
          <div>
            <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780] mb-1">Breakdown</div>
            {[5, 4, 3, 2, 1].map((s) => {
              const n = d.distribution[String(s)] || 0;
              return (
                <div key={s} className="flex items-center gap-2 text-xs">
                  <span className="w-6">{s}★</span>
                  <span className="flex-1 h-2 rounded bg-[#F2F0EA] overflow-hidden"><span className={`block h-full ${s <= 2 ? "bg-[#DC2626]" : "bg-[#F59E0B]"}`} style={{ width: `${d.count ? (n / d.count) * 100 : 0}%` }}/></span>
                  <span className="w-6 text-right">{n}</span>
                </div>
              );
            })}
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780] mb-1">By staff (lowest first)</div>
            {d.by_staff.length === 0 ? <div className="text-xs text-[#8A8780]">—</div> : (
              <table className="w-full text-xs" data-testid="ticket-ratings-staff"><tbody>
                {d.by_staff.slice(0, 8).map((p) => (
                  <tr key={p.name} className="border-b border-[#F2F0EA] last:border-0">
                    <td className="py-1">{p.name}</td><td className="py-1"><StarsRow v={Math.round(p.avg)}/></td>
                    <td className="py-1 text-right font-semibold">{p.avg.toFixed(1)}</td><td className="py-1 text-right text-[#8A8780]">{p.count}</td>
                    <td className="py-1 text-right">{p.low > 0 && <span className="text-[#B42318]">{p.low} low</span>}</td>
                  </tr>
                ))}
              </tbody></table>
            )}
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780] mb-1">Recent 1–2★ ratings</div>
            {d.recent_low.length === 0 ? <div className="text-xs text-[#8A8780]">None — nice work.</div> : (
              <div className="space-y-1.5" data-testid="ticket-ratings-low">
                {d.recent_low.map((r) => (
                  <div key={r.id} className="text-xs rounded border border-[#F4C7B9] bg-[#FFF6F3] px-2 py-1.5">
                    <div className="flex items-center gap-1.5"><b>{r.ticket_no}</b><StarsRow v={r.stars}/><span className="text-[#8A8780] truncate">{r.customer_name}</span></div>
                    {r.comment && <div className="italic text-[#5C5A55] mt-0.5">“{r.comment}”</div>}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

export { StarsRow };
