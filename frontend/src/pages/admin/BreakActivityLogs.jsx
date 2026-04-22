import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";

export default function BreakActivityLogs() {
  const [staff, setStaff] = useState([]);
  const [sid, setSid] = useState("");
  const [rows, setRows] = useState([]);

  useEffect(() => {
    api.get("/office-staff").then(r => {
      setStaff(r.data);
      if (r.data.length && !sid) setSid(r.data[0].id);
    }).catch(e => toast.error(formatApiError(e)));
    // eslint-disable-next-line
  }, []);

  useEffect(() => {
    if (!sid) return;
    api.get(`/office-staff/${sid}/activity-logs?limit=300`).then(r => setRows(r.data))
      .catch(e => toast.error(formatApiError(e)));
  }, [sid]);

  const dutyEvents = rows.filter(l => (l.action || "").startsWith("my_duty") || (l.action || "").startsWith("office_staff"));

  return (
    <AppShell title="Break & Activity Logs" subtitle="Full audit trail · immutable"
      actions={
        <select value={sid} onChange={e => setSid(e.target.value)} data-testid="log-staff-picker"
                className="h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
          {staff.map(s => <option key={s.id} value={s.id}>{s.name} ({s.role})</option>)}
        </select>
      }>
      <div className="bg-white border border-[#E5E2D9] rounded-md" data-testid="activity-logs">
        <div className="px-5 py-3 border-b border-[#E5E2D9] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] flex justify-between">
          <span>All activity · {rows.length} records</span>
          <span>Duty events: {dutyEvents.length}</span>
        </div>
        <div className="max-h-[70vh] overflow-y-auto">
          {rows.length === 0 && <div className="px-5 py-8 text-xs text-center text-[#8A8780]">No activity logged.</div>}
          {rows.map(l => {
            const isDuty = (l.action || "").startsWith("my_duty");
            return (
              <div key={l.id} className={`px-5 py-3 border-t border-[#E5E2D9] flex items-center justify-between ${isDuty ? "bg-[#F7F6F2]" : ""}`}>
                <div className="flex-1 min-w-0">
                  <div className={`text-xs font-mono ${isDuty ? "text-[#2D5A27] font-semibold" : "text-[#5C5A55]"}`}>{l.action}</div>
                  {l.target && <div className="text-[10px] text-[#8A8780] font-mono break-all mt-0.5">target: {l.target}</div>}
                  {l.meta && Object.keys(l.meta).length > 0 && (
                    <div className="text-[10px] text-[#8A8780] font-mono mt-0.5 truncate">{JSON.stringify(l.meta)}</div>
                  )}
                </div>
                <div className="text-[10px] text-[#8A8780] ml-4 shrink-0">{new Date(l.timestamp).toLocaleString()}</div>
              </div>
            );
          })}
        </div>
      </div>
    </AppShell>
  );
}
