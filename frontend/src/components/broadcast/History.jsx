import React from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";
import { dmyhm } from "../../lib/dates";

const TONE = { sent: "bg-[#ECFDF3] text-[#065F46]", sending: "bg-[#EFF6FF] text-[#1D4ED8]", scheduled: "bg-[#FEF9C3] text-[#854D0E]",
  cancelled: "bg-[#F3F4F6] text-[#6B7280]", failed: "bg-[#FEE2E2] text-[#B91C1C]" };

export default function History({ items, reload }) {
  const remove = (id) => api.delete(`/crm/push-broadcasts/${id}`).then(() => { toast.success("Removed from history"); reload(); }).catch((e) => toast.error(formatApiError(e)));
  const cancel = (id) => api.post(`/crm/push-broadcasts/${id}/cancel`).then(() => { toast.success("Cancelled"); reload(); }).catch((e) => toast.error(formatApiError(e)));
  if (!items.length) return <div className="text-sm text-[#8A8780] py-10 text-center" data-testid="bc-history-empty">No broadcasts yet.</div>;
  return (
    <div className="overflow-x-auto rounded-xl border border-[#E5E2D9]" data-testid="bc-history">
      <table className="w-full text-sm">
        <thead className="bg-[#F7F6F2] text-[11px] uppercase tracking-wider text-[#5C5A55]">
          <tr>{["Message", "Type", "Status", "When", "Targeted", "Delivered", "No device", "Off / opted out", ""].map((h) => <th key={h} className="text-left px-3 py-2">{h}</th>)}</tr>
        </thead>
        <tbody>
          {items.map((b) => (
            <tr key={b.id} className="border-t border-[#F0EEE6]" data-testid={`bc-row-${b.id}`}>
              <td className="px-3 py-2 max-w-xs"><div className="font-semibold truncate">{b.title}</div><div className="text-xs text-[#8A8780] truncate">{b.body}</div></td>
              <td className="px-3 py-2 capitalize">{b.kind}</td>
              <td className="px-3 py-2"><span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${TONE[b.status] || ""}`} data-testid={`bc-status-${b.id}`}>{b.status}</span>
                {b.note && <div className="text-[10px] text-[#8A8780]">{b.note}</div>}</td>
              <td className="px-3 py-2 text-xs whitespace-nowrap">{dmyhm(b.scheduled_at || b.created_at)}</td>
              <td className="px-3 py-2">{b.stats?.targeted ?? 0}</td>
              <td className="px-3 py-2 font-semibold text-[#065F46]">{b.stats?.delivered ?? 0}</td>
              <td className="px-3 py-2">{b.stats?.no_device ?? 0}</td>
              <td className="px-3 py-2">{b.stats?.skipped ?? 0}</td>
              <td className="px-3 py-2 whitespace-nowrap space-x-3">{b.status === "scheduled" && (
                <button type="button" onClick={() => cancel(b.id)} className="text-xs font-bold text-[#DC2626]" data-testid={`bc-cancel-${b.id}`}>Cancel</button>)}
                {b.status !== "sending" && b.status !== "scheduled" && (
                  <button type="button" onClick={() => remove(b.id)} className="text-xs font-bold text-[#5C5A55] hover:text-[#DC2626]" data-testid={`bc-remove-${b.id}`}>Remove</button>)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
