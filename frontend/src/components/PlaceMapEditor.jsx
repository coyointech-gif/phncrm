import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { MapContainer, TileLayer, Marker, useMap, useMapEvents } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  Crosshair, Plus, Minus, House, Buildings, Briefcase, FirstAidKit, Storefront, PencilSimple, ArrowRight,
} from "@phosphor-icons/react";
import { fetchGps, reverseGeocode } from "../lib/gps";
import { LIGHT_TILES, LIGHT_ATTR } from "../lib/mapStyle";

export const PLACE_TYPES = [
  { key: "home", label: "Home", icon: House }, { key: "hostel", label: "Hostel", icon: Buildings },
  { key: "office", label: "Office", icon: Briefcase }, { key: "clinic", label: "Clinic", icon: FirstAidKit },
  { key: "commercial", label: "Commercial", icon: Storefront }, { key: "custom", label: "Custom", icon: PencilSimple },
];
export const placeIcon = (label) => (PLACE_TYPES.find((p) => p.key === label) || PLACE_TYPES[5]).icon;

const pinIcon = L.divIcon({
  className: "", iconSize: [40, 50], iconAnchor: [20, 48],
  html: `<div style="width:40px;height:40px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:#E11D2E;box-shadow:0 8px 18px rgba(225,29,46,.45);display:flex;align-items:center;justify-content:center"><div style="transform:rotate(45deg);width:13px;height:13px;border-radius:50%;background:#fff"></div></div>`,
});

/** Map controls rendered inside the map: zoom in/out, recenter on the pin. */
function Controls({ onLocate, locating, testid }) {
  const map = useMap();
  const btn = "w-11 h-11 bg-white flex items-center justify-center text-[#0B1340] active:bg-[#F3F4F6]";
  return (
    <>
      <div className="absolute z-[500] right-3 top-3 rounded-xl overflow-hidden shadow-md divide-y divide-[#E5E7EB]">
        <button type="button" className={btn} onClick={() => map.zoomIn()} data-testid={`${testid}-zoom-in`} aria-label="Zoom in"><Plus size={20} weight="bold"/></button>
        <button type="button" className={btn} onClick={() => map.zoomOut()} data-testid={`${testid}-zoom-out`} aria-label="Zoom out"><Minus size={20} weight="bold"/></button>
      </div>
      <button type="button" onClick={onLocate} disabled={locating} data-testid={`${testid}-locate`}
              className="absolute z-[500] right-3 bottom-3 h-11 px-4 rounded-full bg-white shadow-md text-[13px] font-semibold text-[#E11D2E] inline-flex items-center gap-1.5">
        <Crosshair size={18} weight="bold" className={locating ? "animate-spin" : ""}/>{locating ? "Locating…" : "My location"}
      </button>
    </>
  );
}
function FlyTo({ pos, zoom }) {
  const map = useMap();
  useEffect(() => { if (pos) map.flyTo(pos, zoom, { duration: 0.6 }); }, [pos?.[0], pos?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
function TapToMove({ onPick }) { useMapEvents({ click: (e) => onPick([e.latlng.lat, e.latlng.lng]) }); return null; }

/** Large map to confirm a location: auto-locates, +/- zoom, drag/tap pin, address, "save as" label. */
export function PlaceMapEditor({ onSave, saveText = "Save & Start", showDefault = false, initial, testid = "place" }) {
  const [pos, setPos] = useState(initial ? [initial.latitude, initial.longitude] : null);
  const [fly, setFly] = useState(initial ? [initial.latitude, initial.longitude] : null);
  const [address, setAddress] = useState(initial?.address || "");
  const [label, setLabel] = useState(initial?.label || "home");
  const [custom, setCustom] = useState(initial?.label === "custom" ? initial?.name || "" : "");
  const [makeDefault, setMakeDefault] = useState(false);
  const [busy, setBusy] = useState(false);
  const [locating, setLocating] = useState(false);

  const lookup = async (p) => {
    try {
      const g = await reverseGeocode(p[0], p[1]);
      setAddress(g.display_name || [g.house_number, g.road, g.neighbourhood, g.city].filter(Boolean).join(", "));
    } catch { /* address stays editable */ }
  };
  const locate = async () => {
    setLocating(true);
    try {
      const g = await fetchGps();
      const p = [g.latitude, g.longitude];
      setPos(p); setFly(p); lookup(p);
    } catch (e) {
      toast.error(e.message || "Couldn't get your location — tap the map to place your pin");
      if (!fly) setFly([10.0, 76.3]);
    }
    setLocating(false);
  };
  useEffect(() => { if (!initial) locate(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const move = (p) => { setPos(p); lookup(p); };

  const save = async () => {
    if (!pos) return toast.error("Allow location or tap the map to place your pin");
    if (label === "custom" && !custom.trim()) return toast.error("Type a name for this place");
    setBusy(true);
    try {
      await onSave({ latitude: pos[0], longitude: pos[1], address, label,
        custom_label: label === "custom" ? custom.trim() : null, make_default: makeDefault });
    } finally { setBusy(false); }
  };

  return (
    <div className="space-y-3" data-testid={`${testid}-editor`}>
      <div className="relative h-[52vh] min-h-[300px] max-h-[520px] rounded-2xl overflow-hidden border border-[#E5E7EB]" data-testid={`${testid}-map`}>
        {fly ? (
          <MapContainer center={fly} zoom={17} style={{ height: "100%", width: "100%" }} zoomControl={false} attributionControl={false}>
            <TileLayer url={LIGHT_TILES} attribution={LIGHT_ATTR} maxZoom={19}/>
            <FlyTo pos={fly} zoom={17}/>
            <TapToMove onPick={move}/>
            <Controls onLocate={locate} locating={locating} testid={testid}/>
            {pos && <Marker position={pos} icon={pinIcon} draggable
                            eventHandlers={{ dragend: (e) => { const l = e.target.getLatLng(); move([l.lat, l.lng]); } }}/>}
          </MapContainer>
        ) : (
          <div className="h-full flex flex-col items-center justify-center gap-2 text-[13px] text-[#6B7280] bg-[#F9FAFB]">
            <Crosshair size={28} className="animate-spin text-[#E11D2E]"/> Finding your location…
          </div>
        )}
        {fly && !pos && <div className="absolute z-[500] left-3 top-3 right-16 bg-white/95 rounded-xl px-3 py-2 text-[12px] font-semibold shadow text-[#E11D2E]" data-testid={`${testid}-tap-hint`}>Tap the map to drop your pin</div>}
        {pos && <div className="absolute z-[500] left-3 top-3 bg-white/95 rounded-full px-3 py-1.5 text-[11px] font-semibold shadow">Drag the pin or tap to pinpoint</div>}
      </div>
      <textarea value={address} onChange={(e) => setAddress(e.target.value)} rows={2} placeholder="Address (auto-filled)"
                data-testid={`${testid}-address`}
                className="w-full rounded-2xl border border-[#E5E7EB] px-4 py-3 text-[14px] outline-none focus:border-[#E11D2E] resize-none"/>
      <div>
        <div className="text-[14px] font-bold text-[#0B1340] mb-2">Save as</div>
        <div className="grid grid-cols-3 gap-2">
          {PLACE_TYPES.map(({ key, label: l, icon: Icon }) => (
            <button key={key} type="button" onClick={() => setLabel(key)} data-testid={`${testid}-type-${key}`}
                    className={`h-11 rounded-xl border text-[13px] font-semibold inline-flex items-center justify-center gap-1.5 transition-colors ${
                      label === key ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E]" : "border-[#E5E7EB] text-[#374151] bg-white"}`}>
              <Icon size={16} weight={label === key ? "fill" : "regular"}/>{l}
            </button>
          ))}
        </div>
        {label === "custom" && (
          <input value={custom} onChange={(e) => setCustom(e.target.value)} maxLength={40} placeholder="e.g. Mom's house"
                 data-testid={`${testid}-custom-name`} autoFocus
                 className="mt-2 w-full h-11 rounded-xl border border-[#E5E7EB] px-4 text-[14px] outline-none focus:border-[#E11D2E]"/>
        )}
      </div>
      {showDefault && (
        <label className="flex items-center gap-2 text-[14px]">
          <input type="checkbox" checked={makeDefault} onChange={(e) => setMakeDefault(e.target.checked)}
                 className="w-5 h-5 accent-[#E11D2E]" data-testid={`${testid}-make-default`}/>
          Make this my default location
        </label>
      )}
      <button type="button" onClick={save} disabled={busy || !pos} data-testid={`${testid}-save`}
              className="w-full h-[54px] rounded-full bg-[#E11D2E] hover:bg-[#C8102E] text-white font-bold text-[17px] inline-flex items-center justify-center gap-2 shadow-[0_10px_24px_rgba(225,29,46,0.28)] disabled:opacity-50">
        {busy ? "Saving…" : <>{saveText} <ArrowRight size={20} weight="bold"/></>}
      </button>
    </div>
  );
}
