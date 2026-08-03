import React, { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, Navigate, Link, useNavigate, useLocation } from "react-router-dom";
import {
  House, Calendar, Truck, Receipt, Certificate, PaperPlaneTilt, Coins,
  User, ShoppingBag, Package, SignOut, CaretRight, ChatCircleDots,
  Ticket,
} from "@phosphor-icons/react";
import { useCustAuth } from "../../lib/customerAuth";
import { RIGO_AVATAR_URL } from "../../components/rigo";

// Bottom nav — keep it lean, only the 4 most-used destinations
const BOTTOM_TABS = [
  { to: "/me", label: "Home", icon: House, end: true },
  { to: "/me/services", label: "Services", icon: ShoppingBag },
  { to: "/me/requests", label: "Requests", icon: PaperPlaneTilt },
  { to: "/me/dues", label: "Dues", icon: Receipt },
];

// Profile-icon dropdown — everything else lives here
const PROFILE_MENU = [
  { to: "/me/profile", label: "Profile", icon: User, note: "Your account & address" },
  { to: "/me/chat", label: "Chat · Rigo", icon: ChatCircleDots, note: "Ask Rigo or our office team" },
  { to: "/me/customer-care", label: "Customer Care", icon: Ticket, note: "Your tickets & our replies" },
  { to: "/me/dues", label: "Dues", icon: Receipt, note: "Invoices & payments" },
  { to: "/me/orders", label: "Orders", icon: Package, note: "Product purchases" },
  { to: "/me/bookings", label: "Bookings", icon: Calendar, note: "Health & service bookings" },
  { to: "/me/tracking", label: "Tracking", icon: Truck, note: "Live pickup tracking" },
  { to: "/me/affiliate", label: "Rewards", icon: Coins, note: "Referrals & earnings" },
  { to: "/me/certificates", label: "Certificates", icon: Certificate, note: "Your CO₂-savings certs" },
];

export default function MeLayout() {
  const { customer, ready, logout } = useCustAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef(null);
  const nav = useNavigate();
  const location = useLocation();

  // Iter 138 — presence heartbeat. Fires on every SPA route change and
  // every 30s while the tab is visible so staff CRM sees an "Active"
  // tag and the page the customer is currently viewing.
  useEffect(() => {
    if (!customer) return;
    const beat = () => {
      if (document.hidden) return;
      import("../../lib/customerAuth").then(({ custApi }) => {
        custApi.post("/me/presence", { page: location.pathname }).catch(() => {});
      });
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

  // Close dropdown on outside click or Escape
  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false);
    };
    const onKey = (e) => { if (e.key === "Escape") setMenuOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  if (!ready) return null;
  if (!customer) return <Navigate to="/me/login" replace />;

  const handleLogout = () => {
    setMenuOpen(false);
    logout?.();
    nav("/me/login", { replace: true });
  };

  return (
    <div className="min-h-screen bg-[#F7F6F2]" data-testid="me-shell">
      <header className="sticky top-0 z-30 bg-white border-b border-[#E5E2D9]">
        <div className="max-w-lg mx-auto flex items-center gap-3 px-4 h-14">
          <img src="/brand/rescigo-mark-128.png" alt="Rescigo"
                className="w-8 h-8 rounded-md object-contain bg-white ring-1 ring-[#E5E2D9] p-0.5"/>
          <div className="flex-1 min-w-0">
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] leading-none">Welcome</div>
            <div className="font-heading text-[15px] leading-tight truncate" data-testid="me-name">{customer.name}</div>
          </div>

          <div className="relative" ref={menuRef}>
            <button
              onClick={() => setMenuOpen(v => !v)}
              data-testid="me-profile-btn"
              aria-label="Open profile menu"
              aria-expanded={menuOpen}
              className={`w-9 h-9 rounded-full flex items-center justify-center transition ring-1 ${
                menuOpen
                  ? "bg-[#2D5A27] text-white ring-[#2D5A27]"
                  : "bg-[#EFF3EE] hover:bg-[#D4E0D1] text-[#2D5A27] ring-transparent"
              }`}>
              <User size={18} weight="fill"/>
            </button>

            {menuOpen && (
              <div
                data-testid="me-profile-menu"
                className="absolute right-0 top-11 w-72 bg-white rounded-xl shadow-lg ring-1 ring-[#E5E2D9] py-2 z-40"
              >
                <div className="px-4 py-2 border-b border-[#E5E2D9]">
                  <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">Signed in as</div>
                  <div className="text-sm font-medium truncate">{customer.name}</div>
                  {customer.phone && (
                    <div className="text-[11px] text-[#5C5A55] font-mono">{customer.phone}</div>
                  )}
                </div>
                <div className="py-1">
                  {PROFILE_MENU.map(item => (
                    <Link
                      key={item.to}
                      to={item.to}
                      onClick={() => setMenuOpen(false)}
                      data-testid={`me-menu-${item.label.toLowerCase()}`}
                      className="flex items-center gap-3 px-4 py-2.5 hover:bg-[#F7F6F2] transition"
                    >
                      <div className="w-8 h-8 rounded-md bg-[#EFF3EE] flex items-center justify-center text-[#2D5A27] shrink-0">
                        <item.icon size={16} weight="duotone"/>
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="text-sm font-medium text-[#1A1A1A]">{item.label}</div>
                        <div className="text-[11px] text-[#8A8780] truncate">{item.note}</div>
                      </div>
                      <CaretRight size={12} className="text-[#8A8780]"/>
                    </Link>
                  ))}
                </div>
                <div className="border-t border-[#E5E2D9] pt-1">
                  <button
                    onClick={handleLogout}
                    data-testid="me-menu-logout"
                    className="w-full flex items-center gap-3 px-4 py-2.5 hover:bg-[#FBE7DD] transition text-[#C25D38]"
                  >
                    <div className="w-8 h-8 rounded-md bg-[#FBE7DD] flex items-center justify-center shrink-0">
                      <SignOut size={16} weight="duotone"/>
                    </div>
                    <div className="text-sm font-medium">Sign out</div>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      <main className="max-w-lg mx-auto px-4 py-5 pb-24">
        <Outlet />
      </main>

      {/* Iter 90/92 — floating Rigo chat FAB with mascot avatar */}
      {!window.location.pathname.startsWith("/me/chat") && (
        <Link
          to="/me/chat"
          data-testid="me-chat-fab"
          className="fixed bottom-24 right-4 z-30 w-14 h-14 rounded-full bg-white ring-2 ring-[#C25D38]/50 shadow-lg overflow-hidden transition-transform hover:scale-105"
          title="Chat with Rigo"
        >
          <img src={RIGO_AVATAR_URL} alt="Rigo" className="w-full h-full object-cover" />
          <span className="absolute -top-0.5 -right-0.5 w-3.5 h-3.5 rounded-full bg-[#C25D38] ring-2 ring-white animate-pulse"/>
        </Link>
      )}

      <nav
        className="fixed bottom-0 left-0 right-0 bg-white border-t border-[#E5E2D9] z-20"
        data-testid="me-nav"
      >
        <div className="max-w-lg mx-auto grid grid-cols-4">
          {BOTTOM_TABS.map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              data-testid={`me-tab-${t.label.toLowerCase()}`}
              className={({ isActive }) =>
                `flex flex-col items-center gap-1 py-3 text-[10px] uppercase tracking-[0.14em] ${
                  isActive ? "text-[#2D5A27]" : "text-[#8A8780]"
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <t.icon size={22} weight={isActive ? "fill" : "regular"} />
                  <span>{t.label}</span>
                </>
              )}
            </NavLink>
          ))}
        </div>
      </nav>
    </div>
  );
}
