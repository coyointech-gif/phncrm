import React, { useState } from "react";
import { toast } from "sonner";
import { Check, MapPinLine, NavigationArrow, QrCode, Scales, Camera, Signature } from "@phosphor-icons/react";
import { staffApi, getGps, formatStaffErr } from "../../lib/staffApi";

const fmt = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");

/** Accept → En route → Reached (GPS verified) → Start, as in the field workflow. */
export default function TaskFlow({ t, onChange }) {
  const [busy, setBusy] = useState(false);
  const accepted = !!t.navigation_started_at;
  const reached = !!t.reached_at;
  const started = t.status === "in_progress" || t.status === "completed";
  const act = async (fn) => { setBusy(true); try { await fn(); onChange(); } catch (e) { toast.error(formatStaffErr(e)); } finally { setBusy(false); } };
  const accept = () => act(async () => { await staffApi.post(`/staff-app/tasks/${t.id}/navigation-started`); toast.success("Accepted — customer notified"); });
  const reach = () => act(async () => {
    let gps = null;
    try { gps = await getGps({ timeout: 8000, maximumAge: 15000 }); } catch { /* no fix */ }
    try {
      const r = await staffApi.post(`/staff-app/tasks/${t.id}/reached`, { latitude: gps?.latitude ?? null, longitude: gps?.longitude ?? null });
      toast.success(r.data.distance_m != null ? `Arrival verified · within ${r.data.distance_m} m` : "Arrival recorded");
    } catch (e) {
      const d = e?.response?.data?.detail || "";
      if (e?.response?.status !== 409 || !d.startsWith("GPS_FAR")) throw e;
      const why = window.prompt(`${d.replace("GPS_FAR: ", "")}\n\nType a reason to confirm arrival manually:`);
      if (!why || why.trim().length < 3) return;
      await staffApi.post(`/staff-app/tasks/${t.id}/reached`, { latitude: gps?.latitude ?? null, longitude: gps?.longitude ?? null, override_reason: why.trim() });
      toast.success("Arrival confirmed manually");
    }
  });
  const steps = [
    ["Task accepted", accepted ? fmt(t.navigation_started_at) : "Accept to notify the customer", accepted],
    ["En route", accepted ? "Navigating to customer location" : "—", accepted],
    ["Reached location", reached ? `${fmt(t.reached_at)}${t.reached_distance_m != null ? ` · within ${t.reached_distance_m} m` : ""}${t.reached_override ? " · manual" : ""}` : "Confirm with GPS on arrival", reached],
    ["Start task", started ? fmt(t.start_time) : "Begin the waste collection process", started],
  ];
  const cur = steps.findIndex((s) => !s[2]);
  if (t.status === "completed" || t.status === "missed" || t.status === "skipped" || t.status === "cancelled") return null;
  return (
    <div className="bg-white rounded-2xl border border-[#EEEAE2] p-4 space-y-3" data-testid="task-flow">
      <ol className="space-y-3">
        {steps.map(([l, sub, done], i) => (
          <li key={l} className={`flex items-start gap-3 rounded-xl ${i === cur ? "bg-[#EEF3FB] p-2 -mx-2" : ""}`} data-testid={`task-flow-step-${i}`}>
            <span className={`w-8 h-8 rounded-full grid place-items-center shrink-0 text-sm font-bold ${done ? "bg-[#16A34A] text-white" : i === cur ? "bg-[#0B2B66] text-white" : "bg-[#F1F0EC] text-[#8A8780]"}`}>{done ? <Check size={16} weight="bold"/> : i + 1}</span>
            <div><div className={`text-[15px] ${done || i === cur ? "font-semibold text-[#0B2B66]" : "text-[#6B6A66]"}`}>{l}</div><div className="text-[12px] text-[#6B6A66]">{sub}</div></div>
          </li>
        ))}
      </ol>
      {!accepted && <button disabled={busy} onClick={accept} data-testid="task-flow-accept" className="w-full h-12 rounded-xl bg-[#E11D2A] text-white font-semibold inline-flex items-center justify-center gap-2 disabled:opacity-50"><NavigationArrow size={18} weight="fill"/>Accept & Go</button>}
      {accepted && !reached && !started && (
        <button disabled={busy} onClick={reach} data-testid="task-flow-reached" className="w-full h-12 rounded-xl bg-[#0B2B66] text-white font-semibold inline-flex items-center justify-center gap-2 disabled:opacity-50"><MapPinLine size={18} weight="fill"/>{busy ? "Checking GPS…" : "Reached Location"}</button>
      )}
      {reached && !started && (
        <div className="grid grid-cols-4 gap-2 pt-1" data-testid="task-flow-next">
          {[[QrCode, "Scan bags"], [Scales, "Record weight"], [Camera, "Capture photos"], [Signature, "Customer confirm"]].map(([I, l]) => (
            <div key={l} className="rounded-xl border border-[#EEEAE2] py-2 flex flex-col items-center gap-1 text-[11px] text-center text-[#0B2B66]"><I size={20} weight="duotone"/>{l}</div>))}
        </div>
      )}
    </div>
  );
}
