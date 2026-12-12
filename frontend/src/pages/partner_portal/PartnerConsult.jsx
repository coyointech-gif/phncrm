/* eslint-disable react-hooks/exhaustive-deps */
import React, { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, Plus, Trash, VideoCamera, Phone } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { useCareCall } from "../../lib/careCall";
import { Calendar } from "../../components/ui/calendar";
import { Popover, PopoverContent, PopoverTrigger } from "../../components/ui/popover";
import { CallStage, CareChat } from "../../components/care/CallStage";

const BLANK = { name: "", strength: "", dose: "1-0-1", food: "after", days: 5, qty: 10, category: null };

function MedRow({ m, i, set, del }) {
  const [opts, setOpts] = useState([]);
  const search = (v) => {
    set(i, { ...m, name: v, category: null });
    if (v.length >= 2) partnerApi.get("/service-partners/me/care/medicines", { params: { q: v } }).then((r) => setOpts(r.data.medicines)).catch(() => {});
    else setOpts([]);
  };
  return (
    <div className="grid grid-cols-12 gap-1 items-start relative" data-testid={`rx-med-${i}`}>
      <div className="col-span-3 relative">
        <input value={m.name} onChange={(e) => search(e.target.value)} placeholder="Medicine" className="w-full p-1.5 border rounded text-xs" data-testid={`rx-med-name-${i}`} />
        {opts.length > 0 && (
          <div className="absolute z-10 bg-white border rounded shadow w-full max-h-40 overflow-y-auto">
            {opts.map((o) => <button type="button" key={o.id} className="block w-full text-left text-xs p-1.5 hover:bg-[#FAFAFA]" data-testid={`rx-med-opt-${o.id}`}
                                     onClick={() => { set(i, { ...m, name: o.name, category: o.product_category || null, product_id: o.id }); setOpts([]); }}>{o.name}</button>)}
          </div>
        )}
      </div>
      <input value={m.strength} onChange={(e) => set(i, { ...m, strength: e.target.value })} placeholder="40mg" className="col-span-2 p-1.5 border rounded text-xs" data-testid={`rx-med-strength-${i}`} />
      <input value={m.dose} onChange={(e) => set(i, { ...m, dose: e.target.value })} placeholder="1-0-1" className="col-span-2 p-1.5 border rounded text-xs" data-testid={`rx-med-dose-${i}`} />
      <select value={m.food} onChange={(e) => set(i, { ...m, food: e.target.value })} className="col-span-3 p-1.5 border rounded text-xs" data-testid={`rx-med-food-${i}`}>
        <option value="after">After food</option><option value="before">Before food</option>
      </select>
      <input type="number" value={m.days} onChange={(e) => set(i, { ...m, days: +e.target.value })} title="Days" className="col-span-1 p-1.5 border rounded text-xs" data-testid={`rx-med-days-${i}`} />
      <button type="button" onClick={() => del(i)} className="col-span-1 p-1.5 text-[#999]" data-testid={`rx-med-del-${i}`}><Trash size={14} /></button>
    </div>
  );
}

function RxPad({ bid, onDone }) {
  const [f, setF] = useState({ complaints: "", findings: "", diagnosis: "", advice: "", followup_date: "", tests: "" });
  const [meds, setMeds] = useState([{ ...BLANK }]);
  const [busy, setBusy] = useState(false);
  const [calOpen, setCalOpen] = useState(false);
  const set = (i, m) => setMeds((l) => l.map((x, j) => (j === i ? m : x)));
  const sign = async () => {
    setBusy(true);
    try {
      const medicines = meds.filter((m) => m.name.trim().length >= 2).map((m) => ({ ...m, qty: m.qty || (m.days || 0) * (m.dose || "").split("-").reduce((a, b) => a + (+b || 0), 0) || null }));
      await partnerApi.post(`/service-partners/me/care/consults/${bid}/prescription`, {
        ...f, followup_date: f.followup_date || null, medicines, tests: f.tests.split(",").map((t) => t.trim()).filter(Boolean),
      });
      toast.success("Prescription signed and sent to the patient"); onDone();
    } catch (e) { toast.error(fmtPartnerErr(e)); }
    setBusy(false);
  };
  const T = (k, ph, rows = 2) => <textarea value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} rows={rows} placeholder={ph} className="w-full p-2 border rounded-lg text-sm" data-testid={`rx-${k}`} />;
  return (
    <div className="rounded-2xl bg-white border p-4 space-y-2" data-testid="rx-pad">
      <div className="text-xs uppercase tracking-widest text-[#999]">Prescription pad</div>
      {T("complaints", "Complaints")}{T("findings", "Findings")}{T("diagnosis", "Diagnosis", 1)}
      <div className="text-xs font-medium mt-2">Medicines</div>
      {meds.map((m, i) => <MedRow key={i} m={m} i={i} set={set} del={(j) => setMeds((l) => l.filter((_, k) => k !== j))} />)}
      <button type="button" onClick={() => setMeds([...meds, { ...BLANK }])} className="text-xs text-[#DC2626] inline-flex items-center gap-1" data-testid="rx-add-med"><Plus size={12} /> Add medicine</button>
      <input value={f.tests} onChange={(e) => setF({ ...f, tests: e.target.value })} placeholder="Lab tests (comma separated)" className="w-full p-2 border rounded-lg text-sm" data-testid="rx-tests" />
      {T("advice", "Advice")}
      <div className="text-xs flex items-center gap-2">Follow-up
        <Popover open={calOpen} onOpenChange={setCalOpen}>
          <PopoverTrigger asChild><button type="button" className="p-1.5 border rounded text-xs min-w-[120px] text-left" data-testid="rx-followup">{f.followup_date || "Pick a date"}</button></PopoverTrigger>
          <PopoverContent className="w-auto p-0" align="start">
            <Calendar mode="single" selected={f.followup_date ? new Date(...f.followup_date.split("-").map((x, n) => (n === 1 ? +x - 1 : +x))) : undefined} disabled={(d) => d < new Date(new Date().toDateString())}
                      onSelect={(d) => d && (setCalOpen(false), setF({ ...f, followup_date: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}` }))} />
          </PopoverContent>
        </Popover>
        {f.followup_date && <button type="button" className="text-[#999]" onClick={() => setF({ ...f, followup_date: "" })} data-testid="rx-followup-clear">Clear</button>}
      </div>
      <button disabled={busy} onClick={sign} className="w-full py-3 rounded-full bg-[#DC2626] text-white font-semibold disabled:opacity-50" data-testid="rx-finish-sign">{busy ? "Signing…" : "Finish & sign"}</button>
    </div>
  );
}

/** /service-partner/care/consult/:bid — call + patient summary + prescription pad. */
export default function PartnerConsult() {
  const { bid } = useParams();
  const base = `/service-partners/me/care/calls/${bid}`;
  const call = useCareCall({ api: partnerApi, base, role: "doctor" });
  const b = call.info?.booking, sm = call.info?.summary || {};
  const d = b?.details || {};
  const tele = d.mode !== "clinic";
  const done = b?.status === "completed";
  const go = (audio) => call.start(audio).catch((e) => toast.error(e.message || "Camera / mic blocked"));
  return (
    <div className="min-h-screen bg-[#FAF7F5] font-body" data-testid="partner-consult">
      <div className="max-w-6xl mx-auto px-4 py-4">
        <Link to="/service-partner/care" className="text-sm inline-flex items-center gap-1" data-testid="consult-back"><ArrowLeft size={14} /> Today</Link>
        <div className="mt-2 text-lg font-semibold" data-testid="consult-patient">{d.patient_name || "Patient"}{d.patient_age ? `, ${d.patient_age}y` : ""} <span className="text-xs text-[#666] font-normal">· {b?.no} · {d.instant ? "Consult now" : tele ? "Video" : `Clinic token #${d.token_no || "—"}`}</span></div>
        <div className="text-sm text-[#666]">Reason: {d.reason || d.symptoms || "—"}</div>
        <div className="grid lg:grid-cols-[1.1fr_1fr] gap-4 mt-3">
          <div className="space-y-3">
            {tele && !done && <>
              <CallStage call={call} peerName={d.patient_name || "Patient"} />
              {["idle", "ended"].includes(call.state) && (
                <div className="grid grid-cols-2 gap-2">
                  <button onClick={() => go(false)} className="py-3 rounded-full bg-[#DC2626] text-white font-medium inline-flex items-center justify-center gap-2" data-testid="start-video-call"><VideoCamera size={18} /> Start video</button>
                  <button onClick={() => go(true)} className="py-3 rounded-full border font-medium inline-flex items-center justify-center gap-2" data-testid="start-audio-call"><Phone size={18} /> Audio only</button>
                </div>
              )}
            </>}
            <div className="rounded-2xl bg-white border p-4 text-sm" data-testid="patient-summary">
              <div className="text-xs uppercase tracking-widest text-[#999] mb-1">Health summary</div>
              <div><b>Allergies:</b> {[].concat(sm.allergies || []).join(", ") || "—"}</div>
              <div><b>Conditions:</b> {[].concat(sm.conditions || []).join(", ") || "—"}</div>
              <div><b>Current medicines:</b> {[].concat(sm.medications || []).map((x) => (typeof x === "string" ? x : x.name)).join(", ") || "—"}</div>
              <div><b>Blood group:</b> {sm.blood_group || "—"}</div>
              {sm.past_rx?.length > 0 && <div className="mt-1"><b>Past prescriptions:</b> {sm.past_rx.map((r) => `${r.rx_no} (${r.diagnosis || "—"})`).join(", ")}</div>}
            </div>
            <CareChat call={call} api={partnerApi} base={base} me="doctor" compact />
          </div>
          {done ? <div className="rounded-2xl bg-green-50 border border-green-200 p-4 text-sm" data-testid="consult-signed">Prescription signed · follow-up chat stays open for the patient.</div>
            : <RxPad bid={bid} onDone={() => call.end().catch(() => {})} />}
        </div>
      </div>
    </div>
  );
}
