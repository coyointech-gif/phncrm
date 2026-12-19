import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Crown, UsersThree, CurrencyInr, ArrowsClockwise, Warning, ChartPieSlice, DownloadSimple, Gift, Truck } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { HC, inr, dmy, StatusPill } from "../../components/membership/hc";
import PlanManager from "./PlanManager";
import MembershipSettings from "./MembershipSettings";
import MemberSchedules from "./MemberSchedules";

const inp = "h-10 px-3 rounded-lg border border-[#DCE3DE] text-sm bg-white focus:outline-none focus:border-[#0E6B43]";

const download = async (kind, fmt) => {
  try {
    const r = await api.get(`/membership/export?kind=${kind}&fmt=${fmt}`, { responseType: "blob" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(r.data); a.download = `happiness-club-${kind}.${fmt}`; a.click();
  } catch (e) { toast.error(formatApiError(e)); }
};

const Kpi = ({ icon: I, label, value, tone = HC.green, testid }) => (
  <div className="rounded-xl border border-[#E3EAE5] bg-white p-4" data-testid={testid}>
    <div className="flex items-center gap-2 text-xs text-[#5C5A55]"><span className="w-8 h-8 rounded-lg grid place-items-center" style={{ background: `${tone}18`, color: tone }}><I size={17} weight="duotone" /></span>{label}</div>
    <div className="font-heading text-2xl mt-2 text-[#0A4D31]">{value}</div>
  </div>
);

const Dashboard = () => {
  const [d, setD] = useState(null);
  const [f, setF] = useState({ start: "", end: "", plan_id: "", method: "" });
  const [plans, setPlans] = useState([]);
  useEffect(() => { api.get("/membership/plans").then((r) => setPlans(r.data.filter((p) => p.status !== "archived"))).catch(() => {}); }, []);
  useEffect(() => {
    api.get("/membership/dashboard", { params: Object.fromEntries(Object.entries(f).filter(([, v]) => v)) }).then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  }, [f]);
  if (!d) return <div className="p-10 text-center text-[#8A8780]">Loading…</div>;
  const pct = (v) => (v == null ? "—" : `${v}%`);
  const max = Math.max(1, ...d.by_plan.map((x) => x.members));
  return (
    <div className="space-y-5" data-testid="membership-dashboard">
      <div className="flex flex-wrap gap-2 items-center">
        <input type="date" className={`${inp} w-40`} value={f.start || d.range.start} onChange={(e) => setF({ ...f, start: e.target.value })} data-testid="md-start" />
        <input type="date" className={`${inp} w-40`} value={f.end || d.range.end} onChange={(e) => setF({ ...f, end: e.target.value })} data-testid="md-end" />
        <select className={`${inp} w-48`} value={f.plan_id} onChange={(e) => setF({ ...f, plan_id: e.target.value })} data-testid="md-plan"><option value="">All plans</option>{plans.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <select className={`${inp} w-44`} value={f.method} onChange={(e) => setF({ ...f, method: e.target.value })} data-testid="md-method">
          <option value="">All payment methods</option><option value="razorpay_autopay">AutoPay</option><option value="razorpay">Online</option><option value="offline">Offline</option><option value="complimentary">Complimentary</option></select>
        <div className="ml-auto flex gap-2">
          <button onClick={() => download("members", "csv")} className="h-10 px-3 rounded-lg border text-sm inline-flex items-center gap-1" data-testid="md-export-csv"><DownloadSimple size={14} />Members CSV</button>
          <button onClick={() => download("payments", "xlsx")} className="h-10 px-3 rounded-lg border text-sm inline-flex items-center gap-1" data-testid="md-export-xlsx"><DownloadSimple size={14} />Payments Excel</button>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-3">
        <Kpi icon={UsersThree} label="Total memberships" value={d.total} testid="md-total" />
        <Kpi icon={Crown} label="Active" value={d.active} tone={HC.gold} testid="md-active" />
        <Kpi icon={Crown} label="New in period" value={d.new_this_period} testid="md-new" />
        <Kpi icon={CurrencyInr} label="Revenue (period)" value={inr(d.revenue)} testid="md-revenue" />
        <Kpi icon={ArrowsClockwise} label="Monthly recurring" value={inr(d.mrr)} tone={HC.gold} testid="md-mrr" />
        <Kpi icon={Warning} label="Failed payments" value={d.failed_payments} tone="#B4141F" testid="md-failed" />
        <Kpi icon={ArrowsClockwise} label="AutoPay success" value={pct(d.autopay_success_rate)} testid="md-autopay" />
        <Kpi icon={ArrowsClockwise} label="Renewal success" value={pct(d.renewal_success_rate)} testid="md-renewal" />
        <Kpi icon={Warning} label="Expired" value={d.expired} tone="#8A8780" testid="md-expired" />
        <Kpi icon={Warning} label="Cancelled" value={d.cancelled} tone="#8A8780" testid="md-cancelled" />
        <Kpi icon={Gift} label="Benefits redeemed" value={d.benefits_redeemed} testid="md-redeemed" />
        <Kpi icon={Truck} label="Member collections" value={`${d.collections.completed}/${d.collections.total}`} testid="md-collections" />
      </div>
      <div className="grid md:grid-cols-2 gap-4">
        <section className="rounded-xl border border-[#E3EAE5] bg-white p-4"><div className="font-heading text-[#0A4D31] flex items-center gap-2 mb-3"><ChartPieSlice size={18} />Members by plan</div>
          {d.by_plan.length === 0 && <div className="text-sm text-[#8A8780]">No active members yet.</div>}
          {d.by_plan.map((x) => <div key={x.plan} className="mb-2"><div className="flex justify-between text-sm"><span>{x.plan}</span><b>{x.members}</b></div>
            <div className="h-2 rounded bg-[#EEF3EF]"><div className="h-2 rounded" style={{ width: `${(100 * x.members) / max}%`, background: HC.green }} /></div></div>)}</section>
        <section className="rounded-xl border border-[#E3EAE5] bg-white p-4"><div className="font-heading text-[#0A4D31] mb-3">Members by primary waste</div>
          {d.by_waste.length === 0 && <div className="text-sm text-[#8A8780]">—</div>}
          <div className="flex flex-wrap gap-2">{d.by_waste.map((x) => <span key={x.category} className="px-3 py-1 rounded-full text-sm" style={{ background: HC.goldSoft, color: "#6B5200" }}>{x.category} · {x.members}</span>)}</div></section>
      </div>
    </div>
  );
};

const Members = () => {
  const [d, setD] = useState(null);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const load = () => api.get("/membership/members", { params: { q: q || undefined, status: status || undefined } }).then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { const t = setTimeout(load, 300); return () => clearTimeout(t); }, [status, q]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="rounded-xl border border-[#E3EAE5] bg-white" data-testid="membership-members">
      <div className="p-3 flex gap-2 border-b">
        <input className={`${inp} w-72`} placeholder="Search name, phone, member ID" value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && load()} data-testid="mm-search" />
        <select className={`${inp} w-48`} value={status} onChange={(e) => setStatus(e.target.value)} data-testid="mm-status">
          <option value="">All statuses</option>{["active", "grace", "pending_payment", "suspended", "cancelled", "expired", "upgraded"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select>
        <span className="ml-auto self-center text-xs text-[#6B6A66]">{d?.total ?? 0} memberships · manage each from the customer's page</span>
      </div>
      <table className="w-full text-sm"><thead className="bg-[#F4F8F5] text-[11px] uppercase tracking-wider text-[#5C5A55]"><tr>
        {["Member", "Customer", "Plan", "Fee", "Method", "Valid till", "Status"].map((h) => <th key={h} className="p-2 text-left">{h}</th>)}</tr></thead>
        <tbody>{(d?.items || []).map((m) => (
          <tr key={m.id} className="border-t hover:bg-[#FAFCFA]" data-testid={`mm-row-${m.id}`}>
            <td className="p-2 font-mono text-xs">{m.member_no}</td>
            <td className="p-2"><Link to={`/customers/${m.customer_id}`} className="font-medium text-[#0A4D31] hover:underline">{m.customer_name}</Link><div className="text-xs text-[#8A8780]">{m.customer_phone}</div></td>
            <td className="p-2">{m.plan_snapshot?.name}</td>
            <td className="p-2">{inr(m.fee)}{m.fee !== m.standard_fee && <span className="text-[11px] text-[#8A8780] line-through ml-1">{inr(m.standard_fee)}</span>}</td>
            <td className="p-2 text-xs">{(m.payment_method || "").replace("razorpay_autopay", "AutoPay").replace("razorpay", "Online")}</td>
            <td className="p-2 text-xs">{dmy(m.expiry_at)}</td><td className="p-2"><StatusPill s={m.status} /></td></tr>))}</tbody></table>
      {d && d.items.length === 0 && <div className="p-8 text-center text-[#8A8780]">No memberships found.</div>}
    </div>
  );
};

const Payments = () => {
  const [rows, setRows] = useState(null);
  useEffect(() => { api.get("/membership/payments").then((r) => setRows(r.data)).catch((e) => toast.error(formatApiError(e))); }, []);
  return (
    <div className="rounded-xl border border-[#E3EAE5] bg-white overflow-x-auto" data-testid="membership-payments">
      <table className="w-full text-sm"><thead className="bg-[#F4F8F5] text-[11px] uppercase tracking-wider text-[#5C5A55]"><tr>
        {["Date", "Member", "Customer", "Plan", "Type", "Method", "Standard", "Charged", "Status", "Reference", "Recorded by"].map((h) => <th key={h} className="p-2 text-left">{h}</th>)}</tr></thead>
        <tbody>{(rows || []).map((p) => (
          <tr key={p.id} className="border-t" data-testid={`mp-row-${p.id}`}>
            <td className="p-2 text-xs">{new Date(p.created_at).toLocaleString("en-IN")}</td><td className="p-2 font-mono text-xs">{p.member_no}</td>
            <td className="p-2">{p.customer_name}</td><td className="p-2">{p.plan_name}</td><td className="p-2 text-xs">{p.kind}</td><td className="p-2 text-xs">{p.method}</td>
            <td className="p-2">{inr(p.standard_amount)}</td><td className="p-2 font-semibold">{inr(p.amount)}</td>
            <td className="p-2"><span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${p.status === "paid" ? "bg-[#E8F5EE] text-[#0E6B43]" : "bg-[#FDECEC] text-[#B4141F]"}`}>{p.status}</span></td>
            <td className="p-2 font-mono text-[11px] max-w-[160px] truncate">{p.gateway_ref}</td><td className="p-2 text-xs">{p.recorded_by_name || "Gateway"}</td></tr>))}</tbody></table>
      {rows && rows.length === 0 && <div className="p-8 text-center text-[#8A8780]">No payments yet.</div>}
    </div>
  );
};

const TABS = [["dashboard", "Dashboard", Dashboard], ["plans", "Plans & benefits", PlanManager], ["members", "Customer memberships", Members],
  ["payments", "Subscription payments", Payments], ["schedules", "Member collection schedule", MemberSchedules], ["settings", "Settings & notifications", MembershipSettings]];

export default function MembershipAdmin() {
  const [tab, setTab] = useState("dashboard");
  const Cmp = TABS.find((t) => t[0] === tab)[2];
  return (
    <AppShell title="Membership & Subscriptions" subtitle="Rescigo Happiness Club — plans, members, payments and member schedules">
      <div className="flex flex-wrap gap-1.5 mb-5" data-testid="membership-tabs">
        {TABS.map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} data-testid={`membership-tab-${k}`}
            className={`h-10 px-4 rounded-full text-sm font-semibold transition-colors ${tab === k ? "text-white" : "bg-white border border-[#E3EAE5] text-[#0A4D31]"}`}
            style={tab === k ? { background: HC.green } : undefined}>{l}</button>))}
      </div>
      <Cmp />
    </AppShell>
  );
}
