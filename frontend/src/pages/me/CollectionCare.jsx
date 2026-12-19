import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Star, UserSwitch, CalendarPlus, Ticket, CheckCircle } from "@phosphor-icons/react";
import { custApi, formatErr } from "../../lib/customerApi";

const card = "rounded-[20px] border bg-white p-4 shadow-[0_6px_18px_rgba(17,24,39,0.05)]";

const RateBox = ({ srId, staff, onDone, delayed }) => {
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async () => {
    if (!stars) return toast.error("Tap a star first");
    setBusy(true);
    try { await custApi.post(`/me/collection/${srId}/rating`, { stars, comment }); toast.success("Thanks for your feedback!"); onDone(); }
    catch (e) { toast.error(formatErr(e)); } finally { setBusy(false); }
  };
  return (
    <div className={`${card} border-[#FDE68A]`} data-testid="cc-rate">
      <div className="font-display font-bold text-[16px] text-[#0B1340]">{delayed ? "Rate your collection staff" : "How was your collection experience?"}</div>
      {delayed && <div className="text-[12px] text-[#92400E]">Your collection is delayed today — you can share how it went so far.</div>}
      <div className="text-[13px] text-[#6B7280]">Rate {staff || "your collection staff"}</div>
      <div className="flex gap-1.5 my-3">
        {[1, 2, 3, 4, 5].map((i) => (
          <button key={i} type="button" onClick={() => setStars(i)} data-testid={`cc-star-${i}`} className="active:scale-90 transition-transform">
            <Star size={34} weight={i <= stars ? "fill" : "regular"} className={i <= stars ? "text-[#F5A623]" : "text-[#D1D5DB]"} />
          </button>
        ))}
        {stars > 0 && <span className="self-center text-[13px] font-semibold text-[#0B1340] ml-1">{stars} out of 5</span>}
      </div>
      <textarea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment (optional)" maxLength={600}
        className="w-full rounded-xl border border-[#E5E7EB] px-3 py-2 text-[14px]" data-testid="cc-comment" />
      <button type="button" disabled={busy} onClick={send} data-testid="cc-rate-submit"
        className="mt-2 w-full py-3 rounded-full bg-[#E11D2E] text-white font-semibold disabled:opacity-50">{busy ? "Sending…" : "Submit rating"}</button>
    </div>
  );
};

/** Delay choices (alternative staff / reschedule), ticket status and staff rating for one collection. */
export default function CollectionCare({ srId }) {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const load = () => custApi.get(`/me/collection/${srId}/care`).then((r) => setD(r.data)).catch(() => {});
  useEffect(() => { if (srId) load(); }, [srId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null;
  const ask = async (choice) => {
    setBusy(choice);
    try { const r = await custApi.post(`/me/collection/${srId}/delay-request`, { choice, comment: note || null }); toast.success(`Request raised · ${r.data.ticket.ticket_no}`); load(); }
    catch (e) { toast.error(formatErr(e)); } finally { setBusy(""); }
  };
  return (
    <div className="space-y-3" data-testid="collection-care">
      {d.can_request && (
        <div className={`${card} border-[#FECACA] bg-[#FFF7F7]`} data-testid="cc-delay">
          <div className="font-display font-bold text-[16px] text-[#0B1340]">We're sorry about the delay</div>
          <p className="text-[13px] text-[#4B5563] mt-0.5">Your collection hasn't started yet. How would you like us to proceed?</p>
          <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Anything we should know? (optional)"
            className="w-full mt-2 rounded-xl border border-[#E5E7EB] px-3 py-2 text-[14px]" data-testid="cc-delay-note" />
          <div className="grid grid-cols-2 gap-2 mt-2">
            <button type="button" disabled={!!busy} onClick={() => ask("reassign")} data-testid="cc-reassign" className="py-3 rounded-2xl bg-[#0B2B66] text-white text-[13px] font-semibold inline-flex flex-col items-center gap-1 disabled:opacity-50"><UserSwitch size={20} />{busy === "reassign" ? "Sending…" : "Alternative staff"}</button>
            <button type="button" disabled={!!busy} onClick={() => ask("reschedule")} data-testid="cc-reschedule" className="py-3 rounded-2xl border-2 border-[#0B2B66] text-[#0B2B66] text-[13px] font-semibold inline-flex flex-col items-center gap-1 disabled:opacity-50"><CalendarPlus size={20} />{busy === "reschedule" ? "Sending…" : "Reschedule"}</button>
          </div>
          <p className="text-[11px] text-[#6B7280] mt-2">Our relationship manager gets a priority ticket and will contact you.</p>
        </div>
      )}
      {d.ticket && (
        <div className={`${card} border-[#DBEAFE]`} data-testid="cc-ticket">
          <div className="flex items-center gap-2"><Ticket size={20} weight="duotone" className="text-[#0B2B66]" />
            <div className="flex-1"><div className="font-semibold text-[14px] text-[#0B1340]">{d.ticket.wc_choice === "reassign" ? "Alternative staff requested" : "Rescheduling requested"}</div>
              <div className="text-[12px] text-[#6B7280]">Ticket {d.ticket.ticket_no}</div></div>
            <span className={`text-[11px] font-bold px-2 py-1 rounded-full ${["closed", "resolved"].includes(d.ticket.status) ? "bg-[#DCFCE7] text-[#166534]" : "bg-[#FEF3C7] text-[#92400E]"}`} data-testid="cc-ticket-status">{d.ticket.status.replace(/_/g, " ")}</span>
          </div>
        </div>
      )}
      {d.can_rate && <RateBox srId={srId} staff={d.staff_name} onDone={load} delayed={d.delay_rating} />}
      {d.rating && (
        <div className={`${card} border-[#E5E7EB] flex items-center gap-2`} data-testid="cc-rated">
          <CheckCircle size={20} weight="fill" className="text-[#16A34A]" /><span className="text-[13px] text-[#374151]">You rated this collection {d.rating.stars}★. Thank you!</span>
        </div>
      )}
    </div>
  );
}
