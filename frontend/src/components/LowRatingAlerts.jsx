import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { WarningOctagon, CheckCircle } from "@phosphor-icons/react";
import { Stars } from "./StarRating";

/** Office: 1–2 star customer ratings waiting for a same-day follow-up. */
export function LowRatingAlerts({ client }) {
  const [rows, setRows] = useState(null);
  const [notes, setNotes] = useState({});
  const load = () => client.get("/staff-reviews/low-alerts").then((r) => setRows(r.data.alerts || [])).catch(() => setRows([]));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const done = async (id) => {
    try {
      await client.post(`/staff-reviews/${id}/follow-up`, { note: notes[id] || "" });
      toast.success("Marked as followed up");
      setRows((rs) => rs.filter((r) => r.id !== id));
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
  };

  if (!rows || rows.length === 0) return null;
  return (
    <div className="bg-[#FFF6F3] border border-[#F0DAD3] rounded-md p-4 mb-4" data-testid="low-rating-alerts">
      <div className="flex items-center gap-2 mb-2">
        <WarningOctagon size={16} weight="fill" className="text-[#C25D38]"/>
        <div className="text-sm font-medium text-[#7A2E18]">Low ratings to follow up today</div>
        <span className="ml-auto text-[11px] bg-[#C25D38] text-white rounded-full px-2" data-testid="low-rating-count">{rows.length}</span>
      </div>
      <div className="space-y-2">
        {rows.map((r) => (
          <div key={r.id} className="bg-white border border-[#F0DAD3] rounded p-3" data-testid={`low-rating-${r.id}`}>
            <div className="flex items-center gap-2 flex-wrap text-sm">
              <Stars value={r.stars} size={12}/>
              <b>{r.staff_name || "Staff"}</b>
              <span className="text-[#8A8780]">rated by {r.customer_name || "customer"}</span>
              {r.service_request_id && <Link to={`/operations/service-requests/${r.service_request_id}`} className="text-[#C25D38] underline text-xs">{r.request_no || "Open request"}</Link>}
              <span className="ml-auto text-[11px] text-[#8A8780]">{new Date(r.created_at).toLocaleString()}</span>
            </div>
            {r.comment && <div className="text-xs text-[#5C5A55] mt-1">“{r.comment}”</div>}
            <div className="flex gap-2 mt-2">
              <input value={notes[r.id] || ""} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })}
                     placeholder="What did you do? (optional)" data-testid={`low-rating-note-${r.id}`}
                     className="flex-1 border border-[#E5E2D9] rounded px-2 py-1 text-xs"/>
              <button onClick={() => done(r.id)} data-testid={`low-rating-done-${r.id}`}
                      className="px-3 py-1 rounded bg-[#2D5A27] text-white text-xs inline-flex items-center gap-1">
                <CheckCircle size={12}/> Followed up</button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
