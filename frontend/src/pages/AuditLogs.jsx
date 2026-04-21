import React, { useEffect, useState } from "react";
import AppShell from "../components/layout/AppShell";
import { api, formatApiError } from "../lib/api";
import { toast } from "sonner";
import { ShieldCheck } from "@phosphor-icons/react";

export default function AuditLogs() {
  const [logs, setLogs] = useState([]);
  const [q, setQ] = useState("");

  const load = async () => {
    try {
      const params = new URLSearchParams();
      if (q) params.set("action", q);
      const r = await api.get(`/audit-logs?${params}&limit=300`);
      setLogs(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, []);

  return (
    <AppShell title="Audit Logs" subtitle="System"
      actions={
        <div className="flex gap-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter action"
                 data-testid="audit-filter"
                 className="h-10 px-3 border border-[#E5E2D9] rounded-md text-sm w-48" />
          <button onClick={load} className="h-10 px-4 bg-[#2D5A27] text-white rounded-md text-sm font-medium">Refresh</button>
        </div>
      }
    >
      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-2">
          <ShieldCheck size={18} color="#2D5A27" weight="fill" />
          <div className="font-heading">Tamper-evident audit trail</div>
          <div className="flex-1" />
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">{logs.length} events</div>
        </div>
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-6 py-3">Timestamp</th>
              <th className="px-6 py-3">Action</th>
              <th className="px-6 py-3">Actor</th>
              <th className="px-6 py-3">Target</th>
              <th className="px-6 py-3">Meta</th>
              <th className="px-6 py-3">IP</th>
            </tr>
          </thead>
          <tbody>
            {logs.length === 0 && <tr><td colSpan={6} className="px-6 py-10 text-center text-[#8A8780]">No events.</td></tr>}
            {logs.map((l, i) => (
              <tr key={l.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                <td className="px-6 py-3 font-mono text-xs text-[#5C5A55] whitespace-nowrap">{new Date(l.timestamp).toLocaleString()}</td>
                <td className="px-6 py-3 font-mono text-xs"><span className="text-[#2D5A27]">{l.action}</span></td>
                <td className="px-6 py-3">{l.actor}</td>
                <td className="px-6 py-3 font-mono text-[11px] text-[#5C5A55] truncate max-w-[180px]">{l.target || "—"}</td>
                <td className="px-6 py-3 font-mono text-[11px] text-[#5C5A55] truncate max-w-[220px]">
                  {l.meta && Object.keys(l.meta).length > 0 ? JSON.stringify(l.meta) : "—"}
                </td>
                <td className="px-6 py-3 font-mono text-[11px] text-[#8A8780]">{l.ip}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AppShell>
  );
}
