/**
 * MeCustomerCare — /me/customer-care  (Iter 117)
 *
 * The customer's view of their support tickets: submitted grievances,
 * status, mood chip, priority, staff replies, and a voice-playback link
 * when they recorded a voice note. Closed tickets auto-hide 10 days
 * after resolution (backend policy) — a banner tells the customer so.
 */
import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { custApi, formatErr } from "../../lib/customerApi";
import { toast } from "sonner";
import {
  ChatCircleDots, Ticket, Warning, CheckCircle, Clock, X,
  Info, PaperPlaneTilt, CaretRight, Microphone, ArrowLeft, Headset, ArrowRight, Phone, Star,
} from "@phosphor-icons/react";
import { GrievanceLauncher } from "./MeDashboard";

const STATUS_META = {
  open:        { bg: "bg-[#F4C7B9]", fg: "text-[#7A2E18]", label: "open" },
  in_progress: { bg: "bg-[#F9E4B7]", fg: "text-[#7A5A11]", label: "in progress" },
  resolved:    { bg: "bg-[#FEE2E2]", fg: "text-[#7F1D1D]", label: "resolved" },
  closed:      { bg: "bg-[#E5E2D9]", fg: "text-[#5C5A55]", label: "closed" },
};

const MOOD_META = {
  angry:    { bg: "bg-[#F4C7B9]", fg: "text-[#7A2E18]", icon: "😠", label: "angry" },
  very_bad: { bg: "bg-[#F4C7B9]", fg: "text-[#7A2E18]", icon: "😢", label: "very bad" },
  bad:      { bg: "bg-[#F9E4B7]", fg: "text-[#7A5A11]", icon: "😕", label: "bad" },
  normal:   null,
  good:     { bg: "bg-[#FEE2E2]", fg: "text-[#7F1D1D]", icon: "🙂", label: "good" },
};

export default function MeCustomerCare() {
  const [loading, setLoading] = useState(true);
  const [tickets, setTickets] = useState([]);
  const [hideAfterDays, setHideAfterDays] = useState(10);
  const [selected, setSelected] = useState(null);      // ticket_id | null
  const [filter, setFilter] = useState("all");
  const [phone, setPhone] = useState(null);

  const load = async () => {
    try {
      const r = await custApi.get("/me/tickets");
      setTickets(r.data.tickets || []);
      setHideAfterDays(r.data.hide_after_days || 10);
      setPhone(r.data.support_phone || null);
    } catch (e) {
      toast.error(formatErr(e));
    } finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);

  const doneTickets = useMemo(
    () => tickets.filter(t => ["closed","resolved"].includes(t.status)),
    [tickets]
  );

  if (selected) {
    return (
      <MeTicketDetail
        ticketId={selected}
        onBack={() => { setSelected(null); load(); }}
      />
    );
  }

  const FILTERS = [["all", "All"], ["open", "Open"], ["in_progress", "In Progress"], ["closed", "Closed"]];
  const shown = tickets.filter((t) => filter === "all" ? true
    : filter === "closed" ? ["closed", "resolved"].includes(t.status) : t.status === filter);
  return (
    <div className="font-body px-4 pt-4 pb-6 space-y-4" data-testid="me-customer-care">
      <div className="flex items-start gap-3">
        <Link to="/me" aria-label="Back" data-testid="me-cc-back" className="mt-1 text-[#E11D2E]"><ArrowLeft size={24} weight="bold"/></Link>
        <div>
          <h1 className="font-display font-black text-[26px] leading-tight text-[#0B1340]">Customer Care</h1>
          <div className="text-[13px] text-[#6B7280]">Your grievances & support tickets</div>
        </div>
      </div>

      <div className="rounded-[20px] bg-[#EFF6FF] p-3.5 flex gap-3 items-start" data-testid="me-cc-notice">
        <Info size={22} className="text-[#2563EB] shrink-0 mt-0.5"/>
        <div className="text-[12px] text-[#374151] leading-relaxed">
          <strong className="text-[#0B1340]">Closed tickets are automatically removed after {hideAfterDays} days</strong> for
          smooth app performance. They remain safely with our support team should you need to reference them later.
        </div>
      </div>

      <div data-testid="me-cc-new-grievance">
        <GrievanceLauncher onSubmitted={load} trigger={(open) => (
          <button type="button" onClick={open} data-testid="me-grievance-btn"
                  className="w-full text-left rounded-[22px] bg-gradient-to-br from-[#F0283A] to-[#D7102A] text-white p-4 flex items-center gap-4 shadow-[0_12px_26px_rgba(225,29,46,0.32)] active:scale-[0.99] transition-transform">
            <Headset size={38} className="shrink-0"/>
            <span className="w-px self-stretch bg-white/40"/>
            <span className="flex-1 min-w-0">
              <span className="block font-display font-black text-[19px] leading-tight">Submit a Grievance</span>
              <span className="block text-[12px] text-white/90 mt-0.5">Tell us what went wrong — we'll open a ticket right away.</span>
            </span>
            <span className="w-10 h-10 rounded-full bg-white text-[#E11D2E] flex items-center justify-center shrink-0"><ArrowRight size={18} weight="bold"/></span>
          </button>
        )}/>
      </div>

      <div>
        <h2 className="font-display font-black text-[20px] text-[#0B1340]">My Tickets</h2>
        <div className="mt-2 flex gap-2 overflow-x-auto [scrollbar-width:none]" data-testid="me-cc-filters">
          {FILTERS.map(([k, l]) => {
            const n = k === "all" ? tickets.length : k === "closed" ? doneTickets.length : tickets.filter((t) => t.status === k).length;
            return (
              <button key={k} type="button" onClick={() => setFilter(k)} data-testid={`me-cc-filter-${k}`}
                      className={`h-9 px-4 rounded-full text-[13px] font-semibold whitespace-nowrap border transition-colors ${filter === k ? "bg-[#FFE4E6] border-[#FFE4E6] text-[#E11D2E]" : "bg-white border-[#E5E7EB] text-[#0B1340]"}`}>
                {l}{n > 0 && <span className="ml-1 opacity-70">{n}</span>}
              </button>
            );
          })}
        </div>
      </div>

      {loading && <div className="text-center py-10 text-[#8A8780] text-sm">Loading…</div>}

      {!loading && shown.length === 0 && (
        <div className="text-center py-9 rounded-[22px] border border-[#F3F4F6] bg-white shadow-[0_6px_20px_rgba(17,24,39,0.05)]" data-testid="me-cc-empty">
          <span className="relative inline-block"><Ticket size={56} className="text-[#6B7280]"/><span className="absolute -top-2 -right-3 text-[#E11D2E] font-black text-lg rotate-12">//</span></span>
          <div className="mt-2 font-display font-black text-[18px] text-[#0B1340]">{tickets.length ? "No tickets here." : "No tickets yet."}</div>
          <div className="text-[13px] text-[#6B7280] mt-1">{tickets.length ? "Try another filter." : "When you submit a grievance, it will show up here."}</div>
        </div>
      )}

      {!loading && shown.length > 0 && (
        <div className="space-y-2" data-testid="me-cc-list">
          {shown.map(t => <TicketCard key={t.id} t={t} onOpen={() => setSelected(t.id)}/>)}
        </div>
      )}

      <div>
        <h2 className="font-display font-black text-[20px] text-[#0B1340] mb-2">Need more help?</h2>
        <div className="grid grid-cols-2 gap-2.5">
          {phone ? (
            <a href={`tel:${phone}`} data-testid="me-cc-call" className="rounded-[20px] bg-white border border-[#F3F4F6] shadow-[0_6px_18px_rgba(17,24,39,0.05)] p-3 flex items-center gap-2.5">
              <Phone size={26} className="text-[#E11D2E] shrink-0"/><span className="text-[13px] font-semibold text-[#0B1340] leading-tight">Call Customer Care<br/>(24 × 7)</span></a>
          ) : (
            <button type="button" onClick={() => toast.info("Our support number will be added soon — please chat with us.")} data-testid="me-cc-call"
                    className="text-left rounded-[20px] bg-white border border-[#F3F4F6] shadow-[0_6px_18px_rgba(17,24,39,0.05)] p-3 flex items-center gap-2.5">
              <Phone size={26} className="text-[#E11D2E] shrink-0"/><span className="text-[13px] font-semibold text-[#0B1340] leading-tight">Call Customer Care<br/>(24 × 7)</span></button>
          )}
          <Link to="/me/chat" data-testid="me-cc-chat" className="rounded-[20px] bg-white border border-[#F3F4F6] shadow-[0_6px_18px_rgba(17,24,39,0.05)] p-3 flex items-center gap-2.5">
            <ChatCircleDots size={28} className="text-[#E11D2E] shrink-0"/><span className="text-[13px] font-semibold text-[#0B1340] leading-tight">Chat with Support<br/>(Live)</span></Link>
        </div>
      </div>
    </div>
  );
}

function Section({ title, count, hint, children }) {
  return (
    <div>
      <div className="flex items-baseline gap-2 mb-1.5">
        <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
          {title} <span className="text-[#8A8780]">· {count}</span>
        </div>
        {hint && <div className="text-[9px] text-[#8A8780]">{hint}</div>}
      </div>
      <div className="space-y-1.5">{children}</div>
    </div>
  );
}

function TicketCard({ t, onOpen }) {
  const st = STATUS_META[t.status] || STATUS_META.open;
  const mood = MOOD_META[t.mood];
  const isDone = t.status === "closed" || t.status === "resolved";
  const hot = !isDone && (t.mood === "angry" || t.mood === "very_bad" || t.priority === "high");
  return (
    <button type="button" onClick={onOpen}
            data-testid={`me-cc-ticket-${t.id}`}
            className={`w-full text-left rounded-[20px] border bg-white p-3.5 shadow-[0_6px_18px_rgba(17,24,39,0.05)] active:scale-[0.99] transition-transform ${
              hot ? "border-[#FCA5A5] border-l-4 border-l-[#E11D2E]" : "border-[#F3F4F6]"
            }`}>
      <div className="flex items-center gap-2 flex-wrap">
        <span className="font-display font-black text-[15px] text-[#0B1340]">{t.ticket_no}</span>
        <span className={`px-2 py-0.5 text-[11px] rounded-full font-semibold capitalize ${st.bg} ${st.fg}`}>
          {st.label}
        </span>
        {t.priority === "high" && (
          <span className="px-2 py-0.5 text-[9px] uppercase tracking-[0.14em] rounded bg-[#F4C7B9] text-[#7A2E18] font-semibold">
            high
          </span>
        )}
        {mood && (
          <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.14em] rounded font-semibold ${mood.bg} ${mood.fg}`}
                title={`Recorded mood: ${mood.label}`}>
            {mood.icon} {mood.label}
          </span>
        )}
        {t.voice_id && (
          <span className="text-[9px] uppercase tracking-[0.14em] text-[#DC2626] inline-flex items-center gap-0.5">
            <Microphone size={9} weight="fill"/>voice
          </span>
        )}
        <CaretRight size={12} className="ml-auto text-[#8A8780]"/>
      </div>
      <div className="text-[14px] text-[#111827] mt-1 line-clamp-2">{t.issue}</div>
      {t.customer_rating && (
        <div className="mt-1 inline-flex items-center gap-0.5" data-testid={`me-cc-ticket-rating-${t.id}`}>
          {[1, 2, 3, 4, 5].map((i) => <Star key={i} size={12} weight={t.customer_rating.stars >= i ? "fill" : "regular"} className={t.customer_rating.stars >= i ? "text-[#F59E0B]" : "text-[#D1D5DB]"}/>)}
        </div>
      )}
      <div className="flex items-center justify-between mt-1.5">
        <div className="text-[10px] text-[#8A8780]">
          Filed {new Date(t.created_at).toLocaleDateString()}
        </div>
        {t.replies_count > 0 ? (
          <div className="text-[10px] text-[#DC2626] inline-flex items-center gap-0.5 font-medium">
            <ChatCircleDots size={11} weight="fill"/>
            {t.replies_count} {t.replies_count > 1 ? "replies" : "reply"} from us
          </div>
        ) : !isDone ? (
          <div className="text-[10px] text-[#8A8780] inline-flex items-center gap-0.5">
            <Clock size={10}/>Awaiting our response
          </div>
        ) : null}
      </div>
    </button>
  );
}

// -------- Ticket detail — replies thread + full context --------
const RATE_WORDS = ["", "Very poor", "Poor", "Okay", "Good", "Excellent"];

/** Closed ticket → "How did we handle this?" 1-5 stars + optional comment (once). */
function TicketRating({ ticket, onRated }) {
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const done = ticket.customer_rating;
  const submit = async () => {
    if (!stars) return toast.error("Tap a star to rate");
    setBusy(true);
    try {
      const r = await custApi.post(`/me/tickets/${ticket.id}/rating`, { stars, comment: comment.trim() || null });
      onRated(r.data.customer_rating);
      toast.success("Thanks for rating our support!");
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };
  return (
    <div className="mt-3 rounded-[18px] bg-[#FFFBEB] border border-[#FDE68A] p-3" data-testid="me-cc-rating">
      <div className="text-[14px] font-bold text-[#0B1340]">{done ? "Your rating" : "How did we handle this?"}</div>
      <div className="flex items-center gap-1.5 mt-1.5">
        {[1, 2, 3, 4, 5].map((i) => {
          const on = (done ? done.stars : stars) >= i;
          return (
            <button key={i} type="button" disabled={!!done} onClick={() => setStars(i)} aria-label={`${i} star`} data-testid={`me-cc-rate-star-${i}`}
                    className="active:scale-90 transition-transform disabled:cursor-default">
              <Star size={30} weight={on ? "fill" : "regular"} className={on ? "text-[#F59E0B]" : "text-[#D1D5DB]"}/>
            </button>
          );
        })}
        <span className="ml-1 text-[12px] font-semibold text-[#92400E]" data-testid="me-cc-rate-word">{RATE_WORDS[done ? done.stars : stars]}</span>
      </div>
      {done ? (done.comment && <div className="mt-1.5 text-[12px] text-[#374151] italic" data-testid="me-cc-rate-comment-view">“{done.comment}”</div>) : (<>
        {stars > 0 && (
          <textarea rows={2} maxLength={500} value={comment} onChange={(e) => setComment(e.target.value)} data-testid="me-cc-rate-comment"
                    placeholder={stars <= 2 ? "What went wrong? (optional)" : "Anything to add? (optional)"}
                    className="mt-2 w-full rounded-xl border border-[#FDE68A] bg-white px-3 py-2 text-[13px] outline-none focus:border-[#F59E0B] resize-none"/>
        )}
        <button type="button" onClick={submit} disabled={busy || !stars} data-testid="me-cc-rate-submit"
                className="mt-2 h-10 px-5 rounded-full bg-[#E11D2E] text-white text-[13px] font-semibold disabled:opacity-40">{busy ? "Sending…" : "Submit rating"}</button>
      </>)}
    </div>
  );
}

function MeTicketDetail({ ticketId, onBack }) {
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState(null);

  useEffect(() => {
    let alive = true;
    custApi.get(`/me/tickets/${ticketId}`)
      .then(r => { if (alive) setData(r.data); })
      .catch(e => { if (alive) toast.error(formatErr(e)); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [ticketId]);

  if (loading) return <div className="p-6 text-sm text-[#5C5A55]">Loading…</div>;
  if (!data) return null;
  const { ticket, replies } = data;
  const st = STATUS_META[ticket.status] || STATUS_META.open;
  const isDone = ticket.status === "closed" || ticket.status === "resolved";

  return (
    <div className="max-w-2xl mx-auto px-4 py-5 space-y-4"
         data-testid="me-cc-detail">
      <button onClick={onBack}
              data-testid="me-cc-detail-back"
              className="text-[11px] uppercase tracking-[0.14em] text-[#5C5A55] hover:text-[#1A1A1A] inline-flex items-center gap-1">
        <ArrowLeft size={11}/>Back to tickets
      </button>

      <div className="rounded-md border border-[#E5E2D9] bg-white p-4">
        <div className="flex items-center gap-2 flex-wrap mb-2">
          <span className="font-mono text-sm font-semibold">{ticket.ticket_no}</span>
          <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.14em] rounded font-semibold ${st.bg} ${st.fg}`}>
            {st.label}
          </span>
          {ticket.priority === "high" && (
            <span className="px-2 py-0.5 text-[9px] uppercase tracking-[0.14em] rounded bg-[#F4C7B9] text-[#7A2E18] font-semibold">
              high priority
            </span>
          )}
        </div>
        <div className="text-sm text-[#1A1A1A] whitespace-pre-wrap">{ticket.issue}</div>
        <div className="text-[10px] text-[#8A8780] mt-2">
          Filed on {new Date(ticket.created_at).toLocaleString()}
        </div>
        {isDone && (ticket.resolved_at || ticket.closed_at) && (
          <div className="text-[10px] text-[#DC2626] mt-0.5">
            <CheckCircle size={10} weight="fill" className="inline-block mr-0.5"/>
            Marked {ticket.status} on {new Date(ticket.resolved_at || ticket.closed_at).toLocaleDateString()}
          </div>
        )}
        {isDone && (data.rating_enabled || ticket.customer_rating) && (
          <TicketRating ticket={ticket} onRated={(cr) => setData((d) => ({ ...d, ticket: { ...d.ticket, customer_rating: cr } }))}/>
        )}
        {ticket.resolution && (
          <div className="mt-2 p-2 rounded bg-[#FEE2E2] border border-[#FEE2E2] text-[12px]">
            <div className="text-[9px] uppercase tracking-[0.14em] font-semibold text-[#7F1D1D] mb-0.5">
              Our resolution
            </div>
            <div className="text-[#7F1D1D] whitespace-pre-wrap">{ticket.resolution}</div>
          </div>
        )}
      </div>

      {/* Replies thread */}
      <div>
        <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-1.5">
          Messages from our team · {replies.length}
        </div>
        {replies.length === 0 ? (
          <div className="rounded-md border border-dashed border-[#E5E2D9] p-4 text-center">
            <div className="text-[12px] text-[#8A8780]">
              No messages yet. Our team will respond here as soon as we look into your ticket.
            </div>
          </div>
        ) : (
          <div className="space-y-1.5" data-testid="me-cc-reply-list">
            {replies.map(r => (
              <div key={r.id} className="flex justify-start"
                   data-testid={`me-cc-reply-${r.id}`}>
                <div className="max-w-[85%] rounded-2xl rounded-bl-none bg-white border border-[#FEE2E2] px-3 py-2 text-[13px]">
                  <div className="text-[9px] uppercase tracking-[0.12em] font-semibold text-[#DC2626] mb-0.5">
                    {r.author_name || "Rescigo team"}
                  </div>
                  <div className="whitespace-pre-wrap leading-snug">{r.body}</div>
                  <div className="text-[9px] mt-0.5 text-[#8A8780]">
                    {new Date(r.created_at).toLocaleString()}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
