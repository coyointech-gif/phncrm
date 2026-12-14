import React, { useEffect, useState } from "react";
import { ClockCounterClockwise, Heartbeat, Prescription, ArrowCounterClockwise, CaretDown, Flask } from "@phosphor-icons/react";
import { LAB_KEYS } from "./LabReportPanel";
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, Legend, CartesianGrid } from "recharts";
import { partnerApi } from "../../lib/partnerApi";

const VITALS = [["bp", "BP"], ["pulse", "Pulse"], ["temp", "Temp °F"], ["spo2", "SpO₂ %"], ["weight", "Wt kg"], ["sugar", "Sugar"]];
const openLab = async (cid, r) => {
  try { const { data } = await partnerApi.get(`/service-partners/me/care/patients/${cid}/lab-report/${r.booking_id}/${r.report_id}`, { responseType: "blob" }); window.open(URL.createObjectURL(data), "_blank"); } catch { /* not available */ }
};
const fmt = (s) => (s ? new Date(s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "");

const SERIES = [["sys", "BP systolic", "#E11D2A"], ["dia", "BP diastolic", "#F59E0B"], ["sugar", "Sugar mg/dL", "#2563EB"], ["chol", "Cholesterol (lab)", "#7C3AED"], ["ldl", "LDL (lab)", "#DB2777"]];

const VitalsChart = ({ rows, labs = [] }) => {
  const raw = [...rows.map((v) => {
    const [sys, dia] = String(v.bp || "").split("/").map((x) => parseInt(x, 10));
    return { d: v.date, sys: sys || null, dia: dia || null, sugar: v.sugar ?? null };
  }), ...labs.map((l) => ({ d: l.date, sugar: l.values.fbs ?? l.values.rbs ?? null, chol: l.values.total_chol ?? null, ldl: l.values.ldl ?? null, lab: true }))];
  const pts = raw.filter((p) => p.sys || p.sugar || p.chol || p.ldl).sort((a, b) => (a.d < b.d ? -1 : 1))
    .map((p) => ({ ...p, date: `${new Date(p.d).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}${p.lab ? " · lab" : ""}` }));
  const [on, setOn] = useState({ sys: true, dia: true, sugar: true, chol: true, ldl: true });
  if (pts.length < 2) return <div className="text-xs text-[#9CA3AF] mb-2" data-testid="vh-chart-empty">A trend chart appears once the patient has BP, sugar or cholesterol from two visits or lab reports.</div>;
  return (
    <div className="mb-3" data-testid="vh-chart">
      <div className="flex gap-1.5 mb-1">{SERIES.map(([k, l, c]) => (
        <button key={k} type="button" onClick={() => setOn({ ...on, [k]: !on[k] })} className={`h-7 px-2.5 rounded-full text-[11px] font-semibold border transition-opacity ${on[k] ? "" : "opacity-40"}`} style={{ color: c, borderColor: c }} data-testid={`vh-chart-toggle-${k}`}>{l}</button>))}</div>
      <div className="h-44">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={pts} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
            <CartesianGrid stroke="#F3F4F6" />
            <XAxis dataKey="date" tick={{ fontSize: 10 }} />
            <YAxis tick={{ fontSize: 10 }} />
            <Tooltip contentStyle={{ fontSize: 12, borderRadius: 10 }} />
            <Legend wrapperStyle={{ display: "none" }} />
            {SERIES.filter(([k]) => on[k]).map(([k, l, c]) => <Line key={k} type="monotone" dataKey={k} name={l} stroke={c} strokeWidth={2} dot={{ r: 3 }} connectNulls />)}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
};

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
  const hasLab = (h.lab_results || []).length + (h.lab_reports || []).length > 0;
  return (
    <div className="bg-white rounded-2xl border p-4 mb-4" data-testid="rx-visit-history">
      <div className="flex items-center gap-2 font-bold mb-3"><ClockCounterClockwise size={18} className="text-[#E11D2A]" />Patient Visit History
        <span className="text-xs font-normal text-[#6B7280]">{h.prescriptions.length} past prescriptions · {vit.length} vitals records</span></div>
      {!h.prescriptions.length && !vit.length && !hasLab ? <div className="text-sm text-[#9CA3AF]" data-testid="vh-empty">No earlier visits on Rescigo for this patient.</div> : (
        <div className="grid lg:grid-cols-2 gap-4">
          <div className="space-y-2 max-h-72 overflow-y-auto pr-1" data-testid="vh-rx-list">
            {h.prescriptions.map((r) => <RxCard key={r.id} r={r} onRepeat={onRepeat} canRepeat={canRepeat} />)}
            {!h.prescriptions.length && <div className="text-sm text-[#9CA3AF]">No past prescriptions.</div>}
          </div>
          <div className="overflow-x-auto" data-testid="vh-vitals">
            <div className="text-xs font-semibold text-[#6B7280] mb-1 inline-flex items-center gap-1"><Heartbeat size={14} />Vitals trend</div>
            <VitalsChart rows={h.vitals} labs={h.lab_results || []} />
            {!!(h.lab_reports || []).length && <div className="mb-2 space-y-1" data-testid="vh-lab-reports">
              <div className="text-xs font-semibold text-[#6B7280] inline-flex items-center gap-1"><Flask size={14} />Lab reports</div>
              {h.lab_reports.map((r) => (
                <div key={r.report_id} className="flex flex-wrap items-center gap-2 text-xs border rounded-lg px-2 py-1.5" data-testid={`vh-lab-${r.report_id}`}>
                  <span className="font-semibold">{fmt(r.date)}</span><span className="text-[#6B7280]">{r.lab} · {(r.tests || []).join(", ")}</span>
                  {Object.entries(r.values || {}).map(([k, v]) => <span key={k} className="px-1.5 rounded bg-[#EFF6FF] text-[#2563EB]">{(LAB_KEYS.find((x) => x[0] === k) || [k, k])[1]} {v}</span>)}
                  <button type="button" onClick={() => openLab(h.customer_id, r)} className="ml-auto text-[#E11D2A] font-semibold" data-testid={`vh-lab-open-${r.report_id}`}>Open report</button>
                </div>))}
            </div>}
            {vit.length ? <table className="w-full text-xs"><thead className="text-[#6B7280]"><tr><th className="text-left py-1">Date</th>{VITALS.map(([, l]) => <th key={l} className="text-left px-1">{l}</th>)}</tr></thead>
              <tbody>{vit.map((v) => <tr key={v.booking_id} className="border-t" data-testid={`vh-vital-${v.booking_id}`}><td className="py-1.5 whitespace-nowrap">{fmt(v.date)}</td>{VITALS.map(([k]) => <td key={k} className="px-1">{v[k] ?? "—"}</td>)}</tr>)}</tbody></table>
              : <div className="text-sm text-[#9CA3AF]">No earlier vitals recorded.</div>}
          </div>
        </div>
      )}
    </div>
  );
};
