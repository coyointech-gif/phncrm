import React, { useEffect, useMemo, useState } from "react";
import { LIGHT_TILES, ROUTE_COLOR } from "../lib/mapStyle";
import { MapContainer, TileLayer, Marker, Polyline, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { toast } from "sonner";
import { Path, MapTrifold, ListBullets, NavigationArrow, ArrowCounterClockwise } from "@phosphor-icons/react";

const km = (a, b) => {
  const R = 6371, r = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * r) / 2) ** 2
    + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lng - a.lng) * r) / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
};
const nearestOrder = (start, stops) => {
  const left = [...stops]; const out = []; let cur = start;
  while (left.length) {
    let bi = 0, bd = Infinity;
    left.forEach((s, i) => { const d = km(cur, s); if (d < bd) { bd = d; bi = i; } });
    const nx = left.splice(bi, 1)[0]; out.push(nx); cur = nx;
  }
  return out;
};
const numIcon = (n) => L.divIcon({
  className: "", iconSize: [26, 26], iconAnchor: [13, 13],
  html: `<div style="width:26px;height:26px;border-radius:50%;background:#1A1A1A;color:#fff;font:600 12px sans-serif;display:flex;align-items:center;justify-content:center;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35)">${n}</div>`,
});
const meIcon = L.divIcon({
  className: "", iconSize: [18, 18], iconAnchor: [9, 9],
  html: `<div style="width:18px;height:18px;border-radius:50%;background:#1E5FA0;border:3px solid #fff;box-shadow:0 0 0 4px rgba(30,95,160,.25)"></div>`,
});

function Fit({ pts }) {
  const map = useMap();
  useEffect(() => { if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 15 }); }, [map, pts]);
  return null;
}

const getPos = () => new Promise((res, rej) => {
  if (!navigator.geolocation) return rej(new Error("no gps"));
  navigator.geolocation.getCurrentPosition((p) => res({ lat: p.coords.latitude, lng: p.coords.longitude }),
    rej, { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
});

/** Reorder a delivery list by nearest-next route from the user's GPS and show it on a map.
 *  stops: [{id, lat, lng, title, subtitle}] (lat/lng may be null). Children render the list in `order`. */
export function useRouteOrder(stops, storageKey) {
  const [order, setOrder] = useState(() => {
    try { return JSON.parse(localStorage.getItem(storageKey) || "null"); } catch { return null; }
  });
  const ordered = useMemo(() => {
    if (!order) return stops;
    const idx = new Map(order.map((id, i) => [id, i]));
    return [...stops].sort((a, b) => (idx.get(a.id) ?? 1e6) - (idx.get(b.id) ?? 1e6));
  }, [stops, order]);
  const [road, setRoad] = useState(() => {
    try { return JSON.parse(localStorage.getItem(`${storageKey}_road`) || "null"); } catch { return null; }
  });
  const saveRoad = (r) => { setRoad(r); if (r) localStorage.setItem(`${storageKey}_road`, JSON.stringify(r)); else localStorage.removeItem(`${storageKey}_road`); };
  const save = (ids) => {
    setOrder(ids);
    if (ids) localStorage.setItem(storageKey, JSON.stringify(ids)); else { localStorage.removeItem(storageKey); saveRoad(null); }
  };
  return { ordered, optimized: !!order, save, road, saveRoad };
}

export function RouteToolbar({ stops, ordered, optimized, save, view, setView, testPrefix, client, road, saveRoad }) {
  const [busy, setBusy] = useState(false);
  const [me, setMe] = useState(null);
  const located = ordered.filter((s) => s.lat != null && s.lng != null);
  const totalKm = useMemo(() => {
    let t = 0; let cur = me;
    located.forEach((s) => { if (cur) t += km(cur, s); cur = s; });
    return t;
  }, [located, me]);
  const optimize = async () => {
    setBusy(true);
    let start = null;
    try { start = await getPos(); setMe(start); } catch { toast.info("Location off — ordering from the first stop"); }
    const withGps = stops.filter((s) => s.lat != null && s.lng != null);
    const noGps = stops.filter((s) => s.lat == null || s.lng == null);
    if (!withGps.length) { toast.error("None of these stops have a saved location"); setBusy(false); return; }
    let seq = nearestOrder(start || withGps[0], withGps);
    let roadInfo = null;
    if (client) {
      try {
        const origin = start || seq[0];
        const pts = seq.slice(0, 24);
        const r = await client.post("/maps/road-route", { points: [origin, ...pts.map((p) => ({ lat: p.lat, lng: p.lng }))] });
        roadInfo = { path: r.data.path, km: r.data.distance_km, min: r.data.traffic_min ?? r.data.duration_min,
                     traffic: !!r.data.has_traffic, origin };
      } catch { toast.info("Road route unavailable — showing straight lines"); }
    }
    save([...seq, ...noGps].map((s) => s.id));
    saveRoad?.(roadInfo);
    toast.success(`Route optimised · ${seq.length} stops${roadInfo ? ` · ${roadInfo.km} km · ~${Math.round(roadInfo.min)} min${roadInfo.traffic ? " with traffic" : ""}` : ""}${noGps.length ? ` · ${noGps.length} without location at the end` : ""}`);
    setBusy(false);
  };
  const gmaps = () => {
    const pts = located.slice(0, 10);
    if (!pts.length) return;
    const dest = pts[pts.length - 1];
    const way = pts.slice(0, -1).map((p) => `${p.lat},${p.lng}`).join("|");
    window.open(`https://www.google.com/maps/dir/?api=1&destination=${dest.lat},${dest.lng}${way ? `&waypoints=${encodeURIComponent(way)}` : ""}&travelmode=driving`, "_blank");
  };
  const btn = "h-9 px-3 rounded-md text-[12px] font-semibold inline-flex items-center gap-1.5 border transition-colors";
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid={`${testPrefix}-route-toolbar`}>
      <button onClick={optimize} disabled={busy || !stops.length} data-testid={`${testPrefix}-optimize`}
              className={`${btn} bg-[#2D5A27] text-white border-[#2D5A27] disabled:opacity-50`}>
        <Path size={14}/>{busy ? "Optimising…" : "Optimise route"}
      </button>
      {optimized && (
        <button onClick={() => save(null)} data-testid={`${testPrefix}-reset-order`}
                className={`${btn} bg-white text-[#5C5A55] border-[#E5E2D9]`}><ArrowCounterClockwise size={13}/>Original order</button>
      )}
      <div className="inline-flex rounded-md border border-[#E5E2D9] overflow-hidden">
        {[["list", ListBullets, "List"], ["map", MapTrifold, "Map"]].map(([v, Icon, l]) => (
          <button key={v} onClick={() => setView(v)} data-testid={`${testPrefix}-view-${v}`}
                  className={`h-9 px-3 text-[12px] inline-flex items-center gap-1 ${view === v ? "bg-[#1A1A1A] text-white" : "bg-white text-[#5C5A55]"}`}>
            <Icon size={13}/>{l}
          </button>
        ))}
      </div>
      {located.length > 0 && (
        <button onClick={gmaps} data-testid={`${testPrefix}-google-maps`}
                className={`${btn} bg-white text-[#1E5FA0] border-[#C9D7EA]`}><NavigationArrow size={13}/>Navigate all</button>
      )}
      {optimized && road && <span className="text-[11px] text-[#9A4A0B] font-semibold" data-testid={`${testPrefix}-route-km`}>{road.km} km by road · ~{Math.round(road.min)} min{road.traffic ? " with live traffic" : ""}</span>}
      {optimized && !road && me && <span className="text-[11px] text-[#5C5A55]" data-testid={`${testPrefix}-route-km`}>≈ {totalKm.toFixed(1)} km straight-line</span>}
    </div>
  );
}

export function RouteMap({ ordered, onOpen, testPrefix, road }) {
  const [me, setMe] = useState(null);
  useEffect(() => { getPos().then(setMe).catch(() => {}); }, []);
  const located = useMemo(() => ordered.filter((s) => s.lat != null && s.lng != null), [ordered]);
  const line = useMemo(() => [...(me ? [[me.lat, me.lng]] : []), ...located.map((s) => [s.lat, s.lng])], [me, located]);
  if (!located.length) {
    return <div className="p-6 text-center text-sm text-[#8A8780] bg-white border border-[#E5E2D9] rounded-lg" data-testid={`${testPrefix}-map-empty`}>No stops with a saved location</div>;
  }
  return (
    <div className="relative z-0 isolate h-[60vh] rounded-lg overflow-hidden border border-[#E5E2D9]" data-testid={`${testPrefix}-map`}>
      <MapContainer center={[located[0].lat, located[0].lng]} zoom={12} className="h-full w-full">
        <TileLayer url={LIGHT_TILES} attribution="&copy; OpenStreetMap"/>
        <Fit pts={line}/>
        {me && <Marker position={[me.lat, me.lng]} icon={meIcon}><Tooltip>You</Tooltip></Marker>}
        {located.map((s, i) => (
          <Marker key={s.id} position={[s.lat, s.lng]} icon={numIcon(i + 1)} eventHandlers={{ click: () => onOpen?.(s.id) }}>
            <Tooltip direction="top">{i + 1}. {s.title}{s.subtitle ? ` · ${s.subtitle}` : ""}</Tooltip>
          </Marker>
        ))}
        {road?.path?.length
          ? <><Polyline positions={road.path} pathOptions={{ color: "#ffffff", weight: 8, opacity: 0.9 }}/>
              <Polyline positions={road.path} pathOptions={{ color: ROUTE_COLOR, weight: 5 }}/></>
          : <Polyline positions={line} pathOptions={{ color: ROUTE_COLOR, weight: 3, dashArray: "6 6" }}/>}
      </MapContainer>
    </div>
  );
}
