import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Star, UserCircle, ChatText, Warning, Clock } from "@phosphor-icons/react";
import { Switch } from "../../components/ui/switch";
import { useAuth } from "../../lib/auth";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";

export const Stars = ({ n, size = 15 }) => (
  <span className="inline-flex text-[#F5A623]">{[1, 2, 3, 4, 5].map((i) => <Star key={i} size={size} weight={i <= Math.round(n) ? "fill" : "regular"} />)}</span>
);

const toHm = (h) => `${String(Math.floor(h)).padStart(2, "0")}:${String(Math.round((h % 1) * 60)).padStart(2, "0")}`;

const DelayRatingSettings = () => {
  const { user } = useAuth();
  const canEdit = ["superadmin", "admin"].includes(user?.role);
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/workforce/staff-ratings/settings").then((r) => setS(r.data)).catch(() => {}); }, []);
  if (!s) return null;
  const save = async (next) => {
    setS(next); setBusy(true);
    try { await api.put("/workforce/staff-ratings/settings", next); toast.success("Rating setting saved"); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <section className="rounded-xl border border-[#E5E2D9] bg-white p-4 mb-6 flex flex-wrap items-center gap-4" data-testid="delay-rating-settings">
      <span className="w-10 h-10 rounded-lg bg-[#FFF4D6] text-[#8A5A00] grid place-items-center"><Clock size={20} weight="duotone" /></span>
      <div className="flex-1 min-w-[220px]">
        <div className="font-semibold text-[#0B2B66]">Star rating when collection is delayed</div>
        <div className="text-sm text-[#6B6A66]">If the staff hasn't started by the set time, customers can rate the staff without waiting for completion.</div>
      </div>
      <label className="text-sm text-[#5C5A55] inline-flex items-center gap-2">After
        <input type="time" value={toHm(s.delay_rating_hour)} disabled={!canEdit || busy || !s.delay_rating_enabled} data-testid="delay-rating-time"
          onChange={(e) => { const [h, m] = e.target.value.split(":").map(Number); if (!Number.isNaN(h)) setS({ ...s, delay_rating_hour: h + (m || 0) / 60 }); }}
          onBlur={() => canEdit && save(s)}
          className="h-10 px-2 rounded-lg border border-[#E5E2D9] disabled:opacity-50" />
      </label>
      <div className="inline-flex items-center gap-2 text-sm font-medium">
        <span className={s.delay_rating_enabled ? "text-[#166534]" : "text-[#8A8780]"} data-testid="delay-rating-state">{s.delay_rating_enabled ? "On" : "Off"}</span>
        <Switch checked={s.delay_rating_enabled} disabled={!canEdit || busy} onCheckedChange={(v) => save({ ...s, delay_rating_enabled: v })} data-testid="delay-rating-toggle" />
      </div>
    </section>
  );
};

export default function StaffRatings() {
  const [d, setD] = useState(null);
  const [pick, setPick] = useState("");
  useEffect(() => {
    api.get("/workforce/staff-ratings", { params: pick ? { staff_id: pick } : {} }).then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  }, [pick]);
  return (
    <AppShell title="Field Staff Star Ratings & Reviews" subtitle="What customers say after each collection">
      <DelayRatingSettings />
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
