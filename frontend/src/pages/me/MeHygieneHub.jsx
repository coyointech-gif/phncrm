import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import { MePageTitle, MeSection, MeStagger } from "./MeUI";
import {
  Recycle, ShoppingBag, Package, Truck, Clock, CheckCircle,
  PaperPlaneTilt, CaretRight, Warning, Storefront, ClipboardText,
} from "@phosphor-icons/react";

/**
 * /me/hygiene — Hygiene hub
 * Bundles the customer's hygiene-related journeys:
 *   1. Waste Management Service Requests  → new / tracking / history
 *   2. Biohazard Store                    → shop biohazard products
 *   3. Biohazard Bag Ordering             → new order / tracking / history
 */
export default function MeHygieneHub() {
  const [wm, setWm] = useState({ open_count: 0, done_count: 0, next: null });
  const [bag, setBag] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      custApi.get("/me/requests?scope=summary").then(r => r.data).catch(() => ({})),
      custApi.get("/me/bags/summary").then(r => r.data).catch(() => ({})),
    ]).then(([w, b]) => {
      setWm({
        open_count: w?.open_count ?? w?.open ?? 0,
        done_count: w?.done_count ?? w?.completed ?? 0,
        next: w?.next || null,
      });
      setBag(b || {});
      setLoading(false);
    });
  }, []);

  return (
    <div className="font-body pb-6" data-testid="me-hygiene">
      <MePageTitle
        eyebrow="Hygiene"
        title={<>Clean home,<br/><span className="text-[#DC2626]">clean conscience</span></>}
        subtitle="Waste pickups, biohazard supplies and safe disposal — all in one place."
      />

      <MeStagger stagger={40}>
        {/* ── Section 1: Waste Management ── */}
        <MeSection className="mt-2">
          <SectionHead icon={Recycle} title="Waste Management" note="Pickup service requests" />
          <div className="grid grid-cols-3 gap-2 mt-2">
            <StatPill label="Open" value={loading ? "—" : wm.open_count} tone="amber" testid="hyg-wm-open"/>
            <StatPill label="Done" value={loading ? "—" : wm.done_count} tone="green" testid="hyg-wm-done"/>
            <StatPill label="Total" value={loading ? "—" : (wm.open_count + wm.done_count)} tone="slate"/>
          </div>
          <div className="mt-3 space-y-2">
            <HubLink to="/me/requests?action=new" icon={PaperPlaneTilt} title="New pickup request" desc="Schedule a home / clinic pickup" tone="red" testid="hyg-wm-new"/>
            <HubLink to="/me/tracking" icon={Truck} title="Tracking" desc="See live status of active pickups" tone="blue" testid="hyg-wm-tracking"/>
            <HubLink to="/me/requests" icon={ClipboardText} title="History" desc="All past requests & certificates" tone="slate" testid="hyg-wm-history"/>
          </div>
        </MeSection>

        {/* ── Section 2: Biohazard Store ── */}
        <MeSection className="mt-6">
          <SectionHead icon={Storefront} title="Biohazard Store" note="Certified supplies at your door" />
          <div className="mt-3 space-y-2">
            <HubLink to="/me/services/biohazard" icon={Storefront} title="Browse store" desc="Bags, sharps containers, PPE" tone="red" testid="hyg-store-browse"/>
            <HubLink to="/me/orders" icon={Package} title="My orders" desc="Track deliveries & re-order" tone="slate" testid="hyg-store-orders"/>
          </div>
        </MeSection>

        {/* ── Section 3: Biohazard Bag Ordering ── */}
        <MeSection className="mt-6">
          <SectionHead icon={ShoppingBag} title="Biohazard Bag Ordering" note="Color-coded bags subscription & top-ups" />
          {bag && (bag.pending_bags || bag.balance_bags != null) && (
            <div className="mt-2 rounded-xl border border-[#F4C7B9] bg-[#FEF7F6] p-3 grid grid-cols-3 gap-2 text-center">
              <div>
                <div className="text-[10px] uppercase tracking-[0.16em] text-[#7A2E18] font-bold">Balance</div>
                <div className="text-lg font-black text-[#111827]">{bag.balance_bags ?? bag.available ?? 0}</div>
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-[0.16em] text-[#7A2E18] font-bold">Pending</div>
                <div className="text-lg font-black text-[#DC2626]">{bag.pending_bags ?? bag.pending ?? 0}</div>
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-[0.16em] text-[#7A2E18] font-bold">Delivered</div>
                <div className="text-lg font-black text-[#15803D]">{bag.delivered_bags ?? bag.delivered ?? 0}</div>
              </div>
            </div>
          )}
          <div className="mt-3 space-y-2">
            <HubLink to="/me/orders?action=new-bag" icon={PaperPlaneTilt} title="Order bags" desc="Yellow / red / blue / white / black" tone="red" testid="hyg-bag-new"/>
            <HubLink to="/me/orders" icon={Truck} title="Tracking" desc="Live delivery status" tone="blue" testid="hyg-bag-tracking"/>
            <HubLink to="/me/orders?tab=history" icon={ClipboardText} title="History" desc="Past bag orders & invoices" tone="slate" testid="hyg-bag-history"/>
          </div>
        </MeSection>

        {/* Compliance strip */}
        <MeSection className="mt-6">
          <div className="rounded-2xl bg-gradient-to-br from-[#FEF7F6] to-[#FDECEA] border border-[#F4C7B9] p-4 flex items-start gap-3">
            <div className="w-10 h-10 rounded-full bg-white shrink-0 flex items-center justify-center">
              <CheckCircle size={20} weight="fill" className="text-[#DC2626]"/>
            </div>
            <div className="min-w-0">
              <div className="text-[13px] font-bold text-[#111827]">CPCB-compliant handling</div>
              <div className="text-[11px] text-[#5C5A55] leading-snug mt-0.5">
                Every pickup is bar-coded, weighed and issued with a certificate of safe disposal.
              </div>
            </div>
          </div>
        </MeSection>
      </MeStagger>
    </div>
  );
}

// ── shared tiles ──────────────────────────────────────────────
const SectionHead = ({ icon: Icon, title, note }) => (
  <div className="flex items-center gap-2">
    <div className="w-9 h-9 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0">
      <Icon size={18} weight="fill"/>
    </div>
    <div className="min-w-0">
      <div className="font-display font-black text-[16px] text-[#111827] leading-none">{title}</div>
      <div className="text-[11px] text-gray-500 mt-0.5">{note}</div>
    </div>
  </div>
);

const StatPill = ({ label, value, tone, testid }) => {
  const tones = {
    amber: "bg-[#FFF8E6] text-[#7A5A11] border-[#F9E4B7]",
    green: "bg-[#EEF7EC] text-[#1A3317] border-[#C6D4C2]",
    slate: "bg-white text-[#111827] border-[#E5E2D9]",
  };
  return (
    <div className={`rounded-xl border ${tones[tone]} px-2 py-2 text-center`} data-testid={testid}>
      <div className="text-[9px] uppercase tracking-[0.18em] font-bold opacity-80">{label}</div>
      <div className="text-lg font-black leading-tight">{value}</div>
    </div>
  );
};

const HubLink = ({ to, icon: Icon, title, desc, tone, testid }) => {
  const tones = {
    red: "bg-[#FEE2E2] text-[#DC2626]",
    blue: "bg-[#E0EBFF] text-[#1E3A8A]",
    slate: "bg-[#F3F4F6] text-[#111827]",
  };
  return (
    <Link
      to={to}
      data-testid={testid}
      className="flex items-center gap-3 rounded-2xl bg-white border border-gray-100 shadow-[0_4px_14px_rgba(0,0,0,0.03)] px-3 py-3 active:scale-[0.995] transition"
    >
      <div className={`w-11 h-11 rounded-xl ${tones[tone] || tones.slate} flex items-center justify-center shrink-0`}>
        <Icon size={20} weight="fill"/>
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-[14px] font-bold text-[#111827] leading-tight">{title}</div>
        <div className="text-[11px] text-gray-500 mt-0.5 truncate">{desc}</div>
      </div>
      <CaretRight size={14} className="text-gray-400 shrink-0"/>
    </Link>
  );
};
