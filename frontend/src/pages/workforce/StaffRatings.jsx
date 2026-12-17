import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Star, UserCircle, ChatText, Warning } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";

export const Stars = ({ n, size = 15 }) => (
  <span className="inline-flex text-[#F5A623]">{[1, 2, 3, 4, 5].map((i) => <Star key={i} size={size} weight={i <= Math.round(n) ? "fill" : "regular"} />)}</span>
);

export default function StaffRatings() {
  const [d, setD] = useState(null);
  const [pick, setPick] = useState("");
  useEffect(() => {
    api.get("/workforce/staff-ratings", { params: pick ? { staff_id: pick } : {} }).then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  }, [pick]);
  return (
    <AppShell title="Field Staff Star Ratings & Reviews" subtitle="What customers say after each collection">
      {!d ? <div className="p-10 text-center text-[#8A8780]">Loading…</div> : (
        <div className="grid lg:grid-cols-[380px_1fr] gap-6" data-testid="staff-ratings">
          <section className="rounded-xl border border-[#E5E2D9] bg-white overflow-hidden">
            <button onClick={() => setPick("")} className={`w-full text-left px-4 py-3 font-semibold border-b border-[#F0EEE8] ${!pick ? "bg-[#EEF3FB] text-[#0B2B66]" : ""}`} data-testid="rating-all">All staff ({d.staff.length})</button>
            {d.staff.length === 0 && <div className="p-6 text-sm text-[#8A8780] text-center">No ratings yet.</div>}
            {d.staff.map((s) => (
              <button key={s.staff_id} onClick={() => setPick(s.staff_id)} data-testid={`rating-staff-${s.staff_id}`}
                className={`w-full text-left px-4 py-3 border-b border-[#F0EEE8] flex items-center gap-3 hover:bg-[#FAFAF8] ${pick === s.staff_id ? "bg-[#EEF3FB]" : ""}`}>
                <UserCircle size={30} weight="duotone" className="text-[#0B2B66]" />
                <div className="flex-1 min-w-0"><div className="font-semibold truncate">{s.name || "—"}</div>
                  <div className="text-xs text-[#6B6A66] flex items-center gap-1.5"><Stars n={s.avg} size={12} />{s.avg.toFixed(1)} · {s.count} reviews</div></div>
                {s.low > 0 && <span className="text-[11px] font-semibold px-1.5 py-0.5 rounded bg-[#FDECEC] text-[#B4141F] inline-flex items-center gap-1"><Warning size={11} />{s.low} low</span>}
              </button>
            ))}
          </section>
          <section className="space-y-3" data-testid="rating-reviews">
            {d.reviews.length === 0 && <div className="rounded-xl border border-dashed border-[#D6D3CB] p-10 text-center text-[#8A8780]">No reviews to show.</div>}
            {d.reviews.map((r) => (
              <div key={r.id} className={`rounded-xl border bg-white p-4 ${r.stars <= 2 ? "border-[#F5B5B8]" : "border-[#E5E2D9]"}`} data-testid={`review-${r.id}`}>
                <div className="flex flex-wrap items-center gap-2"><Stars n={r.stars} /><span className="font-semibold">{r.staff_name}</span>
                  <span className="text-xs text-[#6B6A66]">by {r.customer_name} · {r.request_no} · {new Date(r.created_at).toLocaleString("en-IN")}</span>
                  {r.context === "delayed" && <span className="text-[11px] px-1.5 rounded bg-[#FFF4D6] text-[#8A5A00]">after delay</span>}</div>
                {r.comment && <p className="mt-2 text-[15px] text-[#1A1A1A] flex gap-2"><ChatText size={16} className="text-[#8A8780] mt-1 shrink-0" />{r.comment}</p>}
              </div>
            ))}
          </section>
        </div>
      )}
    </AppShell>
  );
}
