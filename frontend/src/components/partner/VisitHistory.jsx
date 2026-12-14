import React, { useEffect, useState } from "react";
import { ClockCounterClockwise, Heartbeat, Prescription, ArrowCounterClockwise, CaretDown } from "@phosphor-icons/react";
import { partnerApi } from "../../lib/partnerApi";

const VITALS = [["bp", "BP"], ["pulse", "Pulse"], ["temp", "Temp °F"], ["spo2", "SpO₂ %"], ["weight", "Wt kg"], ["sugar", "Sugar"]];
const fmt = (s) => (s ? new Date(s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "");

const RxCard = ({ r, onRepeat, canRepeat }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="border rounded-xl p-3" data-testid={`vh-rx-${r.id}`}>
      <button type="button" onClick={() => setOpen(!open)} className="w-full flex items-start gap-2 text-left" data-testid={`vh-rx-toggle-${r.id}`}>
        <div className="flex-1 min-w-0">
          <div className="text-[13px] font-semibold truncate">{r.diagnosis || "No diagnosis"}</div>
          <div className="text-xs text-[#6B7280]">{fmt(r.created_at)} · {r.rx_no} · {r.mine ? "You" : `Dr. ${(r.doctor_name || "").replace(/^Dr\.?\s*/i, "")}`}</div>
        </div>
        <CaretDown size={14} className={`mt-1 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && <div className="mt-2 text-xs space-y-1.5">
        {(r.medicines || []).map((m, i) => <div key={i} className="flex gap-2"><Prescription size={13} className="text-[#E11D2A] mt-0.5" /><span><b>{m.name}</b> {m.strength && !m.name.toLowerCase().includes(m.strength.split(" ")[0].toLowerCase()) ? m.strength : ""} · {m.dose} · {m.days ? `${m.days} days` : ""}</span></div>)}
        {!!(r.tests || []).length && <div className="text-[#2563EB]">Tests: {r.tests.join(", ")}</div>}
        {r.advice && <div className="text-[#4B5563]">Advice: {r.advice}</div>}
        {canRepeat && !!(r.medicines || []).length && <button type="button" onClick={() => onRepeat(r.medicines)} className="mt-1 h-8 px-3 rounded-lg border border-[#E11D2A] text-[#E11D2A] font-semibold inline-flex items-center gap-1" data-testid={`vh-repeat-${r.id}`}><ArrowCounterClockwise size={13} />Repeat these medicines</button>}
      </div>}
    </div>
  );
};

export const VisitHistory = ({ bid, onRepeat, canRepeat }) => {
  const [h, setH] = useState(null);
  useEffect(() => { partnerApi.get(`/service-partners/me/care/consults/${bid}/history`).then((r) => setH(r.data)).catch(() => setH({ prescriptions: [], vitals: [] })); }, [bid]);
  if (!h) return null;
  const vit = h.vitals.filter((v) => !v.current);
  return (
    <div className="bg-white rounded-2xl border p-4 mb-4" data-testid="rx-visit-history">
      <div className="flex items-center gap-2 font-bold mb-3"><ClockCounterClockwise size={18} className="text-[#E11D2A]" />Patient Visit History
        <span className="text-xs font-normal text-[#6B7280]">{h.prescriptions.length} past prescriptions · {vit.length} vitals records</span></div>
      {!h.prescriptions.length && !vit.length ? <div className="text-sm text-[#9CA3AF]" data-testid="vh-empty">No earlier visits on Rescigo for this patient.</div> : (
        <div className="grid lg:grid-cols-2 gap-4">
          <div className="space-y-2 max-h-72 overflow-y-auto pr-1" data-testid="vh-rx-list">
            {h.prescriptions.map((r) => <RxCard key={r.id} r={r} onRepeat={onRepeat} canRepeat={canRepeat} />)}
            {!h.prescriptions.length && <div className="text-sm text-[#9CA3AF]">No past prescriptions.</div>}
          </div>
          <div className="overflow-x-auto" data-testid="vh-vitals">
            <div className="text-xs font-semibold text-[#6B7280] mb-1 inline-flex items-center gap-1"><Heartbeat size={14} />Vitals trend</div>
            {vit.length ? <table className="w-full text-xs"><thead className="text-[#6B7280]"><tr><th className="text-left py-1">Date</th>{VITALS.map(([, l]) => <th key={l} className="text-left px-1">{l}</th>)}</tr></thead>
              <tbody>{vit.map((v) => <tr key={v.booking_id} className="border-t" data-testid={`vh-vital-${v.booking_id}`}><td className="py-1.5 whitespace-nowrap">{fmt(v.date)}</td>{VITALS.map(([k]) => <td key={k} className="px-1">{v[k] ?? "—"}</td>)}</tr>)}</tbody></table>
              : <div className="text-sm text-[#9CA3AF]">No earlier vitals recorded.</div>}
          </div>
        </div>
      )}
    </div>
  );
};
