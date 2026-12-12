import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import { useCustomerCms } from "../../lib/useCustomerCms";
import {
  Stethoscope, TestTube, Truck, Pill, Wheelchair, Heart, ShieldCheck, Clock, House, Moped, Headset,
  CalendarBlank, Flask, Package, FirstAidKit, ShieldPlus,
} from "@phosphor-icons/react";
import { CareHero } from "../../components/care/CareHero";
import { BackLink, Hero, FeatureStrip, SectionHead, ServiceCard, PromoBanner, ListLink, ART } from "./hub/HubUI";

/** /me/health (and the Home screen) — Health Services hub. */
export default function MeHealthLanding({ home = false }) {
  const [bookings, setBookings] = useState({ upcoming: 0, labs: 0 });
  const [medOrders, setMedOrders] = useState(0);
  const cms = useCustomerCms();
  const v = (k) => cms.isFeatureVisible("health", k);
  const overlay = (cms.unavailable_overlays || {}).health;
  useEffect(() => {
    custApi.get("/me/health/bookings").then(r => {
      const rows = r.data?.bookings || r.data || [];
      const now = Date.now();
      const open = (b) => !["cancelled", "completed", "done", "rejected"].includes((b.status || "").toLowerCase());
      setBookings({
        upcoming: rows.filter(b => open(b) && new Date(b.date || b.scheduled_at || b.created_at).getTime() >= now).length,
        labs: rows.filter(b => open(b) && /lab/i.test(`${b.category || ""} ${b.kind || ""} ${b.type || ""}`)).length,
      });
    }).catch(() => {});
    custApi.get("/me/orders").then(r => {
      const rows = r.data?.orders || r.data?.rows || (Array.isArray(r.data) ? r.data : []);
      setMedOrders(rows.filter(o => (o.subcategory || o.partner_subcategory) === "pharmacy"
        && !["delivered", "cancelled", "completed", "returned"].includes((o.status || "").toLowerCase())).length);
    }).catch(() => {});
  }, []);

  const ALL = [
    { key: "svc_doctors", to: "/me/health/doctors", icon: Stethoscope, title: "Doctors", desc: "Online & in-clinic consults", tone: "pink" },
    { key: "svc_labs", to: "/me/health/labs", icon: TestTube, title: "Diagnostic Labs", desc: "Blood tests, health packages", tone: "purple" },
    { key: "svc_pharmacy", to: "/me/pharmacy", icon: Pill, title: "Pharmacy", desc: "Order medicines with home delivery", tone: "green" },
    { key: "svc_ambulance", to: "/me/health/ambulance", icon: Truck, title: "Ambulance", desc: "BLS · ALS · patient transfer", tone: "orange" },
    { key: "svc_equipment", to: "/me/rentals", icon: Wheelchair, title: "Equipment Rental", desc: "Wheelchairs, beds, oxygen", tone: "blue" },
    { key: "svc_labs", id: "packages", to: "/me/health/labs?tab=packages", icon: Heart, title: "Health Packages", desc: "Preventive & wellness checkups", tone: "red" },
  ];
  const SERVICES = cms.orderFeatures("health", ALL.filter(s => v(s.key)), (s) => s.key);

  return (
    <div className="font-body pb-6 relative" data-testid={home ? "me-home-health" : "me-health-landing"}>
      <div className={overlay?.enabled ? "pointer-events-none select-none" : ""}
           aria-hidden={overlay?.enabled ? "true" : undefined}
           style={overlay?.enabled ? { filter: "blur(3px)" } : undefined}>
        {!home && <BackLink to="/me" label="Health Services" testid="health-back"/>}
        <Hero testid="health-hero" t1="Complete Healthcare" t2="at Your Fingertips"
              sub="Consult doctors, book tests, order medicines and more – all in one place." img={ART("hero_health")}/>
        <FeatureStrip testid="health-features" items={[
          { icon: ShieldCheck, label: "Verified\nDoctors" }, { icon: Clock, label: "Quick\nBooking" },
          { icon: House, label: "Home\nServices" }, { icon: Moped, label: "Medicine\nDelivery" }, { icon: Headset, label: "24×7\nSupport" }]}/>

        <CareHero/>
        <SectionHead title="Explore Health Services"/>
        <div className="px-4 grid grid-cols-2 min-[400px]:grid-cols-3 gap-3" data-testid="health-services-grid">
          {SERVICES.map(s => (
            <ServiceCard key={s.id || s.key} {...s} testid={`health-svc-${s.title.toLowerCase().replace(/\s+/g, "-")}`}/>
          ))}
        </div>

        {v("upcoming") && (<>
          <SectionHead title="Ongoing & Upcoming" to="/me/health/bookings" testid="health-view-all-upcoming"/>
          <div className="mx-4 rounded-[22px] bg-white shadow-[0_8px_26px_rgba(17,24,39,0.07)] border border-[#F3F4F6] py-3 flex divide-x divide-[#F3F4F6]" data-testid="health-ongoing">
            {[{ to: "/me/health/bookings", icon: CalendarBlank, t: "My Appointments", n: `${bookings.upcoming} upcoming`, id: "appointments" },
              { to: "/me/health/bookings", icon: Flask, t: "Lab Tests", n: `${bookings.labs} in progress`, id: "labs" },
              { to: "/me/orders", icon: Package, t: "Medicine Orders", n: `${medOrders} to be delivered`, id: "medicine" }].map(x => (
              <Link key={x.id} to={x.to} data-testid={`health-ongoing-${x.id}`} className="flex-1 flex items-center gap-2 px-2.5 min-w-0">
                <x.icon size={26} className="text-[#E11D2E] shrink-0"/>
                <span className="min-w-0"><span className="block text-[12px] font-bold text-[#0B1340] leading-tight">{x.t}</span>
                  <span className="block text-[11px] text-[#4B5563]">{x.n}</span></span>
              </Link>
            ))}
          </div>
        </>)}

        <PromoBanner testid="health-packages-banner" icon={ShieldPlus} title="Preventive Health Checkups"
                     text="Stay ahead with curated health packages for you and your family." cta="Explore Packages" to="/me/health/labs?tab=packages"/>
        {v("svc_emergency") && (
          <div className="px-4 mt-3"><ListLink to="/me/health/emergency" icon={FirstAidKit} title="Emergency" note="One-tap emergency contacts" testid="health-svc-emergency"/></div>
        )}
      </div>

      {overlay?.enabled && <UnavailableOverlay title={overlay.title} subtitle={overlay.subtitle}/>}
    </div>
  );
}

// ── Glassy "not available in your location" overlay ─────────────
function UnavailableOverlay({ title, subtitle }) {
  return (
    <div
      data-testid="health-unavailable-overlay"
      className="absolute inset-0 z-30 flex items-center justify-center px-6 py-10"
      style={{
        background: "rgba(255, 251, 246, 0.55)",
        backdropFilter: "blur(4px) saturate(140%)",
        WebkitBackdropFilter: "blur(4px) saturate(140%)",
      }}
      role="alert"
      aria-live="polite"
    >
      <div className="max-w-sm w-full text-center rounded-2xl border border-[#F1DDBB] bg-white/85 backdrop-blur-lg p-6 shadow-[0_20px_50px_rgba(180,83,9,0.18)]">
        <div className="mx-auto w-14 h-14 rounded-full bg-gradient-to-br from-[#FDE68A] to-[#F59E0B] text-white flex items-center justify-center shadow-md">
          <svg viewBox="0 0 24 24" width="26" height="26" fill="currentColor" aria-hidden="true">
            <path d="M12 2a10 10 0 100 20 10 10 0 000-20zm.9 5.2l-.35 8.6h-1.1L11.1 7.2zm-.9 11.35a1.15 1.15 0 110-2.3 1.15 1.15 0 010 2.3z"/>
          </svg>
        </div>
        <div className="mt-4 font-heading text-[17px] text-[#7A2E18] leading-snug"
              data-testid="health-unavailable-title">
          {title || "This feature is currently not available in your location"}
        </div>
        {subtitle && (
          <div className="mt-2 text-[13px] text-[#5C5A55] leading-relaxed"
                data-testid="health-unavailable-subtitle">
            {subtitle}
          </div>
        )}
        <div className="mt-4 inline-flex items-center gap-1 text-[10px] uppercase tracking-[0.22em] font-bold text-[#B45309] bg-[#FFF7E0] rounded-full px-2.5 py-1">
          <span className="w-1.5 h-1.5 rounded-full bg-[#B45309] animate-pulse"/>
          Rolling out soon
        </div>
      </div>
    </div>
  );
}

