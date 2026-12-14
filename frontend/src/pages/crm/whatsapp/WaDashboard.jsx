import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import AppShell from "../../../components/layout/AppShell";
import { api } from "../../../lib/api";
import WaTabs from "./WaTabs";

const Tile = ({ label, value, tone = "", testid, hint }) => (
  <div className={`rounded-lg p-5 border border-[#E5E2D9] ${tone || "bg-white"}`}>
    <div className="text-[11px] uppercase tracking-[0.16em] opacity-70">{label}</div>
    <div className="font-heading text-4xl mt-1" data-testid={testid}>{value ?? "—"}</div>
    {hint && <div className="text-xs opacity-70 mt-1">{hint}</div>}
  </div>
);

export default function WaDashboard() {
  const [d, setD] = useState(null);
  useEffect(() => { const load = () => api.get("/crm/whatsapp/dashboard").then(r => setD(r.data)).catch(() => {}); load(); const iv = setInterval(load, 15000); return () => clearInterval(iv); }, []);
  const max = Math.max(1, ...(d?.per_staff || []).map(s => s.count));
  return (
    <AppShell title="WhatsApp CRM" subtitle="Today on WhatsApp">
      <WaTabs/>
      {!d ? <div className="text-sm text-[#8A8780]">Loading…</div> : <>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3" data-testid="wa-dashboard">
          <Tile label="Messages in today" value={d.inbound_today} testid="wa-dash-in"/>
          <Tile label="Messages out today" value={d.outbound_today} testid="wa-dash-out"/>
          <Tile label="Unread chats" value={d.unread_chats} testid="wa-dash-unread" tone={d.unread_chats ? "bg-[#C8102E] text-white border-transparent" : ""} hint={`${d.open_chats} open`}/>
          <Tile label="Avg first reply" value={d.avg_first_reply_min == null ? "—" : `${d.avg_first_reply_min}m`} testid="wa-dash-reply" tone="bg-[#0B2B66] text-white border-transparent"/>
        </div>
        <div className="grid lg:grid-cols-3 gap-4 mt-4">
          <div className="bg-white border border-[#E5E2D9] rounded-lg p-5 lg:col-span-2" data-testid="wa-dash-staff">
            <div className="font-heading text-lg mb-3">Replies per staff member · today</div>
            {d.per_staff.length === 0 && <div className="text-sm text-[#8A8780]">No staff replies yet today.</div>}
            {d.per_staff.map(s => (
              <div key={s.name} className="flex items-center gap-3 py-1.5">
                <span className="w-36 text-sm truncate">{s.name}</span>
                <div className="flex-1 h-3 bg-[#F0EEE6] rounded-full overflow-hidden"><div className="h-full bg-[#2D5A27] rounded-full transition-all" style={{ width: `${(s.count / max) * 100}%` }}/></div>
                <span className="w-8 text-right text-sm font-semibold">{s.count}</span>
              </div>
            ))}
          </div>
          <div className="space-y-3">
            <div className="bg-white border border-[#E5E2D9] rounded-lg p-5" data-testid="wa-dash-auto">
              <div className="font-heading text-lg mb-2">Automatic messages · today</div>
              <div className="flex justify-between text-sm py-1"><span>Sent</span><b data-testid="wa-dash-auto-sent">{d.auto.sent}</b></div>
              <div className="flex justify-between text-sm py-1"><span>Failed</span><b className="text-[#C8102E]">{d.auto.failed}</b></div>
              <div className="flex justify-between text-sm py-1"><span>Skipped (opted out / no number)</span><b>{d.auto.skipped}</b></div>
              <div className="flex justify-between text-sm py-1 border-t border-[#F0EEE6] mt-1 pt-2"><span>Replied STOP (all time)</span><b>{d.opted_out}</b></div>
              <div className="flex justify-between text-sm py-1"><span>Auto turned off by staff (all time)</span><b>{d.auto_opt_out_customers}</b></div>
            </div>
            <Link to="/crm/whatsapp/broadcasts" data-testid="wa-dash-pending" className="block bg-[#FFF7E0] border border-[#F9E4B7] rounded-lg p-5 hover:shadow-md transition-shadow">
              <div className="text-[11px] uppercase tracking-[0.16em] text-[#7A5A11]">Broadcasts waiting for approval</div>
              <div className="font-heading text-4xl text-[#7A5A11]">{d.pending_broadcasts}</div>
            </Link>
          </div>
        </div>
      </>}
    </AppShell>
  );
}
