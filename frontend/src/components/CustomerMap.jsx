import React, { useMemo, useState } from "react";
import { MapContainer, TileLayer, Marker, Tooltip, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Link } from "react-router-dom";

const BIKE = '<path d="M5 17a3 3 0 1 0 0-.01M19 17a3 3 0 1 0 0-.01M5 17l4-7h5l3 7M9 10l-1-3H6M14 10l2-3h2" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>';
const CAR = '<path d="M3 15v-3l2-5h14l2 5v3zM7 18a1.5 1.5 0 1 0 0-.01M17 18a1.5 1.5 0 1 0 0-.01M3 12h18" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>';
const PIN = '<circle cx="12" cy="12" r="3.5" fill="#fff"/>';

export const vehicleClass = (c) => {
  const v = String(c.vehicle_type || "").toLowerCase();
  if (/^(2|two)/.test(v)) return "2w";
  if (v) return "4w";
  return c.vehicle_access ? "4w" : "";
};

const icons = {};
const iconFor = (active, vc) => {
  const k = `${active}-${vc}`;
  if (!icons[k]) {
    const bg = active ? "#2E8B2E" : "#E46F1B";
    const glyph = vc === "2w" ? BIKE : vc === "4w" ? CAR : PIN;
    icons[k] = L.divIcon({
      className: "", iconSize: [28, 28], iconAnchor: [14, 14],
      html: `<div style="width:28px;height:28px;border-radius:50%;background:${bg};border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35);display:flex;align-items:center;justify-content:center"><svg width="18" height="18" viewBox="0 0 24 24">${glyph}</svg></div>`,
    });
  }
  return icons[k];
};

function Fit({ pts }) {
  const map = useMap();
  React.useEffect(() => {
    if (pts.length) map.fitBounds(pts, { padding: [30, 30], maxZoom: 15 });
  }, [map, pts]);
  return null;
}

export function CustomerMap({ customers, selected }) {
  const [veh, setVeh] = useState("");
  const [onlyTicked, setOnlyTicked] = useState(selected.size > 0);
  const rows = useMemo(() => customers.filter((c) => (!onlyTicked || selected.has(c.id))
    && (!veh || vehicleClass(c) === veh)), [customers, selected, onlyTicked, veh]);
  const located = rows.filter((c) => {
    const la = Number(c.latitude), lo = Number(c.longitude);
    return c.latitude != null && c.longitude != null && c.latitude !== "" && Number.isFinite(la) && Number.isFinite(lo)
      && la !== 0 && lo !== 0 && Math.abs(la) <= 90 && Math.abs(lo) <= 180;
  });
  const pts = useMemo(() => located.map((c) => [Number(c.latitude), Number(c.longitude)]), [located]);
  const active = (c) => String(c.status || "").toLowerCase() === "active";
  return (
    <div className="border-b border-[#E5E2D9]" data-testid="cust-map-view">
      <div className="flex flex-wrap items-center gap-3 px-6 py-2 text-xs bg-[#FAFAF7]">
        <select value={veh} onChange={(e) => setVeh(e.target.value)} data-testid="cust-map-vehicle"
                className="h-8 px-2 border border-[#E5E2D9] rounded-md bg-white">
          <option value="">All vehicle access</option>
          <option value="2w">Two-wheeler</option>
          <option value="4w">Four-wheeler</option>
        </select>
        <label className="inline-flex items-center gap-1.5">
          <input type="checkbox" checked={onlyTicked} onChange={(e) => setOnlyTicked(e.target.checked)}
                 disabled={!selected.size} data-testid="cust-map-only-ticked"/>
          Only ticked customers ({selected.size})
        </label>
        <span data-testid="cust-map-count">{located.length} on map · {rows.length - located.length} without location</span>
        <span className="ml-auto inline-flex items-center gap-3">
          <span className="inline-flex items-center gap-1"><i className="w-2.5 h-2.5 rounded-full bg-[#2E8B2E]"/>Active</span>
          <span className="inline-flex items-center gap-1"><i className="w-2.5 h-2.5 rounded-full bg-[#E46F1B]"/>Inactive</span>
        </span>
      </div>
      <div className="h-[460px]">
        <MapContainer center={[10.0, 76.3]} zoom={9} className="h-full w-full" scrollWheelZoom>
          <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="&copy; OpenStreetMap"/>
          <Fit pts={pts}/>
          {located.map((c) => (
            <Marker key={c.id} position={[Number(c.latitude), Number(c.longitude)]} icon={iconFor(active(c), vehicleClass(c))}>
              <Tooltip>
                <div className="text-xs">
                  <b>{c.name}</b> · {c.customer_code}<br/>
                  {c.phone} · {active(c) ? "Active" : (c.status || "Inactive")}
                  {c.customer_due?.amount > 0 && <><br/>Due ₹{Math.round(c.customer_due.amount)}</>}
                </div>
              </Tooltip>
            </Marker>
          ))}
        </MapContainer>
      </div>
      <div className="px-6 py-1 text-[10px] text-[#8A8780]">Hover a pin for details · <Link to="/customers" className="underline">Customers</Link></div>
    </div>
  );
}
