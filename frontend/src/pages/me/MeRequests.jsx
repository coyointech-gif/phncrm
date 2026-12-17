import React, { useEffect, useMemo, useState, useRef, useCallback } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { custApi, formatErr } from "../../lib/customerApi";
import { BookingNotice } from "../../components/booking/BookingNotice";
import { toast } from "sonner";
import {
  Plus, PaperPlaneTilt, CheckCircle, XCircle, Clock, CurrencyInr,
  House, Truck, Package as PackageI, Recycle, ArrowRight, ArrowLeft,
  WarningCircle, Calendar, CaretDown, CaretUp, ShoppingBag,
  Copy, Check, ArrowsClockwise, ShieldCheck, CaretRight, MapPin, Receipt, Wallet, CreditCard,
} from "@phosphor-icons/react";
import { dmy } from "../../lib/dates";

const STATE_STYLE = {
  NEW: "bg-[#F9E4B7] text-[#7A5A11]",
  QUOTED: "bg-[#FEE2E2] text-[#7F1D1D]",
  APPROVED: "bg-[#C8E6C9] text-[#1B5E20]",
  REJECTED: "bg-[#F4C7B9] text-[#7A2E18]",
  SCHEDULED: "bg-[#BBDEFB] text-[#0D47A1]",
  IN_PROGRESS: "bg-[#F9E4B7] text-[#7A5A11]",
  COMPLETED: "bg-[#DC2626] text-white",
  CANCELLED: "bg-[#E5E2D9] text-[#5C5A55]",
};
const PRIORITY_STYLE = {
  NORMAL: "bg-[#FEE2E2] text-[#DC2626]",
  HIGH: "bg-[#F9E4B7] text-[#7A5A11]",
  URGENT: "bg-[#F4C7B9] text-[#7A2E18]",
  EMERGENCY: "bg-[#F4C7B9] text-[#7A2E18]",
  LOW: "bg-[#F7F6F2] text-[#8A8780] border border-[#E5E2D9]",
};

/**
 * Strip the "Select-all" marker we prepend to the notes/description when the
 * customer picks 'Any of these dates'. Removes the bracket block AND its
 * trailing 'Admin will notify …' sentence in a single regex sweep.
 */
function _stripAnyOfMarker(text) {
  if (!text) return text;
  // Match either (a) a leading newline + marker line, or (b) the marker at
  // the very start of the string. Preserves the newline that follows the
  // marker so surrounding lines stay joined correctly.
  return text
    .replace(/(?:\n|^)[^\n]*\[Any of:[^\]]*\][^\n]*/g, "")
    .trim();
}


// Bag-request specific status styling (independent from SR statuses so
// we don't accidentally reuse APPROVED green for a customer bag request
// that's still awaiting fulfilment).
const BAG_STATUS_STYLE = {
  pending: "bg-[#F9E4B7] text-[#7A5A11]",
  approved: "bg-[#DDE9F6] text-[#0D47A1]",
  fulfilled: "bg-[#C8E6C9] text-[#1B5E20]",
  rejected: "bg-[#F4C7B9] text-[#7A2E18]",
  cancelled: "bg-[#E5E2D9] text-[#5C5A55]",
};

// SR statuses that count as "history" — anything terminal or explicitly
// closed. Everything else (NEW / QUOTED / APPROVED / SCHEDULED /
// IN_PROGRESS + `requires_admin_confirmation`) stays active.
const TABS = [["all", "All"], ["active", "Active"], ["scheduled", "Scheduled"], ["completed", "Completed"], ["cancelled", "Cancelled"]];
const SR_HISTORY_STATES = new Set([
  "COMPLETED", "CANCELLED", "REJECTED", "DELETED",
]);
// Bag-request statuses considered "history": fulfilled (bags received),
// rejected, or cancelled. `pending` and `approved` still ride the top
// section because they need customer attention (share PIN / pay).
const BAG_HISTORY_STATES = new Set(["fulfilled", "rejected", "cancelled", "payment_failed"]);

export default function MeRequests() {
  const [srs, setSrs] = useState([]);
  const [bags, setBags] = useState([]);
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState("active");
  const [searchParams, setSearchParams] = useSearchParams();
  // Iter 70 — pull-to-refresh state. `pull` is the current drag delta
  // in px (0 = idle); `refreshing` gates concurrent reloads. Mobile
  // touch handlers below drive both.
  const [pull, setPull] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const startY = useRef(null);
  const scrollerRef = useRef(null);
  const PTR_THRESHOLD = 70;   // px pull required to trigger reload
  const PTR_MAX = 110;         // clamp so the indicator never overshoots

  const load = useCallback(async () => {
    try {
      const [a, b] = await Promise.all([
        custApi.get("/me/service-requests"),
        custApi.get("/me/bag-requests").catch(() => ({ data: [] })),
      ]);
      setSrs(a.data || []);
      setBags(b.data || []);
    } catch (e) { toast.error(formatErr(e)); }
  }, []);
  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (searchParams.get("new") === "1") {
      setOpen(true);
      searchParams.delete("new");
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  // Pull-to-refresh handlers — attached to the scroll container. Only
  // engage when the container is at scrollTop=0 so we don't hijack a
  // mid-scroll gesture. Uses passive listeners for the initial touch
  // to keep scroll snappy.
  const onTouchStart = (e) => {
    if (refreshing) return;
    const scr = scrollerRef.current;
    if (scr && scr.scrollTop > 0) return;
    startY.current = e.touches[0].clientY;
  };
  const onTouchMove = (e) => {
    if (startY.current == null || refreshing) return;
    const delta = e.touches[0].clientY - startY.current;
    if (delta <= 0) { setPull(0); return; }
    // Rubber-band: divide by 1.6 for physical feel
    const clamped = Math.min(delta / 1.6, PTR_MAX);
    setPull(clamped);
    if (delta > 4) e.preventDefault();  // stop rubber-band bounce
  };
  const onTouchEnd = async () => {
    if (refreshing) return;
    const p = pull;
    startY.current = null;
    if (p >= PTR_THRESHOLD) {
      setRefreshing(true);
      setPull(PTR_THRESHOLD);
      try { await load(); toast.success("Refreshed"); }
      finally { setRefreshing(false); setPull(0); }
    } else {
      setPull(0);
    }
  };

  const { activeSrs, activeBags } = useMemo(() => ({
    activeSrs: srs.filter(r => !SR_HISTORY_STATES.has(r.status)),
    activeBags: bags.filter(r => !BAG_HISTORY_STATES.has(r.status)),
  }), [srs, bags]);

  const groups = useMemo(() => {
    const all = [...srs.filter(r => r.status !== "DELETED").map(r => ({ kind: "sr", r })), ...bags.map(r => ({ kind: "bag", r }))];
    const st = (x) => (x.r.status || "");
    return {
      all,
      active: [...activeSrs.map(r => ({ kind: "sr", r })), ...activeBags.map(r => ({ kind: "bag", r }))],
      scheduled: all.filter(x => x.kind === "sr" && st(x) === "SCHEDULED"),
      completed: all.filter(x => st(x) === "COMPLETED" || st(x) === "fulfilled"),
      cancelled: all.filter(x => ["CANCELLED", "REJECTED", "cancelled", "rejected", "payment_failed"].includes(st(x))),
    };
  }, [srs, bags, activeSrs, activeBags]);
  // Opened from a notification: show the record and highlight it.
  const focusId = searchParams.get("focus");
  useEffect(() => {
    if (!focusId || !(srs.length || bags.length)) return;
    if (!groups.active.some((x) => x.r.id === focusId)) setTab("all");
    const t = setTimeout(() => {
      const el = document.querySelector(`[data-testid="mr-bag-${focusId}"],[data-testid="mr-sr-${focusId}"]`);
      if (!el) return;
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.classList.add("ring-2", "ring-[#E11D2E]");
      setTimeout(() => el.classList.remove("ring-2", "ring-[#E11D2E]"), 3000);
    }, 250);
    return () => clearTimeout(t);
  }, [focusId, srs.length, bags.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const showPtrIndicator = pull > 0 || refreshing;
  const ptrProgress = Math.min(pull / PTR_THRESHOLD, 1);

  if (open) return <CreateRequestWizard onClose={() => setOpen(false)} onCreated={() => { setOpen(false); load(); }}/>;

  return (
    <div
      ref={scrollerRef}
      onTouchStart={onTouchStart}
      onTouchMove={onTouchMove}
      onTouchEnd={onTouchEnd}
      onTouchCancel={onTouchEnd}
      className="space-y-4 relative touch-pan-y px-4 py-4"
      style={{ transform: pull ? `translateY(${pull}px)` : undefined,
                transition: refreshing || pull === 0 ? "transform 240ms ease" : "none" }}
      data-testid="me-requests">
      {/* Pull-to-refresh indicator — hovers above the header while
          the finger is down. Refreshing state shows a spinner. */}
      {showPtrIndicator && (
        <div className="absolute left-0 right-0 -top-10 flex items-center justify-center"
              style={{ opacity: refreshing ? 1 : ptrProgress }}
              data-testid="mr-ptr-indicator">
          <div className="h-9 w-9 rounded-full bg-white border border-[#E5E2D9] flex items-center justify-center shadow-sm">
            <ArrowsClockwise
              size={14}
              weight={refreshing ? "bold" : "regular"}
              className={refreshing ? "animate-spin text-[#DC2626]" : "text-[#5C5A55]"}
              style={{ transform: refreshing ? undefined : `rotate(${ptrProgress * 320}deg)` }}
            />
          </div>
        </div>
      )}

      <div className="flex items-start gap-3">
        <Link to="/me" aria-label="Back" data-testid="mr-page-back" className="mt-1.5 text-[#0B1340]"><ArrowLeft size={24}/></Link>
        <div className="flex-1 min-w-0">
          <h1 className="font-display font-black text-[26px] leading-tight text-[#0B1340]">My Requests</h1>
          <div className="text-[12px] text-[#6B7280]">Track and manage your service requests</div>
        </div>
        <button onClick={() => setOpen(true)} data-testid="mr-new"
                className="h-11 px-4 mt-1 inline-flex items-center gap-1.5 bg-[#E11D2E] hover:bg-[#C8102E] text-white rounded-[14px] text-[14px] font-semibold shadow-[0_8px_18px_rgba(225,29,46,0.3)] active:scale-95 transition-transform shrink-0">
          <Plus size={16} weight="bold"/>New Request
        </button>
      </div>

      <div className="flex gap-1 overflow-x-auto border-b border-[#F3F4F6] -mx-4 px-4 [scrollbar-width:none]" data-testid="mr-tabs">
        {TABS.map(([k, l]) => (
          <button key={k} type="button" onClick={() => setTab(k)} data-testid={`mr-tab-${k}`}
                  className={`relative h-11 px-3 whitespace-nowrap text-[15px] transition-colors ${tab === k ? "text-[#E11D2E] font-semibold" : "text-[#4B5563]"}`}>
            {l} <span className="ml-0.5" data-testid={`mr-tab-count-${k}`}>{groups[k].length}</span>
            {tab === k && <span className="absolute left-1 right-1 bottom-0 h-[3px] rounded-full bg-[#E11D2E]"/>}
          </button>
        ))}
      </div>

      <section data-testid={tab === "active" ? "mr-active-section" : "mr-history-list"}>
        {groups[tab].length === 0 ? (
          <div className="bg-white border border-[#F3F4F6] rounded-[22px] p-8 text-center text-sm text-[#6B7280] shadow-[0_6px_18px_rgba(17,24,39,0.05)]" data-testid="mr-empty">
            <PaperPlaneTilt size={28} className="inline-block mb-2 text-[#E11D2E] opacity-60"/><br/>
            {tab === "active" ? <>No active requests. Tap <strong>New Request</strong> to book a pickup or order bags.</> : "Nothing here yet."}
          </div>
        ) : (
          <div className="space-y-3">
            {groups[tab].map(x => x.kind === "sr" ? <SrRow key={`sr-${x.r.id}`} r={x.r}/> : <BagRow key={`br-${x.r.id}`} r={x.r}/>)}
          </div>
        )}
      </section>

    </div>
  );
}

// -----------------------------------------------------------------
// Row renderers — separate components so SR vs bag-request rows stay
// self-contained. Test IDs mr-sr-{id} and mr-bag-{id} let QA target
// them directly.
// -----------------------------------------------------------------

const titleCase = (v) => String(v || "").toLowerCase().replace(/_/g, " ").replace(/\b\w/, (c) => c.toUpperCase());

const SrRow = ({ r }) => {
  // Iter 203 — richer list card: shows package + preferred date +
  // amount + payment pill inline, so the customer sees everything
  // important without opening the detail view.
  const paid = r.paid_upfront || r.payment_status === "paid";
  const awaiting = !paid && r.razorpay_order_id;
  return (
    <Link to={`/me/tracking/${r.id}`}
          className="block bg-white border border-[#F3F4F6] rounded-[22px] p-3.5 shadow-[0_6px_20px_rgba(17,24,39,0.06)] active:scale-[0.99] transition-transform"
          data-testid={`mr-sr-${r.id}`}>
      <div className="flex items-center gap-3">
        <div className="w-14 h-14 rounded-2xl bg-[#FFF1F2] flex items-center justify-center shrink-0">
          <Truck size={28} className="text-[#E11D2E]"/>
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="font-display font-black text-[15px] text-[#0B1340]"
                   data-testid={`mr-sr-no-${r.id}`}>{r.request_no}</span>
            <span className={`text-[11px] px-2 py-0.5 rounded-full font-semibold ${r.status === "NEW" ? "bg-[#FFE4E6] text-[#E11D2E]" : STATE_STYLE[r.status] || "bg-[#E5E2D9]"}`}>{titleCase(r.status)}</span>
            {r.priority && r.priority !== "NORMAL" && (
              <span className={`text-[11px] px-2 py-0.5 rounded-full font-semibold ${r.priority === "HIGH" ? "bg-[#FEF3C7] text-[#92400E]" : PRIORITY_STYLE[r.priority] || "bg-[#E5E2D9]"}`}>{titleCase(r.priority)}</span>
            )}
            {paid && (
              <span className="text-[9px] px-1.5 py-0.5 rounded uppercase tracking-wider bg-[#C8E6C9] text-[#1B5E20] font-semibold inline-flex items-center gap-1"
                     data-testid={`mr-sr-paid-${r.id}`}>
                <CheckCircle size={9} weight="fill"/>Paid
              </span>
            )}
            {awaiting && (
              <span className="text-[9px] px-1.5 py-0.5 rounded uppercase tracking-wider bg-[#FEE9C0] text-[#7A5A11] font-semibold">
                Awaiting pay
              </span>
            )}
            {r.requires_admin_confirmation && (
              <span className="text-[9px] px-1.5 py-0.5 rounded uppercase tracking-wider bg-[#F4C7B9] text-[#7A2E18]">
                <WarningCircle size={9} className="inline mr-0.5"/>Admin review
              </span>
            )}
          </div>
          <div className="text-[15px] font-bold mt-1 truncate text-[#0B1340]">{r.package_name || "Package pending"}</div>
          <div className="text-[13px] text-[#4B5563] mt-0.5 flex items-center gap-1.5">
            <Calendar size={15}/>
            {r.preferred_date
              ? new Date(r.preferred_date).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })
              : r.scheduled_date ? <>Scheduled <strong>{dmy(r.scheduled_date)}</strong></> : "Date pending"}
            {r.preferred_slot && <span> · {r.preferred_slot}</span>}
            {r.preferred_date && r.scheduled_date && r.scheduled_date !== r.preferred_date && (
              <span> · <strong>{dmy(r.scheduled_date)}</strong></span>
            )}
          </div>
        </div>
        <div className="text-right shrink-0">
          {(r.payable_total != null || r.quote_amount) && (
            <div className="font-display font-black text-[18px] text-[#0B1340]" data-testid={`mr-sr-amount-${r.id}`}>
              ₹{Number(r.payable_total ?? r.quote_amount).toFixed(0)}
            </div>
          )}
          <CaretRight size={18} className="text-[#6B7280] ml-auto mt-2"/>
        </div>
      </div>
    </Link>
  );
};

const COLOR_SWATCH = {
  yellow: "#F5C518", blue: "#1E5FA0", red: "#C0392B",
  white: "#F4F4F4", black: "#1A1A1A", grey: "#7A7A7A",
};

const BagRow = ({ r }) => {
  const paid = r.payment_status === "paid";
  const needsPay = r.payment_mode === "online" && !paid && r.payment_link_url && r.status !== "cancelled" && r.status !== "rejected";
  const showPin = r.delivery_pin && r.status !== "fulfilled" && r.status !== "rejected" && r.status !== "cancelled";
  // Iter 70 — Copy PIN affordance. Falls back gracefully when the
  // Clipboard API is unavailable (older WebViews) via a hidden
  // textarea + execCommand trick.
  const [copied, setCopied] = useState(false);
  const copyPin = async () => {
    if (!r.delivery_pin) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(r.delivery_pin);
      } else {
        const ta = document.createElement("textarea");
        ta.value = r.delivery_pin;
        ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select(); document.execCommand("copy");
        document.body.removeChild(ta);
      }
      setCopied(true);
      toast.success("PIN copied");
      setTimeout(() => setCopied(false), 1600);
    } catch {
      toast.error("Couldn't copy — long-press to copy manually.");
    }
  };
  return (
    <div className="bg-white border border-[#F3F4F6] rounded-[22px] p-3.5 shadow-[0_6px_20px_rgba(17,24,39,0.06)]"
          data-testid={`mr-bag-${r.id}`}>
      <div className="flex items-start gap-3">
        <div className="w-14 h-14 rounded-2xl bg-[#FFF7ED] flex items-center justify-center shrink-0">
          <ShoppingBag size={26} className="text-[#E11D2E]"/>
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-display font-black text-[15px] text-[#0B1340]"
                  data-testid={`mr-bag-no-${r.id}`}>{r.request_no || r.id.slice(0, 8)}</span>
            <span className={`text-[11px] px-2 py-0.5 rounded-full font-semibold ${BAG_STATUS_STYLE[r.status] || "bg-[#E5E2D9]"}`}>{r.status === "awaiting_payment" ? "awaiting payment · not placed yet" : r.status === "payment_failed" ? "payment not completed · not placed" : r.status}</span>
            {paid && <span className="text-[9px] px-2 py-0.5 rounded uppercase tracking-wider bg-[#C8E6C9] text-[#1B5E20]">Paid</span>}
            {!paid && r.payment_mode === "cod" && r.status !== "fulfilled" && (
              <span className="text-[9px] px-2 py-0.5 rounded uppercase tracking-wider bg-[#F7F6F2] text-[#5C5A55]">COD</span>
            )}
            {!paid && r.payment_mode === "online" && r.status !== "fulfilled" && (
              <span className="text-[9px] px-2 py-0.5 rounded uppercase tracking-wider bg-[#F4C7B9] text-[#7A2E18]">Unpaid</span>
            )}
          </div>
          <div className="text-[15px] font-bold text-[#0B1340] mt-1 flex items-center gap-1.5">
            {r.colour_code && (
              <span className="w-3 h-3 rounded-full border border-black/10"
                    style={{ background: COLOR_SWATCH[r.colour_code] || "#7A7A7A" }}/>
            )}
            {r.quantity} × {r.waste_category}{r.colour_code ? ` · ${r.colour_code.toUpperCase()}` : ""}
          </div>
          <div className="text-[11px] text-[#8A8780]">
            {r.total_amount != null && <>₹{Number(r.total_amount).toFixed(2)} · </>}
            {r.created_at ? new Date(r.created_at).toLocaleString(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : ""}
          </div>
          <div className="mt-2 flex items-center gap-2 flex-wrap">
            {showPin && (
              <div className="inline-flex items-center gap-1.5 bg-[#F9F0D6] border border-[#F5C518]/60 rounded px-2 py-1"
                    data-testid={`mr-bag-pin-${r.id}`}>
                <span className="text-[9px] uppercase tracking-[0.16em] text-[#7A5A11] font-semibold">PIN</span>
                <span className="font-mono text-sm text-[#1A1A1A] tracking-[0.25em]">{r.delivery_pin}</span>
                <button type="button"
                        onClick={copyPin}
                        data-testid={`mr-bag-pin-copy-${r.id}`}
                        aria-label={copied ? "PIN copied" : "Copy PIN"}
                        className="ml-0.5 h-6 w-6 grid place-items-center rounded hover:bg-[#F5C518]/25 text-[#7A5A11] transition-colors">
                  {copied
                    ? <Check size={12} weight="bold" className="text-[#1B5E20]" />
                    : <Copy size={12} weight="regular" />}
                </button>
              </div>
            )}
            {needsPay && (
              <a href={r.payment_link_url} target="_blank" rel="noopener noreferrer"
                  data-testid={`mr-bag-pay-${r.id}`}
                  className="inline-flex items-center gap-1 h-8 px-3 rounded bg-[#DC2626] hover:bg-[#B91C1C] text-white text-xs font-medium">
                <CurrencyInr size={11}/>Pay now
              </a>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

// =================================================================
// CREATE REQUEST WIZARD — 4 steps
// 1. Service Type (Home / Drop)
// 2. Priority (Normal / High / Urgent)
// 3. Waste Category → Package
// 4. Date (Normal only) + Address + Notes
// =================================================================
function CreateRequestWizard({ onClose, onCreated }) {
  const [step, setStep] = useState(1);
  const [busy, setBusy] = useState(false);
  // Iter 201 · Show BOTH Confirm and Pay-and-Book buttons on Step 3
  // regardless of the tenant feature flag, since minimum ₹1000 wallet
  // balance guard now protects the booking flow either way.
  const MIN_WALLET_BALANCE = 1000;
  const [walletBalance, setWalletBalance] = useState(null);
  const [walletLoading, setWalletLoading] = useState(true);
  useEffect(() => {
    let alive = true;
    custApi.get("/me/wallet")
      .then(r => { if (alive) setWalletBalance(Number(r.data?.balance || 0)); })
      .catch(() => { if (alive) setWalletBalance(0); })
      .finally(() => { if (alive) setWalletLoading(false); });
    return () => { alive = false; };
  }, []);
  const walletOK = walletBalance != null && walletBalance >= MIN_WALLET_BALANCE;
  // Iter 200 · load Razorpay Standard Checkout script once.
  const loadRazorpayScript = () => new Promise((resolve) => {
    if (window.Razorpay) return resolve(true);
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve(true);
    s.onerror = () => resolve(false);
    document.body.appendChild(s);
  });

  const submitAndPay = async () => {
    if (!f.package_id) { toast.error("Pick a package"); return; }
    // Iter 202 · Multi-date path validation.
    if (multiDateMode) {
      if (multiDates.length < 2) {
        toast.error("Pick at least 2 dates for multi-date booking");
        return;
      }
    } else if (!isHighOrEmergency && !f.preferred_date) {
      toast.error("Pick a service date"); return;
    }
    // Iter 201 · minimum wallet balance guard.
    if (!walletOK) {
      toast.error(
        `Minimum wallet balance of ₹${MIN_WALLET_BALANCE} required to book. `
        + `You have ₹${(walletBalance || 0).toFixed(0)}. Top up from Wallet.`
      );
      return;
    }
    setBusy(true);
    let created = null;      // single-date: SR row · multi-date: { booking_group_id, service_requests }
    let orderEndpoint = null;
    let verifyEndpoint = null;
    let describe = "";
    let poller = null;       // /refresh-payment fallback if the tab closes before verify
    try {
      if (multiDateMode) {
        // Iter 202 · Multi-book — creates N SRs and one Razorpay Order.
        const base = buildSrPayload();
        const payload = {
          service_category_type: base.service_category_type,
          waste_category: base.waste_category,
          service_category: base.service_category,
          address: base.address,
          description: base.description,
          package_id: base.package_id,
          photos: base.photos,
          extra_charge_ids: base.extra_charge_ids,
          preferred_slot: base.preferred_slot,
          dates: [...multiDates].sort(),
        };
        const r = await custApi.post("/me/service-requests/multi-book", payload);
        created = r.data;
        // Iter 202 fix · surface any partial failures so the customer
        // isn't silently charged for fewer dates than they picked.
        if (created.failed_count > 0) {
          const missed = (created.errors || [])
            .map(e => `${e.date} (${e.error})`).join(", ");
          toast.warning(
            `${created.created_count} of ${created.created_count + created.failed_count} dates booked — skipped: ${missed}`,
            { duration: 6000 },
          );
        } else {
          toast.success(`${created.created_count} requests created`);
        }
        orderEndpoint = `/me/service-requests/group/${created.booking_group_id}/razorpay-order`;
        verifyEndpoint = `/me/service-requests/${created.service_requests[0].id}/razorpay-verify`;
        poller = `/me/service-requests/group/${created.booking_group_id}/refresh-payment`;
        describe = `Pay & Book · ${created.created_count} dates`;
      } else {
        const payload = { ...buildSrPayload(), paid_upfront: true };
        const r = await custApi.post("/me/service-requests", payload);
        created = r.data;
        toast.success(`Request created · ${created.request_no}`);
        orderEndpoint = `/me/service-requests/${created.id}/razorpay-order`;
        verifyEndpoint = `/me/service-requests/${created.id}/razorpay-verify`;
        poller = `/me/service-requests/${created.id}/refresh-payment`;
        describe = `Pay & Book · ${created.request_no}`;
      }
      const ord = await custApi.post(orderEndpoint);
      const orderData = ord.data;
      const ok = await loadRazorpayScript();
      if (!ok || !window.Razorpay) {
        toast.error("Payment SDK failed to load. You can pay later from the request.");
        onCreated?.(created); onClose?.();
        setBusy(false); return;
      }
      const rzp = new window.Razorpay({
        key: orderData.key_id,
        amount: orderData.amount, currency: orderData.currency,
        name: "Rescigo", description: describe,
        order_id: orderData.order_id,
        prefill: orderData.prefill,
        theme: { color: "#0B2B66" },
        handler: async (resp) => {
          try {
            await custApi.post(verifyEndpoint, {
              razorpay_order_id: resp.razorpay_order_id,
              razorpay_payment_id: resp.razorpay_payment_id,
              razorpay_signature: resp.razorpay_signature,
            });
            toast.success("Payment received · slot confirmed");
          } catch (err) {
            // Verify path failed — fall back to the server-side
            // reconciler in case Razorpay already captured the payment.
            try {
              const rec = await custApi.post(poller);
              if (rec.data?.reconciled) {
                toast.success("Payment received · slot confirmed");
              } else {
                toast.error(`Payment verify failed: ${formatErr(err)}`);
              }
            } catch {
              toast.error(`Payment verify failed: ${formatErr(err)}`);
            }
          } finally {
            onCreated?.(created); onClose?.();
          }
        },
        modal: {
          ondismiss: async () => {
            // Iter 202 · Poll the server once — if the customer paid
            // but the handler never fired (tab focus lost, redirected
            // to bank), the /refresh-payment endpoint will find the
            // captured payment and flip the SR(s) to paid.
            try {
              const rec = await custApi.post(poller);
              if (rec.data?.reconciled) {
                toast.success("Payment received · slot confirmed");
              } else {
                toast.info("Payment cancelled — your request is unpaid. Pay later from My Requests.");
              }
            } catch {
              toast.info("Payment cancelled — pay later from My Requests.");
            }
            onCreated?.(created); onClose?.();
          },
        },
      });
      rzp.on("payment.failed", (evt) => {
        toast.error(`Payment failed: ${evt?.error?.description || "unknown error"}`);
      });
      rzp.open();
    } catch (e) {
      toast.error(formatErr(e));
      if (created) { onCreated?.(created); onClose?.(); }
    } finally {
      setBusy(false);
    }
  };
  const [me, setMe] = useState(null);
  const [charges, setCharges] = useState({});
  const [categories, setCategories] = useState([]);
  const [dateOptions, setDateOptions] = useState([]);
  const [packages, setPackages] = useState([]);
  const [pkgLoading, setPkgLoading] = useState(false);

  const [f, setF] = useState({
    service_category_type: "home_service",
    priority: "NORMAL",
    waste_category: "D-BMW",  // Default to D-BMW per product requirement
    package_id: "",
    preferred_date: "",
    address: "",
    description: "",
    extra_charge_ids: [],
  });
  // Iter 202 · Multi-date Pay & Book — customer picks 2-6 dates in one
  // go, we mint a single Razorpay order for the combined amount and
  // create N SRs linked by booking_group_id.
  const [multiDateMode, setMultiDateMode] = useState(false);
  const [multiDates, setMultiDates] = useState([]);
  const [extraCharges, setExtraCharges] = useState([]); // optional add-ons
  const [bill, setBill] = useState(null);
  const [zoneSnap, setZoneSnap] = useState(null);
  const [altLocations, setAltLocations] = useState([]);
  const [specialDates, setSpecialDates] = useState([]);   // upcoming rules for this zone
  // Iter 202 · dates the customer already has an active booking on
  // (same package). Used to grey these out in the multi-date grid so
  // the customer doesn't hit the duplicate-guard 400 mid-flow.
  const [bookedDates, setBookedDates] = useState(new Set());

  useEffect(() => {
    (async () => {
      try {
        const [meR, ch, cats, dates, ec, zs, alt, sp, my] = await Promise.all([
          custApi.get("/me"),
          custApi.get("/me/extra-charges"),
          custApi.get("/me/waste-categories"),
          custApi.get("/me/next-collection-dates"),
          custApi.get("/me/extra-charges-list").catch(() => ({ data: [] })),
          custApi.get("/me/zone-snapshot").catch(() => ({ data: null })),
          custApi.get("/me/alternate-locations?days=14").catch(() => ({ data: { items: [] } })),
          custApi.get("/me/special-collection-dates").catch(() => ({ data: { rules: [] } })),
          custApi.get("/me/service-requests").catch(() => ({ data: [] })),
        ]);
        setMe(meR.data);
        setF(s => ({ ...s, address: meR.data?.address || "" }));
        setCharges(ch.data || {});
        setCategories(cats.data || []);
        if (meR.data?.package_assigned && (cats.data || []).length === 1) setF((s) => ({ ...s, waste_category: cats.data[0].category }));
        setDateOptions(dates.data?.dates || []);
        setExtraCharges(ec.data || []);
        setZoneSnap(zs.data);
        setAltLocations(alt.data?.items || []);
        setSpecialDates(sp.data?.rules || []);
        // Iter 202 · build the set of already-booked dates from active
        // SRs so the multi-date grid can disable them.
        const active = ["NEW", "QUOTED", "APPROVED", "SCHEDULED", "IN_PROGRESS"];
        setBookedDates(new Set(
          (my.data || [])
            .filter(x => active.includes(x.status) && x.preferred_date)
            .map(x => x.preferred_date)
        ));
      } catch (e) { toast.error(formatErr(e)); }
    })();
  }, []);

  // Filter packages by waste_category AND service_category_type (server-side)
  useEffect(() => {
    if (!f.waste_category) { setPackages([]); return; }
    setPkgLoading(true);
    const params = new URLSearchParams();
    params.set("waste_category", f.waste_category);
    params.set("service_category_type", f.service_category_type);
    custApi.get(`/me/packages?${params.toString()}`)
      .then(r => { setPackages(r.data || []); if (me?.package_assigned && (r.data || []).length === 1) setF((s) => ({ ...s, package_id: r.data[0].id })); })
      .catch(e => toast.error(formatErr(e)))
      .finally(() => setPkgLoading(false));
  }, [f.waste_category, f.service_category_type, me?.package_assigned]);

  // Live bill preview
  useEffect(() => {
    if (!f.package_id) { setBill(null); return; }
    custApi.post("/me/preview-bill", {
      package_id: f.package_id,
      service_category_type: f.service_category_type,
      priority: f.priority,
      extra_charge_ids: f.extra_charge_ids,
    }).then(r => setBill(r.data)).catch(() => {});
  }, [f.package_id, f.service_category_type, f.priority, f.extra_charge_ids]);

  const isDrop = f.service_category_type === "drop";
  const isHighOrEmergency = !isDrop &&
    (f.priority === "HIGH" || f.priority === "URGENT" || f.priority === "EMERGENCY");
  // Skip the priority step entirely for drop service
  // Iter 198 — flat 3-step wizard (Type → Package → Confirm). Priority
  // moved into the Confirm step so it's shown alongside date, bill and
  // submit buttons.
  const totalSteps = 3;
  const stepLabel = (n) => ["Service type", "Package", "Confirm"][n - 1];

  const buildSrPayload = () => ({
    ...f,
    priority: isDrop ? "NORMAL" : f.priority,
    service_category: f.waste_category || "general",
    preferred_date: isHighOrEmergency ? null : f.preferred_date,
  });
  const submit = async () => {
    if (!f.package_id) { toast.error("Pick a package"); return; }
    if (!isHighOrEmergency && !f.preferred_date) { toast.error("Pick a service date"); return; }
    // Iter 201 · minimum wallet balance guard applies to Confirm too —
    // ensures the customer has enough on-account to settle the invoice
    // after service, matching Pay & Book's up-front assurance.
    if (!walletOK) {
      toast.error(
        `Minimum wallet balance of ₹${MIN_WALLET_BALANCE} required to book. `
        + `You have ₹${(walletBalance || 0).toFixed(0)}. Top up from Wallet.`
      );
      return;
    }
    setBusy(true);
    try {
      await custApi.post("/me/service-requests", buildSrPayload());
      toast.success(isHighOrEmergency
        ? "Request submitted — admin will confirm date"
        : "Request created");
      onCreated?.();
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  // Step navigation flow (Iter 199): step 1 = type, 2 = package,
  // 3 = confirm (dates + priority + bill + submit).
  const goNext = () => setStep(s => Math.min(s + 1, 3));
  const goBack = () => setStep(s => Math.max(s - 1, 1));
  const canNext = (
    (step === 1 && !!f.service_category_type) ||
    (step === 2 && !!f.package_id) ||
    (step === 3)
  );

  const [dues, setDues] = useState(null);
  const [bagInfoOpen, setBagInfoOpen] = useState({});
  useEffect(() => { custApi.get("/me/summary").then((r) => setDues(r.data?.dues || null)).catch(() => {}); }, []);
  const prioCharge = bill?.charges?.filter((c) => c.auto).reduce((a, c) => a + c.amount, 0) || 0;
  const otherCharges = bill?.charges?.filter((c) => !c.auto) || [];
  const zoneDates = (isDrop ? zoneSnap?.drop_dates : zoneSnap?.home_service_dates) || dateOptions;
  const fmtD = (d, o = { month: "short", day: "numeric" }) => new Date(d).toLocaleDateString("en-IN", o);
  const card = "bg-white rounded-[22px] border border-[#F1EFEC] shadow-[0_6px_22px_rgba(17,24,39,0.06)]";
  const dueAmt = Number(dues?.amount || 0);
  const baseDates = isDrop ? (zoneSnap?.drop_dates || []) : dateOptions;
  const scheduleDates = f.preferred_date && !isDrop && !baseDates.includes(f.preferred_date) && baseDates.length ? [...baseDates, f.preferred_date].sort() : baseDates;

  return (
    <div className={`px-4 pt-2 space-y-4 ${step < 3 ? "pb-24" : "pb-4"}`} data-testid="mr-wizard">
      <div className="flex items-center gap-2">
        <button type="button" onClick={step > 1 ? goBack : onClose} data-testid="mr-back" aria-label="Back"
                className="w-10 h-10 -ml-1 rounded-full grid place-items-center text-[#0B1340] active:scale-95 transition-transform"><ArrowLeft size={22}/></button>
        <div className="flex-1 text-[12px] font-semibold text-[#6B7280]" data-testid="mr-step-label">Step {step} of {totalSteps} · {stepLabel(step)}</div>
        <button type="button" onClick={onClose} data-testid="mr-close" aria-label="Close"
                className="w-10 h-10 rounded-full grid place-items-center text-[#6B7280] hover:text-[#111827]"><XCircle size={22}/></button>
      </div>

      {step === 1 && (
        <div className="space-y-4" data-testid="mr-step-type">
          <WizHero title="New Service Request" sub="Book a biomedical or hygiene waste collection service." img="/app-art/sr_step1_bin.webp"/>
          {dueAmt > 0 && (
            <section className="rounded-[22px] border border-[#FECACA] bg-gradient-to-br from-[#FFF1F2] to-[#FFF7F7] p-4 flex items-center gap-3" data-testid="mr-dues-card">
              <div className="flex-1 min-w-0 space-y-2">
                <div className="flex items-center gap-2 font-display font-black text-[18px] text-[#0B1340]"><Receipt size={22} className="text-[#E11D2E]"/>Previous Dues</div>
                <Link to="/me/dues" data-testid="mr-dues-balance" className="flex items-center gap-2 bg-white/80 rounded-xl px-3 py-2 text-[13px] text-[#111827]">
                  <CurrencyInr size={16} className="text-[#E11D2E]"/><span className="flex-1">View balance · ₹{dueAmt.toLocaleString("en-IN")}</span><CaretRight size={14}/>
                </Link>
                <Link to="/me/dues" data-testid="mr-dues-unpaid" className="flex items-center gap-2 bg-white/80 rounded-xl px-3 py-2 text-[13px] text-[#111827]">
                  <Calendar size={16} className="text-[#E11D2E]"/><span className="flex-1">Unpaid previous requests · {dues.count}</span><CaretRight size={14}/>
                </Link>
              </div>
              <Link to="/me/dues" data-testid="mr-dues-pay" className="px-4 py-3 rounded-2xl bg-[#E11D2E] text-white font-display font-bold text-[16px] shadow-[0_8px_18px_rgba(225,29,46,0.3)] active:scale-95 transition-transform">Pay Now</Link>
            </section>
          )}
          {zoneSnap && (zoneSnap.zone_name || zoneSnap.lsgd_name) && (
            <section className={`${card} p-4`} data-testid="mr-default-zone">
              <div className="flex items-center">
                <div className="flex-1 text-[14px] font-semibold text-[#6B7280]">Your default service area</div>
                <Link to="/me/profile" data-testid="mr-zone-change" className="text-[13px] font-semibold text-[#E11D2E]">Change</Link>
              </div>
              <div className="flex items-start gap-3 mt-2 pb-3 border-b border-[#F3F4F6]">
                <MapPin size={22} className="text-[#E11D2E] mt-0.5 shrink-0"/>
                <div className="min-w-0">
                  <div className="font-display font-bold text-[17px] text-[#0B1340]">{zoneSnap.zone_name || zoneSnap.lsgd_name}</div>
                  <div className="text-[12px] text-[#6B7280]">{[zoneSnap.ward_name, zoneSnap.lsgd_name].filter(Boolean).join(" · ")}</div>
                  {isDrop && zoneSnap.default_drop_location && (
                    <div className="text-[12px] text-[#374151] mt-1">Drop point: <b>{zoneSnap.default_drop_location.name}</b>
                      {zoneSnap.default_drop_location.start_time && ` · ${zoneSnap.default_drop_location.start_time}–${zoneSnap.default_drop_location.end_time}`}</div>
                  )}
                </div>
              </div>
              <div className="flex items-start gap-3 pt-3">
                <Calendar size={22} className="text-[#E11D2E] shrink-0"/>
                <div>
                  <div className="text-[14px] text-[#111827]">Upcoming {isDrop ? "drop" : "collection"} dates</div>
                  <div className="flex flex-wrap gap-2 mt-2" data-testid="mr-zone-dates">
                    {zoneDates.length ? zoneDates.slice(0, 3).map((d) => (
                      <span key={d} className="px-3 py-1.5 rounded-xl bg-[#FFF1F2] text-[#E11D2E] text-[13px] font-semibold">{fmtD(d)}</span>
                    )) : <span className="text-[12px] text-[#6B7280]">No dates yet</span>}
                  </div>
                </div>
              </div>
            </section>
          )}
          <div className="grid grid-cols-2 gap-3">
            {[{ v: "home_service", l: "Home Service", d: "We come to your door", I: House },
              { v: "drop", l: "Drop Service", d: "Drop at our centre", I: Truck }].map((opt) => {
              const on = f.service_category_type === opt.v;
              return (
                <button key={opt.v} type="button" onClick={() => setF((s) => ({ ...s, service_category_type: opt.v }))} data-testid={`mr-type-${opt.v}`}
                        className={`relative text-left p-4 rounded-[22px] border-2 transition-all active:scale-[0.98] ${on ? "border-[#E11D2E] bg-[#FFF7F7]" : "border-[#F1EFEC] bg-white"}`}>
                  <span className={`absolute top-3 right-3 w-6 h-6 rounded-full grid place-items-center ${on ? "bg-[#E11D2E] text-white" : "border-2 border-[#D1D5DB]"}`}>{on && <Check size={14} weight="bold"/>}</span>
                  <span className={`w-12 h-12 rounded-2xl grid place-items-center ${on ? "bg-[#FEE2E2] text-[#E11D2E]" : "bg-[#F3F4F6] text-[#0B1340]"}`}><opt.I size={26} weight="duotone"/></span>
                  <div className="font-display font-bold text-[17px] text-[#0B1340] mt-2">{opt.l}</div>
                  <div className="text-[12px] text-[#6B7280]">{opt.d}</div>
                </button>
              );
            })}
          </div>
          {isDrop && altLocations.length > 0 && (
            <section className={`${card} p-3`} data-testid="mr-alt-locations">
              <div className="text-[12px] font-semibold text-[#6B7280] mb-2">Other drop points · next 14 days</div>
              <div className="space-y-1.5 max-h-48 overflow-y-auto">
                {altLocations.slice(0, 12).map((al, i) => (
                  <div key={`${al.drop_location_id}-${al.date}`} data-testid={`mr-alt-${i}`} className="flex items-center gap-2 px-3 py-2 rounded-xl bg-[#F9FAFB] text-[12px]">
                    <Calendar size={13} className="text-[#E11D2E]"/><span className="font-semibold">{fmtD(al.date)}</span>
                    <span className="flex-1 truncate">{al.name}</span>{al.start_time && <span className="text-[#6B7280]">{al.start_time}</span>}
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      {step === 2 && (
        <div className="space-y-4" data-testid="mr-step-package">
          <WizHero title="Choose Waste & Package" sub={me?.package_assigned ? "Your assigned package is shown below." : "Select the type of waste and a package that suits your need."} img="/app-art/sr_step2_box.webp"/>
          {me && !me.package_assigned ? (
            <div className={`${card} p-6 text-center`} data-testid="mr-package-pending">
              <div className="mx-auto w-14 h-14 rounded-full bg-[#FFF4D6] text-[#8A5A00] grid place-items-center"><Clock size={28} weight="duotone"/></div>
              <div className="font-display font-bold text-[18px] text-[#0B1340] mt-3">Package assignment pending</div>
              <p className="text-[14px] text-[#6B7280] mt-1">Our team is setting up the right package for your premises. You can book a service as soon as it's assigned.</p>
            </div>
          ) : <>
          <div>
            <div className="font-display font-bold text-[18px] text-[#0B1340] mb-2">Waste Category</div>
            <div className="grid grid-cols-3 gap-2">
              {categories.map((c) => {
                const on = f.waste_category === c.category;
                return (
                  <button key={c.category} type="button" onClick={() => setF((s) => ({ ...s, waste_category: c.category, package_id: "" }))} data-testid={`mr-cat-${c.category}`}
                          className={`relative h-11 px-2 rounded-xl border text-[13px] inline-flex items-center justify-center gap-1.5 transition-colors ${on ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E] font-semibold" : "border-[#E5E7EB] bg-white text-[#111827]"}`}>
                    <Recycle size={15}/><span className="truncate">{c.category}</span>
                    {on && <CheckCircle size={16} weight="fill" className="shrink-0"/>}
                  </button>
                );
              })}
            </div>
          </div>
          <div>
            <div className="font-display font-bold text-[18px] text-[#0B1340] mb-2">Available Package{packages.length > 1 ? "s" : ""}</div>
            {pkgLoading ? <div className="text-sm text-[#6B7280]">Loading…</div>
              : packages.length === 0 ? (
                <div className={`${card} p-5 text-center text-[13px] text-[#6B7280]`} data-testid="mr-no-packages">No packages include {f.waste_category} yet. Try another category or contact us.</div>
              ) : (
                <div className="space-y-3">
                  {packages.map((p) => (
                    <PackageCard key={p.id} p={p} selected={f.package_id === p.id} open={!!bagInfoOpen[p.id]}
                                 onToggleInfo={() => setBagInfoOpen((o) => ({ ...o, [p.id]: !o[p.id] }))}
                                 onSelect={() => setF((s) => ({ ...s, package_id: p.id }))}/>
                  ))}
                </div>
              )}
          </div>
          </>}
        </div>
      )}

      {step === 3 && (
        <div className="space-y-4" data-testid="mr-step-confirm">
          <WizHero title="Schedule & Confirm" sub="Choose priority, service date(s) and confirm your booking." img="/app-art/sr_step3_calendar.webp"/>
          {!isDrop && (
            <div data-testid="mr-confirm-priority">
              <div className="font-display font-bold text-[18px] text-[#0B1340] mb-2">Priority</div>
              <div className="grid grid-cols-3 gap-2">
                {[["NORMAL", "Normal"], ["HIGH", "High"], ["EMERGENCY", "Emergency"]].map(([v, l]) => {
                  const on = f.priority === v; const ch = charges[v];
                  return (
                    <button key={v} type="button" onClick={() => setF((s) => ({ ...s, priority: v }))} data-testid={`mr-prio-${v}`}
                            className={`h-14 rounded-xl border-2 text-[14px] leading-tight transition-colors ${on ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E] font-semibold" : "border-[#E5E7EB] bg-white text-[#111827]"}`}>
                      <span className="inline-flex items-center gap-1">{l}{on && <CheckCircle size={16} weight="fill"/>}</span>
                      {ch && Number(ch.amount) > 0 && <span className="block text-[12px]">+₹{Number(ch.amount).toFixed(0)}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          {isHighOrEmergency ? (
            <div className="p-3 rounded-xl bg-[#FEF3C7] text-[#92400E] text-[13px] flex gap-2" data-testid="mr-admin-date-note"><Clock size={16} weight="fill"/>Our team will confirm the date for {f.priority.toLowerCase()} priority requests.</div>
          ) : (
            <>
              {!isDrop && dateOptions.length >= 2 && (
                <label className="block rounded-[18px] border border-[#BFDBFE] bg-[#EFF6FF] p-3.5 cursor-pointer" data-testid="mr-multi-date-banner">
                  <span className="flex items-start gap-2">
                    <Calendar size={20} className="text-[#1E3A8A] mt-0.5"/>
                    <span className="flex-1">
                      <span className="block font-semibold text-[15px] text-[#1E3A8A]">Pay now & schedule multiple service dates</span>
                      <span className="block text-[12px] text-[#1E3A8A]/80">Make your payment now and select multiple service dates in advance.</span>
                    </span>
                  </span>
                  <span className="mt-2 flex items-center gap-2 text-[13px] text-[#1E3A8A]" data-testid="mr-multi-date-toggle">
                    <input type="checkbox" checked={multiDateMode} className="h-4 w-4 accent-[#1E3A8A]"
                           onChange={(e) => { const on = e.target.checked; setMultiDateMode(on); setMultiDates(on && f.preferred_date ? [f.preferred_date] : []); }}/>
                    Enable multi-date booking
                  </span>
                </label>
              )}
              <div>
                <div className="flex items-center mb-2">
                  <div className="font-display font-bold text-[18px] text-[#0B1340] flex-1">{multiDateMode ? "Pick 2 or more dates" : "Service Date"}</div>
                  {multiDateMode && <span className="text-[12px] font-semibold text-[#1E3A8A]" data-testid="mr-multi-date-count">{multiDates.length} selected</span>}
                </div>
                {scheduleDates.length === 0 && specialDates.length === 0 ? (
                  <div className="p-3 rounded-xl bg-[#FEE2E2] text-[#7A2E18] text-[13px]" data-testid="mr-no-dates">
                    {isDrop ? "No drop point is mapped to your zone yet. Please contact us." : "Your zone has no schedule yet. Please contact us or choose High / Emergency."}
                  </div>
                ) : (
                  <div className="grid grid-cols-4 gap-2">
                    {scheduleDates.map((d) => {
                      const booked = bookedDates.has(d);
                      const on = multiDateMode ? multiDates.includes(d) : f.preferred_date === d;
                      const pick = () => {
                        if (booked) return;
                        if (multiDateMode) setMultiDates((cur) => (cur.includes(d) ? cur.filter((x) => x !== d) : [...cur, d].slice(0, 6)));
                        else setF((s) => ({ ...s, preferred_date: d, description: _stripAnyOfMarker(s.description) }));
                      };
                      return (
                        <button key={d} type="button" onClick={pick} disabled={booked} data-testid={`mr-date-${d}`}
                                className={`relative h-[62px] rounded-xl border-2 text-[12px] leading-tight flex flex-col items-center justify-center gap-0.5 transition-colors ${
                                  booked ? "border-[#E5E7EB] bg-[#F3F4F6] text-[#9CA3AF]" : on ? "border-[#E11D2E] bg-[#FFF1F2] text-[#0B1340] font-semibold" : "border-[#E5E7EB] bg-white text-[#111827]"}`}>
                          {on && <span className="absolute -top-2 -right-2 w-5 h-5 rounded-full bg-[#E11D2E] text-white grid place-items-center"><Check size={12} weight="bold"/></span>}
                          <Calendar size={14}/>
                          <span className={booked ? "line-through" : ""}>{fmtD(d, { weekday: "short", day: "numeric", month: "short" })}</span>
                          {booked && <span className="text-[10px]">Booked</span>}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
              {!multiDateMode && f.preferred_date && (
                <BookingNotice mode="customer" date={f.preferred_date}
                  onPick={(d) => setF((s) => ({ ...s, preferred_date: d, description: _stripAnyOfMarker(s.description) }))} />
              )}
              {specialDates.length > 0 && !isDrop && (
                <section className="rounded-[18px] border border-[#DDD6FE] bg-[#F5F3FF] p-3 space-y-2" data-testid="mr-special-dates">
                  <div className="text-[13px] font-semibold text-[#5B21B6] flex items-center gap-1.5"><Calendar size={14}/>Special collection days for your zone</div>
                  {specialDates.map((r) => {
                    const list = r.dates || [];
                    const anySel = list.length > 1 && f.preferred_date === list[0] && (f.description || "").includes(`[Any of: ${list.join(", ")}]`);
                    return (
                      <div key={r.id} className="bg-white rounded-xl p-2.5">
                        <div className="text-[13px] font-semibold text-[#111827]">{r.title}</div>
                        {r.notes && <div className="text-[12px] text-[#6B7280] whitespace-pre-wrap">{r.notes}</div>}
                        <div className="flex flex-wrap gap-1.5 mt-2">
                          {list.map((d) => (
                            <button key={d} type="button" data-testid={`mr-scd-${d}`} onClick={() => setF((s) => ({ ...s, preferred_date: d, description: _stripAnyOfMarker(s.description) }))}
                                    className={`text-[12px] px-2.5 h-8 rounded-lg border ${f.preferred_date === d && !anySel ? "bg-[#5B21B6] text-white border-[#5B21B6]" : "border-[#DDD6FE] text-[#5B21B6]"}`}>
                              {fmtD(d, { weekday: "short", day: "numeric", month: "short" })}
                            </button>
                          ))}
                        </div>
                        {list.length > 1 && (
                          <button type="button" data-testid={`mr-scd-any-${r.id}`}
                                  onClick={() => setF((s) => { const note = `[Any of: ${list.join(", ")}] Admin will notify the exact collection day.`; const ex = _stripAnyOfMarker(s.description); return { ...s, preferred_date: list[0], description: ex ? `${ex}\n${note}` : note }; })}
                                  className={`mt-2 text-[12px] px-2.5 h-8 rounded-lg border ${anySel ? "bg-[#5B21B6] text-white border-[#5B21B6]" : "border-[#5B21B6] text-[#5B21B6]"}`}>
                            {anySel ? "Any date · we'll tell you the exact day" : `Any of these ${list.length} dates`}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </section>
              )}
            </>
          )}
          <label className="block">
            <span className="text-[14px] text-[#111827]">Notes <span className="text-[#6B7280]">(Optional)</span></span>
            <textarea value={f.description} onChange={(e) => setF((s) => ({ ...s, description: e.target.value }))} rows={2} data-testid="mr-notes" placeholder="Any special instructions…"
                      className="mt-1 w-full px-3 py-2.5 border border-[#E5E7EB] rounded-xl text-[14px] focus:outline-none focus:border-[#E11D2E]"/>
          </label>
          {bill && (
            <section className={`${card} p-4 space-y-2 text-[13px]`} data-testid="mr-bill">
              <div className="font-display font-bold text-[17px] text-[#0B1340]">Payment Summary</div>
              <Row icon={PackageI} label={`Package Amount (${bill.package.name})`} value={`₹${bill.package_price.toFixed(0)}`}/>
              <Row icon={Clock} label={`Priority Charge (${titleCase(bill.priority || f.priority)})`} value={`₹${prioCharge.toFixed(0)}`} testid="mr-bill-row-priority"/>
              {otherCharges.map((ch) => <Row key={ch.id} icon={CurrencyInr} label={ch.description} value={`₹${ch.amount.toFixed(0)}`} testid={`mr-bill-row-${ch.type}`}/>)}
              <Row icon={Receipt} label="Previous Dues (paid separately)" value={dueAmt > 0 ? <Link to="/me/dues" className="text-[#E11D2E] font-semibold inline-flex items-center gap-0.5" data-testid="mr-bill-dues">₹{dueAmt.toLocaleString("en-IN")} · View <CaretRight size={12}/></Link> : "₹0"}/>
              <Row icon={Wallet} label="Wallet Balance" value={<span className="text-[#16A34A] font-semibold" data-testid="mr-bill-wallet">₹{(walletBalance || 0).toLocaleString("en-IN")}</span>}/>
              <div className="border-t border-[#F3F4F6] pt-2 flex items-center">
                <span className="flex-1 font-display font-bold text-[16px]">Total for this booking{multiDateMode && multiDates.length > 1 ? ` × ${multiDates.length}` : ""}</span>
                <span className="font-display font-black text-[22px] text-[#E11D2E]" data-testid="mr-bill-total">₹{((bill.total || 0) * (multiDateMode ? Math.max(multiDates.length, 1) : 1)).toFixed(0)}</span>
              </div>
              <div className="text-[11px] text-[#7A2E18] bg-[#FFF1F2] rounded-lg p-2 leading-snug" data-testid="mr-confirm-excess-note">Extra quantity beyond the package allowance is charged separately on the final bill after collection.</div>
            </section>
          )}
          <div className={`text-[12px] rounded-xl p-2.5 flex items-center gap-2 ${walletLoading ? "bg-[#F3F4F6] text-[#4B5563]" : walletOK ? "bg-[#ECFDF5] text-[#166534]" : "bg-[#FEE2E2] text-[#7A2E18]"}`} data-testid="mr-wallet-status">
            <Wallet size={16}/>
            <span className="flex-1">{walletLoading ? "Checking wallet balance…" : walletOK ? `Wallet ₹${(walletBalance || 0).toFixed(0)} · ready to book` : `Minimum ₹${MIN_WALLET_BALANCE} wallet balance needed · you have ₹${(walletBalance || 0).toFixed(0)}`}</span>
            {!walletLoading && !walletOK && <Link to="/me/wallet" data-testid="mr-wallet-topup-link" className="font-semibold underline">Top up</Link>}
          </div>
          <div className="grid grid-cols-2 gap-3">
            {!multiDateMode && (
              <button type="button" onClick={submit} disabled={busy || !walletOK} data-testid="mr-submit"
                      className="h-12 rounded-2xl bg-[#E11D2E] text-white font-semibold text-[15px] inline-flex items-center justify-center gap-2 shadow-[0_8px_18px_rgba(225,29,46,0.3)] disabled:opacity-40 active:scale-95 transition-transform">
                <CheckCircle size={18}/>{busy ? "Submitting…" : "Confirm Booking"}
              </button>
            )}
            <button type="button" onClick={submitAndPay} disabled={busy || !walletOK || (multiDateMode && multiDates.length < 2)} data-testid="mr-pay-book"
                    className={`h-12 rounded-2xl bg-[#0B1340] text-white font-semibold text-[15px] inline-flex items-center justify-center gap-2 disabled:opacity-40 active:scale-95 transition-transform ${multiDateMode ? "col-span-2" : ""}`}>
              <CreditCard size={18}/>{busy ? "Redirecting…" : multiDateMode ? `Pay & Book · ${multiDates.length} dates` : "Pay & Book"}
            </button>
          </div>
          <div className="text-[12px] text-[#6B7280] flex items-center justify-center gap-1.5" data-testid="mr-confirm-hint"><WarningCircle size={14} weight="fill" className="text-[#F59E0B]"/>Service confirmation is subject to slot availability.</div>
        </div>
      )}

      {step < 3 && (
        <div className="fixed z-30 bottom-[84px] left-1/2 -translate-x-1/2 w-full max-w-[460px] px-4 py-3 bg-white/95 backdrop-blur border-t border-[#F3F4F6] flex items-center gap-3" data-testid="mr-footer">
          <div className="flex-1">
            <div className="text-[14px] text-[#374151]">Step {step} of {totalSteps}</div>
            <div className="flex gap-1.5 mt-1">{[1, 2, 3].map((n) => <span key={n} className={`w-2 h-2 rounded-full ${n <= step ? "bg-[#E11D2E]" : "bg-[#E5E7EB]"}`}/>)}</div>
          </div>
          <button type="button" onClick={goNext} disabled={!canNext} data-testid="mr-next"
                  className="h-12 px-7 rounded-2xl bg-[#E11D2E] text-white font-semibold text-[16px] inline-flex items-center gap-2 shadow-[0_8px_18px_rgba(225,29,46,0.3)] disabled:opacity-40 active:scale-95 transition-transform">
            Continue <ArrowRight size={18}/>
          </button>
        </div>
      )}
    </div>
  );
}

const WizHero = ({ title, sub, img }) => (
  <section className="relative min-h-[132px] flex items-center">
    <div className="w-[62%] relative z-10">
      <h1 className="font-display font-black text-[26px] leading-[1.1] text-[#0B1340]">{title}</h1>
      <p className="mt-1.5 text-[13px] text-[#4B5563] leading-snug">{sub}</p>
    </div>
    <img src={img} alt="" className="absolute right-0 top-0 w-[38%] max-w-[170px] h-[130px] object-contain pointer-events-none"/>
  </section>
);

const Row = ({ icon: I, label, value, testid }) => (
  <div className="flex items-center gap-2" data-testid={testid}>
    <I size={16} className="text-[#6B7280] shrink-0"/><span className="flex-1 text-[#374151] truncate">{label}</span><span className="font-semibold text-[#111827]">{value}</span>
  </div>
);

const pkgAllowances = (p) => {
  if ((p.category_allowances || []).length) return p.category_allowances;
  const g = {};
  (p.items || []).forEach((i) => {
    if (i.allowed_quantity == null && i.excess_rate == null) return;
    const k = i.category || i.name || "—";
    g[k] = g[k] ? { ...g[k], allowed_quantity_kg: g[k].allowed_quantity_kg + Number(i.allowed_quantity || 0) }
      : { category: k, allowed_quantity_kg: Number(i.allowed_quantity || 0), excess_rate_per_kg: Number(i.excess_rate || 0) };
  });
  return Object.values(g);
};

function PackageCard({ p, selected, open, onToggleInfo, onSelect }) {
  const al = pkgAllowances(p);
  const isBiomed = /bio[- ]?med|d[-\s]?bmw|medical|bmw/i.test(`${p.name || ""} ${(p.waste_categories || []).join(" ")} ${(p.items || []).map((w) => w.category || "").join(" ")}`);
  return (
    <div className={`rounded-[22px] border-2 overflow-hidden transition-colors ${selected ? "border-[#E11D2E]" : "border-[#FECACA]"}`} data-testid={`mr-pkg-${p.id}`}>
      <div className="flex items-start gap-3 p-4 bg-gradient-to-r from-[#FFF1F2] to-white">
        <PackageI size={28} className="text-[#E11D2E] shrink-0" weight="duotone"/>
        <div className="flex-1 min-w-0">
          <div className="font-display font-black text-[19px] text-[#0B1340] truncate">{p.name}</div>
          <span className="inline-block mt-1 px-2.5 py-0.5 rounded-lg bg-[#FEE2E2] text-[#E11D2E] text-[11px] font-bold uppercase tracking-wider" data-testid={`mr-pkg-fulfil-${p.id}`}>{(p.service_category_type || "home_service").replace(/_/g, " ")}</span>
        </div>
        <div className="text-right shrink-0"><div className="font-display font-black text-[22px] text-[#0B1340]">₹{Number(p.price).toFixed(0)}</div><div className="text-[12px] text-[#6B7280]">onwards</div></div>
      </div>
      <div className="p-3 space-y-3">
        {p.description && <div className="text-[12px] text-[#4B5563] whitespace-pre-line px-1" data-testid={`mr-pkg-desc-${p.id}`}>{p.description}</div>}
        {al.length > 0 && (
          <div className="rounded-xl bg-[#F9FAFB] divide-y divide-[#F3F4F6]" data-testid={`mr-pkg-allowance-${p.id}`}>
            {al.map((a) => (
              <div key={a.category} className="grid grid-cols-2 gap-2 px-3 py-2">
                <div><div className="text-[11px] text-[#6B7280]">Included Quantity</div><div className="text-[13px] font-semibold text-[#111827]">{a.category} | {a.allowed_quantity_kg} kg included</div></div>
                <div className="border-l border-[#E5E7EB] pl-3"><div className="text-[11px] text-[#6B7280]">Extra Quantity Charge</div><div className="text-[14px] font-bold text-[#E11D2E]">₹{Number(a.excess_rate_per_kg || 0).toFixed(0)}/kg</div></div>
              </div>
            ))}
          </div>
        )}
        {isBiomed && (
          <div className="rounded-xl border border-[#F3F4F6]">
            <button type="button" onClick={onToggleInfo} data-testid={`mr-pkg-bag-info-${p.id}`} className="w-full flex items-start gap-2 p-3 text-left">
              <ShoppingBag size={20} className="text-[#0B1340] shrink-0"/>
              <span className="flex-1"><span className="block text-[14px] font-semibold text-[#111827]">Bag & packaging requirements</span>
                <span className="block text-[12px] text-[#6B7280]">Use a QR-coded, non-chlorinated 55-micron biohazard bag and pack the waste properly.</span></span>
              {open ? <CaretUp size={16}/> : <CaretDown size={16}/>}
            </button>
            {open && (
              <div className="px-3 pb-3 text-[12px] text-[#7A2E18] leading-snug" data-testid={`mr-pkg-biohazard-note-${p.id}`}>
                Biohazard bag and packing charges apply if the required bags are not bought from us or the waste is not packed properly. Order your bags in advance and keep the waste ready at the collection time.
              </div>
            )}
          </div>
        )}
        <button type="button" onClick={onSelect} data-testid={`mr-pkg-select-${p.id}`}
                className={`w-full h-11 rounded-xl border-2 border-[#E11D2E] font-semibold text-[15px] inline-flex items-center justify-center gap-2 transition-colors ${selected ? "bg-[#E11D2E] text-white" : "text-[#E11D2E] bg-white"}`}>
          <CheckCircle size={18} weight={selected ? "fill" : "regular"}/>{selected ? "Selected" : "Select this package"}
        </button>
      </div>
    </div>
  );
}
