import React, { useEffect, useState } from "react";
import AppShell from "../components/layout/AppShell";
import { api } from "../lib/api";
import PresenceWidget from "../components/PresenceWidget";
import {
  Users, MapTrifold, Path, MapPin, UsersThree, Leaf, ShieldCheck,
  ArrowUpRight, Gauge,
} from "@phosphor-icons/react";
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
  PieChart, Pie, Cell,
} from "recharts";
import { Link } from "react-router-dom";

const stats = [
  { key: "total_customers", label: "Customers", icon: Users },
  { key: "pending_customers", label: "Pending Verification", icon: ShieldCheck, accent: true },
  { key: "locations", label: "Locations", icon: MapTrifold },
  { key: "zones", label: "Health Zones", icon: Path },
  { key: "drop_points", label: "Drop Points", icon: MapPin },
  { key: "staff", label: "Staff & Admins", icon: UsersThree },
  { key: "waste_types", label: "Waste Types", icon: Leaf },
  { key: "audit_events", label: "Audit Events", icon: Gauge },
];

const CHART_COLORS = ["#2D5A27", "#C25D38", "#8A8780"];

export default function Dashboard() {
  const [kpi, setKpi] = useState(null);
  const [audit, setAudit] = useState([]);
  const me = (() => {
    try { return JSON.parse(localStorage.getItem("rescigo_user") || "null"); }
    catch { return null; }
  })();

  useEffect(() => {
    api.get("/dashboard/kpis").then(r => setKpi(r.data)).catch(() => {});
    api.get("/audit-logs?limit=8").then(r => setAudit(r.data?.rows || [])).catch(() => {});
  }, []);

  const barData = kpi ? [
    { name: "Locations", value: kpi.locations },
    { name: "Zones", value: kpi.zones },
    { name: "Drops", value: kpi.drop_points },
    { name: "Customers", value: kpi.total_customers },
    { name: "Staff", value: kpi.staff },
    { name: "Waste Types", value: kpi.waste_types },
  ] : [];

  return (
    <AppShell
      title="Operations Dashboard"
      subtitle="Overview"
      actions={
        <Link
          to="/customers/verify"
          data-testid="btn-verify-queue"
          className="inline-flex items-center gap-2 h-10 px-4 bg-[#C25D38] hover:bg-[#A74E2F] text-white rounded-md text-sm font-medium transition-colors"
        >
          Verification Queue <ArrowUpRight size={14} weight="bold" />
        </Link>
      }
    >
      <PresenceWidget user={me} />
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mt-4" data-testid="kpi-grid">
        {stats.map((s) => {
          const Icon = s.icon;
          return (
            <div key={s.key} className="stat-card" data-testid={`kpi-${s.key}`}>
              <div className="flex items-start justify-between">
                <div className={`w-9 h-9 rounded-md flex items-center justify-center ${s.accent ? "bg-[#C25D38]/10" : "bg-[#2D5A27]/8"}`}>
                  <Icon size={18} color={s.accent ? "#C25D38" : "#2D5A27"} weight="duotone" />
                </div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">Live</div>
              </div>
              <div className="mt-6">
                <div className="font-heading text-3xl tracking-tight text-[#1A1A1A]">
                  {kpi ? kpi[s.key] ?? 0 : "—"}
                </div>
                <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mt-1">
                  {s.label}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mt-8">
        <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md p-6">
          <div className="flex items-center justify-between mb-4">
            <div>
              <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Master data</div>
              <div className="font-heading text-lg text-[#1A1A1A]">System configuration counts</div>
            </div>
          </div>
          <div className="h-72 min-h-[288px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={barData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                <XAxis dataKey="name" stroke="#5C5A55" fontSize={12} />
                <YAxis stroke="#5C5A55" fontSize={12} />
                <Tooltip
                  contentStyle={{
                    background: "#FFFFFF", border: "1px solid #E5E2D9",
                    borderRadius: 6, fontSize: 12,
                  }}
                />
                <Bar dataKey="value" fill="#2D5A27" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-white border border-[#E5E2D9] rounded-md p-6">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Customers by status</div>
          <div className="font-heading text-lg text-[#1A1A1A] mb-2">Verification breakdown</div>
          <div className="h-56 min-h-[224px]">
            {kpi && (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={kpi.customers_by_status.length ? kpi.customers_by_status : [{name:"No data",value:1}]}
                    innerRadius={40}
                    outerRadius={75}
                    dataKey="value"
                  >
                    {(kpi.customers_by_status.length ? kpi.customers_by_status : [{name:"No data",value:1}]).map((_, i) => (
                      <Cell key={i} fill={CHART_COLORS[i % CHART_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{ background: "#FFFFFF", border: "1px solid #E5E2D9", borderRadius: 6, fontSize: 12 }}
                  />
                </PieChart>
              </ResponsiveContainer>
            )}
          </div>
          <div className="flex flex-wrap gap-3 mt-2">
            {kpi?.customers_by_status?.map((s, i) => (
              <div key={s.name} className="flex items-center gap-2 text-xs text-[#5C5A55]">
                <span className="w-2.5 h-2.5 rounded-sm" style={{ background: CHART_COLORS[i % CHART_COLORS.length] }} />
                {s.name}: <span className="font-medium text-[#1A1A1A]">{s.value}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-8 bg-white border border-[#E5E2D9] rounded-md">
        <div className="p-6 border-b border-[#E5E2D9] flex items-center justify-between">
          <div>
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">Recent activity</div>
            <div className="font-heading text-lg text-[#1A1A1A]">Audit trail</div>
          </div>
          <Link to="/audit-logs" className="text-xs text-[#2D5A27] hover:underline">View all →</Link>
        </div>
        <div className="divide-y divide-[#E5E2D9]">
          {audit.length === 0 && <div className="p-6 text-sm text-[#8A8780]">No activity yet.</div>}
          {audit.map((e) => (
            <div key={e.id} className="px-6 py-3 flex items-center gap-4 text-sm" data-testid="audit-row">
              <div className="w-1.5 h-1.5 rounded-full bg-[#2D5A27]" />
              <div className="font-mono text-[11px] text-[#8A8780] w-44 truncate">
                {new Date(e.timestamp).toLocaleString()}
              </div>
              <div className="text-[#1A1A1A] font-medium w-48 truncate">{e.action}</div>
              <div className="text-[#5C5A55] flex-1 truncate">by {e.actor}</div>
            </div>
          ))}
        </div>
      </div>
    </AppShell>
  );
}
