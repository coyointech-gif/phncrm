import React, { useEffect } from "react";
import { MapContainer, TileLayer, Marker, Popup, Circle, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { LIGHT_TILES, LIGHT_ATTR } from "../../lib/mapStyle";

export const KIND_STYLE = { pharmacy: { color: "#16A34A", label: "Pharmacy", glyph: "℞" }, lab: { color: "#2563EB", label: "Lab", glyph: "⚗" }, equipment: { color: "#7C3AED", label: "Equipment", glyph: "♿" } };
const pin = (kind, dim) => new L.DivIcon({ className: "", iconSize: [28, 36], iconAnchor: [14, 34], popupAnchor: [0, -30], html: `
  <div style="width:28px;height:28px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:${dim ? "#9CA3AF" : KIND_STYLE[kind].color};border:3px solid #fff;box-shadow:0 4px 10px rgba(0,0,0,.25);display:grid;place-items:center">
    <span style="transform:rotate(45deg);color:#fff;font:700 13px/1 sans-serif">${KIND_STYLE[kind].glyph}</span></div>` });
const meIcon = new L.DivIcon({ className: "", iconSize: [20, 20], iconAnchor: [10, 10],
  html: `<div style="width:20px;height:20px;background:#E11D2E;border:3px solid #fff;border-radius:50%;box-shadow:0 0 0 8px rgba(225,29,46,.18)"></div>` });

function Fit({ pts }) {
  const map = useMap();
  const key = JSON.stringify(pts);
  useEffect(() => { if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [40, 40], maxZoom: 14 }); }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

export function NearbyMap({ center, radiusKm, items, height = 360, onSelect, testid = "nearby-map", renderPopup }) {
  const pts = [...(center ? [[center.lat, center.lng]] : []), ...items.map((i) => [i.lat, i.lng])];
  return (
    <div className="rounded-2xl overflow-hidden border border-[#F3F4F6] relative z-0" style={{ height }} data-testid={testid}>
      <MapContainer center={pts[0] || [10.0, 76.3]} zoom={12} style={{ height: "100%", width: "100%" }} scrollWheelZoom={false}>
        <TileLayer url={LIGHT_TILES} attribution={LIGHT_ATTR} />
        <Fit pts={pts} />
        {center && <Marker position={[center.lat, center.lng]} icon={meIcon} />}
        {center && radiusKm && <Circle center={[center.lat, center.lng]} radius={radiusKm * 1000} pathOptions={{ color: "#E11D2E", weight: 1, fillOpacity: 0.04 }} />}
        {items.map((i) => (
          <Marker key={i.id} position={[i.lat, i.lng]} icon={pin(i.kind, i.verified === false)} eventHandlers={{ click: () => onSelect?.(i) }}>
            {renderPopup && <Popup>{renderPopup(i)}</Popup>}
          </Marker>
        ))}
      </MapContainer>
    </div>
  );
}
