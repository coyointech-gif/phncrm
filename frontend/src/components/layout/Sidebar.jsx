import React, { useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  Gauge, MapTrifold, CurrencyInr, Users, ChatsCircle, Path, MapPin, UsersThree,
  Truck, QrCode, Warehouse, ShieldCheck, ChartLine, Certificate, Gear,
  Handshake, CaretLeft, CaretRight, Leaf, Calendar,
} from "@phosphor-icons/react";
import { useAuth } from "../../lib/auth";

const COORDINATOR_HIDDEN_ITEMS = new Set([
  "/workforce/shifts",
  "/workforce/payroll",
]);
// Staff Management module — only superadmin / admin / hr can see it
const STAFF_MGMT_ROLES = new Set(["superadmin", "admin", "hr"]);
// Groups hidden for Service Coordinator (they manage ops, not config)
const COORDINATOR_HIDDEN_GROUPS = new Set([
  "1. Master Control",
  "2. Service & Pricing",
  "A. Staff Management",
  "8. Risk & Finance",
  "10. Administration",
  "System",
]);

const MODULES = [
  {
    group: "Overview",
    items: [
      { to: "/dashboard", label: "Dashboard", icon: Gauge },
    ],
  },
  {
    group: "1. Master Control",
    items: [
      { to: "/master/locations", label: "Location Hierarchy", icon: MapTrifold },
      { to: "/master/zones", label: "Health Zones", icon: Path },
      { to: "/master/schedules", label: "Collection Schedule", icon: Gauge },
      { to: "/master/drop-locations", label: "Drop Locations", icon: MapPin },
    ],
  },
  {
    group: "A. Staff Management",
    items: [
      { to: "/admin/staff-mgmt", label: "Staff List", icon: UsersThree },
      { to: "/admin/staff-mgmt/new", label: "Create Staff", icon: Users },
      { to: "/admin/staff-mgmt/attendance", label: "Attendance & Time", icon: Gauge },
      { to: "/admin/staff-mgmt/logs", label: "Break & Activity Logs", icon: ShieldCheck },
      { to: "/admin/staff-mgmt/payroll", label: "Payroll Summary", icon: CurrencyInr },
      { to: "/admin/staff-mgmt/roles", label: "Roles & Permissions", icon: ShieldCheck },
    ],
  },
  {
    group: "2. Service & Pricing",
    items: [
      { to: "/pricing/service-categories", label: "Service Categories", icon: CurrencyInr },
      { to: "/pricing/services", label: "Service Types", icon: CurrencyInr },
      { to: "/pricing/waste-types", label: "Waste Types", icon: Leaf },
      { to: "/pricing/waste-report", label: "Waste Reports", icon: ChartLine },
      { to: "/pricing/distance", label: "Distance Pricing", icon: CurrencyInr },
      { to: "/pricing/charges", label: "Extra Charges", icon: CurrencyInr },
      { to: "/pricing/products", label: "Products", icon: CurrencyInr },
      { to: "/pricing/packages", label: "Packages", icon: CurrencyInr },
      { to: "/pricing/calculator", label: "Price Calculator", icon: CurrencyInr },
    ],
  },
  {
    group: "3. Customer Mgmt",
    items: [
      { to: "/customers", label: "Customer List", icon: Users },
      { to: "/customers/verify", label: "Verification Queue", icon: ShieldCheck },
    ],
  },
  {
    group: "4. CRM & Leads",
    items: [
      { to: "/crm/leads", label: "Leads Pipeline", icon: ChatsCircle },
      { to: "/crm/tickets", label: "Tickets", icon: ChatsCircle },
    ],
  },
  {
    group: "5. Operations",
    items: [
      { to: "/operations", label: "Daily Planning & Tasks", icon: Path },
      { to: "/operations/service-requests", label: "Service Requests", icon: ChatsCircle },
      { to: "/operations/service-requests/daily", label: "Daily Collection List", icon: Calendar },
      { to: "/operations/routes/daily", label: "Route · Daily View", icon: Calendar },
      { to: "/operations/routes/new", label: "Route · Create Plan", icon: Path },
      { to: "/operations/routes?status=draft", label: "Route · Optimized", icon: Path },
      { to: "/operations/routes?status=assigned", label: "Route · Jobs", icon: Path },
      { to: "/live", label: "Live Ops Dashboard", icon: MapTrifold },
    ],
  },
  {
    group: "6. Field Workforce",
    items: [
      { to: "/staff", label: "Field Staff", icon: UsersThree },
      { to: "/workforce/leaderboard", label: "Leaderboard", icon: ChartLine },
      { to: "/workforce/shifts", label: "Shift Scheduler", icon: Gauge },
      { to: "/workforce/payroll", label: "Payroll", icon: CurrencyInr },
      { to: "/fleet", label: "Fleet & Vehicles", icon: Truck },
    ],
  },
  {
    group: "7. Chain of Custody",
    items: [
      { to: "/qr", label: "QR & Inventory", icon: QrCode },
      { to: "/disposal", label: "Disposal Center", icon: Warehouse },
    ],
  },
  {
    group: "8. Risk & Finance",
    items: [
      { to: "/fraud", label: "Fraud & Control", icon: ShieldCheck },
      { to: "/finance/invoices", label: "Invoices", icon: CurrencyInr },
      { to: "/finance/transactions", label: "Transactions", icon: CurrencyInr },
      { to: "/finance/revenue", label: "Revenue", icon: ChartLine },
      { to: "/finance/settings", label: "Finance Settings", icon: Gear },
    ],
  },
  {
    group: "9. Insights & Impact",
    items: [
      { to: "/analytics", label: "Analytics & Reports", icon: ChartLine },
      { to: "/certificates", label: "Certificates", icon: Certificate },
    ],
  },
  {
    group: "10. Administration",
    items: [
      { to: "/franchise", label: "Franchise Management", icon: Handshake },
      { to: "/settings", label: "System Settings", icon: Gear },
    ],
  },
  {
    group: "System",
    items: [
      { to: "/audit-logs", label: "Audit Logs", icon: ShieldCheck },
    ],
  },
];

export default function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const { user } = useAuth();
  const isCoordinator = user?.role === "service_coordinator";
  const canSeeStaffMgmt = user && STAFF_MGMT_ROLES.has(user.role);
  let visibleModules = isCoordinator
    ? MODULES
        .filter(g => !COORDINATOR_HIDDEN_GROUPS.has(g.group))
        .map(g => ({ ...g, items: g.items.filter(it => !COORDINATOR_HIDDEN_ITEMS.has(it.to)) }))
    : MODULES;
  // Hide Staff Management group from anyone except superadmin / admin / hr
  if (!canSeeStaffMgmt) {
    visibleModules = visibleModules.filter(g => g.group !== "A. Staff Management");
  }

  return (
    <aside
      data-testid="sidebar"
      className={`${collapsed ? "w-16" : "w-64"} shrink-0 border-r border-[#E5E2D9] bg-white sticky top-0 h-screen overflow-y-auto transition-[width] duration-200`}
    >
      <div className="flex items-center gap-2 p-4 border-b border-[#E5E2D9] h-16">
        <div className={`w-9 h-9 rounded-md ${isCoordinator ? "bg-[#4A7C59]" : "bg-[#2D5A27]"} flex items-center justify-center shrink-0`}>
          <Leaf size={20} color="#FFFFFF" weight="fill" />
        </div>
        {!collapsed && (
          <div className="flex-1">
            <div className="font-heading font-semibold text-[15px] leading-tight text-[#1A1A1A]">Rescigo</div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">
              {isCoordinator ? "Coordinator Panel" : "Admin Control"}
            </div>
          </div>
        )}
        <button
          data-testid="sidebar-toggle"
          onClick={() => setCollapsed(c => !c)}
          className="p-1.5 rounded hover:bg-[#EFEDE5] text-[#5C5A55]"
          title={collapsed ? "Expand" : "Collapse"}
        >
          {collapsed ? <CaretRight size={14} /> : <CaretLeft size={14} />}
        </button>
      </div>

      <nav className="pb-6">
        {visibleModules.map((group) => (
          <div key={group.group}>
            {!collapsed && <div className="sidebar-group-label">{group.group}</div>}
            {collapsed && <div className="h-3" />}
            {group.items.map((it) => {
              const active = location.pathname === it.to || location.pathname.startsWith(it.to + "/");
              const Icon = it.icon;
              return (
                <NavLink
                  key={it.to}
                  to={it.to}
                  data-testid={`nav-${it.to.replace(/\//g, "-")}`}
                  className={`sidebar-item ${active ? "active" : ""} ${collapsed ? "justify-center px-0" : ""}`}
                  title={collapsed ? it.label : undefined}
                >
                  <Icon size={18} weight={active ? "fill" : "regular"} />
                  {!collapsed && <span className="truncate">{it.label}</span>}
                </NavLink>
              );
            })}
          </div>
        ))}
      </nav>
    </aside>
  );
}
