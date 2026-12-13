/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  partnerApi, fmtPartnerErr, clearPartnerToken, isPartnerAuthed,
} from "../../lib/partnerApi";
import { ShoppingBag, Calendar, Truck, CurrencyInr, Storefront, Lightning, ArrowRight, FirstAid, ShieldCheck, GearSix, House, Plus } from "@phosphor-icons/react";
import { PartnerShell, Stat, Panel, QuickAction } from "../../components/partner/PartnerShell";
import { navFor, subFor } from "../../components/partner/partnerNavs";


export default function PartnerDashboard({ view }) {
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    try {
      const r = await partnerApi.get("/service-partners/me/dashboard");
      if ((r.data?.user?.role || "") === "op_desk") { nav("/service-partner/care", { replace: true }); return; }
      setData(r.data);
    } catch (e) {
      if (e?.response?.status === 401) {
        clearPartnerToken();
        nav("/service-partner/login", { replace: true });
      } else toast.error(fmtPartnerErr(e));
    }
    setLoading(false);
  };
  useEffect(() => {
    if (!isPartnerAuthed()) {
      nav("/service-partner/login", { replace: true });
      return;
    }
    load();
  }, []);


  if (loading) return <Loading/>;
  if (!data) return null;
  const p = data.partner;
  if (!view && REDIRECT[p.subcategory]) { nav(REDIRECT[p.subcategory], { replace: true }); return <Loading/>; }
  const k = data.kpis || {};
  const h = new Date().getHours();
  const items = navFor(p, data.user?.role);
  if (view === "profile") return (
    <PartnerShell sub={subFor(p)} nav={items} title="Business Profile" subtitle={p.business_name || p.name} testid="partner-profile">
      <div className="max-w-2xl"><ProfileCard p={p} /></div>
    </PartnerShell>
  );
  return (
    <PartnerShell sub={subFor(p)} nav={items} title={p.business_name || p.name} subtitle={`${[prettyLabel(p.category), prettyLabel(p.subcategory)].filter(Boolean).join(" · ")} Partner`} testid="partner-dashboard">
      <div className="rounded-3xl bg-gradient-to-r from-[#FFF1F2] to-white border border-[#FDE2E2] p-6 mb-5 flex items-center gap-4">
        <div className="w-14 h-14 rounded-2xl bg-white shadow flex items-center justify-center"><Storefront size={32} weight="duotone" className="text-[#E11D2A]" /></div>
        <div><div className="text-2xl font-bold" data-testid="partner-greeting">Good {h < 12 ? "Morning" : h < 17 ? "Afternoon" : "Evening"}!</div><div className="text-[#4B5563]">Here's your {prettyLabel(p.subcategory).toLowerCase() || "business"} at a glance.</div></div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 mb-5" data-testid="partner-kpis">
        <Stat icon={ShoppingBag} label="Orders Today" value={k.orders_today} tone="red" testid="kpi-orders-today" onClick={() => nav("/service-partner/orders")} />
        <Stat icon={ShoppingBag} label="Orders This Month" value={k.orders_this_month} tone="blue" testid="kpi-orders-month" />
        <Stat icon={CurrencyInr} label="Revenue This Month" value={fmtINR(k.revenue_this_month)} tone="green" testid="kpi-revenue" />
        <Stat icon={Storefront} label="Active Listings" value={k.active_listings} tone="violet" testid="kpi-listings" onClick={() => nav("/service-partner/listings")} />
        <Stat icon={Calendar} label="Open Appointments" value={k.open_appointments} tone="amber" testid="kpi-appointments" onClick={() => p.category === "health" && nav("/service-partner/health")} />
        <Stat icon={Truck} label="Pending Delivery" value={k.pending_deliveries} tone="pink" testid="kpi-deliveries" onClick={() => nav("/service-partner/deliveries")} />
      </div>
      <div className="grid xl:grid-cols-[1.6fr_1fr] gap-4">
        <div className="space-y-4">
          <RecentOrders />
          <Panel title="Quick Actions" icon={Lightning}>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              <QuickAction icon={Plus} label="Add Listing" to="/service-partner/listings" testid="link-listings" />
              <QuickAction icon={ShoppingBag} label="View Orders" to="/service-partner/orders" testid="link-orders" />
              <QuickAction icon={Truck} label="Deliveries" to="/service-partner/deliveries" testid="link-deliveries" />
              {p.category === "health" ? <QuickAction icon={FirstAid} label="Bookings & Schedule" to="/service-partner/health" testid="link-health" />
                : <QuickAction icon={GearSix} label="Business Profile" to="/service-partner/profile" testid="link-profile" />}
              {["hospital", "builder", "insurance"].includes(p.kind) && <QuickAction icon={FirstAid} label={`AirQ (${p.kind})`} to="/service-partner/wave4" testid="link-wave4" />}
            </div>
          </Panel>
        </div>
        <div className="space-y-4">
          {(data.next_steps || []).length > 0 && (
            <Panel title="Next Steps" icon={Lightning} testid="partner-next-steps">
              <ul className="space-y-2.5">{data.next_steps.map((s, i) => (
                <li key={i} className="flex items-start gap-3 text-sm"><span className="w-6 h-6 grid place-items-center rounded-full bg-[#FFF1F2] text-[#E11D2A] text-xs font-bold flex-none">{i + 1}</span>{s}</li>
              ))}</ul>
            </Panel>
          )}
          <ProfileCard p={p} compact />
        </div>
      </div>
      <div className="text-[11px] text-[#9CA3AF] flex items-center gap-1.5 pt-4"><ShieldCheck size={12} /> All access audit-logged · Two-step verification active.</div>
    </PartnerShell>
  );
}

const REDIRECT = { doctor: "/service-partner/care", pharmacy: "/service-partner/rx-quotes", lab: "/service-partner/lab" };

function RecentOrders() {
  const nav = useNavigate();
  const [rows, setRows] = useState(null);
  useEffect(() => { partnerApi.get("/service-partners/me/orders").then((r) => setRows((r.data.orders || r.data.items || r.data || []).slice?.(0, 6) || [])).catch(() => setRows([])); }, []);
  return (
    <Panel title="Recent Orders" icon={ShoppingBag} extra={<button onClick={() => nav("/service-partner/orders")} className="text-sm text-[#E11D2A] font-semibold inline-flex items-center gap-1" data-testid="recent-orders-all">View All <ArrowRight size={14} /></button>} testid="recent-orders">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left bg-[#F9FAFB]"><tr><th className="p-2">Order</th><th>Customer</th><th>Value</th><th>Date</th><th>Status</th></tr></thead>
          <tbody>{(rows || []).map((o) => (
            <tr key={o.id} className="border-t cursor-pointer hover:bg-[#FAFAFA]" onClick={() => nav("/service-partner/orders")} data-testid={`recent-order-${o.id}`}>
              <td className="p-2 font-medium">{o.order_no || o.no}</td><td>{o.customer_name || o.customer?.name || "—"}</td><td>{fmtINR(o.total)}</td>
              <td className="text-xs">{o.created_at ? new Date(o.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—"}</td>
              <td><span className="px-2 py-0.5 rounded-md text-xs capitalize bg-[#F3F4F6]">{String(o.status || "").replace(/_/g, " ")}</span></td>
            </tr>
          ))}</tbody>
        </table>
        {rows && rows.length === 0 && <div className="text-sm text-[#9CA3AF] py-6 text-center">No orders yet.</div>}
      </div>
    </Panel>
  );
}

function ProfileCard({ p, compact }) {
  return (
    <Panel title="Business Profile" icon={GearSix} testid="business-profile">
      <div className="font-bold text-lg">{p.business_name || p.name}</div>
      <dl className="mt-2 space-y-2 text-sm">
        <Info k="Phone" v={p.phone || "—"}/><Info k="Email" v={p.email || "—"}/>{!compact && <Info k="GST" v={p.gst_no || "—"}/>}
        <Info k="Address" v={p.address || "—"}/><Info k="Service radius" v={`${p.service_radius_km ?? "—"} km`}/>
        <Info k="Commission" v={`${p.commission_pct ?? "—"}%`}/><Info k="Hours" v={p.hours_open ? `${p.hours_open} – ${p.hours_close}` : "Not set"}/>
      </dl>
      <div className="text-xs text-[#6B7280] mt-3">To change these details, contact Rescigo support.</div>
    </Panel>
  );
}

const Info = ({ k, v }) => (
  <div className="grid grid-cols-3 gap-2">
    <dt className="col-span-1 text-[#6B7280]">{k}</dt>
    <dd className="col-span-2 text-[#111827] font-medium break-words">{v}</dd>
  </div>
);
const Loading = () => (
  <div className="min-h-screen grid place-items-center bg-[#F7F7F9] text-sm text-[#6B7280]">
    Loading partner dashboard…
  </div>
);

function fmtINR(n) {
  if (n == null) return "—";
  return `₹${Number(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}
function prettyLabel(s) {
  if (!s) return "";
  return s.split("_").map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}
