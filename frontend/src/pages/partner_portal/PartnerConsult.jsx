/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Plus, Trash, VideoCamera, Phone, PlayCircle, Users, CheckCircle, Clock, FilePdf, GoogleLogo, Heartbeat, NotePencil, FirstAid, Pill, Warning, Flask, ChatCircle } from "@phosphor-icons/react";
import { PartnerShell, Stat, Panel } from "../../components/partner/PartnerShell";
import { doctorNav, useCareDash } from "./PartnerCare";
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
    <div className="grid grid-cols-6 gap-1 items-start relative p-2 rounded-lg bg-[#FAFAFA]" data-testid={`rx-med-${i}`}>
      <div className="col-span-5 relative">
        <input value={m.name} onChange={(e) => search(e.target.value)} placeholder="Medicine" className="w-full p-1.5 border rounded text-xs" data-testid={`rx-med-name-${i}`} />
        {opts.length > 0 && (
          <div className="absolute z-10 bg-white border rounded shadow w-full max-h-40 overflow-y-auto">
            {opts.map((o) => <button type="button" key={o.id} className="block w-full text-left text-xs p-1.5 hover:bg-[#FAFAFA]" data-testid={`rx-med-opt-${o.id}`}
                                     onClick={() => { set(i, { ...m, name: o.name, category: o.product_category || null, product_id: o.id }); setOpts([]); }}>{o.name}</button>)}
          </div>
        )}
      </div>
      <input value={m.strength} onChange={(e) => set(i, { ...m, strength: e.target.value })} placeholder="Strength" className="col-span-2 p-1.5 border rounded text-xs" data-testid={`rx-med-strength-${i}`} />
      <input value={m.dose} onChange={(e) => set(i, { ...m, dose: e.target.value })} placeholder="1-0-1" className="col-span-1 p-1.5 border rounded text-xs" data-testid={`rx-med-dose-${i}`} />
      <select value={m.food} onChange={(e) => set(i, { ...m, food: e.target.value })} className="col-span-2 p-1.5 border rounded text-xs" data-testid={`rx-med-food-${i}`}>
        <option value="after">After food</option><option value="before">Before food</option>
      </select>
      <input type="number" value={m.days} onChange={(e) => set(i, { ...m, days: +e.target.value })} title="Days" placeholder="Days" className="col-span-1 p-1.5 border rounded text-xs" data-testid={`rx-med-days-${i}`} />
      <button type="button" onClick={() => del(i)} className="col-span-1 row-start-1 col-start-6 p-1.5 text-[#999] justify-self-end" data-testid={`rx-med-del-${i}`}><Trash size={14} /></button>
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


function Clinical({ bid }) {
  const [c, setC] = useState(null);
  const [v, setV] = useState({});
  const [notes, setNotes] = useState("");
  useEffect(() => { partnerApi.get(`/service-partners/me/care/consults/${bid}/clinical`).then((r) => { setC(r.data); setV(r.data.vitals || {}); setNotes(r.data.notes || ""); }).catch(() => {}); }, [bid]);
  const save = async () => {
    const body = { notes };
    ["bp", "pulse", "temp", "spo2", "weight", "sugar"].forEach((k) => { if (v[k] !== undefined && v[k] !== "") body[k] = k === "bp" ? String(v[k]) : +v[k]; });
    try { await partnerApi.put(`/service-partners/me/care/consults/${bid}/clinical`, body); toast.success("Vitals & notes saved"); }
    catch (e) {
      const det = e?.response?.data?.detail;
      const NAMES = { bp: "BP", pulse: "Pulse (20–250)", temp: "Temp °F (90–110)", spo2: "SpO₂ (50–100)", weight: "Weight kg (1–300)", sugar: "Sugar (20–800)" };
      toast.error(Array.isArray(det) ? `Check ${det.map((x) => NAMES[x.loc?.[x.loc.length - 1]] || x.loc?.join(".")).join(", ")}` : fmtPartnerErr(e));
    }
  };
  if (!c) return null;
  const F = [["bp", "BP", "mmHg"], ["pulse", "Pulse", "bpm"], ["temp", "Temp", "°F"], ["spo2", "SpO₂", "%"], ["weight", "Weight", "kg"], ["sugar", "Sugar", "mg/dL"]];
  return (
    <div className="space-y-3" data-testid="clinical-panel">
      {c.last && <div className="flex items-center gap-3 p-3 rounded-xl border text-sm"><Clock size={20} /><div className="flex-1"><b>Last Consultation</b><div className="text-xs text-[#6B7280]">{c.last.date} • {c.last.diagnosis || c.last.no}</div></div></div>}
      <div className="flex items-center gap-2 font-semibold text-sm"><Heartbeat size={18} /> Vitals (Current)</div>
      <div className="grid grid-cols-3 gap-2">
        {F.map(([k, l, u]) => (
          <label key={k} className="rounded-xl border p-2 text-center">
            <div className="text-xs text-[#6B7280]">{l}</div>
            <input value={v[k] ?? ""} onChange={(e) => setV({ ...v, [k]: e.target.value })} placeholder="—" className="w-full text-center font-bold text-lg outline-none" data-testid={`vital-${k}`} />
            <div className="text-[10px] text-[#9CA3AF]">{u}</div>
          </label>
        ))}
      </div>
      <div className="flex items-center gap-2 font-semibold text-sm"><NotePencil size={18} /> Consultation Notes</div>
      <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={4} placeholder="Enter consultation notes…" className="w-full p-3 rounded-xl border text-sm" data-testid="clinical-notes" />
      <button onClick={save} className="w-full h-10 rounded-xl border border-[#E11D2A] text-[#E11D2A] font-semibold text-sm" data-testid="clinical-save">Save vitals & notes</button>
    </div>
  );
}

function PatientCard({ b, sm }) {
  const d = b?.details || {};
  const tiles = [["Medical History", FirstAid, [].concat(sm.conditions || []).join(", ")], ["Medications", Pill, [].concat(sm.medications || []).map((x) => (typeof x === "string" ? x : x.name)).join(", ")],
    ["Allergies", Warning, [].concat(sm.allergies || []).join(", ")], ["Past Rx", Flask, (sm.past_rx || []).map((r) => r.rx_no).join(", ")]];
  return (
    <div className="space-y-3" data-testid="patient-summary">
      <div className="flex items-center gap-3">
        <div className="w-14 h-14 rounded-full bg-[#FFF1F2] text-[#E11D2A] text-xl font-bold flex items-center justify-center">{(d.patient_name || "P")[0]}</div>
        <div className="flex-1"><div className="text-lg font-bold" data-testid="consult-patient">{d.patient_name || "Patient"}</div><div className="text-xs text-[#6B7280]">{b?.no} · Blood group {sm.blood_group || "—"}</div></div>
        <div className="text-sm text-right">{d.patient_age ? `${d.patient_age} yrs` : ""}<div className="capitalize">{d.patient_gender || ""}</div></div>
      </div>
      <div className="text-sm"><b>Reason:</b> {d.reason || d.symptoms || "—"}</div>
      <div className="grid grid-cols-2 gap-2">
        {tiles.map(([l, I, v]) => <div key={l} className="rounded-xl border p-2.5"><div className="flex items-center gap-1.5 text-xs font-semibold"><I size={16} className="text-[#E11D2A]" />{l}</div><div className="text-xs text-[#4B5563] mt-1 line-clamp-2">{v || "—"}</div></div>)}
      </div>
    </div>
  );
}

const Row = ({ t, active, onClick, right }) => (
  <button onClick={onClick} className={`w-full flex items-center gap-3 p-2.5 rounded-xl text-left border ${active ? "border-[#FCA5A5] bg-[#FFF1F2]" : "border-transparent hover:bg-[#F9FAFB]"}`} data-testid={`vc-row-${t.id}`}>
    <div className="w-10 h-10 rounded-full bg-[#F3F4F6] font-bold flex items-center justify-center">{(t.patient || "P")[0]}</div>
    <div className="flex-1 min-w-0"><div className="font-semibold truncate">{t.patient || "Patient"}</div><div className="text-xs text-[#6B7280]">{[t.age && `${t.age} yrs`, t.gender].filter(Boolean).join(" • ") || t.no}</div></div>
    {right}
  </button>
);

/** /service-partner/care/video and /service-partner/care/consult/:bid — video consultations workspace. */
export default function PartnerConsult() {
  const { bid: routeBid } = useParams();
  const nav = useNavigate();
  const [d, reload] = useCareDash();
  const [tab, setTab] = useState("live");
  const [side, setSide] = useState("patient");
  const vids = (d?.today || []).filter((t) => t.mode !== "clinic");
  const bid = routeBid || vids.find((t) => t.status === "in_progress")?.id || vids.find((t) => t.status === "confirmed")?.id;
  const base = `/service-partners/me/care/calls/${bid}`;
  const call = useCareCall({ api: partnerApi, base, role: "doctor", enabled: !!bid && !!d && d.role !== "op_desk" });
  const b = call.info?.booking, sm = call.info?.summary || {};
  const done = b?.status === "completed";
  const lists = { live: vids.filter((t) => t.status === "in_progress"), waiting: vids.filter((t) => t.status === "confirmed"), upcoming: vids.filter((t) => t.status === "confirmed" || t.status === "pending"), completed: vids.filter((t) => t.status === "completed") };
  if (!d) return <PartnerShell sub="Doctor Workspace" nav={doctorNav(null)} title="Video Consultations" testid="partner-consult"><div className="text-sm text-[#6B7280]">Loading…</div></PartnerShell>;
  if (d.role === "op_desk") return <PartnerShell sub="Clinic OP Desk" nav={doctorNav(d)} title="Video Consultations" testid="partner-consult"><div className="text-sm" data-testid="vc-not-allowed">OP desk staff can't open consultations.</div></PartnerShell>;
  const go = (audio) => call.start(audio).catch((e) => toast.error(e.message || "Camera / mic blocked"));
  const meet = async () => { try { const { data } = await partnerApi.post(`/service-partners/me/care/consults/${bid}/meet`); window.open(data.meet_link, "_blank"); reload(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const pdf = async () => {
    try { const { data } = await partnerApi.get(`/service-partners/me/care/rx/${b.details.erx_id}/pdf`, { responseType: "blob" }); window.open(URL.createObjectURL(data), "_blank"); }
    catch { toast.error("Couldn't open the prescription PDF"); }
  };
  const tabs = [["live", "Ongoing / Live", VideoCamera], ["waiting", `Waiting Room (${lists.waiting.length})`, Users], ["upcoming", `Upcoming (${lists.upcoming.length})`, Clock], ["completed", "Completed", CheckCircle]];
  const cur = vids.find((t) => t.id === bid);
  return (
    <PartnerShell sub="Doctor Workspace" nav={doctorNav(d)} title="Video Consultations" subtitle="Conduct online consultations, manage waiting room and consultation records." testid="partner-consult">
      <div className="flex flex-wrap gap-2 mb-4 pt-1">
        {tabs.map(([k, l, I]) => <button key={k} onClick={() => setTab(k)} className={`flex items-center gap-2 h-11 px-5 rounded-xl text-sm font-semibold border ${tab === k ? "bg-[#E11D2A] text-white border-[#E11D2A]" : "bg-white"}`} data-testid={`vc-tab-${k}`}><I size={18} />{l}</button>)}
      </div>
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3 mb-4">
        <Stat icon={VideoCamera} label="Today's Video Consults" value={vids.length} tone="red" testid="vstat-today" />
        <Stat icon={PlayCircle} label="In Consultation" value={lists.live.length} tone="blue" testid="vstat-live" />
        <Stat icon={Users} label="In Waiting Room" value={lists.waiting.length} tone="amber" testid="vstat-waiting" />
        <Stat icon={CheckCircle} label="Completed" value={lists.completed.length} tone="green" testid="vstat-done" />
      </div>
      <div className="grid xl:grid-cols-[300px_1fr_400px] gap-4">
        <div className="space-y-4">
          <Panel title={tabs.find((x) => x[0] === tab)[1]} icon={ChatCircle} testid="vc-list">
            <div className="space-y-1">
              {lists[tab].map((t) => <Row key={t.id} t={t} active={t.id === bid} onClick={() => nav(`/service-partner/care/consult/${t.id}`)}
                right={<span className="text-xs text-right">{t.status === "in_progress" ? <span className="text-[#E11D2A] font-semibold">● Live</span> : t.slot_time || (t.mode === "instant" ? "Now" : "")}</span>} />)}
              {lists[tab].length === 0 && <div className="text-sm text-[#9CA3AF] py-4 text-center">Nothing here.</div>}
            </div>
          </Panel>
        </div>
        <div className="space-y-3">
          {!bid ? <div className="rounded-3xl bg-[#111827] text-white/70 aspect-video flex items-center justify-center text-sm" data-testid="vc-empty">No video consultation selected.</div> : done ? (
            <div className="rounded-3xl bg-[#F0FDF4] border border-[#BBF7D0] p-8 text-center" data-testid="consult-signed">
              <CheckCircle size={48} className="mx-auto text-[#16A34A]" /><div className="font-bold mt-2">Consultation complete</div>
              <div className="text-sm text-[#4B5563]">Prescription signed · follow-up chat stays open for the patient.</div>
              {b?.details?.erx_id && <button onClick={pdf} className="mt-3 inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-[#E11D2A] text-[#E11D2A] text-sm font-semibold" data-testid="vc-rx-pdf"><FilePdf size={18} /> Prescription PDF</button>}
            </div>
          ) : <>
            <CallStage call={call} peerName={b?.details?.patient_name || "Patient"} />
            {["idle", "ended"].includes(call.state) && (
              <div className="grid grid-cols-3 gap-2">
                <button onClick={() => go(false)} className="h-11 rounded-xl bg-[#E11D2A] text-white font-semibold inline-flex items-center justify-center gap-2" data-testid="start-video-call"><VideoCamera size={18} /> Start video</button>
                <button onClick={() => go(true)} className="h-11 rounded-xl border font-semibold inline-flex items-center justify-center gap-2 bg-white" data-testid="start-audio-call"><Phone size={18} /> Audio only</button>
                {cur?.meet_link ? <a href={cur.meet_link} target="_blank" rel="noreferrer" className="h-11 rounded-xl border font-semibold inline-flex items-center justify-center gap-2 bg-white text-sm" data-testid="open-meet"><GoogleLogo size={18} /> Open Meet</a>
                  : <button onClick={meet} className="h-11 rounded-xl border font-semibold inline-flex items-center justify-center gap-2 bg-white text-sm" data-testid="create-meet"><GoogleLogo size={18} /> Google Meet</button>}
              </div>
            )}
          </>}
          {bid && <CareChat call={call} api={partnerApi} base={base} me="doctor" compact />}
        </div>
        {bid && (
          <div className="bg-white rounded-2xl border shadow-sm">
            <div className="flex border-b">
              {[["patient", "Patient Details"], ["notes", "Clinical Notes"], ["rx", "Prescription"]].map(([k, l]) => (
                <button key={k} onClick={() => setSide(k)} className={`flex-1 py-3.5 text-sm font-semibold border-b-2 ${side === k ? "border-[#E11D2A] text-[#E11D2A]" : "border-transparent"}`} data-testid={`vc-side-${k}`}>{l}</button>
              ))}
            </div>
            <div className="p-4">
              {side === "patient" && <PatientCard b={b} sm={sm} />}
              {side === "notes" && <Clinical bid={bid} />}
              {side === "rx" && <button type="button" onClick={() => nav(`/service-partner/care/rx/${bid}`)} className="w-full mb-3 h-10 rounded-xl border border-[#E11D2A] text-[#E11D2A] text-sm font-semibold" data-testid="vc-open-builder">{done ? "View prescription in builder" : "Open full prescription builder"}</button>}
              {side === "rx" && (done ? <div className="text-sm">Prescription already signed.</div> : <RxPad bid={bid} onDone={() => { call.end().catch(() => {}); reload(); }} />)}
            </div>
            {!done && side !== "rx" && (
              <div className="px-4 pb-4 grid grid-cols-2 gap-2">
                <button onClick={() => setSide("rx")} className="h-11 rounded-xl bg-[#E11D2A] text-white font-semibold text-sm" data-testid="vc-write-rx">Write Prescription</button>
                <button onClick={() => setSide("rx")} className="h-11 rounded-xl border border-[#E11D2A] text-[#E11D2A] font-semibold text-sm" data-testid="vc-complete">Complete Consultation</button>
              </div>
            )}
          </div>
        )}
      </div>
    </PartnerShell>
  );
}
