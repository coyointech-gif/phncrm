import React, { useEffect, useState } from "react";
import { custApi } from "../../lib/customerApi";
import { BagRequestModal } from "./MeDashboard";
import { useCustomerCms } from "../../lib/useCustomerCms";
import {
  ShieldCheck, Recycle, Truck, Leaf, CalendarPlus, ClipboardText, Storefront, Package, FileText, Clock, ShoppingBag,
} from "@phosphor-icons/react";
import { BackLink, Hero, FeatureStrip, SectionHead, ServiceCard, ListLink, ART } from "./hub/HubUI";

const COLOUR_HEX = {
  yellow: "#F5C518", blue: "#1E40AF", red: "#DC2626",
  white: "#F5F5F5", black: "#1F2937", green: "#15803D",
};

/** /me/hygiene — Hygiene Services hub (pickups, bag requests, biohazard store). */
export default function MeHygieneHub() {
  const [wm, setWm] = useState({ open_count: 0, done_count: 0 });
  const [bag, setBag] = useState(null);
  const [bagOrders, setBagOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showBagModal, setShowBagModal] = useState(false);
  const cms = useCustomerCms();
  const v = (k) => cms.isFeatureVisible("hygiene", k);

  const loadBags = () => {
    custApi.get("/me/bags/summary").then(r => setBag(r.data)).catch(() => setBag({}));
    custApi.get("/me/bag-requests").then(r => {
      const rows = Array.isArray(r.data) ? r.data : (r.data?.items || []);
      setBagOrders(rows.slice(0, 6));
    }).catch(() => setBagOrders([]));
  };

  useEffect(() => {
    custApi.get("/me/service-requests").then(r => r.data || []).catch(() => []).then((srs) => {
      const rows = Array.isArray(srs) ? srs : (srs.rows || []);
      const open = rows.filter(s => !["completed", "cancelled", "closed", "done"].includes((s.status || "").toLowerCase())).length;
      setWm({ open_count: open, done_count: rows.length - open });
      setLoading(false);
    });
    loadBags();
  }, []);

  const quick = [
    v("wm_new") && { to: "/me/requests?action=new", icon: CalendarPlus, title: "New Pickup Request", desc: "Schedule a home / clinic pickup", tone: "red", testid: "hyg-wm-new" },
    v("wm_tracking") && { to: "/me/tracking", icon: Truck, title: "Track Pickup", desc: "See live status of active pickups", tone: "purple", testid: "hyg-wm-tracking" },
    v("bag_new") && { onClick: () => setShowBagModal(true), icon: ClipboardText, title: "Request New Bags", desc: "Order QR-coded biohazard bags", tone: "green", testid: "hyg-bag-new" },
  ].filter(Boolean);

  return (
    <div className="font-body pb-6" data-testid="me-hygiene">
      <BackLink to="/me" label="Hygiene Services" testid="hygiene-back"/>
      <Hero testid="hygiene-hero" t1="Safe & Compliant" t2="Waste Management"
            sub="Schedule pickups, track requests and manage biomedical waste the right way." img={ART("hero_hygiene")}/>
      <FeatureStrip testid="hygiene-features" items={[
        { icon: ShieldCheck, label: "CPCB\nCompliant" }, { icon: Recycle, label: "Safe\nDisposal" },
        { icon: Truck, label: "Scheduled\nPickup" }, { icon: Leaf, label: "Eco-friendly\nProcessing" }]}/>

      {quick.length > 0 && (<>
        <SectionHead title="Quick Actions"/>
        <div className="px-4 grid grid-cols-3 gap-2.5" data-testid="hygiene-quick">
          {quick.map(q => <ServiceCard key={q.testid} {...q}/>)}
        </div>
      </>)}

      <SectionHead title="My Hygiene Requests" to="/me/requests" testid="hyg-view-all"/>
      <div className="px-4 grid grid-cols-3 gap-2.5">
        <Stat label="Open" value={loading ? "—" : wm.open_count} cls="bg-gradient-to-b from-[#FFF7E0] to-[#FFFBEF] text-[#7A5A11]" testid="hyg-wm-open"/>
        <Stat label="Done" value={loading ? "—" : wm.done_count} cls="bg-gradient-to-b from-[#E8F7EC] to-[#F4FBF6] text-[#166534]" testid="hyg-wm-done"/>
        <Stat label="Total" value={loading ? "—" : wm.open_count + wm.done_count} cls="bg-white border border-[#F3F4F6] text-[#0B1340]" testid="hyg-wm-total"/>
      </div>

      {v("bag_kpi") && bag && (bag.pending_bags != null || bag.balance_bags != null) && (
        <div className="mx-4 mt-3 rounded-[20px] bg-[#FFF5F5] p-3 grid grid-cols-3 text-center" data-testid="hyg-bag-kpi">
          <Mini k="Bag balance" v={bag.balance_bags ?? 0} testid="hyg-bag-balance"/>
          <Mini k="Pending" v={bag.pending_bags ?? 0} red testid="hyg-bag-pending"/>
          <Mini k="Delivered" v={bag.delivered_bags ?? 0} testid="hyg-bag-delivered"/>
        </div>
      )}

      <div className="px-4 mt-3 space-y-2.5">
        {v("store_browse") && <ListLink to="/me/care-store" icon={Storefront} title="Biohazard Store" note="Certified supplies at your door" testid="hyg-store"/>}
        {v("store_browse") && <ListLink to="/me/services/biohazard_store" icon={ShoppingBag} title="Browse Store" note="Sharps containers, PPE, spill kits" testid="hyg-store-browse"/>}
        {v("store_orders") && <ListLink to="/me/orders?category=biohazard" icon={Package} title="My Orders" note="Track deliveries & re-order" tone="purple" testid="hyg-store-orders"/>}
        {v("wm_history") && <ListLink to="/me/requests" icon={FileText} title="History" note="All past requests & certificates" tone="purple" testid="hyg-wm-history"/>}
      </div>

      {v("bag_history") && bagOrders.length > 0 && (
        <div className="px-4 mt-5">
          <div className="text-[11px] uppercase tracking-[0.18em] text-[#6B7280] font-bold mb-2 flex items-center gap-2"><Clock size={12} weight="bold"/> Recent bag orders</div>
          <div className="space-y-2">{bagOrders.map(o => <BagOrderRow key={o.id} o={o}/>)}</div>
        </div>
      )}

      {showBagModal && (
        <BagRequestModal onClose={() => setShowBagModal(false)} onCreated={() => { setShowBagModal(false); loadBags(); }}/>
      )}
    </div>
  );
}

const Stat = ({ label, value, cls, testid }) => (
  <div className={`rounded-[18px] py-2.5 text-center shadow-[0_6px_16px_rgba(17,24,39,0.05)] ${cls}`} data-testid={testid}>
    <div className="text-[13px] font-semibold">{label}</div>
    <div className="font-display font-black text-[30px] leading-none mt-0.5">{value}</div>
  </div>
);
const Mini = ({ k, v, red, testid }) => (
  <div><div className="text-[10px] uppercase tracking-[0.14em] text-[#9F1239] font-bold">{k}</div>
    <div className={`text-[18px] font-black ${red ? "text-[#E11D2E]" : "text-[#0B1340]"}`} data-testid={testid}>{v}</div></div>
);

const BagOrderRow = ({ o }) => {
  const dot = COLOUR_HEX[(o.colour_code || "").toLowerCase()] || "#DC2626";
  const statusStyle = {
    approved: "bg-[#EEF7EC] text-[#1A3317]",
    pending: "bg-[#FFF8E6] text-[#7A5A11]",
    delivered: "bg-[#EEF7EC] text-[#1A3317]",
    rejected: "bg-[#F4C7B9] text-[#7A2E18]",
    cancelled: "bg-[#F3F4F6] text-[#5C5A55]",
  }[(o.status || "").toLowerCase()] || "bg-[#F3F4F6] text-[#5C5A55]";
  const payStyle = {
    paid: "bg-[#EEF7EC] text-[#1A3317]",
    unpaid: "bg-[#F4C7B9] text-[#7A2E18]",
    cod: "bg-[#FFF8E6] text-[#7A5A11]",
  }[(o.payment_status || o.payment_mode || "").toLowerCase()] || "";
  return (
    <div
      className="flex items-center gap-3 rounded-2xl bg-white border border-gray-100 shadow-[0_4px_14px_rgba(0,0,0,0.03)] px-3 py-3"
      data-testid={`hyg-bag-order-${o.id}`}
    >
      <span
        className="w-9 h-9 rounded-full shrink-0 border border-gray-200"
        style={{ background: dot }}
        title={o.colour_code}
      />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-mono text-[11px] text-[#DC2626]">{o.request_no || o.id.slice(0, 8)}</span>
          <span className={`text-[9px] px-1.5 py-0.5 rounded uppercase tracking-wider ${statusStyle}`}>{o.status || "—"}</span>
          {payStyle && (
            <span className={`text-[9px] px-1.5 py-0.5 rounded uppercase tracking-wider ${payStyle}`}>
              {(o.payment_status || o.payment_mode || "").toLowerCase()}
            </span>
          )}
        </div>
        <div className="text-[12px] font-bold text-[#111827] mt-0.5">
          {o.quantity} × {(o.colour_code || "").toUpperCase()} bags
          {o.total != null && <span className="ml-2 font-mono text-[#DC2626]">₹{Number(o.total).toFixed(0)}</span>}
        </div>
        <div className="text-[10px] text-gray-500 mt-0.5">
          {o.created_at ? new Date(o.created_at).toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : ""}
        </div>
      </div>
    </div>
  );
};
