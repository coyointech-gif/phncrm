/**
 * TaskMap — field-staff map view (Iter 122)
 *
 * Renders the staff's current position + every pending / in-progress
 * task on a Google Map. Provides a nearest-neighbour route optimizer
 * and one-tap navigation launch per stop. Google Maps JS API is
 * lazy-loaded via a plain <script> tag so we don't pull in a whole
 * npm dependency for one page.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import {
  MapTrifold, ListBullets, Path, NavigationArrow, MapPin, Truck,
  ArrowsClockwise, CircleNotch,
} from "@phosphor-icons/react";

const GMAPS_KEY = process.env.REACT_APP_GOOGLE_MAPS_API_KEY;

// -------- Google Maps loader --------
// Loads exactly once per page-lifecycle. Multiple TaskMap mounts share
// the same promise so we never inject the script twice.
let _mapsPromise = null;
function loadGoogleMaps() {
  if (_mapsPromise) return _mapsPromise;
  _mapsPromise = new Promise((resolve, reject) => {
    if (typeof window === "undefined") return reject("no window");
    if (window.google?.maps) return resolve(window.google.maps);
    if (!GMAPS_KEY) return reject("REACT_APP_GOOGLE_MAPS_API_KEY missing");
    const s = document.createElement("script");
    s.src = `https://maps.googleapis.com/maps/api/js?key=${GMAPS_KEY}&libraries=geometry`;
    s.async = true;
    s.defer = true;
    s.onload = () => resolve(window.google.maps);
    s.onerror = () => reject("Google Maps failed to load");
    document.head.appendChild(s);
  });
  return _mapsPromise;
}

// -------- Haversine (km) --------
// Used both for the nearest-neighbour optimizer and the per-stop ETA
// preview. Fast enough for 100+ stops without touching the Directions API.
function haversineKm(a, b) {
  const R = 6371;
  const dLat = ((b.lat - a.lat) * Math.PI) / 180;
  const dLng = ((b.lng - a.lng) * Math.PI) / 180;
  const la1 = (a.lat * Math.PI) / 180;
  const la2 = (b.lat * Math.PI) / 180;
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(la1) * Math.cos(la2) * Math.sin(dLng / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
}

// Greedy nearest-neighbour tour starting from `start`. Simple, deterministic,
// good-enough for daily-route lists under ~50 stops — the 15-20% detour vs.
// a full TSP solver is worth the zero-cost + zero-API-call trade-off.
function optimizeRoute(start, stops) {
  const remaining = [...stops];
  const ordered = [];
  let cursor = start;
  while (remaining.length) {
    let bestIdx = 0;
    let bestKm = Infinity;
    for (let i = 0; i < remaining.length; i++) {
      const d = haversineKm(cursor, remaining[i]);
      if (d < bestKm) { bestKm = d; bestIdx = i; }
    }
    const next = remaining.splice(bestIdx, 1)[0];
    ordered.push({ ...next, leg_km: bestKm });
    cursor = next;
  }
  return ordered;
}

export default function TaskMap({ tasks, onOpenTask }) {
  const mapDivRef = useRef(null);
  const mapRef = useRef(null);
  const markersRef = useRef([]);
  const polylineRef = useRef(null);
  const staffMarkerRef = useRef(null);
  const [mapsReady, setMapsReady] = useState(false);
  const [staffPos, setStaffPos] = useState(null);
  const [locating, setLocating] = useState(false);
  const [optimized, setOptimized] = useState(null);

  // Only consider tasks that (a) have GPS on the customer AND (b) are
  // still actionable — completed / missed / cancelled stops don't belong
  // on the active route.
  const eligible = useMemo(() => {
    return (tasks || [])
      .filter(t => ["pending", "in_progress"].includes(t.status))
      .map(t => {
        const c = t.customer || {};
        return c.latitude && c.longitude
          ? {
              id: t.id,
              lat: Number(c.latitude),
              lng: Number(c.longitude),
              name: c.name || "Customer",
              phone: c.phone || "",
              address: c.address || "",
              request_no: t.sr_request_no,
              priority: t.sr_priority || t.priority,
              status: t.status,
              nav_url: t.nav_url,
              task: t,
            }
          : null;
      })
      .filter(Boolean);
  }, [tasks]);

  const displayOrder = optimized || eligible;

  // -------- Load Maps JS + create map --------
  useEffect(() => {
    let cancelled = false;
    loadGoogleMaps()
      .then(() => { if (!cancelled) setMapsReady(true); })
      .catch(err => { if (!cancelled) toast.error(String(err)); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!mapsReady || !mapDivRef.current || mapRef.current) return;
    // Rough Kerala center as fallback until we know the staff's position.
    const center = staffPos || (eligible[0] ? { lat: eligible[0].lat, lng: eligible[0].lng } : { lat: 10.0, lng: 76.3 });
    mapRef.current = new window.google.maps.Map(mapDivRef.current, {
      center, zoom: 13,
      mapTypeControl: false,
      streetViewControl: false,
      fullscreenControl: true,
      gestureHandling: "greedy",
    });
  }, [mapsReady, staffPos, eligible]);

  // -------- Locate the field staff --------
  const locate = useCallback(() => {
    if (!navigator.geolocation) {
      toast.error("Geolocation not supported on this device");
      return;
    }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      pos => {
        setStaffPos({ lat: pos.coords.latitude, lng: pos.coords.longitude });
        setLocating(false);
      },
      err => {
        toast.error(`Location denied: ${err.message}`);
        setLocating(false);
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 30000 },
    );
  }, []);

  useEffect(() => { locate(); }, [locate]);

  // -------- Render markers + polyline whenever inputs change --------
  useEffect(() => {
    if (!mapsReady || !mapRef.current) return;
    const G = window.google.maps;

    // Clear previous markers
    markersRef.current.forEach(m => m.setMap(null));
    markersRef.current = [];
    if (polylineRef.current) {
      polylineRef.current.setMap(null);
      polylineRef.current = null;
    }
    if (staffMarkerRef.current) {
      staffMarkerRef.current.setMap(null);
      staffMarkerRef.current = null;
    }

    // Bounds so all stops + staff fit on load
    const bounds = new G.LatLngBounds();

    // Staff marker
    if (staffPos) {
      staffMarkerRef.current = new G.Marker({
        position: staffPos,
        map: mapRef.current,
        title: "You are here",
        icon: {
          path: G.SymbolPath.CIRCLE,
          scale: 10,
          fillColor: "#1F3A57",
          fillOpacity: 1,
          strokeColor: "#FFFFFF",
          strokeWeight: 3,
        },
        zIndex: 999,
      });
      bounds.extend(staffPos);
    }

    // Stop markers (numbered by display order)
    displayOrder.forEach((s, i) => {
      const priColor = s.priority === "high"   ? "#7A2E18"
                      : s.priority === "medium" ? "#7A5A11"
                      :                          "#2D5A27";
      const marker = new G.Marker({
        position: { lat: s.lat, lng: s.lng },
        map: mapRef.current,
        label: {
          text: String(i + 1),
          color: "#FFFFFF",
          fontSize: "12px",
          fontWeight: "bold",
        },
        icon: {
          path: G.SymbolPath.CIRCLE,
          scale: 14,
          fillColor: priColor,
          fillOpacity: 1,
          strokeColor: "#FFFFFF",
          strokeWeight: 2,
        },
      });
      const info = new G.InfoWindow({
        content: `<div style="font-family:sans-serif;font-size:12px;padding:2px 4px;">
          <strong>${i + 1}. ${s.name}</strong><br/>
          <span style="color:#5C5A55;">${s.address || ""}</span><br/>
          <span style="color:#8A8780;font-size:10px;">${s.phone || ""}</span><br/>
          ${s.request_no ? `<span style="font-family:monospace;font-size:10px;color:#2D5A27;">${s.request_no}</span>` : ""}
        </div>`,
      });
      marker.addListener("click", () => info.open(mapRef.current, marker));
      markersRef.current.push(marker);
      bounds.extend({ lat: s.lat, lng: s.lng });
    });

    // Polyline connecting the stops (only when an order is set)
    if (displayOrder.length > 1 || (staffPos && displayOrder.length > 0)) {
      const pathPts = [];
      if (staffPos) pathPts.push(staffPos);
      displayOrder.forEach(s => pathPts.push({ lat: s.lat, lng: s.lng }));
      polylineRef.current = new G.Polyline({
        path: pathPts,
        map: mapRef.current,
        strokeColor: "#C25D38",
        strokeOpacity: 0.9,
        strokeWeight: 3,
        icons: [{
          icon: { path: G.SymbolPath.FORWARD_CLOSED_ARROW, scale: 3 },
          offset: "50%",
          repeat: "80px",
        }],
      });
    }

    if (!bounds.isEmpty()) {
      mapRef.current.fitBounds(bounds, 60);
    }
  }, [mapsReady, staffPos, displayOrder]);

  // -------- Route optimization action --------
  const runOptimize = () => {
    if (!staffPos) {
      toast.error("Turn on location first — we optimize from where you are.");
      return;
    }
    if (eligible.length === 0) {
      toast.info("No pending stops with GPS to optimize.");
      return;
    }
    const ordered = optimizeRoute(staffPos, eligible);
    setOptimized(ordered);
    const totalKm = ordered.reduce((acc, s) => acc + (s.leg_km || 0), 0);
    toast.success(`Route optimized · ${ordered.length} stops · ~${totalKm.toFixed(1)} km`);
  };

  const clearOptimize = () => setOptimized(null);

  const totalKm = useMemo(
    () => (optimized || []).reduce((a, s) => a + (s.leg_km || 0), 0),
    [optimized],
  );

  // -------- Open Google Maps navigation to next stop --------
  const navigateTo = (stop) => {
    const url = stop.nav_url ||
      `https://www.google.com/maps/dir/?api=1&destination=${stop.lat},${stop.lng}` +
      (staffPos ? `&origin=${staffPos.lat},${staffPos.lng}` : "");
    window.open(url, "_blank", "noopener");
  };

  // -------- Render --------
  return (
    <div className="space-y-3" data-testid="staff-tasks-map-view">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 bg-white rounded-md border border-[#E5E2D9]">
        <button
          onClick={locate}
          disabled={locating}
          data-testid="staff-map-locate"
          className="h-9 px-3 rounded-md text-white bg-[#1F3A57] hover:bg-[#26476A] disabled:opacity-60 text-[11px] font-semibold inline-flex items-center gap-1"
        >
          {locating
            ? <CircleNotch size={12} className="animate-spin"/>
            : <NavigationArrow size={12} weight="fill"/>}
          {locating ? "Locating…" : "My location"}
        </button>
        <button
          onClick={runOptimize}
          disabled={!staffPos || eligible.length === 0}
          data-testid="staff-map-optimize"
          className="h-9 px-3 rounded-md bg-[#C25D38] hover:bg-[#A54C2C] disabled:opacity-60 text-white text-[11px] font-semibold inline-flex items-center gap-1"
        >
          <Path size={12} weight="bold"/>
          Optimize route
        </button>
        {optimized && (
          <button
            onClick={clearOptimize}
            data-testid="staff-map-clear"
            className="h-9 px-2 rounded-md border border-[#E5E2D9] hover:bg-[#F7F6F2] text-[11px] font-semibold text-[#5C5A55]"
          >
            Reset order
          </button>
        )}
        <div className="ml-auto text-[10px] text-[#5C5A55] flex items-center gap-1.5">
          <Truck size={12}/>
          {eligible.length} stop(s)
          {optimized && ` · ~${totalKm.toFixed(1)} km`}
        </div>
      </div>

      {/* Map */}
      <div className="relative w-full rounded-md overflow-hidden border border-[#E5E2D9] bg-[#F0EFEA]"
           style={{ height: 380 }}>
        {!mapsReady && (
          <div className="absolute inset-0 flex items-center justify-center text-[11px] text-[#5C5A55]">
            <CircleNotch size={16} className="animate-spin mr-1"/>Loading map…
          </div>
        )}
        <div ref={mapDivRef} className="w-full h-full"/>
      </div>

      {/* Optimized order preview list — one-tap navigate to each */}
      {optimized && optimized.length > 0 && (
        <div className="bg-white rounded-md border border-[#E5E2D9]"
             data-testid="staff-map-order-list">
          <div className="px-3 py-2 border-b border-[#F0EEE6] text-[10px] uppercase tracking-[0.16em] text-[#5C5A55]">
            Nearest-first order · tap to open Google Maps
          </div>
          <ol className="divide-y divide-[#F0EEE6]">
            {optimized.map((s, i) => (
              <li key={s.id}
                  data-testid={`staff-map-stop-${i}`}
                  className="flex items-center gap-2 px-3 py-2">
                <span className="flex-shrink-0 w-6 h-6 rounded-full bg-[#C25D38] text-white text-[11px] font-bold flex items-center justify-center">
                  {i + 1}
                </span>
                <div className="flex-1 min-w-0">
                  <div className="text-[13px] font-medium truncate">{s.name}</div>
                  <div className="text-[10px] text-[#8A8780] truncate">{s.address}</div>
                </div>
                <div className="text-[10px] text-[#5C5A55] whitespace-nowrap">
                  {s.leg_km != null ? `${s.leg_km.toFixed(1)} km` : ""}
                </div>
                {onOpenTask && (
                  <button
                    onClick={() => onOpenTask(s.task)}
                    data-testid={`staff-map-open-${s.id}`}
                    title="Open task detail"
                    className="text-[10px] uppercase tracking-[0.14em] font-semibold text-[#2D5A27] hover:underline">
                    Open
                  </button>
                )}
                <button
                  onClick={() => navigateTo(s)}
                  data-testid={`staff-map-nav-${s.id}`}
                  title="Navigate in Google Maps"
                  className="h-8 w-8 rounded-md bg-[#1F3A57] hover:bg-[#26476A] text-white flex items-center justify-center"
                >
                  <NavigationArrow size={13} weight="fill"/>
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}

      {/* Legend */}
      <div className="text-[10px] text-[#8A8780] px-1 flex flex-wrap gap-3">
        <span className="inline-flex items-center gap-1">
          <MapPin size={10} className="text-[#7A2E18]" weight="fill"/> High priority
        </span>
        <span className="inline-flex items-center gap-1">
          <MapPin size={10} className="text-[#7A5A11]" weight="fill"/> Medium
        </span>
        <span className="inline-flex items-center gap-1">
          <MapPin size={10} className="text-[#2D5A27]" weight="fill"/> Low / normal
        </span>
      </div>
    </div>
  );
}

// Re-export the toggle icons so StaffTasks.jsx can use them without an
// extra phosphor import.
export { MapTrifold, ListBullets };
