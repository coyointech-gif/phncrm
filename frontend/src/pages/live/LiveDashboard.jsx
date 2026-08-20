import React, { useEffect, useMemo, useRef, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Pulse, CheckCircle, Clock, XCircle, Users, Bell, MapPin, ArrowsClockwise,
  NavigationArrow,
} from "@phosphor-icons/react";
import { MapContainer, TileLayer, CircleMarker, Popup, useMap } from "react-leaflet";
import L from "leaflet";

delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});

const SEV_STYLE = {
  high: "bg-[#F4C7B9] text-[#7A2E18]",
  medium: "bg-[#F9E4B7] text-[#7A5A11]",
  low: "bg-[#E5E2D9] text-[#5C5A55]",
};

const GMAPS_KEY = process.env.REACT_APP_GOOGLE_MAPS_API_KEY;
// Motion threshold — a ping within 30 s AND >15 m displacement is
// treated as "moving" and gets a pulsing marker.
const MOTION_WINDOW_MS = 30_000;
const MOTION_MIN_M = 15;

function distanceMeters(a, b) {
  const R = 6371000;
  const dLat = ((b.lat - a.lat) * Math.PI) / 180;
  const dLng = ((b.lng - a.lng) * Math.PI) / 180;
  const la1 = (a.lat * Math.PI) / 180;
  const la2 = (b.lat * Math.PI) / 180;
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(la1) * Math.cos(la2) * Math.sin(dLng / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
}

// ---- Google Maps JS loader (used only when provider === 'google') ----
let _mapsPromise = null;
function loadGoogleMaps() {
  if (_mapsPromise) return _mapsPromise;
  _mapsPromise = new Promise((resolve, reject) => {
    if (typeof window === "undefined") return reject("no window");
    if (window.google?.maps) return resolve(window.google.maps);
    if (!GMAPS_KEY) return reject("REACT_APP_GOOGLE_MAPS_API_KEY missing");
    const s = document.createElement("script");
    s.src = `https://maps.googleapis.com/maps/api/js?key=${GMAPS_KEY}`;
    s.async = true; s.defer = true;
    s.onload = () => resolve(window.google.maps);
    s.onerror = () => reject("Google Maps failed to load");
    document.head.appendChild(s);
  });
  return _mapsPromise;
}

export default function LiveDashboard() {
  const [kpi, setKpi] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [locations, setLocations] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [tick, setTick] = useState(0);
  // Iter 172 — layer toggles & map provider
  const [showStaff, setShowStaff] = useState(true);
  const [showCustomers, setShowCustomers] = useState(false);
  const [provider, setProvider] = useState("leaflet"); // "leaflet" | "google"
  // Track previous positions to detect motion since last poll.
  const prevPositionsRef = useRef(new Map()); // staff_id -> {lat,lng,ts}

  const load = async () => {
    try {
      const [k, a, l] = await Promise.all([
        api.get("/live/kpis"),
        api.get("/alerts?status=open"),
        api.get("/live/staff-locations"),
      ]);
      setKpi(k.data); setAlerts(a.data);
      // Enrich each staff row with motion state relative to the last poll.
      const now = Date.now();
      const enriched = (l.data || []).map(row => {
        const prev = prevPositionsRef.current.get(row.staff_id);
        const cur = { lat: row.latitude, lng: row.longitude,
                       ts: row.updated_at ? Date.parse(row.updated_at) : now };
        let moving = false;
        if (prev && prev.ts !== cur.ts) {
          const d = distanceMeters(prev, cur);
          const ageMs = now - cur.ts;
          moving = d >= MOTION_MIN_M && ageMs <= MOTION_WINDOW_MS;
        }
        const stale = cur.ts && (now - cur.ts) > 5 * 60_000; // >5 min old ping
        return { ...row, moving, stale };
      });
      // Store this snapshot as the new baseline.
      const next = new Map();
      (l.data || []).forEach(r => next.set(r.staff_id, {
        lat: r.latitude, lng: r.longitude,
        ts: r.updated_at ? Date.parse(r.updated_at) : Date.now(),
      }));
      prevPositionsRef.current = next;
      setLocations(enriched);
    } catch (e) { console.error(e); }
  };
  const loadCustomers = async () => {
    try {
      const r = await api.get("/live/customer-locations");
      setCustomers(r.data || []);
    } catch (e) { console.error(e); }
  };
  useEffect(() => {
    load();
    const id = setInterval(() => { setTick(t => t + 1); load(); }, 15000);
    return () => clearInterval(id);
  }, []);
  // Iter 172 fix — keep customer layer fresh with each poll AND when the
  // layer is first turned on. Also re-runs when the user hits Refresh
  // (tick change).
  useEffect(() => {
    if (!showCustomers) return;
    loadCustomers();
  }, [showCustomers, tick]);

  const ack = async (id, status) => {
    try { await api.post(`/alerts/${id}/ack`, { status });
      toast.success("Alert " + status); load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const mapCenter = locations.length > 0
    ? [locations[0].latitude, locations[0].longitude]
    : [9.9312, 76.2673]; // Kochi

  const staffCount = locations.length;
  const movingCount = locations.filter(l => l.moving).length;

  return (
    <AppShell title="Live Operations" subtitle="Module 6"
      actions={
        <div className="flex items-center gap-2 text-xs text-[#5C5A55]">
          <span className="w-2 h-2 rounded-full bg-[#2D5A27] animate-pulse"/>
          Live · auto-refresh 15s · tick #{tick}
          <button onClick={() => { setTick(t => t + 1); load(); }} data-testid="live-refresh"
                  className="h-9 px-3 border border-[#E5E2D9] rounded-md inline-flex items-center gap-1.5 ml-2">
            <ArrowsClockwise size={12}/>Refresh
          </button>
        </div>
      }
    >
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4" data-testid="live-kpis">
        <Kpi label="Tasks today" value={kpi?.total_tasks} icon={Pulse}/>
        <Kpi label="Completed" value={kpi?.completed} accent icon={CheckCircle}/>
        <Kpi label="Completion %" value={kpi ? `${kpi.completion_pct}%` : "—"} icon={Pulse}/>
        <Kpi label="Missed" value={kpi?.missed} danger icon={XCircle}/>
        <Kpi label="On duty staff" value={kpi?.on_duty} icon={Users}/>
        <Kpi label="Active staff" value={kpi?.active_staff} icon={Users}/>
        <Kpi label="Open alerts" value={kpi?.alerts_open} danger icon={Bell}/>
        <Kpi label="In progress" value={kpi?.in_progress} icon={Clock}/>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mt-6">
        <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md overflow-hidden">
          {/* Iter 172 — layer & provider toolbar */}
          <div className="px-6 py-3 border-b border-[#E5E2D9] flex flex-wrap items-center gap-2"
               data-testid="live-map-toolbar">
            <MapPin size={16} color="#2D5A27" weight="fill"/>
            <div className="font-heading">Staff live map</div>
            <span className="ml-2 text-[11px] text-[#5C5A55]">
              {staffCount} staff · {movingCount} moving
            </span>
            <div className="flex-1"/>
            <button onClick={() => setShowStaff(v => !v)}
                    data-testid="live-toggle-staff"
                    className={`h-8 px-3 rounded-full text-[11px] font-medium border ${
                      showStaff ? "bg-[#1F3A57] text-white border-[#1F3A57]" : "bg-white text-[#5C5A55] border-[#E5E2D9]"
                    }`}>Staff</button>
            <button onClick={() => setShowCustomers(v => !v)}
                    data-testid="live-toggle-customers"
                    className={`h-8 px-3 rounded-full text-[11px] font-medium border ${
                      showCustomers ? "bg-[#3A7033] text-white border-[#3A7033]" : "bg-white text-[#5C5A55] border-[#E5E2D9]"
                    }`}>Customers {showCustomers && `(${customers.length})`}</button>
            <div className="inline-flex rounded-full border border-[#E5E2D9] overflow-hidden ml-1">
              <button onClick={() => setProvider("leaflet")}
                      data-testid="live-provider-leaflet"
                      className={`h-8 px-3 text-[11px] font-medium ${
                        provider === "leaflet" ? "bg-[#2D5A27] text-white" : "bg-white text-[#5C5A55]"
                      }`}>Leaflet · Free</button>
              <button onClick={() => setProvider("google")}
                      data-testid="live-provider-google"
                      disabled={!GMAPS_KEY}
                      title={!GMAPS_KEY ? "REACT_APP_GOOGLE_MAPS_API_KEY missing" : ""}
                      className={`h-8 px-3 text-[11px] font-medium disabled:opacity-40 ${
                        provider === "google" ? "bg-[#2D5A27] text-white" : "bg-white text-[#5C5A55]"
                      }`}>Google</button>
            </div>
          </div>
          <div className="h-[440px]" data-testid="live-map">
            {provider === "leaflet"
              ? <LeafletMap center={mapCenter} showStaff={showStaff}
                             showCustomers={showCustomers}
                             locations={locations} customers={customers}/>
              : <GoogleMap center={mapCenter} showStaff={showStaff}
                             showCustomers={showCustomers}
                             locations={locations} customers={customers}/>}
          </div>
          {locations.length === 0 && (
            <div className="px-6 py-3 text-xs text-[#8A8780] bg-[#F7F6F2] border-t border-[#E5E2D9]">
              No live pings yet. Field staff on duty ping every ~30 s from the mobile app.
            </div>
          )}
        </div>

        <div className="bg-white border border-[#E5E2D9] rounded-md">
          <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-2">
            <Bell size={16} color="#C25D38" weight="fill"/>
            <div className="font-heading">Alerts</div>
          </div>
          <div className="divide-y divide-[#E5E2D9] max-h-[440px] overflow-y-auto" data-testid="alerts-list">
            {alerts.length === 0 && <div className="px-6 py-10 text-center text-sm text-[#8A8780]">All clear.</div>}
            {alerts.map(a => (
              <div key={a.id} className="px-6 py-3" data-testid={`alert-${a.id}`}>
                <div className="flex items-center justify-between gap-3">
                  <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${SEV_STYLE[a.severity] || SEV_STYLE.low}`}>{a.severity}</span>
                  <span className="text-[10px] text-[#8A8780] font-mono">{new Date(a.created_at).toLocaleTimeString()}</span>
                </div>
                <div className="text-sm mt-1.5 text-[#1A1A1A]">{a.message}</div>
                <div className="text-[11px] text-[#8A8780] mt-0.5 font-mono">{a.type}</div>
                <div className="flex gap-3 mt-2 text-xs">
                  <button onClick={() => ack(a.id, "acknowledged")} className="text-[#2D5A27]">Acknowledge</button>
                  <button onClick={() => ack(a.id, "closed")} className="text-[#C25D38]">Close</button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </AppShell>
  );
}

// ------------- Leaflet variant -------------
function FitAll({ points }) {
  const map = useMap();
  useEffect(() => {
    // Iter 172 · defensive — filter (0,0) & invalid coords client-side
    // in case the backend regresses. Cap max zoom so a small cluster
    // doesn't drop into street level.
    const clean = points.filter(p =>
      Number.isFinite(p.lat) && Number.isFinite(p.lng)
        && (Math.abs(p.lat) > 0.001 || Math.abs(p.lng) > 0.001));
    if (!clean.length) return;
    const b = L.latLngBounds(clean.map(p => [p.lat, p.lng]));
    map.fitBounds(b, { padding: [40, 40], maxZoom: 14 });
  }, [points, map]);
  return null;
}

function LeafletMap({ center, showStaff, showCustomers, locations, customers }) {
  const points = useMemo(() => {
    const arr = [];
    // Iter 173 · exclude stale staff (updated_at > 5 min) from the
    // auto-fit bounds so a handful of pings from last month don't drag
    // the viewport out to Bengaluru or wider. Still render them on the
    // map (grey) so ops can see they exist.
    if (showStaff) locations.forEach(l => {
      if (!l.stale) arr.push({ lat: l.latitude, lng: l.longitude });
    });
    if (showCustomers) customers.forEach(c => arr.push({ lat: c.latitude, lng: c.longitude }));
    return arr;
  }, [showStaff, showCustomers, locations, customers]);

  return (
    <MapContainer center={center} zoom={11} style={{ height: "100%", width: "100%" }}>
      <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution='&copy; OSM'/>
      <FitAll points={points}/>
      {showStaff && locations.map(loc => (
        <CircleMarker key={`s${loc.staff_id}-${loc.moving ? "m" : loc.stale ? "x" : "s"}`}
                      center={[loc.latitude, loc.longitude]}
                      radius={loc.moving ? 12 : 8}
                      pathOptions={{
                        color: loc.moving ? "#2D5A27" : loc.stale ? "#8A8780" : "#1F3A57",
                        fillColor: loc.moving ? "#2D5A27" : loc.stale ? "#B8B4A9" : "#1F3A57",
                        fillOpacity: loc.moving ? 0.9 : 0.75,
                        weight: 2,
                        className: loc.moving ? "live-staff-pulse" : "",
                      }}>
          <Popup>
            <div className="font-medium">{loc.staff_name}</div>
            <div className="text-xs text-[#5C5A55]">
              {loc.role} · {loc.activity}
              {loc.moving && <span className="ml-1 text-[#2D5A27] font-semibold">· moving</span>}
              {loc.stale && <span className="ml-1 text-[#8A8780]">· stale</span>}
            </div>
            <div className="text-xs font-mono text-[#8A8780] mt-1">
              {loc.latitude.toFixed(5)}, {loc.longitude.toFixed(5)}
            </div>
            <a href={`https://www.google.com/maps/dir/?api=1&destination=${loc.latitude},${loc.longitude}`}
               target="_blank" rel="noreferrer"
               className="text-[11px] text-[#1F3A57] underline mt-1 inline-flex items-center gap-1">
              <NavigationArrow size={10} weight="fill"/>Navigate
            </a>
          </Popup>
        </CircleMarker>
      ))}
      {showCustomers && customers.map(c => (
        <CircleMarker key={"c" + c.id}
                      center={[c.latitude, c.longitude]}
                      radius={5}
                      pathOptions={{
                        color: c.priority_tier === "VVIP" ? "#7A2E18"
                              : c.priority_tier === "VIP"  ? "#D4A017"
                              :                              "#3A7033",
                        fillColor: c.priority_tier === "VVIP" ? "#7A2E18"
                                  : c.priority_tier === "VIP"  ? "#D4A017"
                                  :                              "#3A7033",
                        fillOpacity: 0.7, weight: 1,
                      }}>
          <Popup>
            <div className="font-medium">{c.name}</div>
            <div className="text-[10px] text-[#5C5A55]">
              {c.customer_code} {c.priority_tier && `· ${c.priority_tier}`}
            </div>
            <div className="text-[10px] text-[#8A8780]">
              Field staff: {c.responsible_field_staff_name || "—"}
            </div>
            <a href={`https://www.google.com/maps/dir/?api=1&destination=${c.latitude},${c.longitude}`}
               target="_blank" rel="noreferrer"
               className="text-[11px] text-[#1F3A57] underline mt-1 inline-flex items-center gap-1">
              <NavigationArrow size={10} weight="fill"/>Navigate
            </a>
          </Popup>
        </CircleMarker>
      ))}
    </MapContainer>
  );
}

// ------------- Google Maps variant -------------
function GoogleMap({ center, showStaff, showCustomers, locations, customers }) {
  const divRef = useRef(null);
  const mapRef = useRef(null);
  const markersRef = useRef([]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let cancelled = false;
    loadGoogleMaps().then(() => { if (!cancelled) setReady(true); })
      .catch(err => toast.error(String(err)));
    return () => { cancelled = true; };
  }, []);
  useEffect(() => {
    if (!ready || !divRef.current || mapRef.current) return;
    mapRef.current = new window.google.maps.Map(divRef.current, {
      center: { lat: center[0], lng: center[1] }, zoom: 11,
      mapTypeControl: false, streetViewControl: false, gestureHandling: "greedy",
    });
  }, [ready, center]);
  useEffect(() => {
    if (!ready || !mapRef.current || !window.google?.maps) return;
    const G = window.google.maps;
    markersRef.current.forEach(m => m.setMap(null));
    markersRef.current = [];
    const bounds = new G.LatLngBounds();
    if (showStaff) {
      locations.forEach(loc => {
        const marker = new G.Marker({
          position: { lat: loc.latitude, lng: loc.longitude },
          map: mapRef.current,
          title: `${loc.staff_name} · ${loc.activity || ""}`,
          icon: {
            path: G.SymbolPath.CIRCLE,
            scale: loc.moving ? 11 : 7,
            fillColor: loc.moving ? "#2D5A27" : loc.stale ? "#B8B4A9" : "#1F3A57",
            fillOpacity: 0.9,
            strokeColor: "#FFFFFF", strokeWeight: 2,
          },
          zIndex: loc.moving ? 900 : 800,
        });
        const info = new G.InfoWindow({
          content: `<div style="font-family:sans-serif;font-size:12px;padding:4px 6px;">
            <div style="font-weight:600;">${loc.staff_name}</div>
            <div style="color:#5C5A55;">${loc.role || ""} · ${loc.activity || ""}${loc.moving ? " · moving" : loc.stale ? " · stale" : ""}</div>
            <div style="color:#8A8780;font-family:monospace;font-size:10px;">${loc.latitude.toFixed(5)}, ${loc.longitude.toFixed(5)}</div>
            <a href="https://www.google.com/maps/dir/?api=1&destination=${loc.latitude},${loc.longitude}" target="_blank" style="color:#1F3A57;font-size:11px;">Navigate ↗</a>
          </div>`,
        });
        marker.addListener("click", () => info.open(mapRef.current, marker));
        markersRef.current.push(marker);
        bounds.extend(marker.getPosition());
      });
    }
    if (showCustomers) {
      customers.forEach(c => {
        const color = c.priority_tier === "VVIP" ? "#7A2E18"
                     : c.priority_tier === "VIP"  ? "#D4A017"
                     :                              "#3A7033";
        const marker = new G.Marker({
          position: { lat: c.latitude, lng: c.longitude },
          map: mapRef.current,
          icon: {
            path: G.SymbolPath.CIRCLE, scale: 5,
            fillColor: color, fillOpacity: 0.8,
            strokeColor: "#FFFFFF", strokeWeight: 1,
          },
          zIndex: 600,
        });
        const info = new G.InfoWindow({
          content: `<div style="font-family:sans-serif;font-size:12px;padding:4px 6px;">
            <div style="font-weight:600;">${c.name}</div>
            <div style="color:#5C5A55;font-size:10px;">${c.customer_code || ""} ${c.priority_tier ? "· " + c.priority_tier : ""}</div>
            <div style="color:#8A8780;font-size:10px;">Field staff: ${c.responsible_field_staff_name || "—"}</div>
            <a href="https://www.google.com/maps/dir/?api=1&destination=${c.latitude},${c.longitude}" target="_blank" style="color:#1F3A57;font-size:11px;">Navigate ↗</a>
          </div>`,
        });
        marker.addListener("click", () => info.open(mapRef.current, marker));
        markersRef.current.push(marker);
        bounds.extend(marker.getPosition());
      });
    }
    if (!bounds.isEmpty()) mapRef.current.fitBounds(bounds, 60);
  }, [ready, showStaff, showCustomers, locations, customers]);
  return <div ref={divRef} className="w-full h-full"/>;
}

const Kpi = ({ label, value, icon: Icon, accent, danger }) => (
  <div className="stat-card">
    <div className="flex items-start justify-between">
      <div className={`w-9 h-9 rounded-md flex items-center justify-center ${danger ? "bg-[#C25D38]/10" : accent ? "bg-[#2D5A27]/12" : "bg-[#F7F6F2]"}`}>
        <Icon size={18} color={danger ? "#C25D38" : "#2D5A27"} weight="duotone"/>
      </div>
    </div>
    <div className="mt-6">
      <div className="font-heading text-3xl">{value ?? "—"}</div>
      <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mt-1">{label}</div>
    </div>
  </div>
);
