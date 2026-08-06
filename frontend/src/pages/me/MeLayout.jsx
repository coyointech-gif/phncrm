import React, { useEffect, useState } from "react";
import { NavLink, Outlet, Navigate, Link, useNavigate, useLocation } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import {
  House, ShoppingBag, ChatCircleDots, User,
  Bell, MapPin, SignOut, CaretRight,
  Receipt, Package, Calendar, Truck, Coins, Certificate, Ticket,
  PaperPlaneTilt,
} from "@phosphor-icons/react";
import { useCustAuth } from "../../lib/customerAuth";

/**
 * Iter 149 · Premium customer-app shell.
 *
 * Design blueprint: healthcare-trust (calm greens) blended with
 * food-tech energy (orange CTAs, dense cards, bottom nav).
 * Mobile-first, max-w-[460px] centered on desktop, glass header
 * and bottom nav, floating Rigo FAB.
 */

const BOTTOM_TABS = [
  { to: "/me",          label: "Home",     icon: House,           end: true },
  { to: "/me/services", label: "Services", icon: ShoppingBag },
  { to: "/me/chat",     label: "Rigo",     icon: ChatCircleDots },
  { to: "/me/profile",  label: "Profile",  icon: User },
];

const PROFILE_MENU = [
  { to: "/me/profile",       label: "Account",       icon: User,           note: "Address, contact, preferences" },
  { to: "/me/customer-care", label: "Customer care", icon: Ticket,         note: "Tickets & our replies" },
  { to: "/me/dues",          label: "Dues",          icon: Receipt,        note: "Invoices & payments" },
  { to: "/me/orders",        label: "Orders",        icon: Package,        note: "Product purchases" },
  { to: "/me/bookings",      label: "Bookings",      icon: Calendar,       note: "Health & service bookings" },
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

  const shortName  = (customer.name || "").split(" ")[0] || "there";
  const initials   = (customer.name || "?").trim().split(/\s+/)
                       .slice(0, 2).map(s => s[0]?.toUpperCase()).join("");
  const areaLine   = customer.ward || customer.address || "Kerala, India";

  return (
    <div className="min-h-[100dvh] bg-[#F9FAF9] font-body text-[#0F1F0C]"
         data-testid="me-shell">
      {/* Centered mobile-first frame */}
      <div className="mx-auto max-w-[460px] min-h-[100dvh] bg-[#F9FAF9] shadow-[0_0_60px_rgba(15,31,12,0.08)] relative flex flex-col overflow-x-hidden">

        {/* ── Sticky glass header ──────────────────────────────── */}
        <header className="sticky top-0 z-30 backdrop-blur-xl bg-white/85 border-b border-green-900/5"
                 data-testid="me-header">
          <div className="flex items-center gap-3 px-4 h-16">
            <button
              onClick={() => setDrawerOpen(true)}
              data-testid="me-avatar-btn"
              className="w-10 h-10 rounded-full bg-gradient-to-br from-[#2D5A27] to-[#0F1F0C] text-white font-display font-bold text-sm flex items-center justify-center shadow-md active:scale-95 transition-transform">
              {initials || <User size={16} weight="fill"/>}
            </button>
            <div className="flex-1 min-w-0">
              <div className="text-[10px] uppercase tracking-[0.18em] text-[#9CA3AF] font-bold">
                Hello, {shortName}
              </div>
              <div className="flex items-center gap-1 mt-0.5 text-[13px] text-[#0F1F0C]">
                <MapPin size={11} weight="fill" className="text-[#F97316]"/>
                <span className="truncate max-w-[200px] font-medium" data-testid="me-area">{areaLine}</span>
              </div>
            </div>
            <Link to="/me/customer-care" data-testid="me-notif"
                   className="relative w-10 h-10 rounded-full bg-white ring-1 ring-green-900/10 flex items-center justify-center active:scale-95 transition-transform">
              <Bell size={18} weight="duotone" className="text-[#0F1F0C]"/>
              <span className="absolute top-2 right-2 w-2 h-2 rounded-full bg-[#F97316] ring-2 ring-white"/>
            </Link>
          </div>
        </header>

        {/* ── Scrollable page area ────────────────────────────── */}
        <main className="flex-1 pb-24" data-testid="me-main">
          <Outlet />
        </main>

        {/* ── Rigo FAB (hidden on chat page) ──────────────────── */}
        {!location.pathname.startsWith("/me/chat") && (
          <Link
            to="/me/chat"
            data-testid="me-chat-fab"
            className="fixed z-30 bottom-24 right-[calc(50%-215px)] max-[500px]:right-4
                       w-14 h-14 rounded-full bg-gradient-to-br from-[#F97316] to-[#EA580C]
                       text-white flex items-center justify-center
                       shadow-[0_10px_30px_rgba(249,115,22,0.35)]
                       active:scale-95 transition-transform"
            title="Chat with Rigo">
            <ChatCircleDots size={26} weight="fill"/>
            <span className="absolute -top-0.5 -right-0.5 w-3 h-3 rounded-full bg-[#86D67D] ring-2 ring-white animate-pulse"/>
          </Link>
        )}

        {/* ── Bottom nav ──────────────────────────────────────── */}
        <nav
          className="fixed z-40 bottom-0 left-1/2 -translate-x-1/2 w-full max-w-[460px]
                     backdrop-blur-xl bg-white/90 border-t border-green-900/5"
          data-testid="me-nav">
          <div className="grid grid-cols-4">
            {BOTTOM_TABS.map((t) => (
              <NavLink
                key={t.to}
                to={t.to}
                end={t.end}
                data-testid={`me-tab-${t.label.toLowerCase()}`}
                className={({ isActive }) =>
                  `flex flex-col items-center gap-1 py-3 transition-colors ${
                    isActive ? "text-[#2D5A27]" : "text-[#9CA3AF]"
                  }`
                }>
                {({ isActive }) => (
                  <>
                    <div className={`w-11 h-8 rounded-full flex items-center justify-center transition-colors ${
                      isActive ? "bg-[#86D67D]/30" : ""
                    }`}>
                      <t.icon size={22} weight={isActive ? "fill" : "regular"}/>
                    </div>
                    <span className={`text-[10px] font-bold uppercase tracking-[0.10em] ${
                      isActive ? "text-[#0F1F0C]" : "text-[#9CA3AF]"
                    }`}>{t.label}</span>
                  </>
                )}
              </NavLink>
            ))}
          </div>
          <div className="h-[env(safe-area-inset-bottom)]"/>
        </nav>

        {/* ── Slide-in profile drawer ─────────────────────────── */}
        {drawerOpen && (
          <div
            className="fixed z-50 inset-0 bg-black/40 flex justify-start"
            onClick={() => setDrawerOpen(false)}
            data-testid="me-drawer-scrim">
            <div
              className="w-[86%] max-w-[380px] bg-white h-full overflow-y-auto animate-slideIn"
              onClick={(e) => e.stopPropagation()}
              data-testid="me-drawer">
              <div className="px-5 pt-6 pb-5 bg-gradient-to-br from-[#0F1F0C] to-[#1B3B18] text-white">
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
                    className="flex items-center gap-3 px-5 py-3 hover:bg-[#F9FAF9] transition-colors">
                    <div className="w-10 h-10 rounded-xl bg-[#F0F7EF] text-[#2D5A27] flex items-center justify-center shrink-0">
                      <item.icon size={18} weight="duotone"/>
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="text-[14px] font-semibold text-[#0F1F0C]">{item.label}</div>
                      <div className="text-[11px] text-[#9CA3AF] truncate">{item.note}</div>
                    </div>
                    <CaretRight size={12} className="text-[#9CA3AF]"/>
                  </Link>
                ))}
                <div className="mx-5 my-2 border-t border-green-900/5"/>
                <button
                  onClick={handleLogout}
                  data-testid="me-menu-logout"
                  className="w-full flex items-center gap-3 px-5 py-3 hover:bg-[#FEF2EC] transition-colors text-[#DC2626]">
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
  );
}
