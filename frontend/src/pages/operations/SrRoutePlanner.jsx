import React, { useEffect, useMemo, useState } from "react";
import { LIGHT_TILES } from "../../lib/mapStyle";
import { MapContainer, TileLayer, CircleMarker, Circle, Marker, Polyline, Tooltip, useMapEvents, useMap } from "react-leaflet";
import { applySrFilters } from "./SrInboxFilters";
import { PlannerFilterBar, applyPlannerFilters, EMPTY_PF, RadiusPicker, BulkActionBar } from "./SrPlannerTools";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { toast } from "sonner";
import { X, MapTrifold, Path, CalendarCheck, Trash, FloppyDisk, Crosshair } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { dmy } from "../../lib/dates";

const SCHEDULED = new Set(["SCHEDULED", "IN_PROGRESS"]);
const todayIso = () => new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);
const weekEnd = () => new Date(Date.now() + 5.5 * 3600e3 + 6 * 86400e3).toISOString().slice(0, 10);
const inputCls = "h-9 px-2 border border-[#E5E2D9] rounded-md text-xs bg-white w-full";
const numIcon = (n) => L.divIcon({
  className: "", iconSize: [26, 26], iconAnchor: [13, 13],
  html: `<div style="width:26px;height:26px;border-radius:50%;background:#2D5A27;color:#fff;font:700 12px/26px sans-serif;text-align:center;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.4)">${n}</div>`,
});
const startIcon = L.divIcon({
  className: "", iconSize: [30, 30], iconAnchor: [15, 15],
  html: `<div style="width:30px;height:30px;border-radius:6px;background:#7A2E18;color:#fff;font:700 11px/30px sans-serif;text-align:center;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.4)">START</div>`,
});

function MapClicks({ onPick }) {
  useMapEvents({ click: (e) => onPick?.({ lat: e.latlng.lat, lng: e.latlng.lng }) });
  return null;
}

function FitTo({ pts }) {
  const map = useMap();
  const key = pts.map(p => p.join(",")).join("|");
  useEffect(() => {
    if (pts.length) map.fitBounds(pts, { padding: [30, 30], maxZoom: 15 });
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

const GOOGLE = { road: "https://{s}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}", hybrid: "https://{s}.google.com/vt/lyrs=y&x={x}&y={y}&z={z}" };

function PlannerMap({ reqs, selected, start, plan, picking, onPick, onToggle, circle, tiles = "leaflet" }) {
  const located = reqs.filter(r => r.customer_location);
  const fitPts = plan ? plan.stops.map(s => [s.lat, s.lng]).concat(start ? [[start.lat, start.lng]] : [])
    : located.map(r => [r.customer_location.lat, r.customer_location.lng]);
  return (
    <MapContainer center={[10.52, 76.21]} zoom={11} className="h-full w-full rounded-md"
                  style={{ cursor: picking ? "crosshair" : undefined }}>
      {tiles === "leaflet" ? <TileLayer key="osm" url={LIGHT_TILES} attribution="&copy; OpenStreetMap"/>
        : <TileLayer key={tiles} url={GOOGLE[tiles]} subdomains={["mt0", "mt1", "mt2", "mt3"]} maxZoom={20} attribution="Map data &copy; Google"/>}
      <FitTo pts={fitPts}/>
      {picking && <MapClicks onPick={onPick}/>}
      {plan && <Polyline positions={plan.geometry} pathOptions={{ color: "#2D5A27", weight: 5, opacity: 0.8 }}/>}
      {plan ? plan.stops.map(s => (
        <Marker key={s.id} position={[s.lat, s.lng]} icon={numIcon(s.seq)}>
          <Tooltip>{s.seq}. {s.customer_name} · ETA {s.eta}</Tooltip>
        </Marker>
      )) : located.map(r => {
        const on = selected.has(r.id);
        return (
          <CircleMarker key={r.id} center={[r.customer_location.lat, r.customer_location.lng]} radius={on ? 9 : 7}
                        eventHandlers={{ click: () => !picking && onToggle(r.id) }}
                        pathOptions={{ color: on ? "#2D5A27" : "#8A8780", fillColor: on ? "#4C8C3F" : "#fff", fillOpacity: 0.9, weight: 2 }}>
            <Tooltip>{r.customer_name} · {r.request_no}{SCHEDULED.has(r.status) ? ` · scheduled ${dmy(r.scheduled_date)}` : ""}</Tooltip>
          </CircleMarker>
        );
      })}
      {start && <Marker position={[start.lat, start.lng]} icon={startIcon}><Tooltip>{start.label || "Start"}</Tooltip></Marker>}
      {circle && <Circle center={[circle.lat, circle.lng]} radius={circle.km * 1000}
                         pathOptions={{ color: "#7A2E18", weight: 2, fillOpacity: 0.08, dashArray: "6 4" }}/>}
    </MapContainer>
  );
}

function RequestPicker({ reqs, selected, onToggle, onAll, filter, setFilter }) {
  const shown = reqs.filter(r => filter === "all" || (filter === "scheduled") === SCHEDULED.has(r.status));
  const allOn = shown.length > 0 && shown.every(r => selected.has(r.id));
  return (
    <div className="flex flex-col min-h-0">
      <div className="flex items-center gap-2 mb-2">
        <select value={filter} onChange={e => setFilter(e.target.value)} className={inputCls} data-testid="srp-filter">
          <option value="all">All requests</option>
          <option value="unscheduled">Not scheduled</option>
          <option value="scheduled">Already scheduled</option>
        </select>
        <button onClick={() => onAll(shown, !allOn)} data-testid="srp-select-all"
                className="h-9 px-3 shrink-0 rounded-md border border-[#E5E2D9] text-xs font-medium hover:bg-[#F7F6F2]">
          {allOn ? "Clear" : "Select all"}
        </button>
      </div>
      <div className="overflow-y-auto max-h-[260px] min-h-[120px] border border-[#F0ECE3] rounded-md divide-y divide-[#F0ECE3]" data-testid="srp-list">
        {shown.length === 0 && <div className="p-4 text-xs text-[#8A8780] italic text-center">No requests in this range.</div>}
        {shown.map(r => (
          <label key={r.id} className="flex items-start gap-2 px-3 py-2 text-xs cursor-pointer hover:bg-[#FBFAF7]" data-testid={`srp-row-${r.id}`}>
            <input type="checkbox" checked={selected.has(r.id)} onChange={() => onToggle(r.id)} className="mt-0.5"
                   data-testid={`srp-check-${r.id}`}/>
            <span className="min-w-0 flex-1">
              <span className="font-semibold text-[#1A1A1A]">{r.customer_name}</span>
              <span className="text-[#8A8780]"> · {r.request_no}</span>
              <span className="block text-[#5C5A55]">
                {SCHEDULED.has(r.status) ? `Scheduled ${dmy(r.scheduled_date)}${r.assigned_staff_name ? ` · ${r.assigned_staff_name}` : ""}`
                  : `Wants ${r.preferred_date ? dmy(r.preferred_date) : "any date"}`}
                {r.is_urgent && <b className="text-[#C25D38]"> · URGENT</b>}
                {!r.customer_location && <b className="text-[#B91C1C]"> · no location</b>}
              </span>
            </span>
          </label>
        ))}
      </div>
    </div>
  );
}

function StartPicker({ mode, setMode, depots, depotId, setDepotId, staffId, pickPt, onSaveDepot, onDeleteDepot }) {
  const [name, setName] = useState("");
  const modes = [["depot", "Saved location"], ["staff", "Staff's live location"], ["pick", "Pick on map"]];
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-3 gap-1">
        {modes.map(([k, l]) => (
          <button key={k} onClick={() => setMode(k)} data-testid={`srp-start-${k}`}
                  className={`h-8 rounded-md text-[11px] font-medium border ${mode === k ? "bg-[#7A2E18] text-white border-[#7A2E18]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>{l}</button>
        ))}
      </div>
      {mode === "depot" && (
        <div className="flex gap-1">
          <select value={depotId} onChange={e => setDepotId(e.target.value)} className={inputCls} data-testid="srp-depot">
            <option value="">{depots.length ? "Choose saved location" : "No saved locations yet — use Pick on map"}</option>
            {["saved", "drop"].map(src => depots.some(d => d.source === src) && (
              <optgroup key={src} label={src === "drop" ? "Drop locations (Master Control)" : "Saved start points"}>
                {depots.filter(d => d.source === src).map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
              </optgroup>
            ))}
          </select>
          {depotId && depots.find(d => d.id === depotId)?.source === "saved" && <button onClick={() => onDeleteDepot(depotId)} title="Remove saved location" data-testid="srp-depot-delete"
                              className="h-9 w-9 shrink-0 rounded-md border border-[#E5E2D9] inline-flex items-center justify-center text-[#B91C1C]"><Trash size={14}/></button>}
        </div>
      )}
      {mode === "staff" && <p className="text-[11px] text-[#5C5A55]">{staffId ? "Uses the selected staff's latest location from the staff app." : "Choose the field staff below first."}</p>}
      {mode === "pick" && (
        <div className="space-y-1">
          <p className="text-[11px] text-[#5C5A55] flex items-center gap-1"><Crosshair size={12}/>
            {pickPt ? `Picked ${pickPt.lat.toFixed(5)}, ${pickPt.lng.toFixed(5)}` : "Click on the map to set the start point."}</p>
          {pickPt && (
            <div className="flex gap-1">
              <input value={name} onChange={e => setName(e.target.value)} placeholder="Name to save (optional)" className={inputCls} data-testid="srp-depot-name"/>
              <button disabled={name.trim().length < 2} onClick={() => { onSaveDepot(name.trim()); setName(""); }} data-testid="srp-depot-save"
                      className="h-9 px-2 shrink-0 rounded-md border border-[#E5E2D9] text-[11px] inline-flex items-center gap-1 disabled:opacity-40"><FloppyDisk size={12}/>Save</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function PlanResult({ plan, needsReason, reason, setReason, busy, onSchedule }) {
  return (
    <div className="border border-[#B5D5AC] bg-[#F0F7EE] rounded-md p-3 space-y-2" data-testid="srp-plan">
      <div className="text-xs text-[#1A1A1A] font-semibold" data-testid="srp-plan-summary">
        {plan.stops.length} stops · {plan.distance_km} km · {Math.round(plan.duration_min)} min driving · done by ~{plan.finish_eta}
      </div>
      {plan.source !== "road" && <div className="text-[11px] text-[#B45309]">Road routing unavailable — straight-line estimate shown.</div>}
      {plan.skipped.length > 0 && <div className="text-[11px] text-[#B91C1C]" data-testid="srp-plan-skipped">
        Skipped (no customer location): {plan.skipped.map(s => s.customer_name || s.request_no).join(", ")}</div>}
      <ol className="max-h-44 overflow-y-auto text-[11px] divide-y divide-[#D9E8D4]">
        {plan.stops.map(s => (
          <li key={s.id} className="py-1 flex gap-2" data-testid={`srp-stop-${s.seq}`}>
            <b className="w-5 text-[#2D5A27]">{s.seq}</b>
            <span className="flex-1 min-w-0 truncate">{s.customer_name} · {s.request_no}</span>
            <span className="font-mono">{s.eta}</span><span className="text-[#5C5A55] w-14 text-right">{s.leg_km} km</span>
          </li>
        ))}
      </ol>
      {needsReason && (
        <input value={reason} onChange={e => setReason(e.target.value)} className={inputCls} data-testid="srp-reason"
               placeholder="Reason for rescheduling (required for already-scheduled requests)"/>
      )}
      <button onClick={onSchedule} disabled={busy || (needsReason && reason.trim().length < 3)} data-testid="srp-schedule"
              className="w-full h-10 rounded-md bg-[#2D5A27] text-white text-sm font-semibold inline-flex items-center justify-center gap-2 disabled:opacity-50">
        <CalendarCheck size={16}/>{busy ? "Saving…" : needsReason ? "Reschedule all in this order" : "Schedule all in this order"}
      </button>
    </div>
  );
}

export function SrRoutePlanner({ onClose, onDone, initialSelected, initialRange, sharedFilters, initialSource }) {
  const [range, setRange] = useState(initialRange?.from ? initialRange : { from: todayIso(), to: weekEnd() });
  const [reqs, setReqs] = useState([]);
  const [selected, setSelected] = useState(() => new Set(initialSelected || []));
  const [filter, setFilter] = useState("all");
  const [depots, setDepots] = useState([]);
  const [staff, setStaff] = useState([]);
  const [mode, setMode] = useState("depot");
  const [depotId, setDepotId] = useState("");
  const [pickPt, setPickPt] = useState(null);
  const [staffPt, setStaffPt] = useState(null);
  const [staffId, setStaffId] = useState("");
  const [date, setDate] = useState(todayIso());
  const [startTime, setStartTime] = useState("08:00");
  const [plan, setPlan] = useState(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [pf, setPf] = useState(() => ({ ...EMPTY_PF, source: sharedFilters?.source && sharedFilters.source !== "all" ? sharedFilters.source : (initialSource || EMPTY_PF.source) }));
  const [useShared, setUseShared] = useState(!!sharedFilters);
  const [tiles, setTiles] = useState("leaflet");
  const [radius, setRadius] = useState({ customerId: "", km: "1" });
  const [circle, setCircle] = useState(null);

  const loadReqs = () => api.get(`/operations/sr-inbox?lite=true&include_completed=false&source=${pf.source}&from_date=${range.from}&to_date=${range.to}`)
    .then(r => setReqs((r.data.days || []).flatMap(d => d.requests)))
    .catch(e => toast.error(formatApiError(e)));
  const shownReqs = useMemo(() => { const base = applyPlannerFilters(reqs, pf); return useShared && sharedFilters ? applySrFilters(base, { ...sharedFilters, source: "all", status: sharedFilters.status === "COMPLETED" || sharedFilters.status === "CANCELLED" ? "" : sharedFilters.status }) : base; }, [reqs, pf, useShared, sharedFilters]);
  useEffect(() => {
    if (!reqs.length) return;
    const vis = new Set(shownReqs.map(r => r.id));
    setSelected(s => { const n = new Set([...s].filter(id => vis.has(id))); return n.size === s.size ? s : n; });
  }, [shownReqs]); // eslint-disable-line react-hooks/exhaustive-deps
  const bulkIds = plan ? plan.stops.map(s => s.id) : [...selected];
  const bulkEtas = plan ? plan.stops.map(s => s.eta) : [];
  const loadDepots = () => api.get("/operations/route-depots").then(r => setDepots(r.data)).catch(() => {});
  useEffect(() => { loadReqs(); }, [range.from, range.to, pf.source]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    loadDepots();
    api.get("/staff").then(r => setStaff((Array.isArray(r.data) ? r.data : r.data?.items || [])
      .filter(s => !["inactive", "terminated", "suspended", "deleted", "resigned"].includes(s.status))
      .sort((a, b) => (a.name || "").localeCompare(b.name || "")))).catch(() => {});
  }, []);
  useEffect(() => {
    setStaffPt(null);
    if (mode === "staff" && staffId) {
      api.get(`/operations/sr-route/staff-location/${staffId}`).then(r => setStaffPt(r.data))
        .catch(e => toast.error(formatApiError(e)));
    }
  }, [mode, staffId]);

  const start = useMemo(() => {
    if (mode === "depot") { const d = depots.find(x => x.id === depotId); return d ? { lat: d.lat, lng: d.lng, label: d.name } : null; }
    if (mode === "staff") return staffPt ? { lat: staffPt.lat, lng: staffPt.lng, label: "Staff live location" } : null;
    return pickPt ? { ...pickPt, label: "Picked point" } : null;
  }, [mode, depots, depotId, staffPt, pickPt]);
  useEffect(() => { setPlan(null); }, [selected, start, startTime]);

  const toggle = (id) => setSelected(s => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const setAll = (rows, on) => setSelected(s => { const n = new Set(s); rows.forEach(r => (on ? n.add(r.id) : n.delete(r.id))); return n; });
  const needsReason = plan ? plan.stops.some(s => SCHEDULED.has(s.status)) : false;

  const optimize = async () => {
    if (!start) return toast.error("Set a start point first");
    if (!selected.size) return toast.error("Select at least one request");
    if (selected.size > 60) return toast.error("Select up to 60 requests per route");
    setBusy(true);
    try {
      const r = await api.post("/operations/sr-route/optimize", { start, sr_ids: [...selected], start_time: startTime });
      setPlan(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  const schedule = async () => {
    if (!staffId) return toast.error("Choose the field staff");
    setBusy(true);
    try {
      const r = await api.post("/operations/sr-route/schedule", {
        sr_ids: plan.stops.map(s => s.id), etas: plan.stops.map(s => s.eta), date, staff_id: staffId, start,
        distance_km: plan.distance_km, duration_min: plan.duration_min, reason: reason.trim() || null,
      });
      if (r.data.failed.length) toast.warning(`${r.data.ok_count} done · ${r.data.failed.length} failed: ${r.data.failed.map(f => `${f.request_no || f.id}: ${f.error}`).join("; ")}`);
      else toast.success(`${r.data.ok_count} requests scheduled for ${dmy(date)}`);
      setPlan(null); setSelected(new Set()); setReason("");
      loadReqs(); onDone?.();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  const saveDepot = async (name) => {
    try { const r = await api.post("/operations/route-depots", { name, ...pickPt }); await loadDepots(); setMode("depot"); setDepotId(r.data.id); toast.success("Location saved"); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const deleteDepot = async (id) => {
    if (!window.confirm("Remove this saved location?")) return;
    try { await api.delete(`/operations/route-depots/${id}`); setDepotId(""); loadDepots(); } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <div className="fixed inset-0 z-[80] bg-black/40 flex items-stretch justify-center p-3" data-testid="sr-route-planner">
      <div className="bg-white rounded-lg w-full max-w-[1500px] flex flex-col overflow-hidden shadow-2xl">
        <header className="flex items-center justify-between px-4 py-3 border-b border-[#E5E2D9]">
          <div className="flex items-center gap-2 font-heading text-base text-[#1A1A1A]"><MapTrifold size={18} color="#7A2E18"/>Map &amp; route · Service requests</div>
          <button onClick={onClose} data-testid="srp-close" className="h-8 w-8 rounded-md hover:bg-[#F7F6F2] inline-flex items-center justify-center"><X size={16}/></button>
        </header>
        <PlannerFilterBar rows={reqs} staff={staff} f={pf} setF={setPf}/>
        <div className="px-4 py-2 border-b border-[#E5E2D9] flex flex-wrap items-center gap-3 text-xs bg-[#FAFAF7]" data-testid="srp-shared-bar">
          {sharedFilters && (
            <label className="inline-flex items-center gap-1.5 font-medium text-[#0B2B66]">
              <input type="checkbox" checked={useShared} onChange={(e) => setUseShared(e.target.checked)} className="accent-[#E11D2A]" data-testid="srp-use-list-filters"/>
              Use the same filters as the SR list
            </label>
          )}
          <span className="text-[#5C5A55]">{shownReqs.length} on map</span>
          <div className="ml-auto inline-flex rounded-md border border-[#D6D3CB] overflow-hidden" data-testid="srp-tiles">
            {[["leaflet", "Leaflet map"], ["road", "Google map"], ["hybrid", "Google satellite"]].map(([k, l]) => (
              <button key={k} onClick={() => setTiles(k)} data-testid={`srp-tiles-${k}`}
                      className={`h-8 px-3 font-semibold ${tiles === k ? "bg-[#0B2B66] text-white" : "bg-white text-[#4B4A46] hover:bg-[#F4F3EF]"}`}>{l}</button>
            ))}
          </div>
        </div>
        <div className="flex-1 min-h-0 grid lg:grid-cols-[360px_1fr]">
          <aside className="p-3 space-y-3 overflow-y-auto border-r border-[#E5E2D9]">
            <div className="grid grid-cols-2 gap-2 text-[10px] uppercase tracking-[0.16em] text-[#8A8780]">
              <label>From<input type="date" value={range.from} onChange={e => setRange(r => ({ ...r, from: e.target.value }))} className={inputCls} data-testid="srp-from"/></label>
              <label>To<input type="date" value={range.to} onChange={e => setRange(r => ({ ...r, to: e.target.value }))} className={inputCls} data-testid="srp-to"/></label>
            </div>
            <RadiusPicker rows={shownReqs} radius={radius} setRadius={setRadius}
                          onApply={(hits, c) => { setCircle(c); setSelected(new Set(hits.map(h => h.id))); }}/>
            <RequestPicker reqs={shownReqs} selected={selected} onToggle={toggle} onAll={setAll} filter={filter} setFilter={setFilter}/>
            <div className="text-[11px] font-semibold text-[#1A1A1A]" data-testid="srp-selected-count">{selected.size} selected</div>
            <div className="grid grid-cols-2 gap-2 text-[10px] uppercase tracking-[0.16em] text-[#8A8780]">
              <label className="col-span-2">Field staff
                <select value={staffId} onChange={e => setStaffId(e.target.value)} className={inputCls} data-testid="srp-staff">
                  <option value="">Choose staff</option>
                  {staff.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select></label>
              <label>Date<input type="date" value={date} onChange={e => setDate(e.target.value)} className={inputCls} data-testid="srp-date"/></label>
              <label>Start time<input type="time" value={startTime} onChange={e => setStartTime(e.target.value || "08:00")} className={inputCls} data-testid="srp-start-time"/></label>
            </div>
            <StartPicker mode={mode} setMode={setMode} depots={depots} depotId={depotId} setDepotId={setDepotId}
                         staffId={staffId} pickPt={pickPt} onSaveDepot={saveDepot} onDeleteDepot={deleteDepot}/>
            <button onClick={optimize} disabled={busy} data-testid="srp-optimize"
                    className="w-full h-10 rounded-md bg-[#7A2E18] text-white text-sm font-semibold inline-flex items-center justify-center gap-2 disabled:opacity-50">
              <Path size={16}/>{busy && !plan ? "Optimizing…" : "Optimize route"}</button>
            {plan && <PlanResult plan={plan} needsReason={needsReason} reason={reason} setReason={setReason} busy={busy} onSchedule={schedule}/>}
          </aside>
          <div className="flex flex-col min-h-0">
            <div className="p-3 flex-1 min-h-[420px]" data-testid="srp-map">
              <PlannerMap tiles={tiles} reqs={shownReqs} selected={selected} start={start} plan={plan} picking={mode === "pick"}
                          onPick={setPickPt} onToggle={toggle} circle={circle}/>
            </div>
            <BulkActionBar ids={bulkIds} etas={bulkEtas} staff={staff}
                           onDone={() => { setPlan(null); setSelected(new Set()); loadReqs(); onDone?.(); }}/>
          </div>
        </div>
      </div>
    </div>
  );
}
