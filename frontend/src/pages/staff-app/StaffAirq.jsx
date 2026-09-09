/**
 * Iter 231 · Wave 4 · Tranche 2 — Staff-app AirQ crew screen.
 * Aviation crew (pilot/paramedic/flight_nurse/aviation_engineer) only.
 * Auth via staffApi.
 */
import React, { useEffect, useState } from "react";
import { staffApi, formatStaffErr } from "../../lib/staffApi";
import { toast } from "sonner";
import { AirplaneTilt, ClipboardText, HeartStraight, Clock, Plus } from "@phosphor-icons/react";

const TABS = [
  { key: "tasks",     label: "My tasks",   icon: AirplaneTilt },
  { key: "preflight", label: "Pre-flight", icon: ClipboardText },
  { key: "epcr",      label: "ePCR",       icon: HeartStraight },
  { key: "duty",      label: "Duty",       icon: Clock },
];

export default function StaffAirq() {
  const [tab, setTab] = useState("tasks");
  const [me, setMe] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    staffApi.get("/staff-app/airq/me")
      .then(r => setMe(r.data))
      .catch(e => {
        setError(e.response?.status === 403
          ? "This page is for aviation crew only (pilot / paramedic / flight nurse / aviation engineer)."
          : formatStaffErr(e));
      });
  }, []);

  if (error) return (
    <div className="p-6 bg-white rounded-lg border max-w-md mx-auto mt-8" data-testid="staff-airq-error">
      <div className="text-sm text-[#B91C1C]">{error}</div>
    </div>
  );
  if (!me) return <div className="p-8 text-sm text-[#8A8780]">Loading…</div>;

  return (
    <div className="p-4 max-w-3xl mx-auto space-y-3" data-testid="staff-airq-root">
      <div className="bg-white rounded-lg border p-4">
        <div className="text-xs uppercase tracking-wider text-[#8A8780]">AirQ crew</div>
        <div className="font-heading text-lg">{me.name}</div>
        <div className="text-sm text-[#5C5A55]">{me.role}</div>
      </div>
      <div className="flex items-center gap-1 border-b border-[#E5E2D9] overflow-x-auto">
        {TABS.map(t => {
          const Icon = t.icon; const active = tab === t.key;
          return (
            <button key={t.key} onClick={() => setTab(t.key)}
              data-testid={`staff-airq-tab-${t.key}`}
              className={`flex items-center gap-1.5 px-3 py-2 text-sm font-medium border-b-2 whitespace-nowrap ${
                active ? "border-[#0F766E] text-[#0F766E]" : "border-transparent text-[#5C5A55]"
              }`}>
              <Icon size={14} weight={active?"fill":"regular"}/>{t.label}
            </button>
          );
        })}
      </div>
      {tab === "tasks"     && <Tasks/>}
      {tab === "preflight" && <PreflightList/>}
      {tab === "epcr"      && <EpcrList/>}
      {tab === "duty"      && <Duty/>}
    </div>
  );
}

function Tasks() {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    staffApi.get("/staff-app/airq/tasks")
      .then(r => setRows(r.data.tasks || []))
      .catch(e => toast.error(formatStaffErr(e)));
  }, []);
  return (
    <div className="bg-white rounded-lg border p-4" data-testid="staff-airq-tasks">
      <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">
        My assigned missions · {rows.length}
      </div>
      {rows.length === 0 ? <div className="text-sm text-[#8A8780]">No missions assigned</div>
        : rows.map(m => (
          <div key={m.id} className="py-2 border-b last:border-0"
               data-testid={`task-row-${m.id.slice(0,6)}`}>
            <div className="font-medium">{m.mission_no} · {m.mission_kind}</div>
            <div className="text-[11px] text-[#8A8780]">
              {m.aircraft_call_sign || "aircraft tbd"} · P{m.priority?.replace("P","")} ·
              {m.status}
              {m.preflight_ok != null && (m.preflight_ok ? " · ✅ pre-flight" : " · ⚠ pre-flight fail")}
            </div>
          </div>
        ))}
    </div>
  );
}

function PreflightList() {
  const [rows, setRows] = useState([]);
  const [checkFor, setCheckFor] = useState(null);
  useEffect(() => {
    staffApi.get("/staff-app/airq/tasks")
      .then(r => setRows(r.data.tasks || []))
      .catch(e => toast.error(formatStaffErr(e)));
  }, []);
  return (
    <div className="space-y-3" data-testid="staff-airq-preflight">
      <div className="text-sm text-[#5C5A55]">Tap a mission to file pre-flight</div>
      <div className="bg-white rounded-lg border p-4">
        {rows.map(m => (
          <div key={m.id} className="flex items-center justify-between py-2 border-b last:border-0 text-sm">
            <div>
              <div className="font-medium">{m.mission_no}</div>
              <div className="text-[11px] text-[#8A8780]">
                {m.preflight_ok != null
                  ? (m.preflight_ok ? "Filed · all-pass" : "Filed · fail")
                  : "Not filed"}
              </div>
            </div>
            <button onClick={() => setCheckFor(m.id)}
                      data-testid={`pre-file-${m.id.slice(0,6)}`}
                      className="text-[11px] px-2 py-1 rounded bg-[#4338CA] text-white">
              File check
            </button>
          </div>
        ))}
      </div>
      {checkFor && <PreflightModal mid={checkFor}
                                            onClose={() => setCheckFor(null)}
                                            onSaved={() => setCheckFor(null)}/>}
    </div>
  );
}
function PreflightModal({ mid, onClose, onSaved }) {
  const [f, setF] = useState({
    fuel_ok: true, engine_check_ok: true, weather_ok: true,
    weight_balance_ok: true, medical_kit_ok: true,
    comms_ok: true, dgca_permit_verified: true, note: "",
  });
  const toggle = (k) => setF({ ...f, [k]: !f[k] });
  const submit = async () => {
    try {
      const r = await staffApi.post(`/staff-app/airq/missions/${mid}/preflight`, f);
      toast[r.data.all_pass ? "success" : "error"](
        r.data.all_pass ? "All-pass filed" : "Filed with failures");
      onSaved();
    } catch (e) { toast.error(formatStaffErr(e)); }
  };
  const items = [
    ["fuel_ok", "Fuel"], ["engine_check_ok", "Engine check"],
    ["weather_ok", "Weather"], ["weight_balance_ok", "Weight & balance"],
    ["medical_kit_ok", "Medical kit"], ["comms_ok", "Comms"],
    ["dgca_permit_verified", "DGCA permit verified"],
  ];
  return (
    <div className="fixed inset-0 bg-black/40 flex items-end md:items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-t-lg md:rounded-lg max-w-md w-full p-5"
             onClick={e => e.stopPropagation()}>
        <h2 className="font-heading text-lg mb-4">Pre-flight checklist</h2>
        {items.map(([k, l]) => (
          <label key={k} className="flex items-center justify-between py-2 border-b text-sm">
            <span>{l}</span>
            <input type="checkbox" checked={f[k]} onChange={() => toggle(k)}
                     data-testid={`pre-${k}`} className="w-5 h-5"/>
          </label>
        ))}
        <input placeholder="Note" value={f.note}
                 onChange={e => setF({...f, note: e.target.value})}
                 data-testid="pre-note"
                 className="w-full border rounded px-3 py-2 mt-3 text-sm"/>
        <button onClick={submit} data-testid="pre-save"
                  className="w-full py-2 mt-3 rounded bg-[#4338CA] text-white">
          File pre-flight
        </button>
      </div>
    </div>
  );
}

function EpcrList() {
  const [tasks, setTasks] = useState([]);
  const [pick, setPick] = useState(null);
  useEffect(() => {
    staffApi.get("/staff-app/airq/tasks").then(r => setTasks(r.data.tasks || []));
  }, []);
  return (
    <div className="space-y-3" data-testid="staff-airq-epcr">
      {!pick ? (
        <div className="bg-white rounded-lg border p-4">
          <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">
            Pick a mission
          </div>
          {tasks.map(m => (
            <button key={m.id} onClick={() => setPick(m)}
                      data-testid={`epcr-pick-${m.id.slice(0,6)}`}
                      className="w-full text-left py-2 border-b last:border-0 text-sm hover:bg-[#F5F3EE]">
              <div className="font-medium">{m.mission_no} · {m.patient_name || "unnamed"}</div>
              <div className="text-[11px] text-[#8A8780]">{m.mission_kind}</div>
            </button>
          ))}
        </div>
      ) : <EpcrDetail m={pick} onBack={() => setPick(null)}/>}
    </div>
  );
}
function EpcrDetail({ m, onBack }) {
  const [entries, setEntries] = useState([]);
  const [showAdd, setShowAdd] = useState(false);
  const load = () => staffApi.get(`/staff-app/airq/missions/${m.id}/epcr`)
    .then(r => setEntries(r.data.epcr || []))
    .catch(e => toast.error(formatStaffErr(e)));
  useEffect(load, []);   // eslint-disable-line
  return (
    <div className="space-y-3">
      <button onClick={onBack} className="text-sm text-[#0369A1]" data-testid="epcr-back">← back</button>
      <div className="bg-white rounded-lg border p-4">
        <div className="font-medium">{m.mission_no}</div>
        <div className="text-xs text-[#8A8780]">
          Patient: {m.patient_name || "unnamed"}
        </div>
      </div>
      <div className="flex justify-between">
        <div className="text-sm text-[#5C5A55]">{entries.length} entries</div>
        <button onClick={() => setShowAdd(true)} data-testid="epcr-add"
                  className="flex items-center gap-1 text-xs px-3 py-1.5 bg-[#7C2D12] text-white rounded">
          <Plus size={12}/>New entry
        </button>
      </div>
      <div className="bg-white rounded-lg border p-4">
        {entries.length === 0 ? <div className="text-sm text-[#8A8780]">No ePCR entries yet</div>
          : entries.map(e => (
            <div key={e.id} className="py-2 border-b last:border-0 text-sm">
              <div className="text-[11px] text-[#8A8780]">{(e.at || "").slice(0,16)} · {e.by_role}</div>
              <div className="text-xs">
                Vitals: {Object.entries(e.vitals || {}).map(([k, v]) => `${k}=${v}`).join(", ")}
              </div>
              <div className="text-xs">Interventions: {(e.interventions || []).join(", ")}</div>
              {e.note && <div className="text-[11px] italic mt-1">{e.note}</div>}
            </div>
          ))}
      </div>
      {showAdd && <EpcrModal mid={m.id} onClose={() => setShowAdd(false)}
                                       onSaved={() => { setShowAdd(false); load(); }}/>}
    </div>
  );
}
function EpcrModal({ mid, onClose, onSaved }) {
  const [hr, setHr] = useState(""); const [spo2, setSpo2] = useState("");
  const [bp, setBp] = useState("");
  const [interv, setInterv] = useState("");
  const [note, setNote] = useState("");
  const submit = async () => {
    try {
      const vitals = {};
      if (hr)  vitals.hr = parseInt(hr);
      if (spo2) vitals.spo2 = parseInt(spo2);
      if (bp) vitals.bp = bp;
      await staffApi.post(`/staff-app/airq/missions/${mid}/epcr`, {
        vitals,
        interventions: interv.split(",").map(s => s.trim()).filter(Boolean),
        note,
      });
      toast.success("ePCR entry saved"); onSaved();
    } catch (e) { toast.error(formatStaffErr(e)); }
  };
  return (
    <div className="fixed inset-0 bg-black/40 flex items-end md:items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white rounded-t-lg md:rounded-lg max-w-md w-full p-5" onClick={e => e.stopPropagation()}>
        <h2 className="font-heading text-lg mb-4">New ePCR entry</h2>
        <div className="grid grid-cols-2 gap-2">
          <input placeholder="HR" value={hr} onChange={e => setHr(e.target.value)}
                   data-testid="epcr-hr"
                   className="border rounded px-3 py-2 mb-2 text-sm"/>
          <input placeholder="SpO₂" value={spo2} onChange={e => setSpo2(e.target.value)}
                   data-testid="epcr-spo2"
                   className="border rounded px-3 py-2 mb-2 text-sm"/>
        </div>
        <input placeholder="BP (120/80)" value={bp} onChange={e => setBp(e.target.value)}
                 data-testid="epcr-bp"
                 className="w-full border rounded px-3 py-2 mb-2 text-sm"/>
        <input placeholder="Interventions (comma-separated)" value={interv} onChange={e => setInterv(e.target.value)}
                 data-testid="epcr-interv"
                 className="w-full border rounded px-3 py-2 mb-2 text-sm"/>
        <input placeholder="Note" value={note} onChange={e => setNote(e.target.value)}
                 data-testid="epcr-note"
                 className="w-full border rounded px-3 py-2 mb-2 text-sm"/>
        <button onClick={submit} data-testid="epcr-save"
                  className="w-full py-2 rounded bg-[#7C2D12] text-white">Save entry</button>
      </div>
    </div>
  );
}

function Duty() {
  const [d, setD] = useState(null);
  useEffect(() => {
    staffApi.get("/staff-app/airq/duty")
      .then(r => setD(r.data)).catch(e => toast.error(formatStaffErr(e)));
  }, []);
  if (!d) return <div className="text-sm text-[#8A8780]">Loading…</div>;
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-3" data-testid="staff-airq-duty">
      <Stat label="Completed missions (30d)" v={d.completed_missions} c="#166534"/>
      <Stat label="Weekly flight hours" v={d.weekly_flight_hours} c="#0F766E"/>
      <div className={`p-4 rounded-lg border ${d.fatigue_flag ? "bg-[#FEE2E2] border-[#FCA5A5]" : "bg-white"}`}>
        <div className="text-[11px] uppercase tracking-[0.15em] text-[#8A8780]">Fatigue</div>
        <div className="text-lg font-heading font-semibold mt-1"
               style={{color: d.fatigue_flag ? "#B91C1C" : "#166534"}}>
          {d.fatigue_flag ? `⚠ Rest ${d.recommended_rest_hours}h` : "OK"}
        </div>
      </div>
    </div>
  );
}


function Stat({ label, v, c }) {
  return (
    <div className="p-4 bg-white rounded-lg border">
      <div className="text-[22px] font-heading font-semibold" style={{color:c}}>{v}</div>
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#8A8780] mt-1">{label}</div>
    </div>
  );
}
