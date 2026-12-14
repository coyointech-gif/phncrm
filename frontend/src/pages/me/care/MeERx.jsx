import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { custApi, formatErr } from "../../../lib/customerApi";
import { BackButton } from "../../../components/BackButton";
import { RxOrderPanel } from "../../../components/care/RxOrderPanel";

export const RxLetterhead = ({ d }) => (
  <div className="rounded-2xl bg-white border overflow-hidden" data-testid="erx-letterhead">
    <div className="p-4 border-b-4 border-[#DC2626] flex justify-between gap-3">
      <div>
        <div className="text-lg font-semibold">{d.doctor_name}</div>
        <div className="text-xs text-[#666]">{Array.isArray(d.doctor_qualifications) ? d.doctor_qualifications.map((q) => (q && typeof q === "object" ? q.degree : q)).filter(Boolean).join(", ") : d.doctor_qualifications} {d.specialty ? `· ${d.specialty}` : ""}</div>
        <div className="text-xs text-[#666]">Reg. No: {d.registration_no || "—"}</div>
      </div>
      <div className="text-right text-xs text-[#666]">
        <div className="font-medium text-[#111]">{d.clinic?.name}</div><div>{d.clinic?.address}</div>
        {d.teleconsult && <div className="mt-1 inline-block px-2 py-0.5 rounded bg-[#FDECEC] text-[#DC2626] font-semibold" data-testid="erx-tele-mark">Teleconsultation</div>}
      </div>
    </div>
    <div className="p-4 text-sm space-y-3">
      <div className="flex justify-between text-xs text-[#666]"><span>Patient: <b className="text-[#111]">{d.patient_name || "—"}</b>{d.patient_age ? `, ${d.patient_age}y` : ""}</span><span>{d.rx_no} · {d.created_at?.slice(0, 10)}</span></div>
      {d.complaints && <div><b>Complaints:</b> {d.complaints}</div>}
      {d.findings && <div><b>Findings:</b> {d.findings}</div>}
      {d.diagnosis && <div><b>Diagnosis:</b> {d.diagnosis}</div>}
      {d.medicines?.length > 0 && (
        <table className="w-full text-xs border" data-testid="erx-medicines">
          <thead className="bg-[#FAFAFA]"><tr><th className="p-1.5 text-left">Rx</th><th>Dose</th><th>Food</th><th>Days</th><th>Qty</th></tr></thead>
          <tbody>{d.medicines.map((m, i) => (
            <tr key={i} className="border-t"><td className="p-1.5">{m.name} {m.strength}</td><td className="text-center">{m.dose}</td><td className="text-center">{m.food}</td><td className="text-center">{m.days}</td><td className="text-center">{m.qty}</td></tr>
          ))}</tbody>
        </table>
      )}
      {d.tests?.length > 0 && <div><b>Lab tests:</b> {d.tests.join(", ")}</div>}
      {d.advice && <div><b>Advice:</b> {d.advice}</div>}
      {d.followup_date && <div><b>Follow-up:</b> {d.followup_date}</div>}
      <div className="pt-6 text-right text-xs text-[#666]">Digitally signed · {d.doctor_name}</div>
    </div>
  </div>
);

/** /me/care/rx/:eid — e-prescription with Order medicines / Book lab tests / refill controls. */
export default function MeERx() {
  const { eid } = useParams();
  const nav = useNavigate();
  const [d, setD] = useState(null);
  const load = () => custApi.get(`/me/care/rx/${eid}`).then((r) => setD(r.data)).catch(() => setD(false));
  useEffect(() => { load(); }, [eid]); // eslint-disable-line react-hooks/exhaustive-deps
  if (d === false) return <div className="p-6 text-sm">Prescription not found.</div>;
  if (!d) return <div className="p-6 text-sm">Loading…</div>;
  const reorder = async () => {
    try { const { data } = await custApi.post(`/me/care/rx/${eid}/reorder`); toast.success("Refill request created"); nav(`/me/care/prescription/${data.id}`); }
    catch (e) { toast.error(formatErr(e)); }
  };
  const stop = async (m) => { await custApi.post(`/me/care/rx/${eid}/stop-refill`, null, { params: { medicine: m } }); toast.success(`Reminders stopped for ${m}`); load(); };
  return (
    <div className="px-4 py-5 font-body pb-24 space-y-4" data-testid="erx-page">
      <BackButton fallback="/me/care/consults" />
      <RxLetterhead d={d} />
      {[["pharmacy_route", "Medicines"], ["lab_route", "Lab tests"]].map(([k, l]) => d[k]?.partner_name && (
        <div key={k} className="rounded-xl bg-[#EFF6FF] text-[#1D4ED8] text-sm px-3 py-2" data-testid={`erx-${k}`}>{l}: your doctor sent these to <b>{d[k].partner_name}</b>. They'll contact you, or you can take it anywhere else.</div>))}
      {(() => {
        const dl = async (part, name) => { const { data } = await custApi.get(`/me/care/rx/${eid}/pdf`, { params: part ? { part } : {}, responseType: "blob" }); const a = document.createElement("a"); a.href = URL.createObjectURL(data); a.download = name; a.click(); };
        const both = (d.medicines || []).length > 0 && (d.tests || []).length > 0;
        return both ? (
          <div className="grid grid-cols-2 gap-2">
            <button onClick={() => dl("medicines", `${d.rx_no}-medicines.pdf`)} className="py-3 rounded-full border border-[#DC2626] text-[#DC2626] text-sm font-medium" data-testid="erx-download-med">Medicine Rx PDF</button>
            <button onClick={() => dl("tests", `${d.rx_no}-lab-order.pdf`)} className="py-3 rounded-full border border-[#2563EB] text-[#2563EB] text-sm font-medium" data-testid="erx-download-lab">Lab test order PDF</button>
          </div>
        ) : <button onClick={() => dl(null, `${d.rx_no}.pdf`)} className="w-full py-3 rounded-full border border-[#DC2626] text-[#DC2626] text-sm font-medium" data-testid="erx-download-pdf">Download prescription PDF</button>;
      })()}
      <div className="grid grid-cols-2 gap-2">
        <a href="#order" className="py-3 rounded-full bg-[#DC2626] text-white text-center text-sm font-medium" data-testid="erx-order-medicines">Order medicines</a>
        <Link to="/me/health/labs" className="py-3 rounded-full border border-[#DC2626] text-[#DC2626] text-center text-sm font-medium" data-testid="erx-book-tests">Book lab tests</Link>
      </div>
      <div id="order">{d.prescription_id && <RxOrderPanel rid={d.prescription_id} />}</div>
      {d.medicines?.some((m) => m.days) && (
        <div className="rounded-2xl bg-white border p-4 text-sm" data-testid="erx-refill">
          <div className="font-medium">Refill reminders</div>
          <p className="text-xs text-[#666]">We remind you before each medicine runs out.</p>
          {d.medicines.filter((m) => m.days).map((m) => (
            <div key={m.name} className="flex justify-between items-center mt-2 text-xs">
              <span>{m.name} · {m.days} days</span>
              {(d.refill_stopped || []).includes(m.name) ? <span className="text-[#999]">Stopped</span>
                : <button onClick={() => stop(m.name)} className="text-[#DC2626] underline" data-testid={`stop-refill-${m.name.replace(/\W+/g, "-")}`}>Stop reminders</button>}
            </div>
          ))}
          <div className="flex gap-2 mt-3">
            <button onClick={reorder} className="flex-1 py-2 rounded-full bg-[#111] text-white text-xs" data-testid="erx-reorder-btn">Reorder</button>
            <Link to={`/me/health/doctors/${d.doctor_id}`} className="flex-1 py-2 rounded-full border text-center text-xs" data-testid="erx-book-followup">Book follow-up</Link>
          </div>
        </div>
      )}
    </div>
  );
}
