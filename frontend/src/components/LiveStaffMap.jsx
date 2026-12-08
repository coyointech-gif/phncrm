import React, { useEffect, useRef, useState } from "react";
import { MapContainer, TileLayer, Marker, Polyline, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { LIGHT_TILES, LIGHT_ATTR, ROUTE_COLOR } from "../lib/mapStyle";

const staffIcon = L.divIcon({
  className: "", iconSize: [40, 40], iconAnchor: [20, 20],
  html: `<div style="width:40px;height:40px;border-radius:50%;background:#fff;box-shadow:0 4px 14px rgba(0,0,0,.25);display:flex;align-items:center;justify-content:center;border:3px solid ${ROUTE_COLOR}">
    <svg width="20" height="20" viewBox="0 0 256 256" fill="${ROUTE_COLOR}"><path d="M247.42 117l-14-35A15.93 15.93 0 0 0 218.58 72H184V64a8 8 0 0 0-8-8H24A16 16 0 0 0 8 72v112a16 16 0 0 0 16 16h17a32 32 0 0 0 62 0h50a32 32 0 0 0 62 0h17a16 16 0 0 0 16-16v-64a7.94 7.94 0 0 0-.58-3zM72 208a16 16 0 1 1 16-16 16 16 0 0 1-16 16zm112 0a16 16 0 1 1 16-16 16 16 0 0 1-16 16z"/></svg></div>`,
});
const homeIcon = L.divIcon({
  className: "", iconSize: [30, 38], iconAnchor: [15, 36],
  html: `<div style="width:30px;height:30px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:#1A1A1A;box-shadow:0 3px 10px rgba(0,0,0,.3);display:flex;align-items:center;justify-content:center">
    <div style="transform:rotate(45deg);width:10px;height:10px;border-radius:50%;background:#fff"></div></div>`,
});

/** Slides the marker smoothly from its last point to the new one instead of jumping. */
function useGlide(target) {
  const [pos, setPos] = useState(target);
  const from = useRef(target);
  useEffect(() => {
    if (!target) return undefined;
    const start = from.current || target;
    const t0 = performance.now();
    let raf;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / 1500);
      const p = [start[0] + (target[0] - start[0]) * k, start[1] + (target[1] - start[1]) * k];
      setPos(p);
      from.current = p;
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target?.[0], target?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  return pos;
}

function FitOnce({ pts }) {
  const map = useMap();
  const done = useRef(false);
  useEffect(() => {
    if (done.current || pts.length < 2) return;
    map.fitBounds(L.latLngBounds(pts), { padding: [40, 40], maxZoom: 16 });
    done.current = true;
  }, [map, pts]);
  return null;
}

/** Customer view: field staff moving towards the customer's home, with the road route. */
export function LiveStaffMap({ staff, home, path }) {
  const target = staff ? [staff.latitude, staff.longitude] : null;
  const pos = useGlide(target);
  const homePt = home ? [home.latitude, home.longitude] : null;
  const pts = [target, homePt].filter(Boolean);
  if (!pos) return null;
  return (
    <div className="h-64 rounded-xl overflow-hidden border border-[#E5E2D9]" data-testid="mt-live-map">
      <MapContainer center={pos} zoom={14} style={{ height: "100%", width: "100%" }} zoomControl={false} attributionControl={false}>
        <TileLayer url={LIGHT_TILES} attribution={LIGHT_ATTR}/>
        <FitOnce pts={pts}/>
        {path?.length > 1 && <Polyline positions={path} pathOptions={{ color: ROUTE_COLOR, weight: 5, opacity: 0.9 }}/>}
        {!path?.length && homePt && <Polyline positions={[pos, homePt]} pathOptions={{ color: ROUTE_COLOR, weight: 3, dashArray: "6 8" }}/>}
        {homePt && <Marker position={homePt} icon={homeIcon}/>}
        <Marker position={pos} icon={staffIcon}/>
      </MapContainer>
    </div>
  );
}
