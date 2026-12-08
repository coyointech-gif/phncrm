import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Star, X } from "@phosphor-icons/react";
import { Stars, RatingSummary } from "./StarRating";
import { StaffLeaderboard } from "./StaffLeaderboard";

/** Field staff app header badge → opens the staff's own rating (average + comments, no customer names). */
export function MyRatingBadge({ client }) {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { client.get("/staff-app/my-rating").then((r) => setData(r.data)).catch(() => {}); }, [client]);
  return (
    <>
      <button onClick={() => setOpen(true)} data-testid="staff-rating-badge"
              className="inline-flex items-center gap-1 text-[11px] text-white/80 mt-0.5 whitespace-nowrap leading-none">
        <Star size={11} weight="fill" className="text-[#F5A623]"/>
        {data?.avg ? `${data.avg.toFixed(1)} · ${data.count} rating${data.count === 1 ? "" : "s"}` : "No ratings yet"}
      </button>
      {open && createPortal(
        <div className="fixed inset-0 z-[1300] bg-black/40 flex items-end sm:items-center justify-center" onClick={() => setOpen(false)}>
          <div className="bg-white w-full sm:w-[400px] rounded-t-2xl sm:rounded-2xl p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}
               data-testid="staff-rating-modal">
            <div className="flex items-center mb-3">
              <div className="font-heading text-lg">My customer ratings</div>
              <button onClick={() => setOpen(false)} className="ml-auto" data-testid="staff-rating-close"><X size={18}/></button>
            </div>
            <div className="max-h-[70vh] overflow-y-auto space-y-4">
              <RatingSummary data={data} testid="staff-rating"/>
              <StaffLeaderboard client={client}/>
            </div>
          </div>
        </div>, document.body)}
    </>
  );
}

/** Office view of one staff member's ratings, with customer names. */
export function StaffRatingCard({ client, staffId }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    client.get(`/staff-reviews?staff_id=${staffId}`).then((r) => {
      const s = (r.data.summary || [])[0] || { avg: null, count: 0, breakdown: {} };
      setData({ ...s, reviews: r.data.reviews });
    }).catch(() => {});
  }, [client, staffId]);
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md p-4" data-testid="office-staff-rating">
      <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mb-2">Customer ratings</div>
      <RatingSummary data={data} showNames testid="office-staff-rating-summary"/>
    </div>
  );
}

/** Performance page: every staff member's average stars. */
export function RatingsLeaderboard({ client }) {
  const [rows, setRows] = useState(null);
  useEffect(() => { client.get("/staff-reviews/summary").then((r) => setRows(r.data.staff || [])).catch(() => setRows([])); }, [client]);
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md p-4 mb-4" data-testid="perf-ratings">
      <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mb-2">Customer star ratings · collection staff</div>
      {rows === null ? <div className="text-xs text-[#8A8780]">Loading…</div> : rows.length === 0 ? (
        <div className="text-xs text-[#8A8780]" data-testid="perf-ratings-empty">No customer ratings yet. Customers are asked to rate after each completed collection.</div>
      ) : (
        <table className="w-full text-sm">
          <thead><tr className="text-left text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">
            <th className="py-1">Staff</th><th>Average</th><th>Ratings</th><th>5★</th><th>1–2★</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.staff_id} className="border-t border-[#F0ECE3]" data-testid={`perf-rating-${r.staff_id}`}>
                <td className="py-1.5">{r.name || "—"}</td>
                <td><span className="inline-flex items-center gap-1.5"><Stars value={r.avg} size={12}/><b>{r.avg.toFixed(1)}</b></span></td>
                <td>{r.count}</td><td>{r.breakdown["5"]}</td><td>{(r.breakdown["1"] || 0) + (r.breakdown["2"] || 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
