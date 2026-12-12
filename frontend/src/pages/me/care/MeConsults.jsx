import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { custApi } from "../../../lib/customerApi";
import { BackButton } from "../../../components/BackButton";

/** /me/care/consults — upcoming and past clinic / video consultations. */
export default function MeConsults() {
  const [rows, setRows] = useState(null);
  const [past, setPast] = useState(false);
  useEffect(() => { custApi.get("/me/care/consults").then((r) => setRows(r.data.consults)).catch(() => setRows([])); }, []);
  const isPast = (c) => ["completed", "cancelled", "expired", "no_show"].includes(c.status) || c.payment_status === "refunded";
  const list = (rows || []).filter((c) => isPast(c) === past);
  return (
    <div className="px-4 py-5 font-body pb-24" data-testid="consults-page">
      <BackButton fallback="/me/health" />
      <h1 className="text-2xl font-semibold mt-3">My consultations</h1>
      <div className="flex gap-2 mt-3">
        {[["Upcoming", false], ["Past", true]].map(([l, v]) => (
          <button key={l} onClick={() => setPast(v)} data-testid={`consults-tab-${l.toLowerCase()}`}
                  className={`px-4 py-1.5 rounded-full text-sm ${past === v ? "bg-[#DC2626] text-white" : "bg-white border"}`}>{l}</button>
        ))}
      </div>
      {rows === null ? <div className="text-sm mt-4">Loading…</div> : list.length === 0 ? (
        <div className="mt-6 text-sm text-[#666]" data-testid="consults-empty">No {past ? "past" : "upcoming"} consultations.</div>
      ) : (
        <div className="mt-4 space-y-3">
          {list.map((c) => {
            const d = c.details || {}, clinic = d.mode === "clinic";
            return (
              <div key={c.id} className="rounded-2xl bg-white border p-4" data-testid={`consult-${c.id}`}>
                <div className="flex justify-between text-sm">
                  <b>{c.partner_name || (d.instant ? `${d.specialty} · ${c.status === "searching" ? "finding doctor" : "consult now"}` : "Doctor")}</b>
                  <span className="text-xs px-2 py-0.5 rounded-full bg-[#F4F4F5] capitalize">{c.payment_status === "refunded" ? "refunded" : c.status.replace("_", " ")}</span>
                </div>
                <div className="text-xs text-[#666] mt-1">{c.no} · {d.instant ? "Consult now" : clinic ? "Clinic visit" : "Video consult"} · {d.slot_date || c.created_at.slice(0, 10)} {d.slot_time || ""}{d.token_no ? ` · Token #${d.token_no}` : ""}</div>
                <div className="flex gap-3 mt-2 text-sm font-medium text-[#DC2626]">
                  {clinic && !past && <Link to={`/me/care/token/${c.id}`} data-testid={`consult-token-${c.id}`}>Track token</Link>}
                  {!clinic && c.status !== "cancelled" && <Link to={d.instant && c.status === "searching" ? `/me/care/now?b=${c.id}` : `/me/care/call/${c.id}`} data-testid={`consult-open-${c.id}`}>{past ? "Chat & details" : "Waiting room"}</Link>}
                  {d.erx_id && <Link to={`/me/care/rx/${d.erx_id}`} data-testid={`consult-rx-${c.id}`}>Prescription</Link>}
                  {past && c.partner_id && <Link to={`/me/health/doctors/${c.partner_id}`} data-testid={`consult-followup-${c.id}`}>Book follow-up</Link>}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
