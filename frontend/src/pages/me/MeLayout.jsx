import React from "react";
import { NavLink, Outlet, Navigate, Link } from "react-router-dom";
import { House, Calendar, Truck, Receipt, Certificate, Leaf, PaperPlaneTilt, Coins, User, ShoppingBag, Package } from "@phosphor-icons/react";
import { useCustAuth } from "../../lib/customerAuth";

const TABS = [
  { to: "/me", label: "Home", icon: House, end: true },
  { to: "/me/services", label: "Services", icon: ShoppingBag },
  { to: "/me/orders", label: "Orders", icon: Package },
  { to: "/me/bookings", label: "Bookings", icon: Calendar },
  { to: "/me/requests", label: "Requests", icon: PaperPlaneTilt },
  { to: "/me/tracking", label: "Tracking", icon: Truck },
  { to: "/me/dues", label: "Dues", icon: Receipt },
  { to: "/me/affiliate", label: "Rewards", icon: Coins },
  { to: "/me/certificates", label: "Certs", icon: Certificate },
];

export default function MeLayout() {
  const { customer, ready } = useCustAuth();
  if (!ready) return null;
  if (!customer) return <Navigate to="/me/login" replace />;

  return (
    <div className="min-h-screen bg-[#F7F6F2]" data-testid="me-shell">
      <header className="sticky top-0 z-20 bg-white border-b border-[#E5E2D9]">
        <div className="max-w-lg mx-auto flex items-center gap-3 px-4 h-14">
          <div className="w-8 h-8 rounded-md bg-[#2D5A27] flex items-center justify-center">
            <Leaf size={16} color="#FFFFFF" weight="fill" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] leading-none">Welcome</div>
            <div className="font-heading text-[15px] leading-tight truncate" data-testid="me-name">{customer.name}</div>
          </div>
          <Link to="/me/profile" data-testid="me-profile-btn"
                className="w-9 h-9 rounded-full bg-[#EFF3EE] hover:bg-[#D4E0D1] flex items-center justify-center text-[#2D5A27] transition"
                title="My profile">
            <User size={18} weight="fill"/>
          </Link>
        </div>
      </header>

      <main className="max-w-lg mx-auto px-4 py-5 pb-24">
        <Outlet />
      </main>

      <nav className="fixed bottom-0 left-0 right-0 bg-white border-t border-[#E5E2D9] z-20" data-testid="me-nav">
        <div className="max-w-lg mx-auto grid grid-cols-7">
          {TABS.map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              data-testid={`me-tab-${t.label.toLowerCase()}`}
              className={({ isActive }) =>
                `flex flex-col items-center gap-0.5 py-2.5 text-[9px] uppercase tracking-[0.12em] ${
                  isActive ? "text-[#2D5A27]" : "text-[#8A8780]"
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <t.icon size={18} weight={isActive ? "fill" : "regular"} />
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
