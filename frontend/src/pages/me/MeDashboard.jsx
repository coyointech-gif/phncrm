import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  Leaf, CurrencyInr, Package, Certificate, Calendar,
  ArrowRight, Warning, MapPin, ShoppingBag, Plus, X,
  Microphone, Stop, Trash, Play,
} from "@phosphor-icons/react";
import { ISSUE_TAGS } from "../../lib/grievanceTags";
import { custApi } from "../../lib/customerApi";
import { toast } from "sonner";

const MOODS = [
  { key: "normal",    label: "Fine",       emoji: "🙂" },
  { key: "cool",      label: "Neutral",    emoji: "😐" },
  { key: "angry",     label: "Frustrated", emoji: "😠" },
  { key: "very_bad",  label: "Very upset", emoji: "😡" },
];

const ISSUE_TAGS_LOCAL = ISSUE_TAGS;  // re-alias for existing map calls

export default function MeDashboard() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState("");
  const [me, setMe] = useState(null);
  const [upcoming, setUpcoming] = useState(null);
  const [specialDates, setSpecialDates] = useState([]);
  const [bagSummary, setBagSummary] = useState(null);
  const [deliveryAlert, setDeliveryAlert] = useState(null);
  const [reqOpen, setReqOpen] = useState(false);

  const loadBags = () => {
    custApi.get("/me/bags/summary").then(r => setBagSummary(r.data)).catch(() => {});
    custApi.get("/me/bags/delivery-alerts")
      .then(r => setDeliveryAlert(r.data)).catch(() => {});
  };

  useEffect(() => {
    custApi.get("/me/summary")
      .then((r) => setS(r.data))
      .catch((e) => setErr(e?.response?.data?.detail || "Could not load"));
    custApi.get("/me").then(r => setMe(r.data)).catch(() => {});
    custApi.get("/me/next-collection-dates").then(r => setUpcoming(r.data)).catch(() => {});
    custApi.get("/me/special-collection-dates")
      .then(r => setSpecialDates(r.data?.rules || []))
      .catch(() => {});
    loadBags();
  }, []);

  if (err) return <div className="text-sm text-[#C25D38]">{err}</div>;
  if (!s) return <div className="text-sm text-[#8A8780]">Loading…</div>;

  const impactStr = s.impact.co2_kg > 0
    ? `${s.impact.co2_kg} kg CO₂ saved`
    : "Start segregating to earn impact";

  const nextPickup = upcoming?.next || upcoming?.rows?.[0] || null;
  const shortName  = (me?.name || "").split(" ")[0] || "there";

  return (
    <div className="font-body" data-testid="me-dashboard">
      {/* ═══════════════════════════════════════════════════════
          PRIORITY 1 · Next-pickup hero (dark green gradient card)
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 pt-4">
        <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-[#0F1F0C] via-[#1B3B18] to-[#2D5A27] text-white p-5 shadow-[0_20px_50px_rgba(15,31,12,0.20)]"
             data-testid="me-next-pickup-hero">
          <div className="absolute -top-16 -right-12 w-40 h-40 rounded-full bg-[#86D67D]/25 blur-2xl"/>
          <div className="absolute -bottom-16 -left-16 w-48 h-48 rounded-full bg-[#F97316]/15 blur-2xl"/>
          <div className="relative">
            <div className="flex items-center justify-between">
              <div className="text-[10px] uppercase tracking-[0.22em] text-white/70 font-bold">
                {nextPickup ? "Next pickup" : "No pickup scheduled"}
              </div>
              <div className="text-[10px] uppercase tracking-[0.18em] text-[#86D67D] font-bold inline-flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-[#86D67D] animate-pulse"/>Active
              </div>
            </div>
            {nextPickup ? (
              <>
                <div className="mt-2 font-display font-black text-3xl leading-tight tracking-tight" data-testid="me-next-pickup-date">
                  {new Date(nextPickup.date || nextPickup).toLocaleDateString("en-IN", { weekday: "long" })}
                </div>
                <div className="text-[13px] text-white/80 mt-0.5">
                  {new Date(nextPickup.date || nextPickup).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}
                  {nextPickup.slot ? ` · ${nextPickup.slot}` : ""}
                </div>
              </>
            ) : (
              <div className="mt-2 font-display font-bold text-xl leading-tight">
                Book a pickup or wait for the next cycle
              </div>
            )}
            <div className="mt-4 flex gap-2">
              <Link to="/me/tracking" data-testid="me-hero-track"
                    className="flex-1 h-11 rounded-full bg-[#F97316] hover:bg-[#EA580C] text-white text-sm font-bold flex items-center justify-center gap-1.5 active:scale-[0.98] transition-transform shadow-[0_10px_25px_rgba(249,115,22,0.35)]">
                <MapPin size={14} weight="fill"/>Track
              </Link>
              <button onClick={() => setReqOpen(true)} data-testid="me-hero-request"
                      className="flex-1 h-11 rounded-full bg-white/10 backdrop-blur border border-white/20 text-white text-sm font-bold flex items-center justify-center gap-1.5 active:scale-[0.98] transition-transform">
                <Plus size={14} weight="bold"/>Request
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* ═══════════════════════════════════════════════════════
          PRIORITY 2 · Big service tiles (bento grid)
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 mt-6" data-testid="me-service-tiles">
        <div className="flex items-center justify-between mb-3">
          <h2 className="font-display font-black text-lg tracking-tight text-[#0F1F0C]">Explore Rescigo</h2>
          <Link to="/me/services" className="text-[11px] font-bold text-[#F97316] uppercase tracking-widest">See all</Link>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Link to="/me/services" data-testid="me-tile-waste"
                className="relative h-40 rounded-2xl overflow-hidden group active:scale-[0.98] transition-transform"
                style={{
                  backgroundImage: `url('https://images.pexels.com/photos/34054388/pexels-photo-34054388.jpeg?auto=compress&cs=tinysrgb&w=600')`,
                  backgroundSize: "cover", backgroundPosition: "center",
                }}>
            <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/30 to-transparent"/>
            <div className="absolute bottom-0 left-0 p-4 text-white">
              <div className="text-[10px] uppercase tracking-[0.18em] font-bold text-[#86D67D]">Waste</div>
              <div className="font-display font-bold text-base leading-tight mt-0.5">Biomedical &amp; more</div>
            </div>
          </Link>
          <Link to="/me/health" data-testid="me-tile-health"
                className="relative h-40 rounded-2xl overflow-hidden group active:scale-[0.98] transition-transform"
                style={{
                  backgroundImage: `url('https://images.unsplash.com/photo-1631815590058-860e4f83c1e8?auto=format&fit=crop&w=600&q=70')`,
                  backgroundSize: "cover", backgroundPosition: "center",
                }}>
            <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/30 to-transparent"/>
            <div className="absolute bottom-0 left-0 p-4 text-white">
              <div className="text-[10px] uppercase tracking-[0.18em] font-bold text-[#FB923C]">Health</div>
              <div className="font-display font-bold text-base leading-tight mt-0.5">Home nursing, labs</div>
            </div>
          </Link>
          <button onClick={() => setReqOpen(true)} data-testid="me-tile-request"
                  className="h-24 rounded-2xl bg-white border border-green-900/5 shadow-[0_8px_24px_rgba(15,31,12,0.04)] px-4 flex items-center gap-3 active:scale-[0.98] transition-transform">
            <div className="w-10 h-10 rounded-xl bg-[#FEE7D5] text-[#F97316] flex items-center justify-center shrink-0">
              <Plus size={20} weight="bold"/>
            </div>
            <div className="text-left">
              <div className="font-display font-bold text-sm text-[#0F1F0C]">Request pickup</div>
              <div className="text-[11px] text-[#4B5563]">Special or urgent</div>
            </div>
          </button>
          <Link to="/me/dues" data-testid="me-tile-dues"
                className="h-24 rounded-2xl bg-white border border-green-900/5 shadow-[0_8px_24px_rgba(15,31,12,0.04)] px-4 flex items-center gap-3 active:scale-[0.98] transition-transform">
            <div className="w-10 h-10 rounded-xl bg-[#F0F7EF] text-[#2D5A27] flex items-center justify-center shrink-0">
              <CurrencyInr size={20} weight="bold"/>
            </div>
            <div className="text-left">
              <div className="font-display font-bold text-sm text-[#0F1F0C]">Dues</div>
              <div className="text-[11px] text-[#4B5563]">Invoices &amp; payments</div>
            </div>
          </Link>
        </div>
      </section>

      {/* ═══════════════════════════════════════════════════════
          PRIORITY 3 · Rigo concierge card
          ═══════════════════════════════════════════════════════ */}
      <section className="px-5 mt-6" data-testid="me-rigo-concierge">
        <Link to="/me/chat"
              className="block rounded-3xl bg-gradient-to-br from-[#FEF3E8] via-[#FEE7D5] to-[#FDD3AB] p-5 relative overflow-hidden active:scale-[0.99] transition-transform border border-orange-100">
          <div className="flex items-center gap-4">
            <div className="w-14 h-14 rounded-2xl bg-white shadow-md flex items-center justify-center shrink-0 relative">
              <img src="https://images.pexels.com/photos/6019019/pexels-photo-6019019.jpeg?auto=compress&cs=tinysrgb&w=200"
                   alt="Rigo" className="w-full h-full object-cover rounded-2xl"/>
              <span className="absolute -bottom-0.5 -right-0.5 w-3.5 h-3.5 rounded-full bg-[#86D67D] ring-2 ring-white"/>
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-[10px] uppercase tracking-[0.18em] font-bold text-[#EA580C]">Rigo says hi</div>
              <div className="font-display font-bold text-base text-[#0F1F0C] mt-0.5">
                Hey {shortName}, need anything?
              </div>
              <div className="text-[12px] text-[#4B5563] mt-0.5 line-clamp-1">
                Book pickups, check dues, or ask a question — I&apos;m here.
              </div>
            </div>
            <ArrowRight size={16} weight="bold" className="text-[#F97316]"/>
          </div>
        </Link>
      </section>

      {/* ── Divider label ── */}
      <div className="px-5 mt-8 mb-3">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#9CA3AF] font-bold">Your account</div>
      </div>

      <div className="space-y-5 px-5">
      {/* Iter 72 — bag-delivery-pending alert kept dormant */}

      {/* Health Zone + upcoming below (existing) */}

      {/* 2. Your Health Zone + Collection Schedule */}
      {(me || upcoming) && (
        <div className="bg-white rounded-lg border border-[#E5E2D9] p-4" data-testid="me-zone-card">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-md bg-[#D4E0D1] flex items-center justify-center shrink-0">
              <MapPin size={18} color="#2D5A27" weight="fill" />
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-[11px] uppercase tracking-[0.18em] text-[#8A8780]">Your Health Zone</div>
              <div className="font-heading text-lg text-[#1A1A1A]" data-testid="me-zone-name">
                {me?.zone_name || <span className="text-[#C25D38] text-sm">⚠ Not mapped</span>}
              </div>
              {me?.ward_name && (
                <div className="text-xs text-[#5C5A55]">
                  {me.ward_name}{me.lsgd_name ? ` · ${me.lsgd_name}` : ""}
                </div>
              )}
              {upcoming && (upcoming.schedule_days || []).length > 0 && (
                <div className="mt-3">
                  <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mb-1.5">Collection days</div>
                  <div className="flex flex-wrap gap-1">
                    {upcoming.schedule_days.map(d => (
                      <span key={d} className="inline-block text-[10px] px-2 py-0.5 bg-[#D4E0D1]/40 text-[#2D5A27] rounded-full capitalize">
                        {d.slice(0, 3)}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {upcoming && (upcoming.dates || []).length > 0 && (
                <div className="mt-3">
                  <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mb-1.5">Next pickups</div>
                  <div className="flex flex-wrap gap-1">
                    {upcoming.dates.slice(0, 3).map(d => (
                      <span key={d} className="inline-block text-[10px] font-mono px-2 py-0.5 border border-[#E5E2D9] rounded" data-testid={`me-next-${d}`}>
                        {d}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {upcoming?.warning && (
                <div className="mt-2 text-[11px] text-[#C25D38] inline-flex items-center gap-1">
                  <Warning size={11}/>{upcoming.warning}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* 3. Next pickup */}
      <div className="bg-white rounded-lg border border-[#E5E2D9] p-4" data-testid="me-next-task">
        <div className="flex items-start gap-3">
          <div className="w-10 h-10 rounded-md bg-[#D4E0D1] flex items-center justify-center">
            <Calendar size={18} color="#2D5A27" weight="fill" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="text-[11px] uppercase tracking-[0.18em] text-[#8A8780]">Next pickup</div>
            {s.next_task ? (
              <>
                <div className="font-heading text-lg text-[#1A1A1A]">{s.next_task.date}</div>
                <div className="text-xs text-[#5C5A55] capitalize">Status: {s.next_task.status.replace("_", " ")}</div>
                <Link to={`/me/tracking/${s.next_task.id}`}
                      className="inline-flex items-center gap-1.5 mt-2 text-xs text-[#2D5A27] font-medium">
                  Track pickup <ArrowRight size={10} weight="bold" />
                </Link>
              </>
            ) : (
              <>
                <div className="font-heading text-lg text-[#1A1A1A]">No scheduled task</div>
                <Link to="/me/requests?new=1"
                      className="inline-flex items-center gap-1.5 mt-2 text-xs text-[#2D5A27] font-medium">
                  Request pickup <ArrowRight size={10} weight="bold" />
                </Link>
              </>
            )}
          </div>
        </div>
      </div>

      {/* 4. Book next pickup + My pickups */}
      <div className="grid grid-cols-2 gap-3">
        <Link to="/me/requests?new=1" className="bg-white border border-[#E5E2D9] rounded-lg p-4 hover:border-[#2D5A27] transition-colors" data-testid="me-action-book">
          <Calendar size={20} color="#2D5A27" weight="duotone" />
          <div className="font-heading text-sm mt-2">Book next pickup</div>
          <div className="text-[11px] text-[#8A8780]">Create a service request</div>
        </Link>
        <Link to="/me/tracking" className="bg-white border border-[#E5E2D9] rounded-lg p-4 hover:border-[#2D5A27] transition-colors" data-testid="me-action-pickups">
          <Package size={20} color="#2D5A27" weight="duotone" />
          <div className="font-heading text-sm mt-2">My pickups</div>
          <div className="text-[11px] text-[#8A8780]">History & live status</div>
        </Link>
      </div>

      {/* 5. Bag Balance */}
      {bagSummary && (
        <div className="bg-white rounded-lg border border-[#E5E2D9] p-4" data-testid="me-bag-card">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-md bg-[#F9E4B7] flex items-center justify-center shrink-0">
              <ShoppingBag size={18} color="#7A5A11" weight="fill"/>
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center justify-between mb-1">
                <div>
                  <div className="text-[11px] uppercase tracking-[0.18em] text-[#8A8780]">Bag Balance</div>
                  <div className="font-heading text-2xl text-[#1A1A1A]" data-testid="me-bag-available">
                    {bagSummary.available_bags}
                    <span className="text-xs text-[#8A8780] ml-2">available</span>
                  </div>
                </div>
                <button onClick={() => setReqOpen(true)} data-testid="me-bag-request"
                        className="h-9 px-3 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded text-xs inline-flex items-center gap-1.5">
                  <Plus size={12}/>Request Bags
                </button>
              </div>
              <div className="grid grid-cols-3 gap-2 text-center mt-2">
                <Tile label="Assigned" value={bagSummary.total_assigned}/>
                <Tile label="Collected" value={bagSummary.total_collected}/>
                <Tile label="Pending" value={bagSummary.pending_requests}/>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 6. Dues */}
      {s.dues.count > 0 && (
        <Link to="/me/dues" className="block">
          <div className="bg-white border border-[#F4C7B9] rounded-lg p-4 flex items-center gap-3" data-testid="me-dues-alert">
            <div className="w-10 h-10 rounded-md bg-[#C25D38]/10 flex items-center justify-center">
              <Warning size={18} color="#C25D38" weight="fill" />
            </div>
            <div className="flex-1">
              <div className="text-[11px] uppercase tracking-[0.18em] text-[#C25D38]">Outstanding dues</div>
              <div className="font-heading text-lg text-[#1A1A1A]">₹{s.dues.amount.toFixed(2)}</div>
              <div className="text-xs text-[#5C5A55]">{s.dues.count} unpaid invoice{s.dues.count > 1 ? "s" : ""}</div>
            </div>
            <ArrowRight size={16} weight="bold" className="text-[#5C5A55]" />
          </div>
        </Link>
      )}

      {/* 7. Completed · 8. Certificates · 9. Open tickets */}
      <div className="grid grid-cols-3 gap-3" data-testid="me-stats">
        <StatCard icon={Package} label="Completed" value={s.completed_tasks} />
        <StatCard icon={Certificate} label="Certificates" value={s.certificates} />
        <StatCard icon={CurrencyInr} label="Open tickets" value={s.open_tickets} />
      </div>

      {/* Grievance quick-launch — customer-scoped ticket flow */}
      <GrievanceLauncher />

      {/* 9b. Special Collection Days — surfaces only when this customer's
              zone has an upcoming ad-hoc drive scheduled by the admin. */}
      {specialDates.length > 0 && (
        <div className="rounded-xl border border-[#2D5A27]/25 bg-[#EDF7EA] p-4"
             data-testid="me-special-dates">
          <div className="flex items-center gap-2 mb-3">
            <Calendar size={16} weight="fill" className="text-[#2D5A27]" />
            <div className="text-[11px] uppercase tracking-[0.18em] text-[#1A3317] font-semibold">
              Special collection days for your area
            </div>
          </div>
          <div className="space-y-3">
            {specialDates.map(r => (
              <div key={r.id} className="bg-white rounded-md border border-[#2D5A27]/15 p-3">
                <div className="font-semibold text-sm text-[#1A1A1A]">{r.title}</div>
                {r.notes && (
                  <div className="text-xs text-[#5C5A55] mt-0.5 whitespace-pre-wrap">{r.notes}</div>
                )}
                <div className="flex flex-wrap gap-1.5 mt-2">
                  {r.dates.slice(0, 6).map(d => (
                    <span key={d} className="text-[11px] font-mono bg-[#2D5A27] text-white px-2 py-0.5 rounded">
                      {formatSpecialDate(d)}
                    </span>
                  ))}
                  {r.dates.length > 6 && (
                    <span className="text-[11px] text-[#5C5A55] self-center">+{r.dates.length - 6} more</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 10. Your Green Impact — hero moved to the bottom so daily
             action items (dues, pickups, bags) get top-of-fold
             priority. It's still the emotional payoff. */}
      <div className="rounded-xl bg-[#2D5A27] text-white p-5 relative overflow-hidden">
        <div className="absolute -right-4 -top-4 opacity-10"><Leaf size={140} weight="fill" /></div>
        <div className="text-[10px] uppercase tracking-[0.24em] opacity-80">Your green impact</div>
        <div className="font-heading text-4xl mt-1" data-testid="me-co2">{s.impact.co2_kg} <span className="text-xl opacity-80">kg CO₂</span></div>
        <div className="text-xs opacity-75 mt-1">{s.impact.kg} kg waste diverted · {s.impact.bags} bags collected</div>
        <Link to="/me/certificates" className="inline-flex items-center gap-1.5 mt-4 text-xs bg-white/15 hover:bg-white/25 transition-colors rounded-full px-3 py-1.5">
          View certificates <ArrowRight size={12} weight="bold" />
        </Link>
      </div>

      {reqOpen && <BagRequestModal onClose={() => setReqOpen(false)} onCreated={() => { setReqOpen(false); loadBags(); }}/>}
      </div>
    </div>
  );
}

const Tile = ({ label, value }) => (
  <div className="bg-[#F7F6F2] rounded px-2 py-1.5">
    <div className="text-[9px] uppercase tracking-[0.18em] text-[#8A8780]">{label}</div>
    <div className="font-mono font-semibold text-sm">{value ?? 0}</div>
  </div>
);

function formatSpecialDate(iso) {
  try {
    const d = new Date(iso + "T00:00:00");
    const day = d.getDate().toString().padStart(2, "0");
    const mon = d.toLocaleString("en-US", { month: "short" });
    const wd = d.toLocaleString("en-US", { weekday: "short" });
    return `${wd} · ${day} ${mon}`;
  } catch { return iso; }
}

const BAG_REQUEST_ACK_VERSION = "2026-07-11-v1";
const BMW_PALETTE = [
  { v: "yellow", label: "Yellow", swatch: "#F5C518" },
  { v: "blue",   label: "Blue",   swatch: "#1E5FA0" },
  { v: "red",    label: "Red",    swatch: "#C0392B" },
  { v: "white",  label: "White",  swatch: "#F4F4F4" },
];
const GEN_PALETTE = [
  { v: "black",  label: "Black",  swatch: "#1A1A1A" },
  { v: "grey",   label: "Grey",   swatch: "#7A7A7A" },
];
const QTY_OPTIONS = [10, 20, 50, 100];

function BagRequestModal({ onClose, onCreated }) {
  const [f, setF] = useState({
    waste_category: "BMW", colour_code: "yellow",
    quantity: 10, notes: "",
    acknowledged: true,
    payment_mode: "cod",
  });
  const [busy, setBusy] = useState(false);
  const [showFull, setShowFull] = useState(false);
  const [pricing, setPricing] = useState(null);       // {unit_price,total}
  const [result, setResult] = useState(null);         // post-submit result
  const [checking, setChecking] = useState(false);
  const palette = f.waste_category === "BMW" ? BMW_PALETTE : GEN_PALETTE;
  useEffect(() => {
    if (!palette.some(c => c.v === f.colour_code)) {
      setF(s => ({ ...s, colour_code: palette[0].v }));
    }
  }, [f.waste_category, palette, f.colour_code]);
  // Live bill preview — hits the backend whenever inputs change.
  useEffect(() => {
    let cancelled = false;
    if (result) return; // frozen after submit
    (async () => {
      try {
        const r = await custApi.get("/me/bag-requests/pricing", {
          params: {
            waste_category: f.waste_category,
            colour_code: f.colour_code,
            quantity: f.quantity,
          },
        });
        if (!cancelled) setPricing(r.data);
      } catch { /* silent — form still works with unknown total */ }
    })();
    return () => { cancelled = true; };
  }, [f.waste_category, f.colour_code, f.quantity, result]);
  const submit = async (e) => {
    e.preventDefault();
    if (!f.acknowledged) {
      toast.error("Please accept the acknowledgement to continue.");
      return;
    }
    setBusy(true);
    try {
      const r = await custApi.post("/me/bag-requests", {
        ...f,
        acknowledgement_version: BAG_REQUEST_ACK_VERSION,
      });
      setResult(r.data);
      if (f.payment_mode === "online" && r.data.payment_link_url) {
        window.open(r.data.payment_link_url, "_blank", "noopener,noreferrer");
        toast.success("Opened payment page — complete payment to finish.");
      } else {
        toast.success(`Request ${r.data.request_no || "submitted"} — cash on delivery.`);
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not submit");
    }
    setBusy(false);
  };
  const refreshPayment = async () => {
    if (!result?.id) return;
    setChecking(true);
    try {
      const r = await custApi.post(`/me/bag-requests/${result.id}/refresh-payment`);
      if (r.data.payment_status === "paid") {
        toast.success("Payment confirmed ✓");
        setResult(s => ({ ...s, payment_status: "paid" }));
        // Let the parent refresh the request list, then close.
        setTimeout(() => { onCreated(); }, 900);
      } else {
        toast.info("Not paid yet — try again in a moment.");
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not refresh");
    }
    setChecking(false);
  };
  if (result && f.payment_mode === "online") {
    const paid = result.payment_status === "paid";
    return (
      <div className="fixed inset-0 bg-black/40 z-50 flex items-end md:items-center justify-center p-3 overflow-y-auto">
        <div className="bg-white rounded-t-md md:rounded-md w-full max-w-md my-auto" data-testid="me-bag-req-payment">
          <div className="p-4 border-b border-[#E5E2D9]">
            <div className="font-heading text-lg">
              {paid ? "Payment received" : "Complete your payment"}
            </div>
            <div className="text-[11px] text-[#5C5A55]">
              {paid ? "Your bag request is confirmed. Admin will approve and schedule delivery." : "Pay via UPI · Cards · Netbanking · Wallets on the Razorpay page."}
            </div>
          </div>
          <div className="p-4 space-y-3">
            {result.request_no && <div className="flex items-center justify-between bg-[#F7F6F2] rounded px-3 py-2" data-testid="me-bag-req-no-block">
              <div>
                <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Request no.</div>
                <div className="font-mono text-sm text-[#2D5A27]"
                      data-testid="me-bag-req-no">{result.request_no}</div>
              </div>
              <div className="text-[10px] text-[#5C5A55] text-right">
                Track this ID<br/>for your bag delivery.
              </div>
            </div>}
            <div className="bg-[#F7F6F2] rounded p-3 text-sm">
              <div className="flex justify-between"><span className="text-[#5C5A55]">Total</span><span className="font-mono font-semibold">₹{result.total_amount?.toFixed(2)}</span></div>
              <div className="flex justify-between"><span className="text-[#5C5A55]">Status</span>
                <span className={`text-[10px] font-semibold uppercase tracking-wider ${paid ? "text-[#1B5E20]" : "text-[#7A5A11]"}`}>
                  {paid ? "PAID" : "UNPAID"}
                </span>
              </div>
            </div>
            {result.delivery_pin && <div className="bg-[#F9F0D6] border border-[#F5C518]/60 rounded p-3" data-testid="me-bag-req-pin-block">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#7A5A11] font-semibold">
                Delivery PIN
              </div>
              <div className="mt-1 flex items-baseline justify-between gap-3">
                <div className="font-mono text-2xl font-bold text-[#1A1A1A] tracking-[0.35em]"
                      data-testid="me-bag-req-pin">
                  {result.delivery_pin}
                </div>
                <div className="text-[10px] text-[#7A5A11] text-right leading-tight">
                  Share this PIN with the delivery<br/>staff to complete handover.
                </div>
              </div>
            </div>}
            {!paid && result.payment_link_url && (
              <a href={result.payment_link_url} target="_blank" rel="noopener noreferrer"
                 data-testid="me-bag-req-open-pay"
                 className="h-10 flex items-center justify-center bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded text-sm font-medium">
                Open Razorpay payment page →
              </a>
            )}
          </div>
          <div className="p-4 border-t border-[#E5E2D9] flex justify-end gap-2">
            <button type="button" onClick={onCreated} className="h-10 px-4 border border-[#E5E2D9] rounded text-sm">Close</button>
            {!paid && (
              <button type="button" onClick={refreshPayment} disabled={checking}
                      data-testid="me-bag-req-refresh-pay"
                      className="h-10 px-5 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded text-sm font-medium">
                {checking ? "Checking…" : "I've paid — refresh"}
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  // COD submitted — dedicated confirmation screen (previously the form
  // just closed with a toast).
  if (result && f.payment_mode === "cod") {
    return (
      <div className="fixed inset-0 bg-black/40 z-50 flex items-end md:items-center justify-center p-3 overflow-y-auto">
        <div className="bg-white rounded-t-md md:rounded-md w-full max-w-md my-auto" data-testid="me-bag-req-cod">
          <div className="p-4 border-b border-[#E5E2D9]">
            <div className="font-heading text-lg">Request submitted ✓</div>
            <div className="text-[11px] text-[#5C5A55]">
              Cash on delivery — pay the field staff when your bags arrive.
            </div>
          </div>
          <div className="p-4 space-y-3">
            {result.request_no && <div className="flex items-center justify-between bg-[#F7F6F2] rounded px-3 py-2" data-testid="me-bag-req-no-block">
              <div>
                <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Request no.</div>
                <div className="font-mono text-sm text-[#2D5A27]"
                      data-testid="me-bag-req-no">{result.request_no}</div>
              </div>
              <div className="text-[10px] text-[#5C5A55] text-right">
                Track this ID<br/>for your bag delivery.
              </div>
            </div>}
            <div className="bg-[#F7F6F2] rounded p-3 text-sm">
              <div className="flex justify-between">
                <span className="text-[#5C5A55]">Amount due on delivery</span>
                <span className="font-mono font-semibold">₹{result.total_amount?.toFixed(2)}</span>
              </div>
            </div>
            {result.delivery_pin && <div className="bg-[#F9F0D6] border border-[#F5C518]/60 rounded p-3" data-testid="me-bag-req-pin-block">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#7A5A11] font-semibold">
                Delivery PIN
              </div>
              <div className="mt-1 flex items-baseline justify-between gap-3">
                <div className="font-mono text-2xl font-bold text-[#1A1A1A] tracking-[0.35em]"
                      data-testid="me-bag-req-pin">
                  {result.delivery_pin}
                </div>
                <div className="text-[10px] text-[#7A5A11] text-right leading-tight">
                  Share this PIN with the delivery<br/>staff to complete handover.
                </div>
              </div>
            </div>}
          </div>
          <div className="p-4 border-t border-[#E5E2D9] flex justify-end">
            <button type="button" onClick={onCreated}
                    data-testid="me-bag-req-cod-done"
                    className="h-10 px-5 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded text-sm font-medium">
              Done
            </button>
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-end md:items-center justify-center p-3 overflow-y-auto">
      <form onSubmit={submit} className="bg-white rounded-t-md md:rounded-md w-full max-w-md my-auto" data-testid="me-bag-req-modal">
        <div className="p-4 border-b border-[#E5E2D9]">
          <div className="font-heading text-lg">Request New Bags</div>
          <div className="text-[11px] text-[#5C5A55]">Admin will approve and assign QR-coded bags.</div>
        </div>
        <div className="p-4 space-y-4">
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Waste Category</label>
            <div className="grid grid-cols-2 gap-2 mt-1">
              {[{v:"BMW",l:"Biomedical (BMW)"},{v:"GENERAL",l:"General"}].map(o => (
                <button key={o.v} type="button" onClick={() => setF(s => ({...s, waste_category: o.v}))}
                        data-testid={`me-bag-req-cat-${o.v.toLowerCase()}`}
                        className={`h-10 px-3 border rounded text-sm transition-colors ${
                          f.waste_category === o.v
                            ? "bg-[#2D5A27] text-white border-[#2D5A27]"
                            : "bg-white text-[#1A1A1A] border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  {o.l}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Bag Colour · CPCB coding</label>
            <div className="flex flex-wrap gap-2 mt-1">
              {palette.map(c => (
                <button key={c.v} type="button" onClick={() => setF(s => ({...s, colour_code: c.v}))}
                        data-testid={`me-bag-req-colour-${c.v}`}
                        className={`h-10 px-3 pr-3.5 inline-flex items-center gap-2 border rounded text-sm transition-colors ${
                          f.colour_code === c.v
                            ? "border-[#2D5A27] ring-2 ring-[#2D5A27]/30"
                            : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  <span className="w-4 h-4 rounded-full border border-[#00000020]" style={{ background: c.swatch }}/>
                  {c.label}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Quantity</label>
            <div className="grid grid-cols-4 gap-2 mt-1">
              {QTY_OPTIONS.map(q => (
                <button key={q} type="button" onClick={() => setF(s => ({...s, quantity: q}))}
                        data-testid={`me-bag-req-qty-${q}`}
                        className={`h-10 border rounded text-sm font-mono transition-colors ${
                          f.quantity === q
                            ? "bg-[#2D5A27] text-white border-[#2D5A27]"
                            : "bg-white text-[#1A1A1A] border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  {q}
                </button>
              ))}
            </div>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Notes (optional)</label>
            <textarea rows={2} value={f.notes} onChange={e => setF(s => ({...s, notes: e.target.value}))}
                      data-testid="me-bag-req-notes"
                      className="w-full px-3 py-2 border border-[#E5E2D9] rounded mt-1 text-sm"/>
          </div>
          {/* Live bill preview */}
          <div className="border border-[#2D5A27]/30 rounded p-3 bg-[#EFF3EE]" data-testid="me-bag-req-bill">
            <div className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Bill preview</div>
            <div className="flex justify-between mt-1 text-sm">
              <span className="text-[#3A3A3A]">
                {pricing ? `${pricing.quantity} bags × ₹${pricing.unit_price.toFixed(2)}` : "Calculating…"}
              </span>
              <span className="font-mono font-semibold text-[#2D5A27]">
                ₹{pricing ? pricing.total.toFixed(2) : "—"}
              </span>
            </div>
          </div>
          {/* Payment mode */}
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Payment</label>
            <div className="grid grid-cols-2 gap-2 mt-1">
              {[
                {v:"online", l:"Pay online", h:"UPI · Cards · Wallets"},
                {v:"cod",    l:"Cash on delivery", h:"Pay to staff on handover"},
              ].map(o => (
                <button key={o.v} type="button" onClick={() => setF(s => ({...s, payment_mode: o.v}))}
                        data-testid={`me-bag-req-pay-${o.v}`}
                        className={`text-left p-2 border rounded transition-colors ${
                          f.payment_mode === o.v
                            ? "border-[#2D5A27] ring-2 ring-[#2D5A27]/30"
                            : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  <div className="text-sm font-medium">{o.l}</div>
                  <div className="text-[10px] text-[#5C5A55]">{o.h}</div>
                </button>
              ))}
            </div>
          </div>
          <div className="bg-[#F7F6F2] border border-[#E5E2D9] rounded p-3">
            <label className="flex items-start gap-2 cursor-pointer">
              <input type="checkbox"
                     checked={f.acknowledged}
                     onChange={e => setF(s => ({...s, acknowledged: e.target.checked}))}
                     data-testid="me-bag-req-ack"
                     className="mt-1 accent-[#2D5A27]"/>
              <span className="text-[12px] leading-snug text-[#1A1A1A]">
                I accept the <span className="font-semibold">QR-Coded Bag Request &amp; Delivery Acknowledgement</span>.
                <button type="button" onClick={() => setShowFull(v => !v)}
                        data-testid="me-bag-req-readmore"
                        className="ml-1 underline text-[#2D5A27]">
                  {showFull ? "Hide" : "Read more"}
                </button>
              </span>
            </label>
            {showFull && (
              <div className="mt-3 max-h-56 overflow-y-auto text-[11px] leading-relaxed text-[#3A3A3A] space-y-2 pr-1"
                   data-testid="me-bag-req-declaration">
                <p className="font-semibold text-[12px] text-[#1A1A1A]">QR-Coded Bag Issue Declaration</p>
                <p>I acknowledge receipt of the QR-coded waste collection bags issued by Rescigo Health. I understand and agree that:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>Each QR-coded bag carries a unique identity assigned to my customer account.</li>
                  <li>The QR-coded bags remain assigned exclusively to my registered account until officially collected by Rescigo Health.</li>
                  <li>I shall store all issued bags securely.</li>
                  <li>I shall not exchange, transfer, lend, sell, or hand over the QR-coded bags to any unauthorized person, organization, or waste collector.</li>
                  <li>I shall not tamper with, alter, remove, or damage the QR labels.</li>
                </ul>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">Customer Responsibility Before Collection</p>
                <p>Until the QR-coded bag is scanned and officially accepted by an authorized Rescigo Health collection staff, the custody and security of the bag and its contents remain entirely my responsibility.</p>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">Unauthorized Transfer</p>
                <p>I understand that handing over Rescigo-issued QR-coded bags to unauthorized individuals, agencies, or waste handlers may:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>break the digital Chain of Custody,</li>
                  <li>compromise waste traceability,</li>
                  <li>affect regulatory compliance,</li>
                  <li>result in suspension of my registration.</li>
                </ul>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">Company&rsquo;s Responsibility</p>
                <p>Rescigo Health assumes responsibility for the waste only after:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>successful QR verification,</li>
                  <li>official collection by authorized staff,</li>
                  <li>digital acceptance into the Rescigo system.</li>
                </ul>
                <p>Any loss, misuse, theft, damage, substitution, or unauthorized transfer before official collection remains the responsibility of the customer.</p>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">3. Chain of Custody Declaration</p>
                <p>I understand that the integrity of the QR-based Chain of Custody depends upon maintaining the assigned QR-coded bags without alteration. I agree that:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>only the original assigned QR bags shall be used,</li>
                  <li>no duplicate QR labels shall be created,</li>
                  <li>no QR labels shall be removed or replaced,</li>
                  <li>every collection shall be completed only through the official Rescigo platform.</li>
                </ul>
                <p>Failure to comply may result in suspension or cancellation of services.</p>
                <p className="font-semibold text-[12px] text-[#1A1A1A] pt-1">4. Digital Consent</p>
                <p>I consent to Rescigo Health:</p>
                <ul className="list-disc pl-4 space-y-0.5">
                  <li>storing my registration information,</li>
                  <li>maintaining digital waste collection records,</li>
                  <li>generating electronic certificates,</li>
                  <li>generating electronic invoices,</li>
                  <li>using QR-based tracking,</li>
                  <li>capturing GPS coordinates during collection,</li>
                  <li>recording collection timestamps,</li>
                  <li>maintaining disposal records for regulatory compliance.</li>
                </ul>
              </div>
            )}
          </div>
        </div>
        <div className="p-4 border-t border-[#E5E2D9] flex justify-end gap-2">
          <button type="button" onClick={onClose} className="h-10 px-4 border border-[#E5E2D9] rounded text-sm">Cancel</button>
          <button type="submit" disabled={busy || !f.acknowledged} data-testid="me-bag-req-submit"
                  className="h-10 px-5 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded text-sm font-medium">
            {busy ? "Submitting…" : (f.payment_mode === "online"
              ? `Pay ₹${pricing ? pricing.total.toFixed(2) : "—"} & submit`
              : "Submit — pay on delivery")}
          </button>
        </div>
      </form>
    </div>
  );
}

const StatCard = ({ icon: Icon, label, value }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-lg p-3">
    <Icon size={16} color="#5C5A55" weight="duotone" />
    <div className="font-heading text-2xl mt-1.5">{value}</div>
    <div className="text-[10px] uppercase tracking-[0.16em] text-[#8A8780] leading-tight">{label}</div>
  </div>
);

export function GrievanceLauncher({ triggerText, initialOpen = false, hideButton = false, onSubmitted }) {
  const [open, setOpen] = useState(initialOpen);
  const [mood, setMood] = useState("normal");
  const [tags, setTags] = useState([]);
  const [issue, setIssue] = useState("");
  const [busy, setBusy] = useState(false);
  // Iter 115 — voice grievance state
  const [voiceBlob, setVoiceBlob] = useState(null);
  const [voiceId, setVoiceId] = useState(null);
  const [voiceUploading, setVoiceUploading] = useState(false);

  const toggleTag = (t) =>
    setTags(cur => cur.includes(t) ? cur.filter(x => x !== t) : [...cur, t]);

  const reset = () => {
    setMood("normal"); setTags([]); setIssue("");
    setVoiceBlob(null); setVoiceId(null); setVoiceUploading(false);
  };
  const submit = async () => {
    if (!issue.trim() || issue.trim().length < 3) {
      toast.error("Please describe your grievance"); return;
    }
    setBusy(true);
    try {
      // If a voice blob is captured but not yet uploaded, upload now.
      let vid = voiceId;
      if (voiceBlob && !vid) {
        setVoiceUploading(true);
        const fd = new FormData();
        fd.append("file", voiceBlob, "grievance-voice.webm");
        // Let axios set the multipart boundary automatically —
        // manually setting Content-Type strips the boundary and
        // FastAPI rejects the upload.
        const up = await custApi.post("/me/grievance/voice", fd);
        vid = up.data.voice_id;
        setVoiceId(vid);
        setVoiceUploading(false);
      }
      const r = await custApi.post("/me/grievance", {
        issue: issue.trim(), mood, tags,
        voice_id: vid || null,
      });
      toast.success(`Grievance submitted · ${r.data.ticket_no || "Thanks"}`);
      reset(); setOpen(false);
      if (typeof onSubmitted === "function") onSubmitted();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Failed to submit");
      setVoiceUploading(false);
    }
    setBusy(false);
  };

  return (
    <>
      {!hideButton && (
        <button data-testid="me-grievance-btn" onClick={() => setOpen(true)}
                className="w-full rounded-xl border-2 border-dashed border-[#C25D38]/40 bg-[#FFF6F2] hover:bg-[#FEE7DC] p-4 text-left transition-colors">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-full bg-[#C25D38]/15 text-[#C25D38] flex items-center justify-center text-xl">
              <Warning size={22} weight="fill" />
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-sm font-semibold text-[#1A1A1A]">{triggerText || "Submit a grievance"}</div>
              <div className="text-[11px] text-[#5C5A55]">Tell us what went wrong — we&apos;ll open a ticket right away.</div>
            </div>
            <ArrowRight size={16} className="text-[#C25D38]" />
          </div>
        </button>
      )}

      {open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-end sm:items-center justify-center p-2 sm:p-4"
             onClick={() => setOpen(false)}>
          <div onClick={e => e.stopPropagation()}
               className="bg-white w-full sm:max-w-lg rounded-t-2xl sm:rounded-2xl shadow-xl max-h-[90vh] overflow-y-auto"
               data-testid="me-grievance-drawer">
            <div className="px-5 py-4 border-b border-[#E5E2D9] flex items-center justify-between">
              <div>
                <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Rescigo Support</div>
                <div className="font-heading text-lg text-[#1A1A1A]">Submit a grievance</div>
              </div>
              <button onClick={() => setOpen(false)}
                      data-testid="me-grievance-close"
                      className="text-[#8A8780] hover:text-[#1A1A1A]"><X size={22} /></button>
            </div>

            <div className="p-5 space-y-5">
              {/* Mood — labelled 'How you feel?' only in the customer app */}
              <div>
                <div className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] mb-2">
                  How you feel?
                </div>
                <div className="grid grid-cols-4 gap-2">
                  {MOODS.map(m => (
                    <button key={m.key}
                            data-testid={`gm-mood-${m.key}`}
                            onClick={() => setMood(m.key)}
                            className={`p-2.5 rounded-md border text-center transition-colors ${mood === m.key ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                      <div className="text-2xl leading-none">{m.emoji}</div>
                      <div className="text-[10px] mt-1">{m.label}</div>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] mb-2">
                  What&apos;s the issue about? (tap any that apply)
                </div>
                <div className="flex flex-wrap gap-1.5" data-testid="gm-tags">
                  {ISSUE_TAGS_LOCAL.map(t => (
                    <button key={t} onClick={() => toggleTag(t)}
                            data-testid={`gm-tag-${t.replace(/\s+/g,"-").toLowerCase()}`}
                            className={`text-xs px-2.5 h-8 rounded-full border transition-colors ${tags.includes(t) ? "bg-[#3B2C7F] text-white border-[#3B2C7F]" : "bg-white border-[#E5E2D9] text-[#5C5A55] hover:bg-[#F7F6F2]"}`}>
                      {t}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">
                  Describe the issue *
                </label>
                <textarea data-testid="gm-issue"
                          value={issue} onChange={e => setIssue(e.target.value)}
                          rows={5} maxLength={2000}
                          placeholder="Please share what happened — date, location, what you'd like resolved…"
                          className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md bg-white text-sm" />
                <div className="text-[10px] text-[#8A8780] mt-1 text-right">{issue.length}/2000</div>
              </div>

              {/* Iter 115 — Voice grievance */}
              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">
                  Add a voice note <span className="text-[9px] normal-case text-[#8A8780]">optional · auto-deletes in 7 days</span>
                </label>
                <VoiceRecorder
                  blob={voiceBlob}
                  onCapture={setVoiceBlob}
                  onClear={() => { setVoiceBlob(null); setVoiceId(null); }}
                  uploading={voiceUploading}
                />
              </div>
            </div>

            <div className="px-5 py-4 border-t border-[#E5E2D9] flex gap-2 justify-end">
              <button onClick={() => setOpen(false)}
                      className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm hover:bg-[#F7F6F2]">
                Cancel
              </button>
              <button data-testid="gm-submit" disabled={busy} onClick={submit}
                      className="h-10 px-5 bg-[#C25D38] hover:bg-[#A54C2C] text-white rounded-md text-sm font-medium disabled:opacity-50">
                {busy ? "Submitting…" : "Submit grievance"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}



// -------- Voice Recorder (Iter 115) --------
// Wraps browser MediaRecorder API. Enforces a 90-second cap so customers
// don't accidentally record a saga; the timer flashes when close to
// the ceiling. Emits a captured Blob upward for the parent to upload.
const MAX_VOICE_SECS = 90;
function VoiceRecorder({ blob, onCapture, onClear, uploading }) {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState(null);
  const recRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const streamRef = useRef(null);

  useEffect(() => () => {
    // Cleanup on unmount — close the mic stream if the user closed the
    // drawer mid-recording.
    if (recRef.current && recRef.current.state !== "inactive") {
      try { recRef.current.stop(); } catch { /* noop */ }
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => t.stop());
    }
    if (timerRef.current) clearInterval(timerRef.current);
  }, []);

  const start = async () => {
    setError(null);
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setError("Voice recording is not supported on this browser."); return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime })
                        : new MediaRecorder(stream);
      chunksRef.current = [];
      rec.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      rec.onstop = () => {
        const b = new Blob(chunksRef.current, { type: rec.mimeType || "audio/webm" });
        onCapture(b);
        stream.getTracks().forEach(t => t.stop());
        streamRef.current = null;
      };
      rec.start();
      recRef.current = rec;
      setRecording(true);
      setSeconds(0);
      timerRef.current = setInterval(() => {
        setSeconds(s => {
          const next = s + 1;
          if (next >= MAX_VOICE_SECS) stop();
          return next;
        });
      }, 1000);
    } catch (e) {
      setError("Microphone permission was denied. Enable it in your browser settings.");
    }
  };

  const stop = () => {
    if (recRef.current && recRef.current.state !== "inactive") {
      try { recRef.current.stop(); } catch { /* noop */ }
    }
    if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null; }
    setRecording(false);
  };

  const clearRec = () => { onClear(); setSeconds(0); setError(null); };

  const blobUrl = blob && !recording ? URL.createObjectURL(blob) : null;
  useEffect(() => () => { if (blobUrl) URL.revokeObjectURL(blobUrl); }, [blobUrl]);

  return (
    <div className="border border-[#E5E2D9] rounded-lg p-3 bg-[#FAFAF7]"
         data-testid="gm-voice-recorder">
      {!blob && !recording && (
        <button type="button" onClick={start}
                data-testid="gm-voice-start"
                className="w-full h-11 rounded-md bg-white border-2 border-dashed border-[#C25D38]/50 text-[#C25D38] hover:bg-[#FFF6F2] inline-flex items-center justify-center gap-2 text-sm font-medium">
          <Microphone size={16} weight="fill"/>Record voice note
        </button>
      )}
      {recording && (
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-[#C25D38]">
            <span className="relative flex h-3 w-3">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[#C25D38] opacity-75"/>
              <span className="relative inline-flex rounded-full h-3 w-3 bg-[#C25D38]"/>
            </span>
            <span className="text-sm font-mono">
              {String(Math.floor(seconds/60)).padStart(2,"0")}:{String(seconds%60).padStart(2,"0")}
              <span className="text-[10px] text-[#8A8780] ml-1">/ {String(Math.floor(MAX_VOICE_SECS/60))}:{String(MAX_VOICE_SECS%60).padStart(2,"0")}</span>
            </span>
          </div>
          <button type="button" onClick={stop}
                  data-testid="gm-voice-stop"
                  className="h-9 px-3 rounded-md bg-[#C25D38] hover:bg-[#A54C2C] text-white text-sm font-medium inline-flex items-center gap-1.5">
            <Stop size={13} weight="fill"/>Stop
          </button>
        </div>
      )}
      {blob && !recording && (
        <div className="flex items-center gap-2">
          <audio controls src={blobUrl} data-testid="gm-voice-playback"
                  className="flex-1 min-w-0 h-10"/>
          <button type="button" onClick={clearRec} disabled={uploading}
                  data-testid="gm-voice-clear"
                  title="Discard and re-record"
                  className="h-9 w-9 rounded-md border border-[#E5E2D9] hover:bg-[#F7F6F2] text-[#7A2E18] flex items-center justify-center disabled:opacity-50">
            <Trash size={14} weight="bold"/>
          </button>
        </div>
      )}
      {error && (
        <div className="mt-2 text-[11px] text-[#7A2E18]" data-testid="gm-voice-error">
          {error}
        </div>
      )}
      {uploading && (
        <div className="mt-2 text-[11px] text-[#5C5A55]">Uploading voice note…</div>
      )}
    </div>
  );
}
