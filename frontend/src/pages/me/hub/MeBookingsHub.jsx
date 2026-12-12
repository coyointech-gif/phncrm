/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Stethoscope, Flask, Ambulance, Heartbeat, Package, Truck, Biohazard, Prescription, CaretRight, ClockCounterClockwise, CalendarBlank,
} from "@phosphor-icons/react";
import { custApi } from "../../../lib/customerApi";

const DONE_HEALTH = new Set(["completed", "cancelled", "rejected", "no_show", "refunded", "failed"]);
const DONE_ORDER = new Set(["delivered", "completed", "cancelled", "rejected", "returned", "closed", "refunded"]);
const DONE_SR = new Set(["COMPLETED", "CANCELLED", "REJECTED"]);
const DONE_BAG = new Set(["fulfilled", "rejected", "cancelled", "payment_failed"]);
const DONE_RX = new Set(["ordered", "fulfilled", "rejected", "cancelled"]);
const HYG_SUBS = new Set(["biohazard", "biohazard_store", "biomedical", "hygiene"]);
const H_ICON = { doctor: Stethoscope, lab: Flask, ambulance: Ambulance };
const H_TITLE = { doctor: "Doctor consultation", lab: "Lab test", ambulance: "Ambulance", nurse: "Home nursing" };
const pretty = (s) => String(s || "").replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
const day = (s) => (s ? new Date(s.length <= 10 ? `${s}T00:00` : s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "");
const inr = (n) => (n > 0 ? `₹${Number(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}` : "");

function useAllBookings(healthOnly) {
  const [d, setD] = useState(null);
  useEffect(() => {
    const g = (u, k) => custApi.get(u).then((r) => (k ? r.data[k] : r.data) || []).catch(() => []);
    Promise.all([
      g("/me/health/bookings", "bookings"), g("/me/orders", "orders"), g("/me/prescriptions", "prescriptions"),
      healthOnly ? [] : g("/me/service-requests"), healthOnly ? [] : g("/me/bag-requests"),
    ]).then(([hb, orders, rx, srs, bags]) => setD({ hb, orders, rx, srs, bags }));
  }, [healthOnly]);
  return d;
}

function toRows(d) {
  if (!d) return null;
  const health = [
    ...d.hb.map((b) => ({ id: b.id, Icon: H_ICON[b.type] || Heartbeat, title: H_TITLE[b.type] || pretty(b.type), no: b.no, sub: b.partner_name,
      when: b.details?.slot_date ? `${day(b.details.slot_date)}${b.details.slot_time ? ` · ${b.details.slot_time}` : ""}` : day(b.details?.scheduled_at || b.created_at),
      status: b.status, amount: b.amount, live: !DONE_HEALTH.has(b.status), to: "/me/health/bookings", at: b.created_at })),
    ...d.orders.filter((o) => !HYG_SUBS.has(o.partner_subcategory)).map((o) => ({ id: o.id, Icon: o.has_rental ? Truck : Package,
      title: o.has_rental ? "Equipment rental" : o.partner_subcategory === "pharmacy" ? "Pharmacy order" : "Order", no: o.order_no, sub: o.partner_name,
      when: day(o.created_at), status: o.status, amount: o.total, live: !DONE_ORDER.has(o.status), to: "/me/orders", at: o.created_at })),
    ...d.rx.map((r) => ({ id: r.id, Icon: Prescription, title: "Prescription", no: r.rx_no, sub: `${r.patient_name} · ${r.doctor_name}`,
      when: day(r.created_at), status: r.status, amount: r.quote_amount, live: !DONE_RX.has(r.status), to: "/me/pharmacy", at: r.created_at })),
  ];
  const hygiene = [
    ...d.srs.filter((r) => r.status !== "DELETED").map((r) => ({ id: r.id, Icon: Biohazard, title: pretty(r.service_type) || "Waste pickup", no: r.request_no,
      sub: (r.waste_types || []).join(", "), when: day(r.scheduled_date || r.created_at), status: r.status, amount: r.payable_total || r.amount,
      live: !DONE_SR.has(r.status), to: `/me/requests?focus=${r.id}`, at: r.created_at })),
    ...d.bags.map((b) => ({ id: b.id, Icon: Package, title: "Biohazard bags", no: b.request_no || b.no, sub: `${b.items?.length || ""} item(s)`,
      when: day(b.created_at), status: b.status, amount: b.total, live: !DONE_BAG.has(b.status), to: "/me/requests", at: b.created_at })),
    ...d.orders.filter((o) => HYG_SUBS.has(o.partner_subcategory)).map((o) => ({ id: o.id, Icon: Package, title: "Care Store order", no: o.order_no, sub: o.partner_name,
      when: day(o.created_at), status: o.status, amount: o.total, live: !DONE_ORDER.has(o.status), to: "/me/orders", at: o.created_at })),
  ];
  const sort = (a) => a.sort((x, y) => String(y.at).localeCompare(String(x.at)));
  return { health: sort(health), hygiene: sort(hygiene) };
}

const tone = (s) => {
  const v = String(s).toLowerCase();
  if (/cancel|reject|fail/.test(v)) return ["#B42318", "#FEF2F2"];
  if (/complet|deliver|fulfil/.test(v)) return ["#15803D", "#ECFDF3"];
  if (/progress|transit|way|dispatch|active|assign/.test(v)) return ["#1D4ED8", "#EFF6FF"];
  return ["#B45309", "#FFFBEB"];
};

const Row = ({ r }) => {
  const [c, bg] = tone(r.status);
  return (
    <Link to={r.to} className="flex items-center gap-3 p-3 rounded-[20px] bg-white border border-[#F1EFEC] shadow-[0_4px_16px_rgba(17,24,39,0.05)] active:scale-[0.99] transition-transform" data-testid={`bk-row-${r.id}`}>
      <span className="w-12 h-12 rounded-2xl bg-[#FFF1F2] text-[#E11D2E] grid place-items-center shrink-0"><r.Icon size={24} weight="duotone"/></span>
      <span className="flex-1 min-w-0">
        <span className="flex items-center gap-2">
          <span className="font-display font-bold text-[15px] text-[#0B1340] truncate">{r.title}</span>
          <span className="shrink-0 px-2 py-0.5 rounded-full text-[10px] font-bold" style={{ color: c, background: bg }} data-testid={`bk-status-${r.id}`}>{pretty(r.status)}</span>
        </span>
        <span className="block text-[12px] text-[#6B7280] truncate">{[r.no, r.sub].filter(Boolean).join(" · ")}</span>
        <span className="flex items-center gap-1 text-[11px] text-[#4B5563] mt-0.5"><CalendarBlank size={12}/>{r.when}{r.amount > 0 && <b className="ml-auto text-[#0B1340] text-[12px]">{inr(r.amount)}</b>}</span>
      </span>
      <CaretRight size={14} className="text-[#9CA3AF] shrink-0"/>
    </Link>
  );
};

/** Bottom-nav "Bookings": live bookings split into Health and Hygiene; past ones one tap away. */
export default function MeBookingsHub({ healthOnly }) {
  const [sp, setSp] = useSearchParams();
  const tab = healthOnly ? "health" : sp.get("tab") === "hygiene" ? "hygiene" : "health";
  const past = sp.get("past") === "1";
  const set = (p) => setSp({ ...Object.fromEntries(sp), ...p }, { replace: true });
  const raw = useAllBookings(healthOnly);
  const data = useMemo(() => toRows(raw), [raw]);
  const list = data ? data[tab].filter((r) => (past ? !r.live : r.live)) : null;
  const counts = data && { health: data.health.filter((r) => r.live).length, hygiene: data.hygiene.filter((r) => r.live).length };
  return (
    <div className="font-body px-4 pt-4 pb-6" data-testid="me-bookings-hub">
      <h1 className="font-display font-black text-[26px] text-[#0B1340]">My <span className="text-[#E11D2E]">Bookings</span></h1>
      <p className="text-[13px] text-[#4B5563]">{past ? "Completed and cancelled bookings." : "Bookings that are still in progress."}</p>
      {!healthOnly && (
        <div className="mt-4 grid grid-cols-2 p-1 rounded-2xl bg-[#F3F4F6]" data-testid="bk-tabs">
          {[["health", "Health Services"], ["hygiene", "Hygiene Services"]].map(([k, l]) => (
            <button key={k} type="button" onClick={() => set({ tab: k })} data-testid={`bk-tab-${k}`}
                    className={`h-11 rounded-xl text-[14px] font-semibold transition-colors ${tab === k ? "bg-white text-[#E11D2E] shadow" : "text-[#4B5563]"}`}>
              {l}{counts && counts[k] > 0 && <span className="ml-1.5 px-1.5 rounded-full bg-[#E11D2E] text-white text-[10px]">{counts[k]}</span>}
            </button>
          ))}
        </div>
      )}
      <div className="flex items-center mt-4 mb-2">
        <div className="flex-1 font-display font-bold text-[16px] text-[#0B1340]">{past ? "Past bookings" : "Live bookings"}</div>
        <button type="button" onClick={() => set({ past: past ? "0" : "1" })} data-testid="bk-past-toggle"
                className="inline-flex items-center gap-1 text-[13px] font-semibold text-[#E11D2E]">
          <ClockCounterClockwise size={15}/>{past ? "Show live" : "Past bookings"}
        </button>
      </div>
      <div className="space-y-2.5" data-testid="bk-list">
        {list === null && [0, 1, 2].map((i) => <div key={i} className="h-[78px] rounded-[20px] bg-[#F3F4F6] animate-pulse"/>)}
        {list?.map((r) => <Row key={`${r.title}-${r.id}`} r={r}/>)}
        {list?.length === 0 && (
          <div className="rounded-[20px] border border-dashed border-[#E5E7EB] p-8 text-center" data-testid="bk-empty">
            <div className="text-[14px] font-semibold text-[#0B1340]">{past ? "No past bookings yet" : "No live bookings right now"}</div>
            <div className="text-[12px] text-[#6B7280] mt-1">{tab === "health" ? "Book a doctor, lab test, ambulance or order medicines." : "Request a waste pickup or buy biohazard bags."}</div>
            <Link to={tab === "health" ? "/me/health" : "/me/hygiene"} className="inline-block mt-3 h-10 px-4 leading-10 rounded-xl bg-[#E11D2E] text-white text-[13px] font-semibold" data-testid="bk-empty-cta">
              {tab === "health" ? "Go to Health Services" : "Go to Hygiene Services"}
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}
