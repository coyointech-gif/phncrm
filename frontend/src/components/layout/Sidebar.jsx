import React, { useEffect, useMemo, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  Gauge, MapTrifold, CurrencyInr, Users, ChatsCircle, Path, MapPin, UsersThree,
  Truck, QrCode, Warehouse, ShieldCheck, ChartLine, Certificate, Gear,
  Handshake, CaretLeft, CaretRight, Leaf, Calendar, CaretDown, Envelope,
  GraduationCap, Buildings, Newspaper, Image, Eye, Briefcase, Printer, Scales,
} from "@phosphor-icons/react";
import { useAuth } from "../../lib/auth";

/* ---------------------------------------------------------------------------
 * Role-based sidebar module map.
 *
 *   roles (on group OR item) — array of allowed roles. Omit to allow ALL
 *   logged-in users.
 *
 * If a group ends up with zero visible items for a role, the group itself
 * is hidden. No disabled placeholders, no client-side hide-after-load —
 * filtered before render.
 * ------------------------------------------------------------------------- */

// Role groupings for readability
const ALL_LOGGED_IN = null; // null/omitted = all
const ADMIN_ONLY = ["superadmin", "admin"];
const MGMT = ["superadmin", "admin", "manager"];
const HR_ROLES = ["superadmin", "admin", "hr"];
const FINANCE = ["superadmin", "admin", "accountant", "manager", "office_staff", "office"];
const OPS = ["superadmin", "admin", "manager", "service_coordinator", "office_staff", "office"];
const CUSTOMER_MGMT = ["superadmin", "admin", "manager", "service_coordinator",
                        "office_staff", "office"];
const GOV_INSIGHTS = ["superadmin", "admin", "manager", "gov"];

const MODULES = [
  {
    group: "Overview",
    roles: ALL_LOGGED_IN,
    items: [{ to: "/dashboard", label: "Dashboard", icon: Gauge }],
  },
  {
    group: "1. Master Control",
    roles: MGMT,
    perm: "master",
    items: [
      { to: "/master/locations", label: "Location Hierarchy", icon: MapTrifold },
      { to: "/master/zones", label: "Health Zones", icon: Path },
      { to: "/master/schedules", label: "Collection Schedule", icon: Gauge },
      { to: "/master/drop-locations", label: "Drop Locations", icon: MapPin },
    ],
  },
  {
    group: "A. Staff Management",
    roles: HR_ROLES,
    perm: "workforce",
    items: [
      { to: "/admin/staff-mgmt", label: "Staff List", icon: UsersThree },
      { to: "/admin/staff-mgmt/new", label: "Create Staff", icon: Users },
      { to: "/admin/staff-mgmt/attendance", label: "Attendance & Time", icon: Gauge },
      { to: "/admin/staff-mgmt/logs", label: "Break & Activity Logs", icon: ShieldCheck },
      { to: "/admin/staff-mgmt/performance", label: "Performance Tracking", icon: ChartLine },
      { to: "/admin/staff-mgmt/payroll", label: "Payroll Summary", icon: CurrencyInr },
      { to: "/admin/staff-mgmt/roles", label: "Roles & Permissions", icon: ShieldCheck },
    ],
  },
  {
    group: "2. Service & Pricing",
    roles: MGMT,
    perm: "master",
    items: [
      { to: "/pricing/service-categories", label: "Service Categories", icon: CurrencyInr },
      { to: "/pricing/services", label: "Service Types", icon: CurrencyInr },
      { to: "/pricing/waste-types", label: "Waste Types", icon: Leaf },
      { to: "/pricing/waste-report", label: "Waste Reports", icon: ChartLine },
      { to: "/pricing/distance", label: "Distance Pricing", icon: CurrencyInr },
      { to: "/pricing/charges", label: "Service Priority", icon: CurrencyInr },
      { to: "/pricing/products", label: "Products", icon: CurrencyInr },
      { to: "/pricing/packages", label: "Packages", icon: CurrencyInr },
      { to: "/pricing/calculator", label: "Price Calculator", icon: CurrencyInr },
    ],
  },
  {
    group: "3. Customer Mgmt",
    roles: CUSTOMER_MGMT,
    perm: "customers",
    items: [
      { to: "/customers", label: "Customer List", icon: Users },
      { to: "/customers/verify", label: "Verification Queue", icon: ShieldCheck },
      { to: "/customers/referrals/affiliate", label: "Referral · Affiliate", icon: Handshake },
      { to: "/customers/referrals/partners", label: "Referral · Partners", icon: Handshake },
      { to: "/customers/referrals/performance", label: "Referral · Performance", icon: ChartLine },
    ],
  },
  {
    group: "4. CRM & Leads",
    roles: ["superadmin", "admin", "manager", "office_staff", "office"],
    perm: "crm",
    items: [
      { to: "/crm/leads", label: "Leads Pipeline", icon: ChatsCircle },
      { to: "/crm/contact-submissions", label: "Contact Submissions", icon: ChatsCircle },
      { to: "/crm/tickets", label: "Tickets", icon: ChatsCircle },
      { to: "/crm/chats", label: "Chats · Rigo", icon: ChatsCircle },
    ],
  },
  {
    group: "5. Operations",
    roles: OPS,
    perm: "operations",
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
    roles: ["superadmin", "admin", "manager", "hr", "service_coordinator"],
    perm: "workforce",
    items: [
      { to: "/staff", label: "Field Staff", icon: UsersThree },
      { to: "/workforce/leaderboard", label: "Leaderboard", icon: ChartLine },
      // Shifts + Payroll: hide for service_coordinator — pure ops, not HR
      { to: "/workforce/shifts", label: "Shift Scheduler", icon: Gauge,
        roles: ["superadmin", "admin", "manager", "hr"] },
      { to: "/workforce/payroll", label: "Payroll", icon: CurrencyInr,
        roles: ["superadmin", "admin", "manager", "hr"] },
      { to: "/fleet", label: "Fleet & Vehicles", icon: Truck },
    ],
  },
  {
    group: "7. Chain of Custody",
    roles: ["superadmin", "admin", "manager", "service_coordinator"],
    perm: "operations",
    items: [
      { to: "/qr", label: "QR & Inventory", icon: QrCode },
      { to: "/disposal", label: "Disposal Center", icon: Warehouse },
    ],
  },
  {
    group: "8. Risk & Finance",
    roles: FINANCE,
    perm: "finance",
    items: [
      { to: "/fraud", label: "Fraud & Control", icon: ShieldCheck,
        roles: ["superadmin", "admin", "manager", "office_staff", "office"] },
      { to: "/finance/invoices", label: "Invoices", icon: CurrencyInr },
      { to: "/finance/invoices-pending", label: "Invoice Pending", icon: CurrencyInr },
      { to: "/finance/transactions", label: "Transactions", icon: CurrencyInr },
      { to: "/finance/payments", label: "Razorpay Payments", icon: CurrencyInr },
      { to: "/admin/manual-payments", label: "Manual UPI Verifications", icon: ShieldCheck,
        roles: ["superadmin", "admin", "manager"] },
      { to: "/finance/emails", label: "Email Log", icon: Envelope },
      { to: "/finance/revenue", label: "Revenue", icon: ChartLine },
      { to: "/finance/rollup", label: "Rollup & CRM", icon: ChartLine },
      { to: "/finance/settings", label: "Finance Settings", icon: Gear,
        roles: ADMIN_ONLY },
    ],
  },
  {
    group: "9. Insights & Impact",
    roles: GOV_INSIGHTS,
    perm: "reports",
    items: [
      { to: "/analytics", label: "Analytics & Reports", icon: ChartLine },
      { to: "/certificates", label: "Certificates", icon: Certificate },
      { to: "/admin/institutional-certs", label: "Institutional Certs", icon: Certificate },
    ],
  },
  {
    group: "10. Training Academy",
    roles: MGMT,
    perm: "certificates",
    items: [
      { to: "/training-admin", label: "LMS Configuration", icon: GraduationCap },
      { to: "/admin/training-partners", label: "Institutional Partners", icon: Buildings },
      { to: "/training", label: "Public Academy", icon: Certificate },
    ],
  },
  {
    group: "11. Content Management",
    roles: ADMIN_ONLY,
    perm: "settings",
    items: [
      { to: "/admin/content", label: "Publications CMS", icon: Newspaper },
      { to: "/admin/about", label: "About Us · Editor", icon: Newspaper },
      { to: "/admin/nav-menus", label: "Menu Navigation", icon: Eye },
      { to: "/admin/careers", label: "Job Postings", icon: Briefcase },
      { to: "/admin/agencies", label: "Agency Directory", icon: Buildings },
      { to: "/admin/registration-certs", label: "Registration Certs", icon: Certificate },
      { to: "/admin/media", label: "Media Library", icon: Image },
      { to: "/admin/site-pages", label: "Public Pages Visibility", icon: Eye },
    ],
  },
  {
    group: "12. Administration",
    roles: ADMIN_ONLY,
    perm: "settings",
    items: [
      { to: "/admin/service-partners", label: "Service Partners", icon: Handshake },
      { to: "/admin/gov-users", label: "Government Users", icon: Buildings },
      { to: "/franchise", label: "Franchise Management", icon: Handshake },
      { to: "/settings", label: "System Settings", icon: Gear },
      { to: "/settings/printer", label: "Bluetooth Printer", icon: Printer,
        roles: null }, // available to any admin-panel user (see route perms)
      { to: "/settings/scale", label: "Weight Scale", icon: Scales,
        roles: null }, // BLE/USB weight scale settings
      { to: "/settings/chat-bot", label: "Chat Bot · Rigo", icon: ChatsCircle,
        roles: null }, // triggers / office hours / retention
      { to: "/admin/otp-settings", label: "OTP Settings", icon: ShieldCheck },
      { to: "/admin/data-sync", label: "Data Sync (Prod ⇄ Builder)", icon: ShieldCheck },
    ],
  },
  {
    group: "System",
    roles: ADMIN_ONLY,
    perm: "settings",
    items: [
      { to: "/audit-logs", label: "Audit Logs", icon: ShieldCheck },
    ],
  },
];

/** Returns true when role passes the optional `roles` array (null = open). */
function _allows(roles, role) {
  return !roles || roles.includes(role);
}

/**
 * Returns true when the user's effective permission list includes any
 * capability under the given module scope key.  Falls back to `true` when
 * either `key` is missing (open module) or when `perms` isn't loaded yet
 * (backward compat with older /auth/me responses that don't send perms).
 */
function _hasPerm(perms, key) {
  if (!key) return true;
  if (!Array.isArray(perms)) return true;
  if (perms.length === 0) return false;
  if (perms.includes("*")) return true;
  if (perms.includes(key) || perms.includes(`${key}.*`)) return true;
  const prefix = `${key}.`;
  return perms.some(p => p === key || p.startsWith(prefix));
}

/** Filter modules + items for the current role AND effective permissions.
 *  A group is hidden when either the role doesn't pass OR the tenant
 *  admin has revoked every capability for that module scope. */
function visibleFor(role, perms) {
  return MODULES
    .filter(g => _allows(g.roles, role))
    .filter(g => _hasPerm(perms, g.perm))
    .map(g => ({ ...g, items: g.items.filter(it => _allows(it.roles, role)) }))
    .filter(g => g.items.length > 0);
}

const STORAGE_KEY = "rescigo.sidebar.openGroup";

export default function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const { user } = useAuth();
  const role = user?.role;
  const perms = user?.permissions;

  const groups = useMemo(() => visibleFor(role, perms), [role, perms]);

  // Determine which group should be open by default:
  //  1. If active route matches a group → that group
  //  2. Else stored from last session
  //  3. Else first visible group
  const findGroupOfPath = (pathname) =>
    groups.find(g =>
      g.items.some(it => {
        const itPath = it.to.split("?")[0];
        return pathname === itPath || pathname.startsWith(itPath + "/");
      }))?.group;

  const [openGroup, setOpenGroup] = useState(() => {
    const stored = typeof window !== "undefined"
      ? localStorage.getItem(STORAGE_KEY) : null;
    return stored || null;
  });

  // Sync openGroup with active route on mount + path change
  useEffect(() => {
    const match = findGroupOfPath(location.pathname);
    if (match && match !== openGroup) {
      setOpenGroup(match);
    } else if (!openGroup && groups.length > 0) {
      // First-time login: open first allowed module
      setOpenGroup(groups[0].group);
    }
    // eslint-disable-next-line
  }, [location.pathname, groups.length]);

  // Persist
  useEffect(() => {
    if (openGroup) localStorage.setItem(STORAGE_KEY, openGroup);
  }, [openGroup]);

  const isCoordinator = role === "service_coordinator";

  if (!user) return null;

  return (
    <aside data-testid="sidebar"
      className={`${collapsed ? "w-16" : "w-64"} shrink-0 border-r border-[#E5E2D9] bg-white sticky top-0 h-screen overflow-y-auto transition-[width] duration-200`}>
      <div className="flex items-center gap-2 p-4 border-b border-[#E5E2D9] h-16">
        <div className={`w-9 h-9 rounded-md ${isCoordinator ? "bg-[#4A7C59]" : "bg-[#2D5A27]"} flex items-center justify-center shrink-0`}>
          <Leaf size={20} color="#FFFFFF" weight="fill"/>
        </div>
        {!collapsed && (
          <div className="flex-1">
            <div className="font-heading font-semibold text-[15px] leading-tight text-[#1A1A1A]">Rescigo</div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">
              {isCoordinator ? "Coordinator Panel" : "Admin Control"}
            </div>
          </div>
        )}
        <button data-testid="sidebar-toggle"
                onClick={() => setCollapsed(c => !c)}
                className="p-1.5 rounded hover:bg-[#EFEDE5] text-[#5C5A55]"
                title={collapsed ? "Expand" : "Collapse"}>
          {collapsed ? <CaretRight size={14}/> : <CaretLeft size={14}/>}
        </button>
      </div>

      <nav className="pb-6" data-testid="sidebar-nav">
        {groups.map((g) => {
          const isOpen = openGroup === g.group || collapsed;
          const containsActive = g.items.some(it => {
            const itPath = it.to.split("?")[0];
            return location.pathname === itPath ||
                    location.pathname.startsWith(itPath + "/");
          });
          // Single-item groups: render flat (no caret).
          const singleItem = g.items.length === 1;
          const slug = g.group.toLowerCase().replace(/[^a-z0-9]+/g, "-");
          if (collapsed) {
            return (
              <div key={g.group}>
                <div className="h-3"/>
                {g.items.map((it) => (
                  <SidebarLink key={it.to} item={it} collapsed pathname={location.pathname}/>
                ))}
              </div>
            );
          }
          return (
            <div key={g.group} data-testid={`sb-group-${slug}`}>
              {singleItem ? (
                <>
                  <div className="sidebar-group-label">{g.group}</div>
                  <SidebarLink item={g.items[0]} pathname={location.pathname}/>
                </>
              ) : (
                <>
                  <button onClick={() => setOpenGroup(isOpen ? null : g.group)}
                          data-testid={`sb-group-toggle-${slug}`}
                          className={`w-full flex items-center justify-between sidebar-group-label group/btn cursor-pointer hover:text-[#2D5A27] ${containsActive ? "text-[#2D5A27]" : ""}`}>
                    <span>{g.group}</span>
                    <CaretDown size={10}
                      className={`transition-transform duration-150 ${isOpen ? "rotate-0" : "-rotate-90"}`}/>
                  </button>
                  <div className={`overflow-hidden transition-[max-height] duration-200 ${isOpen ? "max-h-[1500px]" : "max-h-0"}`}>
                    {g.items.map(it => <SidebarLink key={it.to} item={it} pathname={location.pathname}/>)}
                  </div>
                </>
              )}
            </div>
          );
        })}
      </nav>
    </aside>
  );
}

function SidebarLink({ item, collapsed, pathname }) {
  const itPath = item.to.split("?")[0];
  const active = pathname === itPath || pathname.startsWith(itPath + "/");
  const Icon = item.icon;
  return (
    <NavLink to={item.to} end={false}
      data-testid={`nav-${item.to.replace(/[^a-z0-9]/gi, "-")}`}
      className={`sidebar-item ${active ? "active" : ""} ${collapsed ? "justify-center px-0" : ""}`}
      title={collapsed ? item.label : undefined}>
      <Icon size={18} weight={active ? "fill" : "regular"}/>
      {!collapsed && <span className="truncate">{item.label}</span>}
    </NavLink>
  );
}
