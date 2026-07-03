import React, { useEffect } from "react";
import { NavLink, Outlet, Navigate, useNavigate, useLocation } from "react-router-dom";
import { Truck, List, SignOut, Leaf, ArrowLeft } from "@phosphor-icons/react";
import { useStaffAuth } from "../../lib/staffAuth";
import { staffApi, getGps } from "../../lib/staffApi";

export default function StaffLayout() {
  const { staff, logout, ready } = useStaffAuth();
  const nav = useNavigate();
  const loc = useLocation();

  // Periodic GPS ping (every 60s) if present
  useEffect(() => {
    if (!staff) return;
    let timer;
    const doPing = async () => {
      try {
        const gps = await getGps({ timeout: 5000, maximumAge: 30000 });
        await staffApi.post("/staff-app/ping", {
          latitude: gps.latitude, longitude: gps.longitude, activity: "active",
        });
      } catch (err) {
        // Background GPS ping — silent by design (permission denied / offline).
        // Log at debug so devs can trace without user-visible spam.
        if (process.env.NODE_ENV !== "production") {
          console.debug("[staff] gps ping skipped:", err?.message || err);
        }
      }
    };
    timer = setInterval(doPing, 60000);
    return () => clearInterval(timer);
  }, [staff]);

  if (!ready) return null;
  if (!staff) return <Navigate to="/staff-app/login" replace />;

  const onTaskRoute = /^\/staff-app\/tasks\/[^/]+/.test(loc.pathname);

  return (
    <div className="min-h-screen bg-[#F7F6F2]" data-testid="staff-shell">
      <header className="sticky top-0 z-20 bg-[#0F1F0C] text-white">
        <div className="max-w-lg mx-auto flex items-center gap-3 px-4 h-14">
          {onTaskRoute ? (
            <button onClick={() => nav("/staff-app/tasks")} className="p-1.5 -ml-1.5 hover:bg-white/10 rounded" data-testid="staff-back">
              <ArrowLeft size={18} />
            </button>
          ) : (
            <img src="/brand/rescigo-mark-128.png" alt="Rescigo"
                  className="w-8 h-8 rounded-md object-contain bg-white p-1 ring-1 ring-white/20"/>
          )}
          <div className="flex-1 min-w-0">
            <div className="text-[10px] uppercase tracking-[0.2em] text-white/50 leading-none">Field staff</div>
            <div className="font-heading text-[15px] leading-tight truncate" data-testid="staff-name">{staff.name}</div>
          </div>
          <button
            data-testid="staff-logout"
            onClick={async () => { await logout(); nav("/staff-app/login"); }}
            className="p-2 rounded hover:bg-white/10 text-white/80"
            title="Sign out"
          ><SignOut size={18} /></button>
        </div>
      </header>

      <main className="max-w-lg mx-auto px-4 py-5 pb-24">
        <Outlet />
      </main>

      <nav className="fixed bottom-0 left-0 right-0 bg-white border-t border-[#E5E2D9] z-20">
        <div className="max-w-lg mx-auto grid grid-cols-2">
          <Tab to="/staff-app" end label="Duty" icon={Leaf} />
          <Tab to="/staff-app/tasks" label="My tasks" icon={List} />
        </div>
      </nav>
    </div>
  );
}

const Tab = ({ to, end, label, icon: Icon }) => (
  <NavLink
    to={to}
    end={end}
    data-testid={`staff-tab-${label.toLowerCase().replace(" ", "-")}`}
    className={({ isActive }) =>
      `flex flex-col items-center gap-0.5 py-3 text-[10px] uppercase tracking-[0.18em] ${
        isActive ? "text-[#2D5A27]" : "text-[#8A8780]"
      }`
    }
  >
    {({ isActive }) => (
      <>
        <Icon size={20} weight={isActive ? "fill" : "duotone"} />
        <span>{label}</span>
      </>
    )}
  </NavLink>
);
