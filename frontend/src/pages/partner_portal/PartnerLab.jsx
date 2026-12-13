import React from "react";
import { useNavigate } from "react-router-dom";
import { House, ClipboardText, Tag, CalendarPlus, Flask, CheckCircle, ClipboardText as Clip, ChartBar, Truck, Buildings, Timer, Lightning, UploadSimple, PlusCircle, Coins, Gear, ArrowRight } from "@phosphor-icons/react";
import { PartnerShell, Stat, Panel, QuickAction, Money } from "../../components/partner/PartnerShell";
import { useCareDash } from "./PartnerCare";
import { SalesChart } from "./PartnerRxQuotes";

const BADGE = { pending: "bg-[#FFFBEB] text-[#B45309]", requested: "bg-[#FFFBEB] text-[#B45309]", confirmed: "bg-[#EFF6FF] text-[#2563EB]", in_progress: "bg-[#F5F3FF] text-[#6D28D9]",
  sample_collected: "bg-[#F5F3FF] text-[#6D28D9]", completed: "bg-[#F0FDF4] text-[#16A34A]", cancelled: "bg-[#F3F4F6] text-[#6B7280]" };

/** /service-partner/lab — laboratory partner dashboard. */
export default function PartnerLab() {
  const nav = useNavigate();
  const [d] = useCareDash();
  const st = d?.stats || {};
  const h = new Date().getHours();
  const items = [{ to: "/service-partner/lab", label: "Dashboard", icon: House, end: true }, { to: "/service-partner/health", label: "Test Requests", icon: ClipboardText, noActive: true },
    { to: "/service-partner/listings", label: "Lab Tests", icon: Flask, noActive: true }, { to: "/service-partner/dashboard", label: "Settings", icon: Gear, noActive: true }];
  return (
    <PartnerShell sub="Laboratory Partner" nav={items} title={d?.partner?.name || "Laboratory"} subtitle="Laboratory Partner Dashboard" testid="partner-lab">
      <div className="rounded-3xl bg-gradient-to-r from-[#FFF1F2] to-white border border-[#FDE2E2] p-6 mb-5 flex items-center gap-4">
        <Flask size={56} weight="duotone" className="text-[#E11D2A]" />
        <div><div className="text-2xl font-bold">Good {h < 12 ? "Morning" : h < 17 ? "Afternoon" : "Evening"}!</div><div className="text-[#4B5563]">Here's your lab operations at a glance.</div></div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 mb-5">
        <Stat icon={CalendarPlus} label="New Test Requests" value={st.new} tone="red" testid="lstat-new" />
        <Stat icon={Tag} label="Pending Quotations" value={st.quotes} tone="blue" testid="lstat-quotes" />
        <Stat icon={CalendarPlus} label="Sample Collection Today" value={st.collection_today} tone="violet" testid="lstat-collection" />
        <Stat icon={Flask} label="Tests In Progress" value={st.in_progress} tone="amber" testid="lstat-progress" />
        <Stat icon={CheckCircle} label="Reports Ready" value={st.reports_ready} tone="green" testid="lstat-ready" />
        <Stat icon={Clip} label="Completed Tests (Today)" value={st.completed_today} tone="pink" testid="lstat-done" />
      </div>
      <div className="grid xl:grid-cols-[1.3fr_1fr_1fr] gap-4 mb-4">
        <Panel title="Test Requests Trend (7 days)" icon={ChartBar}><SalesChart data={d?.trend} testid="lab-trend-chart" /></Panel>
        <Panel title="Sample Collection (Today)" icon={Truck} testid="lab-collection">
          {[["Home Collection", d?.collection?.home, House], ["Lab Visit", d?.collection?.lab, Buildings]].map(([l, c, I]) => (
            <div key={l} className="flex items-center gap-3 py-3 border-b last:border-0">
              <div className="w-11 h-11 rounded-xl bg-[#FFF1F2] flex items-center justify-center"><I size={24} className="text-[#E11D2A]" /></div>
              <div className="flex-1"><div className="font-semibold">{l}</div>
                <div className="flex gap-2 mt-1 text-xs"><span className="px-2 py-0.5 rounded bg-[#F0FDF4] text-[#16A34A]">{c?.done || 0} Completed</span><span className="px-2 py-0.5 rounded bg-[#F3F4F6]">{(c?.total || 0) - (c?.done || 0)} Pending</span></div></div>
              <div className="text-2xl font-bold">{c?.total || 0}</div>
            </div>
          ))}
        </Panel>
        <Panel title="Test Turnaround Time" icon={Timer} testid="lab-tat">
          <div className="text-4xl font-extrabold">{d?.tat_hours != null ? `${d.tat_hours} hrs` : "—"}</div>
          <div className="text-sm text-[#6B7280]">Average report time</div>
        </Panel>
      </div>
      <div className="grid xl:grid-cols-[1.6fr_1fr] gap-4">
        <Panel title="Recent Test Requests" icon={ClipboardText} extra={<button onClick={() => nav("/service-partner/health")} className="text-sm text-[#E11D2A] font-semibold inline-flex items-center gap-1" data-testid="lab-view-all">View All <ArrowRight size={14} /></button>} testid="lab-recent">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left bg-[#F9FAFB]"><tr><th className="p-2">Order ID</th><th>Patient</th><th>Tests</th><th>Type</th><th>Date</th><th>Status</th><th /></tr></thead>
              <tbody>
                {(d?.recent || []).map((r) => (
                  <tr key={r.id} className="border-t" data-testid={`lab-row-${r.id}`}>
                    <td className="p-2 font-medium">{r.no}</td><td>{r.patient || "—"}</td><td className="max-w-[180px] truncate">{r.tests || "—"}</td>
                    <td>{r.home ? <span className="text-[#E11D2A] text-xs">Home</span> : <span className="text-[#2563EB] text-xs">Lab Visit</span>}</td>
                    <td className="text-xs">{new Date(r.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
                    <td><span className={`px-2 py-0.5 rounded-md text-xs capitalize ${BADGE[r.status] || "bg-[#F3F4F6]"}`}>{r.status.replace("_", " ")}</span></td>
                    <td><button onClick={() => nav("/service-partner/health")} className="px-3 py-1 rounded-lg border border-[#E11D2A] text-[#E11D2A] text-xs" data-testid={`lab-view-${r.id}`}>View</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {d && !d.recent?.length && <div className="text-sm text-[#9CA3AF] py-6 text-center">No test requests yet.</div>}
          </div>
        </Panel>
        <div className="space-y-4">
          <Panel title="Quick Actions" icon={Lightning}>
            <div className="grid grid-cols-2 gap-2">
              <QuickAction icon={CalendarPlus} label="Schedule Collection" to="/service-partner/health" testid="lqa-schedule" />
              <QuickAction icon={UploadSimple} label="Upload Report" to="/service-partner/health" testid="lqa-upload" />
              <QuickAction icon={PlusCircle} label="Add Test" to="/service-partner/listings" testid="lqa-add" />
              <QuickAction icon={Coins} label="Settlements" to="/service-partner/dashboard" testid="lqa-settle" />
            </div>
          </Panel>
          <Panel title="Earnings Overview (This Month)" icon={Coins}><Money e={d?.earnings} testid="lab-earnings" /></Panel>
        </div>
      </div>
    </PartnerShell>
  );
}
