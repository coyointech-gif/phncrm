// Iter 138 — `/me/bookings` now shows the customer's NON-waste
// service bookings (doctor / lab / ambulance / home-nursing …) plus a
// "Browse services" call-to-action. Waste pickup bookings have their
// own page at `/me/requests` — this page intentionally does not
// duplicate them.
import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import { toast } from "sonner";
import {
  Stethoscope, TestTube, Truck, FirstAid, ArrowRight, Calendar,
  Clock, CheckCircle, XCircle, Phone, Sparkle, MapPin,
} from "@phosphor-icons/react";

const TYPE_META = {
  doctor:       { label: "Doctor consult", Icon: Stethoscope, bg: "bg-[#EEF7EC]", fg: "text-[#2D5A27]" },
  lab:          { label: "Lab test",       Icon: TestTube,    bg: "bg-[#EEF2FA]", fg: "text-[#0B2B66]" },
  ambulance:    { label: "Ambulance",      Icon: Truck,       bg: "bg-[#FDE9E4]", fg: "text-[#7A2E18]" },
  home_nursing: { label: "Home nursing",   Icon: FirstAid,    bg: "bg-[#F9E4B7]", fg: "text-[#7A5A11]" },
};

const STATUS_TONE = {
  requested:  { label: "Awaiting confirmation", tone: "text-[#7A5A11] bg-[#F9E4B7]" },
  confirmed:  { label: "Confirmed",              tone: "text-[#1A3317] bg-[#D4E0D1]" },
  in_progress:{ label: "In progress",            tone: "text-[#0B2B66] bg-[#DDE7F1]" },
  completed:  { label: "Completed",              tone: "text-[#1A3317] bg-[#D4E0D1]" },
  cancelled:  { label: "Cancelled",              tone: "text-[#7A2E18] bg-[#F4C7B9]" },
  no_show:    { label: "No show",                tone: "text-[#7A2E18] bg-[#F4C7B9]" },
};

const fmt = (iso) => {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString([], {
    day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  });
};

export default function MeBookings() {
  const [bookings, setBookings] = useState(null);
  const [filter, setFilter] = useState("all");

  const load = () => {
    custApi.get("/me/health/bookings")
      .then(r => setBookings(r.data.bookings || []))
      .catch(e => {
        setBookings([]);
        toast.error(e?.response?.data?.detail || "Could not load bookings");
      });
  };
  useEffect(() => { load(); }, []);

  const cancel = async (bid) => {
    if (!window.confirm("Cancel this booking?")) return;
    try {
      await custApi.post(`/me/health/bookings/${bid}/cancel`);
      toast.success("Booking cancelled");
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Cancel failed"); }
  };

  const filtered = useMemo(() => {
    if (!bookings) return [];
    if (filter === "all") return bookings;
    if (filter === "upcoming") {
      return bookings.filter(b => ["requested", "confirmed", "in_progress"].includes(b.status));
    }
    if (filter === "past") {
      return bookings.filter(b => ["completed", "cancelled", "no_show"].includes(b.status));
    }
    return bookings.filter(b => b.type === filter);
  }, [bookings, filter]);

  return (
    <div className="space-y-5" data-testid="me-bookings">
      <header>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#5C5A55]">
          Rescigo · Bookings
        </div>
        <h1 className="font-heading text-2xl sm:text-3xl text-[#1A1A1A] mt-1">
          Your service bookings
        </h1>
        <p className="text-sm text-[#5C5A55] mt-1 max-w-lg">
          Doctors, lab tests, ambulance and home-nursing bookings appear here.
          Waste pickups live on <Link to="/me/requests" className="text-[#2D5A27] underline">Requests</Link>.
        </p>
      </header>

      {/* Book more — non-waste service categories */}
      <div className="bg-white border border-[#E5E2D9] rounded-md p-4">
        <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] font-semibold">
              Book a new service
            </div>
            <div className="text-[11px] text-[#8A8780] mt-0.5">
              Choose a category to see verified partners near you.
            </div>
          </div>
          <Link to="/me/services"
                data-testid="me-book-see-all"
                className="text-xs text-[#2D5A27] inline-flex items-center gap-1 hover:underline">
            See all services <ArrowRight size={11}/>
          </Link>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {Object.entries(TYPE_META).map(([key, meta]) => {
            const Icon = meta.Icon;
            return (
              <Link key={key} to={`/me/services/${key}`}
                    data-testid={`me-book-tile-${key}`}
                    className={`${meta.bg} border border-[#E5E2D9] rounded-md p-3 hover:shadow-md transition-shadow`}>
                <Icon size={22} weight="duotone" className={meta.fg}/>
                <div className={`text-sm font-medium mt-2 ${meta.fg}`}>{meta.label}</div>
              </Link>
            );
          })}
        </div>
      </div>

      {/* Filter chips */}
      <div className="flex items-center gap-1.5 overflow-x-auto">
        {[
          ["all", "All"], ["upcoming", "Upcoming"], ["past", "Past"],
          ["doctor", "Doctor"], ["lab", "Lab"], ["ambulance", "Ambulance"], ["home_nursing", "Nursing"],
        ].map(([k, lbl]) => (
          <button key={k} onClick={() => setFilter(k)}
                  data-testid={`me-book-filter-${k}`}
                  className={`shrink-0 h-8 px-3 rounded-full text-[11px] uppercase tracking-[0.14em] font-medium ${
                    filter === k
                      ? "bg-[#2D5A27] text-white"
                      : "bg-white border border-[#E5E2D9] text-[#5C5A55] hover:bg-[#F7F6F2]"
                  }`}>{lbl}</button>
        ))}
      </div>

      {/* Bookings list */}
      {bookings === null ? (
        <div className="text-center text-[#8A8780] text-sm py-10">Loading…</div>
      ) : filtered.length === 0 ? (
        <div className="bg-white border border-dashed border-[#E5E2D9] rounded-md p-10 text-center"
             data-testid="me-book-empty">
          <Sparkle size={22} className="mx-auto text-[#8A8780] mb-2"/>
          <div className="text-sm text-[#1A1A1A]">No bookings yet.</div>
          <div className="text-[12px] text-[#8A8780] mt-1">
            Tap a service above to book your first appointment.
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          {filtered.map(b => <BookingCard key={b.id} b={b} onCancel={() => cancel(b.id)}/>)}
        </div>
      )}
    </div>
  );
}

function BookingCard({ b, onCancel }) {
  const meta = TYPE_META[b.type] || { label: b.type, Icon: Calendar, bg: "bg-[#F7F6F2]", fg: "text-[#5C5A55]" };
  const Icon = meta.Icon;
  const st = STATUS_TONE[b.status] || { label: b.status, tone: "text-[#5C5A55] bg-[#E5E2D9]" };
  const canCancel = ["requested", "confirmed"].includes(b.status);
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md p-3 sm:p-4"
         data-testid={`me-book-card-${b.id}`}>
      <div className="flex items-start gap-3">
        <div className={`shrink-0 w-10 h-10 rounded-md flex items-center justify-center ${meta.bg}`}>
          <Icon size={18} weight="duotone" className={meta.fg}/>
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <div className="font-medium text-[14px] text-[#1A1A1A]">{meta.label}</div>
            <span className={`px-1.5 py-0.5 rounded text-[9px] uppercase tracking-[0.14em] font-semibold ${st.tone}`}>
              {st.label}
            </span>
            {b.booking_no && (
              <span className="ml-auto text-[10px] font-mono text-[#8A8780]">
                #{b.booking_no}
              </span>
            )}
          </div>
          {b.partner_name && (
            <div className="text-[12px] text-[#5C5A55] mt-0.5">{b.partner_name}</div>
          )}
          <div className="mt-2 grid grid-cols-2 sm:grid-cols-3 gap-x-3 gap-y-1 text-[11px] text-[#5C5A55]">
            {(b.scheduled_at || b.slot_start) && (
              <div className="inline-flex items-center gap-1">
                <Clock size={11}/>{fmt(b.scheduled_at || b.slot_start)}
              </div>
            )}
            {b.address && (
              <div className="inline-flex items-center gap-1 col-span-2">
                <MapPin size={11}/>{b.address}
              </div>
            )}
            {b.partner_phone && (
              <div className="inline-flex items-center gap-1">
                <Phone size={11}/>
                <a href={`tel:${b.partner_phone}`} className="text-[#2D5A27]">{b.partner_phone}</a>
              </div>
            )}
          </div>
          {b.amount ? (
            <div className="text-[12px] mt-1.5 font-mono">
              <span className="text-[#8A8780]">Total </span>
              <span className="text-[#1A1A1A]">₹{Number(b.amount).toFixed(2)}</span>
              {b.payment_status && (
                <span className={`ml-2 text-[10px] uppercase tracking-[0.14em] px-1.5 py-0.5 rounded ${
                  b.payment_status === "paid"
                    ? "bg-[#D4E0D1] text-[#1A3317]"
                    : "bg-[#F4C7B9] text-[#7A2E18]"
                }`}>{b.payment_status}</span>
              )}
            </div>
          ) : null}
        </div>
      </div>
      <div className="flex items-center gap-2 mt-3 flex-wrap">
        <Link to={`/me/services/${b.type}/booking/${b.id}`}
              data-testid={`me-book-view-${b.id}`}
              className="h-8 px-3 text-[11px] font-medium bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md inline-flex items-center gap-1">
          View details <ArrowRight size={11}/>
        </Link>
        {canCancel && (
          <button onClick={onCancel}
                  data-testid={`me-book-cancel-${b.id}`}
                  className="h-8 px-3 text-[11px] font-medium border border-[#F4C7B9] text-[#7A2E18] rounded-md inline-flex items-center gap-1 hover:bg-[#FDE9E4]">
            <XCircle size={11}/>Cancel
          </button>
        )}
        {b.status === "completed" && (
          <span className="inline-flex items-center gap-1 text-[11px] text-[#1A3317]">
            <CheckCircle size={11} weight="fill" color="#2D5A27"/>Completed
          </span>
        )}
      </div>
    </div>
  );
}
