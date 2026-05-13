import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Leaf, CurrencyInr, Package, Certificate, Calendar,
  ArrowRight, Warning, MapPin, ShoppingBag, Plus,
} from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { toast } from "sonner";

export default function MeDashboard() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState("");
  const [me, setMe] = useState(null);
  const [upcoming, setUpcoming] = useState(null);
  const [bagSummary, setBagSummary] = useState(null);
  const [reqOpen, setReqOpen] = useState(false);

  const loadBags = () => custApi.get("/me/bags/summary").then(r => setBagSummary(r.data)).catch(() => {});

  useEffect(() => {
    custApi.get("/me/summary")
      .then((r) => setS(r.data))
      .catch((e) => setErr(e?.response?.data?.detail || "Could not load"));
    custApi.get("/me").then(r => setMe(r.data)).catch(() => {});
    custApi.get("/me/next-collection-dates").then(r => setUpcoming(r.data)).catch(() => {});
    loadBags();
  }, []);

  if (err) return <div className="text-sm text-[#C25D38]">{err}</div>;
  if (!s) return <div className="text-sm text-[#8A8780]">Loading…</div>;

  const impactStr = s.impact.co2_kg > 0
    ? `${s.impact.co2_kg} kg CO₂ saved`
    : "Start segregating to earn impact";

  return (
    <div className="space-y-5" data-testid="me-dashboard">
      {/* Hero impact card */}
      <div className="rounded-xl bg-[#2D5A27] text-white p-5 relative overflow-hidden">
        <div className="absolute -right-4 -top-4 opacity-10"><Leaf size={140} weight="fill" /></div>
        <div className="text-[10px] uppercase tracking-[0.24em] opacity-80">Your green impact</div>
        <div className="font-heading text-4xl mt-1" data-testid="me-co2">{s.impact.co2_kg} <span className="text-xl opacity-80">kg CO₂</span></div>
        <div className="text-xs opacity-75 mt-1">{s.impact.kg} kg waste diverted · {s.impact.bags} bags collected</div>
        <Link to="/me/certificates" className="inline-flex items-center gap-1.5 mt-4 text-xs bg-white/15 hover:bg-white/25 transition-colors rounded-full px-3 py-1.5">
          View certificates <ArrowRight size={12} weight="bold" />
        </Link>
      </div>

      {/* Dues alert */}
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

      {/* Cross-service hub entrance — Phase 2 */}
      <Link to="/me/services" data-testid="me-more-services"
            className="group block bg-gradient-to-br from-[#0B2B66] via-[#1A4080] to-[#2D5A27] text-white rounded-xl p-5 relative overflow-hidden hover:shadow-md transition">
        <div className="absolute -right-8 -top-8 w-44 h-44 rounded-full opacity-10 bg-[#C9A227]"/>
        <div className="relative flex items-center gap-4">
          <div className="w-11 h-11 rounded-lg grid place-items-center bg-white/15 backdrop-blur">
            <ShoppingBag size={18} weight="duotone"/>
          </div>
          <div className="flex-1">
            <div className="text-[10px] uppercase tracking-[0.22em] opacity-80">More from Rescigo</div>
            <div className="font-heading text-xl leading-tight">Pharmacy · Lab · Doctor · Rental · Ambulance</div>
            <div className="text-xs opacity-80 mt-1">Browse partners and services available near you.</div>
          </div>
          <ArrowRight size={16} weight="bold" className="opacity-80 group-hover:translate-x-1 transition"/>
        </div>
      </Link>

      {/* Next pickup */}
      <div className="bg-white rounded-lg border border-[#E5E2D9] p-4" data-testid="me-next-task">        <div className="flex items-start gap-3">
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
                <Link to="/me/bookings"
                      className="inline-flex items-center gap-1.5 mt-2 text-xs text-[#2D5A27] font-medium">
                  Request pickup <ArrowRight size={10} weight="bold" />
                </Link>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Health Zone + Collection Schedule */}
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

      {/* Bag Balance card */}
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

      {/* Quick stats grid */}
      <div className="grid grid-cols-3 gap-3" data-testid="me-stats">
        <StatCard icon={Package} label="Completed" value={s.completed_tasks} />
        <StatCard icon={Certificate} label="Certificates" value={s.certificates} />
        <StatCard icon={CurrencyInr} label="Open tickets" value={s.open_tickets} />
      </div>

      {/* Quick actions */}
      <div className="grid grid-cols-2 gap-3">
        <Link to="/me/bookings" className="bg-white border border-[#E5E2D9] rounded-lg p-4 hover:border-[#2D5A27] transition-colors" data-testid="me-action-book">
          <Calendar size={20} color="#2D5A27" weight="duotone" />
          <div className="font-heading text-sm mt-2">Book pickup</div>
          <div className="text-[11px] text-[#8A8780]">On-demand or schedule</div>
        </Link>
        <Link to="/me/tracking" className="bg-white border border-[#E5E2D9] rounded-lg p-4 hover:border-[#2D5A27] transition-colors">
          <Package size={20} color="#2D5A27" weight="duotone" />
          <div className="font-heading text-sm mt-2">My pickups</div>
          <div className="text-[11px] text-[#8A8780]">History & live status</div>
        </Link>
      </div>

      {reqOpen && <BagRequestModal onClose={() => setReqOpen(false)} onCreated={() => { setReqOpen(false); loadBags(); }}/>}
    </div>
  );
}

const Tile = ({ label, value }) => (
  <div className="bg-[#F7F6F2] rounded px-2 py-1.5">
    <div className="text-[9px] uppercase tracking-[0.18em] text-[#8A8780]">{label}</div>
    <div className="font-mono font-semibold text-sm">{value ?? 0}</div>
  </div>
);

function BagRequestModal({ onClose, onCreated }) {
  const [f, setF] = useState({ waste_category: "BMW", quantity: 10, notes: "" });
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await custApi.post("/me/bag-requests", f);
      toast.success("Request submitted — admin will review");
      onCreated();
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not submit");
    }
    setBusy(false);
  };
  return (
    <div className="fixed inset-0 bg-black/40 z-50 flex items-end md:items-center justify-center p-3">
      <form onSubmit={submit} className="bg-white rounded-t-md md:rounded-md w-full max-w-md" data-testid="me-bag-req-modal">
        <div className="p-4 border-b border-[#E5E2D9]">
          <div className="font-heading text-lg">Request New Bags</div>
          <div className="text-[11px] text-[#5C5A55]">Admin will approve and assign QR-coded bags.</div>
        </div>
        <div className="p-4 space-y-3">
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Waste Category</label>
            <input value={f.waste_category} onChange={e => setF(s => ({...s, waste_category: e.target.value}))}
                   required data-testid="me-bag-req-cat"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded mt-1 text-sm"/>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Quantity</label>
            <input type="number" min="1" max="500" required value={f.quantity}
                   onChange={e => setF(s => ({...s, quantity: Number(e.target.value)}))}
                   data-testid="me-bag-req-qty"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded mt-1 text-sm font-mono"/>
          </div>
          <div>
            <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">Notes (optional)</label>
            <textarea rows={2} value={f.notes} onChange={e => setF(s => ({...s, notes: e.target.value}))}
                      data-testid="me-bag-req-notes"
                      className="w-full px-3 py-2 border border-[#E5E2D9] rounded mt-1 text-sm"/>
          </div>
        </div>
        <div className="p-4 border-t border-[#E5E2D9] flex justify-end gap-2">
          <button type="button" onClick={onClose} className="h-10 px-4 border border-[#E5E2D9] rounded text-sm">Cancel</button>
          <button type="submit" disabled={busy} data-testid="me-bag-req-submit"
                  className="h-10 px-5 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded text-sm font-medium">
            {busy ? "Submitting…" : "Submit Request"}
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
