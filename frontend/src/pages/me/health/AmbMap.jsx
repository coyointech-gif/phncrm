import React, { useEffect } from "react";
import { MapContainer, TileLayer, Marker, Polyline, useMap } from "react-leaflet";
import L from "leaflet";
import { Crosshair, Plus, Minus } from "@phosphor-icons/react";
import { LIGHT_TILES, LIGHT_ATTR } from "../../../lib/mapStyle";

const chip = (title, sub, tone) => `
  <div style="transform:translate(-50%,-100%);display:flex;flex-direction:column;align-items:center;gap:2px;white-space:nowrap">
    <div style="background:${tone === "red" ? "#E11D2E" : "#fff"};color:${tone === "red" ? "#fff" : "#0B1340"};border:1px solid ${tone === "red" ? "#E11D2E" : "#E5E7EB"};
                border-radius:10px;padding:3px 8px;font:600 11px/1.25 Manrope,sans-serif;box-shadow:0 4px 12px rgba(17,24,39,.15);text-align:center">
      ${title}${sub ? `<div style="font-weight:500;font-size:10px;opacity:.85">${sub}</div>` : ""}
    </div>
    <img src="/app-art/amb_van.webp" alt="" style="width:40px;height:auto;filter:drop-shadow(0 3px 4px rgba(0,0,0,.25))"/>
  </div>`;
const vehIcon = (title, sub, tone) => new L.DivIcon({ className: "", html: chip(title, sub, tone), iconSize: [0, 0] });
const meIcon = new L.DivIcon({ className: "", iconSize: [22, 22], iconAnchor: [11, 11],
  html: `<div style="width:22px;height:22px;background:#2563EB;border:3px solid #fff;border-radius:50%;box-shadow:0 0 0 8px rgba(37,99,235,.18)"></div>` });
const hospIcon = (name) => new L.DivIcon({ className: "", iconSize: [0, 0], html: `
  <div style="transform:translate(-50%,-100%);display:flex;flex-direction:column;align-items:center;white-space:nowrap">
    <div style="background:#fff;border:1.5px solid #E11D2E;color:#0B1340;border-radius:10px;padding:3px 8px;font:700 11px Manrope,sans-serif;box-shadow:0 4px 12px rgba(17,24,39,.15)">✚ ${name}</div>
    <div style="width:16px;height:16px;margin-top:2px;background:#E11D2E;border:3px solid #fff;border-radius:50%;box-shadow:0 2px 8px rgba(225,29,46,.5)"></div>
  </div>` });

function Fit({ pts }) {
  const map = useMap();
  const key = JSON.stringify(pts);
  useEffect(() => { if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [50, 50], maxZoom: 14 }); }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

function Controls({ me }) {
  const map = useMap();
  const btn = "w-10 h-10 grid place-items-center bg-white text-[#0B1340] active:scale-95 transition-transform";
  return (
    <div className="absolute right-3 top-3 z-[500] flex flex-col gap-2">
      <button type="button" className={`${btn} rounded-xl shadow`} onClick={() => me && map.setView(me, 15)} data-testid="amb-map-locate" aria-label="My location"><Crosshair size={20}/></button>
      <div className="rounded-xl shadow overflow-hidden divide-y divide-[#F3F4F6]">
        <button type="button" className={btn} onClick={() => map.zoomIn()} data-testid="amb-map-zoom-in" aria-label="Zoom in"><Plus size={18}/></button>
        <button type="button" className={btn} onClick={() => map.zoomOut()} data-testid="amb-map-zoom-out" aria-label="Zoom out"><Minus size={18}/></button>
      </div>
    </div>
  );
}

/** Live map: customer pin, nearby ambulances (selected one highlighted), destination hospital and road route. */
export default function AmbMap({ me, vehicles, selectedId, onPick, drop, path }) {
  const center = me || [8.5241, 76.9366];
  const dropOk = drop?.latitude != null && drop?.longitude != null;
  const pts = [me, dropOk && [drop.latitude, drop.longitude], ...vehicles.slice(0, 4).map((v) => [v.lat, v.lng])].filter(Boolean);
  return (
    <div className="relative h-[300px] rounded-[22px] overflow-hidden border border-[#F1EFEC] shadow-[0_6px_22px_rgba(17,24,39,0.08)]" data-testid="amb-map">
      <MapContainer center={center} zoom={13} zoomControl={false} attributionControl={false} className="h-full w-full">
        <TileLayer url={LIGHT_TILES} attribution={LIGHT_ATTR}/>
        <Fit pts={pts}/>
        <Controls me={me}/>
        {me && <Marker position={me} icon={meIcon}/>}
        {dropOk && <Marker position={[drop.latitude, drop.longitude]} icon={hospIcon((drop.name || "Destination").slice(0, 26))}/>}
        {me && dropOk && <Polyline positions={path || [me, [drop.latitude, drop.longitude]]} pathOptions={{ color: "#2563EB", weight: 5, opacity: 0.85, dashArray: path ? null : "8 8" }}/>}
        {vehicles.map((v, i) => {
          const sel = v.vehicle_id === selectedId;
          return (
            <Marker key={v.vehicle_id} position={[v.lat, v.lng]} eventHandlers={{ click: () => onPick(v) }} zIndexOffset={sel ? 1000 : 0}
                    icon={vehIcon(i === 0 ? "Nearest Ambulance" : sel ? "Selected ambulance" : `Ambulance ${i + 1}`, `${v.distance_km} km away${v.live ? "" : " · at base"}`, sel ? "red" : "")}/>
          );
        })}
      </MapContainer>
    </div>
  );
}
