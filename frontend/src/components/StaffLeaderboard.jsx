import React, { useEffect, useState } from "react";
import { Trophy, CaretLeft, CaretRight, Star } from "@phosphor-icons/react";

const thisMonth = () => new Date().toISOString().slice(0, 7);
const shift = (m, d) => {
  const [y, mo] = m.split("-").map(Number);
  const dt = new Date(Date.UTC(y, mo - 1 + d, 1));
  return dt.toISOString().slice(0, 7);
};
const label = (m) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString(undefined, { month: "long", year: "numeric", timeZone: "UTC" });
const MEDAL = ["#F5A623", "#A8A9AD", "#C77B30"];

/** Field staff app: this month's top-rated collectors (by customer stars). */
export function StaffLeaderboard({ client }) {
  const [month, setMonth] = useState(thisMonth());
  const [data, setData] = useState(null);
  useEffect(() => {
    setData(null);
    client.get(`/staff-app/rating-leaderboard?month=${month}`).then((r) => setData(r.data)).catch(() => setData({ top: [] }));
  }, [client, month]);
  const meInTop = data?.top?.some((r) => r.is_me);
  return (
    <section className="bg-white border border-[#E5E2D9] rounded-xl p-4" data-testid="staff-leaderboard">
      <div className="flex items-center gap-2">
        <Trophy size={18} weight="fill" className="text-[#F5A623]"/>
        <div className="font-heading text-base">Top collectors</div>
        <div className="ml-auto flex items-center gap-1 text-xs text-[#5C5A55]">
          <button onClick={() => setMonth(shift(month, -1))} className="p-1 rounded hover:bg-[#F7F6F2]" data-testid="leaderboard-prev"><CaretLeft size={14}/></button>
          <span className="min-w-[96px] text-center" data-testid="leaderboard-month">{label(month)}</span>
          <button onClick={() => setMonth(shift(month, 1))} disabled={month >= thisMonth()} className="p-1 rounded hover:bg-[#F7F6F2] disabled:opacity-30" data-testid="leaderboard-next"><CaretRight size={14}/></button>
        </div>
      </div>
      {!data ? <div className="text-xs text-[#8A8780] mt-3">Loading…</div> : data.top.length === 0 ? (
        <div className="text-xs text-[#8A8780] mt-3" data-testid="leaderboard-empty">No customer ratings yet this month. Great service gets you here!</div>
      ) : (
        <ol className="mt-3 space-y-1.5">
          {data.top.map((r) => (
            <li key={r.rank} data-testid={`leaderboard-row-${r.rank}`}
                className={`flex items-center gap-3 rounded-lg px-2.5 py-2 ${r.is_me ? "bg-[#FFF4E8] ring-1 ring-[#FC8019]/40" : "bg-[#F7F6F2]"}`}>
              <span className="w-6 h-6 rounded-full flex items-center justify-center text-[11px] font-bold text-white"
                    style={{ background: MEDAL[r.rank - 1] || "#5C5A55" }}>{r.rank}</span>
              <span className="flex-1 text-sm truncate">{r.name}{r.is_me && <b className="text-[#FC8019]"> · You</b>}</span>
              <span className="inline-flex items-center gap-1 text-sm font-semibold"><Star size={12} weight="fill" className="text-[#F5A623]"/>{r.avg.toFixed(1)}</span>
              <span className="text-[11px] text-[#8A8780] w-14 text-right">{r.count} rating{r.count === 1 ? "" : "s"}</span>
            </li>
          ))}
        </ol>
      )}
      {data?.me && !meInTop && (
        <div className="mt-2 text-xs text-[#5C5A55]" data-testid="leaderboard-my-rank">
          You are #{data.me.rank} of {data.total_staff} · {data.me.avg.toFixed(1)}★ from {data.me.count} rating{data.me.count === 1 ? "" : "s"}
        </div>
      )}
    </section>
  );
}
