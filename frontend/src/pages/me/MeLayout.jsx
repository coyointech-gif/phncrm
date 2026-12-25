import React, { useEffect, useState } from "react";
import { NavLink, Outlet, Navigate, Link, useNavigate, useLocation } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import {
  House, HandHeart, User,
  Bell, ChatCircleDots, SignOut, CaretRight,
  Receipt, Coins, Ticket, Gear, Wallet, Gift, CalendarCheck, ShoppingCartSimple,
} from "@phosphor-icons/react";
import { ServiceTabs, HUB_TABS } from "./hub/HubUI";
import { useCart } from "../../lib/cart";
import { useCustAuth } from "../../lib/customerAuth";
import { useCustomerCms } from "../../lib/useCustomerCms";
import { menuIcon, soonPath } from "../../lib/menuIcons";

// Apply CMS menus (order, label, icon, On / Coming soon; Off is already removed) over the built-in list.
const applyMenus = (builtins, cmsRows) => {
  if (!cmsRows) return builtins;
  const byKey = Object.fromEntries(builtins.map((b) => [b.key, b]));
  return cmsRows.map((m) => {
    const b = byKey[m.key];
    if (!b && !m.to && m.state !== "soon") return null;
    const base = b || { key: m.key, to: m.to };
    return { ...base, label: m.label || base.label, icon: m.icon ? menuIcon(m.icon) : base.icon,
             soon: m.state === "soon", to: m.state === "soon" ? soonPath(m.key) : base.to, end: m.state === "soon" ? false : base.end };
  }).filter(Boolean);
};
import { CompleteProfileBanner } from "./MeVerificationGate";
import MeReminderAlarm from "./MeReminderAlarm";
import PaymentDuePopup from "./PaymentDuePopup";
import MembershipPopup from "./MembershipPopup";
import ProfileReminderPopup from "./ProfileReminderPopup";
import LocationUpdatePrompt from "./LocationUpdatePrompt";
import LocationGate from "../../lib/LocationGate";
import AlertPopup from "./AlertPopup";
import MeComingSoon from "./MeComingSoon";
import { soonMenuFor } from "../../lib/menuIcons";
import { PushPromptSheet } from "./AlertsPushPrompt";
import { ALERTS_REFRESH } from "../../lib/alertsPush";
import { startNativePush } from "../../lib/nativePush";

/**
 * Rescigo Health — customer shell (2026 nav revamp)
 * Bottom: Home · Hygiene · Health · Daily Care
 * Top   : Alerts · Profile-menu trigger
 */

const HEALTH_ONLY_PATHS = ["/me/health", "/me/notifications", "/me/coming-soon", "/me/profile", "/me/settings", "/me/customer-care", "/me/chat",
  "/me/pharmacy", "/me/rentals", "/me/checkout", "/me/my-bookings", "/me/orders",
  "/me/services/pharmacy", "/me/services/equipment_rental", "/me/services/partner"];
const healthOnlyAllowed = (path) => path === "/me" || path === "/me/" || HEALTH_ONLY_PATHS.some((p) => path.startsWith(p));
// Bottom menu (2026-12 redesign): Daily Care · Rewards · Home · Bookings · Checkout.
// `cms` = page key in Customer App CMS; tabs without one are always shown.
const BOTTOM_TABS = [
  { key: "care",     cms: "care", to: "/me/care",        label: "Daily Care", icon: HandHeart },
  { key: "rewards",  to: "/me/affiliate",   label: "Rewards",    icon: Gift },
  { key: "home",     cms: "home", to: "/me",             label: "Home",       icon: House, end: true, center: true },
  { key: "bookings", to: "/me/my-bookings", label: "Bookings",   icon: CalendarCheck },
  { key: "checkout", to: "/me/checkout",    label: "Checkout",   icon: ShoppingCartSimple },
];
const HEALTH_ONLY_TABS = new Set(["home", "bookings", "checkout"]);
// Pages that show the 4 service tabs; value = tab to highlight when the URL isn't the tab itself.
const HUB_PAGES = { "/me": "none", "/me/health": "health", "/me/hygiene": "hygiene", "/me/rentals": "rentals", "/me/care-store": "store", "/me/pharmacy": "health", "/me/care": "none", "/me/hygiene/bags": "hygiene" };

const PROFILE_MENU = [
  { key: "menu_profile",  to: "/me/profile",       label: "My Profile",    icon: User,     note: "Address, contact, preferences" },
  { key: "menu_care",     to: "/me/customer-care", label: "Customer care", icon: Ticket,   note: "Tickets & our replies" },
  { key: "menu_chat",     to: "/me/chat",          label: "Chat",          icon: ChatCircleDots, note: "Chat with Rigo" },
  { key: "menu_dues",     to: "/me/dues",          label: "Dues",          icon: Receipt,  note: "Invoices & payments" },
  { key: "menu_wallet",   to: "/me/wallet",        label: "Wallet",        icon: Wallet,   note: "Balance & recharges" },
  { key: "menu_settings", to: "/me/settings",      label: "Settings",      icon: Gear,     note: "Notifications & privacy" },
];

const OPEN_DRAWER_EVENT = "me:open-drawer";
export const openMeDrawer = () => window.dispatchEvent(new CustomEvent(OPEN_DRAWER_EVENT));

export default function MeLayout() {
  const { customer, ready, logout } = useCustAuth();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [alertCount, setAlertCount] = useState(0);
  const nav = useNavigate();
  const location = useLocation();
  // Iter 267 — record screen views + time on screen for AI Service Analytics.
  useEffect(() => {
    const screen = location.pathname;
    const start = Date.now();
    if (!localStorage.getItem("rescigo_cust_token")) return undefined;
    custApi.post("/me/app-events", { type: "screen", screen }).catch(() => {});
    return () => {
      const ms = Date.now() - start;
      if (ms > 1000) custApi.post("/me/app-events", { type: "action", screen, duration_ms: Math.min(ms, 3600000) }).catch(() => {});
    };
  }, [location.pathname]);
  const cms = useCustomerCms();
  // Iter 205 · auto-hide chat FAB while the customer is scrolling so
  // it never sits on top of price / action buttons on smaller screens.
  // Shows again ~300ms after scroll settles.
  const [fabHidden, setFabHidden] = useState(false);
  useEffect(() => {
    let idleTimer;
    let lastY = window.scrollY;
    const onScroll = () => {
      const y = window.scrollY;
      // Hide immediately while actively scrolling.
      if (Math.abs(y - lastY) > 6) setFabHidden(true);
      lastY = y;
      clearTimeout(idleTimer);
      idleTimer = setTimeout(() => setFabHidden(false), 350);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      clearTimeout(idleTimer);
    };
  }, []);

  const healthOnlyTabs = (customer?.status || "").toLowerCase() === "health_only" && cms.ready && !cms.quick_signup_browse_all;
  // Fixed order so Home always sits in the middle.
  const soonMenu = soonMenuFor(cms.menus, location.pathname);
  const visibleTabs = applyMenus(BOTTOM_TABS, cms.menus?.bottom).slice(0, 5).filter(t => (!t.cms || cms.isPageVisible(t.cms)) && (!healthOnlyTabs || HEALTH_ONLY_TABS.has(t.key)));
  // Iter 220 — mark tabs that require a verified account so we can
  // render a lock badge on the bottom-nav for pending / rejected users.
  const custStatus = (customer?.status || "").toLowerCase();
  const { count: cartCount } = useCart();
  // Quick health sign-ups: Health only unless the superadmin lets them browse everything.
  const healthOnly = custStatus === "health_only";
  const healthOnlyLocked = healthOnly && cms.ready && !cms.quick_signup_browse_all;
  const visibleMenu = cms.orderFeatures(
    "profile",
    PROFILE_MENU.filter(m => cms.isFeatureVisible("profile", m.key)
      && (!healthOnlyLocked || healthOnlyAllowed(m.to))),
    (m) => m.key,
  );

  // Presence heartbeat
  useEffect(() => {
    if (!customer) return;
    const beat = () => {
      if (document.hidden) return;
      custApi.post("/me/presence", { page: location.pathname }).catch(() => {});
    };
    beat();
    const iv = setInterval(beat, 30000);
    const onVis = () => { if (!document.hidden) beat(); };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      clearInterval(iv);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [customer, location.pathname]);

  // Global drawer open listener
  useEffect(() => {
    const onOpen = () => setDrawerOpen(true);
    window.addEventListener(OPEN_DRAWER_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_DRAWER_EVENT, onOpen);
  }, []);

  useEffect(() => { setDrawerOpen(false); }, [location.pathname]);

  // Iter 220f — always land at the top of the page when navigating
  // between customer routes. Avoids the "middle of a long page"
  // surprise after tapping a nav item or the browser back button.
  useEffect(() => {
    // `instant` sidesteps the smooth-scroll spring so the top is
    // ready by the time the new page paints.
    try { window.scrollTo({ top: 0, left: 0, behavior: "instant" }); }
    catch { window.scrollTo(0, 0); }
  }, [location.pathname]);

  useEffect(() => { if (customer) startNativePush(nav).catch(() => {}); }, [customer, nav]);

  // Unread notification count for the bell.
  useEffect(() => {
    if (!customer) return;
    const load = () =>
      custApi.get("/me/alerts/unread-count")
        .then(r => setAlertCount(Number(r.data?.unread || 0)))
        .catch(() => {});
    load();
    const iv = setInterval(load, 30000);
    window.addEventListener(ALERTS_REFRESH, load);
    return () => { clearInterval(iv); window.removeEventListener(ALERTS_REFRESH, load); };
  }, [customer]);

  if (!ready) return null;
  if (!customer) return <Navigate to="/me/login" replace />;
  if (healthOnlyLocked && !healthOnlyAllowed(location.pathname)) {
    return <Navigate to="/me" replace />;
  }
  const hubKey = HUB_PAGES[location.pathname.replace(/\/$/, "") || "/me"];
  const hubTabs = applyMenus(HUB_TABS, cms.menus?.top).slice(0, 5).filter((t) => t.soon || (t.key === "health" ? cms.isPageVisible("health")
    : t.key === "hygiene" ? cms.isPageVisible("hygiene") && !healthOnlyLocked
    : t.key === "store" ? !healthOnlyLocked : true));

  const handleLogout = () => {
    setDrawerOpen(false);
    logout?.();
    nav("/me/login", { replace: true });
  };
  const initials = (customer.name || "?").trim().split(/\s+/)
                     .slice(0, 2).map(s => s[0]?.toUpperCase()).join("");

  return (
    <LocationGate
      pingPath="/api/me/location/ping"
      tokenKey="rescigo_cust_token"
      bodyShape="customer"
      label="Rescigo Health"
      onRevoked={() => { try { logout?.(); } catch { /* noop */ } }}
    >
    <div className="min-h-[100dvh] bg-white font-body text-[#111827]" data-testid="me-shell">
      {/* Centered mobile frame */}
      <div className="mx-auto max-w-[460px] min-h-[100dvh] bg-white shadow-[0_0_60px_rgba(220,38,38,0.06)] relative flex flex-col overflow-x-hidden">

        {/* ── Global Top Bar ── */}
        <header
          className="sticky top-0 z-30 bg-white/95 backdrop-blur-xl px-4 py-2.5 flex items-center gap-2"
          data-testid="me-topbar"
        >
          <Link to="/me" className="flex items-center gap-2 flex-1 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-white ring-1 ring-red-100 flex items-center justify-center shrink-0 shadow-sm">
              <img src="/brand/pwa-192.png" alt="Rescigo" className="w-7 h-7 object-contain"/>
            </div>
            <div className="min-w-0">
              <div className="font-display font-black text-[19px] leading-none tracking-tight">
                <span className="text-[#0B1340]">rescigo</span>
                <span className="text-[#E11D2E]">health</span>
              </div>
              <div className="text-[11px] text-[#374151] mt-1 truncate">Health &amp; Waste, Handled Right</div>
            </div>
          </Link>
          <Link
            to="/me/notifications"
            data-testid="me-alerts-btn"
            className="relative w-10 h-10 rounded-full bg-white flex items-center justify-center active:scale-95 transition-transform"
            aria-label="Alerts"
          >
            <Bell size={22} className="text-[#0B1340]"/>
            {alertCount > 0 && (
              <span data-testid="me-alerts-count" className="absolute -top-1 -right-1 min-w-[18px] h-[18px] px-1 rounded-full bg-[#DC2626] text-white text-[10px] font-bold flex items-center justify-center ring-2 ring-white">
                {alertCount > 9 ? "9+" : alertCount}
              </span>
            )}
          </Link>
          <button
            onClick={() => setDrawerOpen(true)}
            data-testid="me-profile-btn"
            className="w-11 h-11 rounded-full bg-[#E11D2E] text-white font-display font-bold text-[15px] flex items-center justify-center shadow-[0_6px_14px_rgba(225,29,46,0.35)] active:scale-95 transition-transform overflow-hidden"
            aria-label="Open profile menu"
          >
            {initials || <User size={16}/>}
          </button>
        </header>

        <main className="flex-1 pb-44 px-0 overflow-x-hidden" data-testid="me-main">
          <div className="min-w-0">
            {hubKey && hubTabs.length > 1 && <ServiceTabs tabs={hubTabs} forceActive={hubKey}/>}
            {healthOnly && (location.pathname === "/me/health" || location.pathname === "/me") && <CompleteProfileBanner compact/>}
            {soonMenu ? <MeComingSoon menuKey={soonMenu.key}/> : <Outlet />}
          </div>
        </main>

        {/* Global reminder alarm engine */}
        <MeReminderAlarm/>
        <PaymentDuePopup/>
        <MembershipPopup/>
        {!location.pathname.startsWith("/me/care/") && <AlertPopup/>}
        <PushPromptSheet/>
        {healthOnly && <ProfileReminderPopup/>}

        {/* Iter 177 — location update prompt (shows once per session
            if the customer's saved coords are missing / (0,0) / off-country) */}
        <LocationUpdatePrompt/>

        {/* ── Floating chat FAB (hidden on /chat, auto-hides while scrolling) ── */}
        {!["/me/chat", "/me/care/", "/me/requests", "/me/health/labs", "/me/health/ambulance", "/me/checkout", "/me/hygiene/bags", "/me/care-store", "/me/pharmacy", "/me/rentals"].some((x) => location.pathname.startsWith(x)) && (
          <Link
            to="/me/chat"
            data-testid="me-chat-fab"
            aria-hidden={fabHidden}
            className={`fixed z-30 bottom-[96px] right-[calc(50%-215px)] max-[500px]:right-3
                       w-12 h-12 rounded-full bg-gradient-to-br from-[#DC2626] to-[#B91C1C]
                       text-white flex items-center justify-center
                       shadow-[0_10px_30px_rgba(220,38,38,0.35)] ring-2 ring-white/90
                       active:scale-95 transition-all duration-200 ${
                         fabHidden
                           ? "opacity-0 translate-y-2 pointer-events-none"
                           : "opacity-100 translate-y-0"
                       }`}
            title="Chat with Rigo">
            <ChatCircleDots size={22} weight="fill"/>
            <span className="absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-[#86D67D] ring-2 ring-white animate-pulse"/>
          </Link>
        )}

        {/* ── Bottom nav: floating white bar, raised red Home pill in the middle ── */}
        <nav className="fixed z-40 bottom-0 left-1/2 -translate-x-1/2 w-full max-w-[460px] px-3 pb-2 pt-1 bg-gradient-to-t from-white via-white/95 to-white/0"
             data-testid="me-nav">
          <div className="grid items-center rounded-[26px] bg-white shadow-[0_8px_30px_rgba(17,24,39,0.12)] border border-[#F3F4F6] px-1 h-[70px]"
               style={{ gridTemplateColumns: `repeat(${Math.max(1, visibleTabs.length)}, minmax(0, 1fr))` }}>
            {visibleTabs.map((t) => (
              <NavLink key={t.key} to={t.to} end={t.end}
                       data-testid={`me-tab-${t.label.toLowerCase().replace(/\s+/g, "-")}`}
                       className="flex justify-center">
                {({ isActive }) => {
                  const on = isActive || (t.key === "home" && location.pathname.replace(/\/$/, "") === "/me");
                  return t.center ? (
                    <span className={`flex flex-col items-center justify-center gap-0.5 w-[92px] h-[58px] rounded-[22px] transition-all duration-200 ${
                      on ? "bg-gradient-to-b from-[#F0283A] to-[#D7102A] text-white shadow-[0_10px_22px_rgba(225,29,46,0.4)] -translate-y-1.5" : "text-[#0B1340]"}`}>
                      <t.icon size={26} weight={on ? "fill" : "regular"}/>
                      <span className="text-[12px] font-semibold">{t.label}</span>
                    </span>
                  ) : (
                    <span className={`relative flex flex-col items-center gap-1 transition-colors ${on ? "text-[#E11D2E]" : "text-[#0B1340]"}`}>
                      <t.icon size={25} weight={on ? "fill" : "regular"}/>
                      {t.soon && <span className="absolute -top-2 left-[calc(50%+4px)] px-1.5 rounded-full bg-[#F59E0B] text-white text-[9px] font-bold ring-2 ring-white" data-testid={`me-tab-soon-${t.key}`}>Soon</span>}
                      {t.key === "checkout" && cartCount > 0 && (
                        <span className="absolute -top-1.5 left-[calc(50%+6px)] min-w-[18px] h-[18px] px-1 rounded-full bg-[#E11D2E] text-white text-[10px] font-bold flex items-center justify-center ring-2 ring-white"
                              data-testid="me-cart-count">{cartCount > 9 ? "9+" : cartCount}</span>
                      )}
                      <span className="text-[11px] font-semibold">{t.label}</span>
                    </span>
                  );
                }}
              </NavLink>
            ))}
          </div>
          <div className="h-[env(safe-area-inset-bottom)]"/>
        </nav>

        {/* ── Slide-in profile drawer ── */}
        {drawerOpen && (
          <div
            className="fixed z-50 inset-0 bg-black/40 flex justify-start"
            onClick={() => setDrawerOpen(false)}
            data-testid="me-drawer-scrim">
            <div
              className="w-[86%] max-w-[380px] bg-white h-full overflow-y-auto animate-slideIn"
              onClick={(e) => e.stopPropagation()}
              data-testid="me-drawer">
              <div className="px-5 pt-6 pb-5 bg-gradient-to-br from-[#DC2626] to-[#991B1B] text-white">
                <div className="flex items-center gap-3">
                  <div className="w-14 h-14 rounded-full bg-white/10 ring-1 ring-white/20 font-display font-bold text-xl flex items-center justify-center">
                    {initials || <User size={20}/>}
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="font-display text-lg leading-tight truncate">{customer.name}</div>
                    {customer.phone && (
                      <div className="text-[12px] text-white/70 font-mono">{customer.phone}</div>
                    )}
                    {customer.customer_code && (
                      <div className="mt-1 inline-block text-[10px] uppercase tracking-widest font-bold bg-white/10 rounded-full px-2 py-0.5">
                        {customer.customer_code}
                      </div>
                    )}
                  </div>
                </div>
              </div>
              <div className="py-2">
                {visibleMenu.map(item => (
                  <Link
                    key={item.to}
                    to={item.to}
                    onClick={() => setDrawerOpen(false)}
                    data-testid={`me-menu-${item.label.toLowerCase().replace(/\s+/g,"-")}`}
                    className="flex items-center gap-3 px-5 py-3 hover:bg-[#FEF2F2] transition-colors">
                    <div className="w-10 h-10 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0">
                      <item.icon size={18} weight="duotone"/>
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="text-[14px] font-semibold text-[#111827]">{item.label}</div>
                      <div className="text-[11px] text-gray-500 truncate">{item.note}</div>
                    </div>
                    <CaretRight size={12} className="text-gray-400"/>
                  </Link>
                ))}
                <div className="mx-5 my-2 border-t border-gray-100"/>
                {cms.isFeatureVisible("profile", "menu_rewards") && (
                <Link
                  to="/me/affiliate"
                  onClick={() => setDrawerOpen(false)}
                  data-testid="me-menu-rewards"
                  className="flex items-center gap-3 px-5 py-3 hover:bg-[#FEF2F2] transition-colors">
                  <div className="w-10 h-10 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0">
                    <Coins size={18} weight="duotone"/>
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="text-[14px] font-semibold text-[#111827]">Rewards</div>
                    <div className="text-[11px] text-gray-500 truncate">Refer & earn</div>
                  </div>
                  <CaretRight size={12} className="text-gray-400"/>
                </Link>
                )}
                <div className="mx-5 my-2 border-t border-gray-100"/>
                <button
                  onClick={handleLogout}
                  data-testid="me-menu-logout"
                  className="w-full flex items-center gap-3 px-5 py-3 hover:bg-[#FEF2F2] transition-colors text-[#DC2626]">
                  <div className="w-10 h-10 rounded-xl bg-[#FEE2E2] flex items-center justify-center shrink-0">
                    <SignOut size={18} weight="duotone"/>
                  </div>
                  <div className="text-[14px] font-semibold">Sign out</div>
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      <style>{`
        @keyframes slideIn { from { transform: translateX(-100%); } to { transform: translateX(0); } }
        .animate-slideIn { animation: slideIn 0.22s ease-out; }
      `}</style>
    </div>
    </LocationGate>
  );
}
