import React, { useEffect, useState } from "react";
import { NavLink, Outlet, Navigate, Link, useNavigate, useLocation } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import {
  House, ShoppingBag, Calendar, Heartbeat, User,
  Bell, ChatCircleDots, SignOut, CaretRight,
  Receipt, Truck, Coins, Certificate, Ticket, PaperPlaneTilt,
} from "@phosphor-icons/react";
import { useCustAuth } from "../../lib/customerAuth";

/**
 * Iter 151 · Rescigo Health — customer shell.
 * Redirect: red primary (brand), white/soft-pink backgrounds, mascot-first hero.
 * Reference design provided by user (Aug 2026).
 */

const BOTTOM_TABS = [
  { to: "/me",          label: "Home",     icon: House,       end: true },
  { to: "/me/services", label: "Services", icon: ShoppingBag },
  { to: "/me/bookings", label: "Bookings", icon: Calendar },
  { to: "/me/health",   label: "Health",   icon: Heartbeat },
  { to: "/me/profile",  label: "Profile",  icon: User },
];

const PROFILE_MENU = [
  { to: "/me/profile",       label: "Account",       icon: User,           note: "Address, contact, preferences" },
  { to: "/me/customer-care", label: "Customer care", icon: Ticket,         note: "Tickets & our replies" },
  { to: "/me/dues",          label: "Dues",          icon: Receipt,        note: "Invoices & payments" },
  { to: "/me/tracking",      label: "Tracking",      icon: Truck,          note: "Live pickup tracking" },
  { to: "/me/affiliate",     label: "Rewards",       icon: Coins,          note: "Refer & earn" },
  { to: "/me/certificates",  label: "Certificates",  icon: Certificate,    note: "Your CO₂-savings certs" },
  { to: "/me/requests",      label: "Requests",      icon: PaperPlaneTilt, note: "Special pickups & bookings" },
];

export default function MeLayout() {
  const { customer, ready, logout } = useCustAuth();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const nav = useNavigate();
  const location = useLocation();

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

  useEffect(() => { setDrawerOpen(false); }, [location.pathname]);

  if (!ready) return null;
  if (!customer) return <Navigate to="/me/login" replace />;

  const handleLogout = () => {
    setDrawerOpen(false);
    logout?.();
    nav("/me/login", { replace: true });
  };
  const initials = (customer.name || "?").trim().split(/\s+/)
                     .slice(0, 2).map(s => s[0]?.toUpperCase()).join("");

  return (
    <div className="min-h-[100dvh] bg-white font-body text-[#111827]" data-testid="me-shell">
      {/* Centered mobile frame */}
      <div className="mx-auto max-w-[460px] min-h-[100dvh] bg-white shadow-[0_0_60px_rgba(220,38,38,0.06)] relative flex flex-col overflow-x-hidden">

        <main className="flex-1 pb-24 px-0" data-testid="me-main">
          <div className="min-w-0">
            <Outlet />
          </div>
        </main>

        {/* ── Floating chat FAB (hidden on /chat) ── */}
        {!location.pathname.startsWith("/me/chat") && (
          <Link
            to="/me/chat"
            data-testid="me-chat-fab"
            className="fixed z-30 bottom-24 right-[calc(50%-215px)] max-[500px]:right-4
                       w-14 h-14 rounded-full bg-gradient-to-br from-[#DC2626] to-[#B91C1C]
                       text-white flex items-center justify-center
                       shadow-[0_10px_30px_rgba(220,38,38,0.35)]
                       active:scale-95 transition-transform"
            title="Chat with Rigo">
            <ChatCircleDots size={26} weight="fill"/>
            <span className="absolute -top-0.5 -right-0.5 w-3 h-3 rounded-full bg-[#86D67D] ring-2 ring-white animate-pulse"/>
          </Link>
        )}

        {/* ── Bottom nav (5 tabs — Home / Services / Bookings / Health / Profile) ── */}
        <nav
          className="fixed z-40 bottom-0 left-1/2 -translate-x-1/2 w-full max-w-[460px]
                     backdrop-blur-xl bg-white/95 border-t border-gray-100 shadow-[0_-4px_20px_rgba(0,0,0,0.04)]"
          data-testid="me-nav">
          <div className="grid grid-cols-5">
            {BOTTOM_TABS.map((t) => (
              <NavLink
                key={t.to}
                to={t.to}
                end={t.end}
                data-testid={`me-tab-${t.label.toLowerCase()}`}
                className={({ isActive }) =>
                  `flex flex-col items-center gap-1 pt-3 pb-2 transition-colors relative ${
                    isActive ? "text-[#DC2626]" : "text-gray-400"
                  }`
                }>
                {({ isActive }) => (
                  <>
                    <t.icon size={22} weight={isActive ? "fill" : "regular"}/>
                    <span className={`text-[10px] font-semibold tracking-wide ${
                      isActive ? "text-[#DC2626]" : "text-gray-500"
                    }`}>{t.label}</span>
                    {isActive && (
                      <span className="absolute bottom-1 w-6 h-0.5 rounded-full bg-[#DC2626]"/>
                    )}
                  </>
                )}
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
                    {initials}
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
                {PROFILE_MENU.map(item => (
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

      {/* Expose drawer open globally so Dashboard header can trigger it */}
      <button data-testid="me-open-drawer-slot"
               onClick={() => setDrawerOpen(true)}
               className="hidden"/>
    </div>
  );
}

// Expose a helper via CustomEvent — Dashboard uses this to open drawer.
