import React, { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  ArrowLeft, MagnifyingGlass, Path, MapPin, ListNumbers, Truck, Warning,
} from "@phosphor-icons/react";

const FREQ = ["", "weekly", "bi-weekly", "monthly", "on_demand"];
const VT = ["any", "2_wheeler", "3_wheeler", "4_wheeler", "6_wheeler_truck"];

export default function RouteCreate() {
  // step 1 — filters
  const [lsgds, setLsgds] = useState([]);
  const [zones, setZones] = useState([]);
  const [wards, setWards] = useState([]);
  const [filters, setFilters] = useState({
    lsgd_id: "", zone_ids: [], ward_ids: [],
    service_frequency: "", vehicle_access: "any", limit: 25,
  });
  const [customers, setCustomers] = useState([]);
  const [picked, setPicked] = useState(new Set());
  const [loading, setLoading] = useState(false);

  // step 2 — route config
  const [start, setStart] = useState({ lat: "", lng: "", label: "" });
  const [end, setEnd] = useState({ lat: "", lng: "", label: "" });
  const [useCustomEnd, setUseCustomEnd] = useState(false);
  const [engine, setEngine] = useState("haversine");
  const [scheduledDate, setScheduledDate] = useState(
    new Date(Date.now() + 86400000).toISOString().slice(0, 10)
  );
  const [name, setName] = useState("");
  const [preview, setPreview] = useState(null);
  const [creating, setCreating] = useState(false);
  const nav = useNavigate();

  // Load LSGDs once
  useEffect(() => {
    api.get("/locations?type=lsgd").then(r => setLsgds(r.data || []))
      .catch(() => {});
    api.get("/zones").then(r => setZones(r.data || [])).catch(() => {});
    api.get("/locations?type=ward").then(r => setWards(r.data || [])).catch(() => {});
  }, []);

  const wardsForLsgd = useMemo(() =>
    wards.filter(w => w.parent_id === filters.lsgd_id), [wards, filters.lsgd_id]);

  const runFilter = async () => {
    if (!filters.lsgd_id) { toast.error("Pick an LSGD"); return; }
    setLoading(true);
    try {
      const r = await api.post("/routes/filter-customers", filters);
      setCustomers(r.data.customers);
      setPicked(new Set(r.data.customers.filter(c => c.has_gps).map(c => c.id)));
    } catch (e) { toast.error(formatApiError(e)); }
    setLoading(false);
  };

  const togglePick = (id) => {
    const n = new Set(picked);
    n.has(id) ? n.delete(id) : n.add(id);
    setPicked(n);
  };

  const useMyLocation = () => {
    if (!navigator.geolocation) { toast.error("Geolocation not supported"); return; }
    navigator.geolocation.getCurrentPosition(
      pos => setStart({ lat: pos.coords.latitude, lng: pos.coords.longitude, label: "My location" }),
      () => toast.error("Could not get location"),
    );
  };

  const runPreview = async () => {
    if (picked.size === 0) { toast.error("Pick at least one customer"); return; }
    if (!start.lat || !start.lng) { toast.error("Set start point"); return; }
    setLoading(true);
    try {
      const body = {
        start: { lat: Number(start.lat), lng: Number(start.lng), label: start.label },
        end: useCustomEnd && end.lat && end.lng
          ? { lat: Number(end.lat), lng: Number(end.lng), label: end.label } : null,
        customer_ids: Array.from(picked),
        engine,
      };
      const r = await api.post("/routes/optimize", body);
      setPreview(r.data);
    } catch (e) { toast.error(formatApiError(e)); setPreview(null); }
    setLoading(false);
  };

  const createJob = async () => {
    if (!preview) { toast.error("Preview the route first"); return; }
    setCreating(true);
    try {
      const body = {
        name: name || null,
        scheduled_date: scheduledDate,
        filters,
        start: { lat: Number(start.lat), lng: Number(start.lng), label: start.label },
        end: useCustomEnd && end.lat && end.lng
          ? { lat: Number(end.lat), lng: Number(end.lng), label: end.label } : null,
        engine,
        customer_ids: Array.from(picked),
      };
      const r = await api.post("/routes/jobs", body);
      toast.success(`Route ${r.data.job_no} created`);
      nav(`/operations/routes/${r.data.id}`);
    } catch (e) { toast.error(formatApiError(e)); }
    setCreating(false);
  };

  return (
    <AppShell title="Create Route Plan" subtitle="Filter → optimize → save"
      actions={
        <button onClick={() => nav("/operations/routes")} className="h-10 px-3 inline-flex items-center gap-2 border border-[#E5E2D9] rounded-md text-sm">
          <ArrowLeft size={14}/>Back
        </button>
      }>
      <div className="grid grid-cols-12 gap-5">
        {/* Step 1 — Filters */}
        <div className="col-span-12 lg:col-span-4 bg-white border border-[#E5E2D9] rounded-md p-5 self-start" data-testid="route-step-filters">
          <div className="text-[10px] uppercase tracking-[0.2em] text-[#2D5A27] mb-3">Step 1 · Filters</div>

          <L>LSGD *</L>
          <select value={filters.lsgd_id} onChange={e => setFilters(f => ({ ...f, lsgd_id: e.target.value, zone_ids: [], ward_ids: [] }))}
                  data-testid="route-lsgd" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm mb-3">
            <option value="">— select LSGD —</option>
            {lsgds.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>

          <L>Health Zones</L>
          <MultiSelect options={zones} value={filters.zone_ids}
                        onChange={(v) => setFilters(f => ({ ...f, zone_ids: v }))}
                        testid="route-zones"/>

          <L className="mt-3">Wards</L>
          <MultiSelect options={wardsForLsgd} value={filters.ward_ids}
                        onChange={(v) => setFilters(f => ({ ...f, ward_ids: v }))}
                        testid="route-wards" labelKey="name"/>

          <L className="mt-3">Service Frequency</L>
          <select value={filters.service_frequency} onChange={e => setFilters(f => ({ ...f, service_frequency: e.target.value }))}
                  className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm mb-3">
            {FREQ.map(f => <option key={f} value={f}>{f || "— any —"}</option>)}
          </select>

          <L>Vehicle Access</L>
          <select value={filters.vehicle_access} onChange={e => setFilters(f => ({ ...f, vehicle_access: e.target.value }))}
                  className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm mb-3">
            {VT.map(v => <option key={v} value={v}>{v.replaceAll("_", " ")}</option>)}
          </select>

          <L>Customer Limit</L>
          <input type="number" min={1} max={200} value={filters.limit}
                 onChange={e => setFilters(f => ({ ...f, limit: Number(e.target.value) || 25 }))}
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm mb-4"/>

          <button onClick={runFilter} disabled={loading || !filters.lsgd_id}
                  data-testid="route-run-filter"
                  className="w-full h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <MagnifyingGlass size={14}/>Find Customers
          </button>
        </div>

        {/* Step 2 — Customers + Route config */}
        <div className="col-span-12 lg:col-span-8 space-y-5">
          {customers.length > 0 && (
            <div className="bg-white border border-[#E5E2D9] rounded-md p-5" data-testid="route-step-customers">
              <div className="flex items-center justify-between mb-3">
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#2D5A27]">Step 2 · Select Customers</div>
                <div className="text-xs text-[#5C5A55]">{picked.size} of {customers.length} selected</div>
              </div>
              <div className="max-h-80 overflow-y-auto divide-y divide-[#F0ECE3]">
                {customers.map(c => (
                  <label key={c.id} className={`flex items-start gap-3 py-2 px-1 cursor-pointer ${!c.has_gps ? "opacity-50" : ""}`}>
                    <input type="checkbox" checked={picked.has(c.id)} disabled={!c.has_gps}
                           onChange={() => togglePick(c.id)} data-testid={`route-pick-${c.id}`}
                           className="mt-1"/>
                    <div className="flex-1 text-sm">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[10px] text-[#8A8780]">{c.customer_code}</span>
                        <span className="font-medium">{c.name}</span>
                        {!c.has_gps && <span className="text-[10px] text-[#C25D38] inline-flex items-center gap-1"><Warning size={10}/>no GPS</span>}
                      </div>
                      <div className="text-xs text-[#5C5A55] mt-0.5">{c.address || "—"} · {c.phone}</div>
                    </div>
                  </label>
                ))}
              </div>
            </div>
          )}

          {customers.length > 0 && (
            <div className="bg-white border border-[#E5E2D9] rounded-md p-5" data-testid="route-step-config">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#2D5A27] mb-3">Step 3 · Route Configuration</div>
              <div className="grid grid-cols-2 gap-4">
                <div className="col-span-2">
                  <L>Start Point (lat, lng) *</L>
                  <div className="flex gap-2">
                    <input value={start.lat} onChange={e => setStart(s => ({ ...s, lat: e.target.value }))}
                           placeholder="Lat (e.g., 9.93)" data-testid="route-start-lat"
                           className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                    <input value={start.lng} onChange={e => setStart(s => ({ ...s, lng: e.target.value }))}
                           placeholder="Lng (e.g., 76.26)" data-testid="route-start-lng"
                           className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                    <button onClick={useMyLocation} title="Use my location"
                            className="h-10 px-3 border border-[#E5E2D9] rounded-md text-sm inline-flex items-center gap-1">
                      <MapPin size={12}/>GPS
                    </button>
                  </div>
                  <input value={start.label} onChange={e => setStart(s => ({ ...s, label: e.target.value }))}
                         placeholder="Label (e.g., Kazhakkottam Drop Point)"
                         className="w-full h-9 px-3 border border-[#E5E2D9] rounded-md text-xs mt-2"/>
                </div>

                <div className="col-span-2">
                  <label className="inline-flex items-center gap-2 text-xs text-[#5C5A55] mb-2 cursor-pointer">
                    <input type="checkbox" checked={useCustomEnd} onChange={e => setUseCustomEnd(e.target.checked)}
                           data-testid="route-end-toggle"/>
                    End point different from start?
                  </label>
                  {useCustomEnd && (
                    <div className="flex gap-2">
                      <input value={end.lat} onChange={e => setEnd(s => ({ ...s, lat: e.target.value }))}
                             placeholder="End Lat" className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                      <input value={end.lng} onChange={e => setEnd(s => ({ ...s, lng: e.target.value }))}
                             placeholder="End Lng" className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                      <input value={end.label} onChange={e => setEnd(s => ({ ...s, label: e.target.value }))}
                             placeholder="Label" className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                    </div>
                  )}
                </div>

                <div>
                  <L>Optimization Engine</L>
                  <select value={engine} onChange={e => setEngine(e.target.value)} data-testid="route-engine"
                          className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
                    <option value="haversine">In-house (Haversine NN)</option>
                    <option value="google">Google Directions API</option>
                  </select>
                </div>

                <div>
                  <L>Scheduled Date *</L>
                  <input type="date" value={scheduledDate} onChange={e => setScheduledDate(e.target.value)}
                         data-testid="route-date"
                         className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                </div>

                <div className="col-span-2">
                  <L>Name (optional)</L>
                  <input value={name} onChange={e => setName(e.target.value)}
                         placeholder="e.g., Mon · Kazhakkottam AM run"
                         className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                </div>
              </div>

              <div className="flex gap-3 mt-5">
                <button onClick={runPreview} disabled={loading || picked.size === 0}
                        data-testid="route-preview-btn"
                        className="h-11 px-4 bg-white border border-[#2D5A27] text-[#2D5A27] hover:bg-[#EFF3EE] rounded-md text-sm font-medium inline-flex items-center gap-2">
                  <Path size={14}/>Preview Optimized Route
                </button>
                <button onClick={createJob} disabled={!preview || creating}
                        data-testid="route-create-btn"
                        className="h-11 px-4 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
                  <Truck size={14}/>{creating ? "Creating…" : "Create Route Job"}
                </button>
              </div>
            </div>
          )}

          {preview && (
            <div className="bg-white border border-[#E5E2D9] rounded-md p-5" data-testid="route-preview">
              <div className="flex items-center justify-between mb-3">
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#2D5A27] inline-flex items-center gap-1.5">
                  <ListNumbers size={12}/>Optimized Sequence · {preview.engine}
                </div>
                <div className="text-xs text-[#5C5A55]">{preview.distance_km} km · ~{preview.duration_min} min · {preview.stop_count} stops</div>
              </div>
              <ol className="space-y-1.5">
                {preview.stops.map(s => (
                  <li key={s.seq} className="flex items-center gap-3 text-sm">
                    <span className="w-6 h-6 rounded-full bg-[#D4E0D1] text-[#2D5A27] text-xs font-bold flex items-center justify-center">{s.seq}</span>
                    <div className="flex-1 min-w-0">
                      <div className="font-medium truncate">{s.customer_name}</div>
                      <div className="text-xs text-[#5C5A55] truncate">{s.customer_code} · {s.address || `${s.lat}, ${s.lng}`}</div>
                    </div>
                    <a href={s.nav_url} target="_blank" rel="noreferrer"
                       className="text-[#2D5A27] text-xs hover:underline">navigate</a>
                  </li>
                ))}
              </ol>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}

const L = ({ children, className = "" }) => (
  <label className={`text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2 ${className}`}>{children}</label>
);

const MultiSelect = ({ options, value, onChange, testid, labelKey = "name" }) => {
  const toggle = (id) => {
    const s = new Set(value);
    s.has(id) ? s.delete(id) : s.add(id);
    onChange(Array.from(s));
  };
  return (
    <div className="border border-[#E5E2D9] rounded-md max-h-32 overflow-y-auto bg-white" data-testid={testid}>
      {options.length === 0 ? (
        <div className="p-2 text-xs text-[#8A8780]">— none —</div>
      ) : options.map(o => (
        <label key={o.id} className="flex items-center gap-2 px-2 py-1 text-xs hover:bg-[#FAF8F2] cursor-pointer">
          <input type="checkbox" checked={value.includes(o.id)} onChange={() => toggle(o.id)}/>
          <span>{o[labelKey] || o.name}</span>
        </label>
      ))}
    </div>
  );
};
