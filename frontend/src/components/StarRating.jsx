import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Star } from "@phosphor-icons/react";
import { toast } from "sonner";

export function Stars({ value = 0, size = 14, testid }) {
  return (
    <span className="inline-flex items-center gap-0.5" data-testid={testid} title={value ? `${value} / 5` : "No ratings yet"}>
      {[1, 2, 3, 4, 5].map((i) => (
        <Star key={i} size={size} weight={value >= i - 0.25 ? "fill" : "regular"}
              className={value >= i - 0.25 ? "text-[#F5A623]" : "text-[#C9C6BD]"}/>
      ))}
    </span>
  );
}

const fmtDate = (s) => (s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : "");

export function RatingSummary({ data, showNames = false, testid = "rating-summary" }) {
  if (!data) return null;
  const rows = data.recent || data.reviews || [];
  return (
    <div className="space-y-3" data-testid={testid}>
      <div className="flex items-center gap-3">
        <div className="text-3xl font-heading" data-testid={`${testid}-avg`}>{data.avg ? data.avg.toFixed(1) : "—"}</div>
        <div>
          <Stars value={data.avg || 0} size={16}/>
          <div className="text-[11px] text-[#5C5A55]" data-testid={`${testid}-count`}>{data.count || 0} customer rating{data.count === 1 ? "" : "s"}</div>
        </div>
      </div>
      {data.breakdown && (
        <div className="space-y-0.5">
          {[5, 4, 3, 2, 1].map((n) => {
            const c = data.breakdown[String(n)] || 0;
            const pct = data.count ? (c / data.count) * 100 : 0;
            return (
              <div key={n} className="flex items-center gap-2 text-[10px] text-[#5C5A55]">
                <span className="w-3">{n}</span>
                <div className="flex-1 h-1.5 rounded bg-[#EFECE4]"><div className="h-full rounded bg-[#F5A623]" style={{ width: `${pct}%` }}/></div>
                <span className="w-6 text-right">{c}</span>
              </div>
            );
          })}
        </div>
      )}
      <div className="divide-y divide-[#F0ECE3] max-h-72 overflow-y-auto">
        {rows.length === 0 && <div className="text-xs text-[#8A8780] py-2">No ratings yet</div>}
        {rows.map((r, i) => (
          <div key={r.id || i} className="py-2 text-xs" data-testid={`${testid}-row-${i}`}>
            <div className="flex items-center gap-2">
              <Stars value={r.stars} size={11}/>
              <span className="text-[10px] text-[#8A8780]">{fmtDate(r.created_at)}{r.request_no ? ` · ${r.request_no}` : ""}</span>
              {showNames && r.customer_name && <span className="ml-auto text-[10px] text-[#5C5A55]">{r.customer_name}{r.staff_name ? ` → ${r.staff_name}` : ""}</span>}
            </div>
            {r.comment && <div className="mt-0.5 text-[#1A1A1A]">“{r.comment}”</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

/** Customer app: ask for a 1–5 star rating after each completed collection. */
export function ReviewPrompt({ client }) {
  const [pending, setPending] = useState([]);
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { client.get("/me/staff-reviews/pending").then((r) => setPending(r.data.pending || [])).catch(() => {}); }, [client]);
  const cur = pending[0];
  if (!cur) return null;
  const next = () => { setPending((p) => p.slice(1)); setStars(0); setComment(""); };
  const submit = async () => {
    if (!stars) return toast.error("Tap a star to rate");
    setBusy(true);
    try { await client.post("/me/staff-reviews", { service_request_id: cur.id, stars, comment: comment || null }); toast.success("Thank you for your rating!"); next(); }
    catch (e) {
      const d = e?.response?.data?.detail;
      toast.error(typeof d === "string" ? d : Array.isArray(d) ? (d[0]?.msg || "Could not save your rating") : "Could not save your rating");
    }
    setBusy(false);
  };
  const skip = async () => { await client.post(`/me/staff-reviews/${cur.id}/skip`).catch(() => {}); next(); };
  return createPortal(
    <div className="fixed inset-0 z-[1300] bg-black/40 flex items-end sm:items-center justify-center" data-testid="review-prompt">
      <div className="bg-white w-full sm:w-[400px] rounded-t-2xl sm:rounded-2xl p-5 space-y-4 shadow-2xl">
        <div>
          <div className="text-[11px] uppercase tracking-[0.18em] text-[#2D5A27] font-semibold">Collection completed</div>
          <div className="font-heading text-lg mt-1">How was {cur.assigned_staff_name || "your collection staff"}?</div>
          <div className="text-xs text-[#5C5A55]">{cur.request_no}{cur.scheduled_date ? ` · ${cur.scheduled_date.split("-").reverse().join("-")}` : ""}</div>
        </div>
        <div className="flex justify-center gap-2" data-testid="review-stars">
          {[1, 2, 3, 4, 5].map((i) => (
            <button key={i} onClick={() => setStars(i)} data-testid={`review-star-${i}`} aria-label={`${i} star`}
                    className="transition-transform hover:scale-110">
              <Star size={38} weight={stars >= i ? "fill" : "regular"} className={stars >= i ? "text-[#F5A623]" : "text-[#C9C6BD]"}/>
            </button>
          ))}
        </div>
        <textarea value={comment} onChange={(e) => setComment(e.target.value)} maxLength={500} rows={3}
                  placeholder="Add a comment (optional)" data-testid="review-comment"
                  className="w-full border border-[#E5E2D9] rounded-lg p-2 text-sm"/>
        <div className="flex gap-2">
          <button onClick={skip} className="flex-1 h-11 rounded-lg border border-[#E5E2D9] text-sm" data-testid="review-skip">Skip</button>
          <button onClick={submit} disabled={busy} className="flex-1 h-11 rounded-lg bg-[#2D5A27] text-white text-sm font-semibold disabled:opacity-50"
                  data-testid="review-submit">{busy ? "Saving…" : "Submit"}</button>
        </div>
      </div>
    </div>, document.body);
}
