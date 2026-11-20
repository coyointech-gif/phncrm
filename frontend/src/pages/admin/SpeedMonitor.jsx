import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Gauge, ArrowClockwise, Warning } from "@phosphor-icons/react";
import { dmy } from "../../lib/dates";

const sec = (ms) => `${((ms || 0) / 1000).toFixed(1)}s`;
const tone = (ms) => (ms >= 8000 ? "text-[#B91C1C]" : ms >= 3000 ? "text-[#B45309]" : "text-[#2D5A27]");

function DayCard({ d, active, onClick }) {
  return (
    <button onClick={onClick} data-testid={`speed-day-${d.day}`}
            className={`text-left p-3 rounded-md border transition-colors ${active ? "border-[#2D5A27] bg-[#F0F7EE]" : "border-[#E5E2D9] bg-white hover:border-[#B7B3A6]"}`}>
      <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">{dmy(d.day)}</div>
      <div className={`text-xl font-semibold mt-1 ${tone(d.avg_ms)}`}>{d.requests ? sec(d.avg_ms) : "—"}</div>
      <div className="text-[11px] text-[#5C5A55]">avg · {d.requests} requests</div>
      <div className={`text-[11px] mt-1 font-semibold ${d.timeouts ? "text-[#B91C1C]" : "text-[#8A8780]"}`}
           data-testid={`speed-day-timeouts-${d.day}`}>{d.timeouts} timeouts · {d.slow} slow</div>
    </button>
  );
}

function StatTable({ title, rows, testid }) {
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md overflow-hidden" data-testid={testid}>
      <div className="px-4 py-3 text-sm font-semibold text-[#1A1A1A] border-b border-[#E5E2D9]">{title}</div>
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-[#F7F6F2] text-left text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">
            <th className="px-4 py-2">Name</th><th className="px-3 py-2 text-right">Requests</th>
            <th className="px-3 py-2 text-right">Average</th><th className="px-3 py-2 text-right">Worst</th>
            <th className="px-3 py-2 text-right">Slow (3s+)</th><th className="px-3 py-2 text-right">Timeouts</th>
            <th className="px-3 py-2 text-right">Errors</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={7} className="px-4 py-8 text-center text-[#8A8780]">No data yet.</td></tr>}
          {rows.map((r, i) => (
            <tr key={r.name} className={i % 2 ? "bg-[#FBFAF7]" : ""}>
              <td className="px-4 py-2 font-mono text-xs break-all">{r.name}</td>
              <td className="px-3 py-2 text-right">{r.count}</td>
              <td className={`px-3 py-2 text-right font-semibold ${tone(r.avg_ms)}`}>{sec(r.avg_ms)}</td>
              <td className={`px-3 py-2 text-right ${tone(r.max_ms)}`}>{sec(r.max_ms)}</td>
              <td className="px-3 py-2 text-right">{r.slow}</td>
              <td className={`px-3 py-2 text-right font-semibold ${r.timeouts ? "text-[#B91C1C]" : ""}`}>{r.timeouts}</td>
              <td className="px-3 py-2 text-right">{r.errors}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function SpeedMonitor() {
  const [data, setData] = useState(null);
  const [day, setDay] = useState(null);
  const [loading, setLoading] = useState(false);
  const load = async () => {
    setLoading(true);
    try { setData((await api.get("/admin/speed-monitor?days=7")).data); }
    catch (e) { toast.error(formatApiError(e)); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);
  const sel = data?.days.find(d => d.day === day);

  return (
    <AppShell title="Speed Monitor" subtitle="System · last 7 days"
      actions={<button onClick={load} disabled={loading} data-testid="speed-refresh"
                       className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs inline-flex items-center gap-1.5 hover:bg-[#F7F6F2] disabled:opacity-60">
        <ArrowClockwise size={13}/>Refresh</button>}>
      <p className="text-xs text-[#5C5A55] mb-4 flex items-center gap-1.5">
        <Gauge size={14}/>Load times measured in staff browsers. Pages are ranked by timeouts, then average wait.
      </p>
      <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-2 mb-5" data-testid="speed-days">
        {(data?.days || []).map(d => (
          <DayCard key={d.day} d={d} active={d.day === day} onClick={() => setDay(d.day === day ? null : d.day)}/>
        ))}
      </div>
      {sel && (
        <div className="mb-5">
          <StatTable title={`Slowest pages on ${dmy(sel.day)}`} rows={sel.slowest_pages} testid="speed-day-pages"/>
        </div>
      )}
      {data && data.days.every(d => !d.requests) && (
        <div className="mb-4 p-3 rounded-md bg-[#FEF7E6] border border-[#F0DDB2] text-xs text-[#7A5A11] flex items-center gap-2"
             data-testid="speed-empty">
          <Warning size={14}/>No timings yet. Data appears a minute or two after staff start using the app.
        </div>
      )}
      <div className="grid gap-5">
        <StatTable title="Slowest pages · 7 days" rows={data?.pages || []} testid="speed-pages"/>
        <StatTable title="Slowest server calls · 7 days" rows={data?.endpoints || []} testid="speed-endpoints"/>
      </div>
    </AppShell>
  );
}
