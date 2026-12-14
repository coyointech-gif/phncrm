import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Phone, NavigationArrow, Crosshair, MapPinLine } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { NearbyMap, KIND_STYLE } from "../../components/mdb/NearbyMap";

const RADII = [3, 5, 10, 25];
const PLURAL = { pharmacy: "Pharmacies", lab: "Labs", equipment: "Equipment" };

export default function MeNearby() {
  const [d, setD] = useState(null);
  const [kind, setKind] = useState("");
  const [radius, setRadius] = useState(10);
  const [here, setHere] = useState(null);
  const [sel, setSel] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    custApi.get("/me/nearby", { params: { kind: kind || undefined, radius_km: radius, ...(here || {}) } }).then((r) => { setD(r.data); setErr(""); }).catch(() => setErr("Couldn't load nearby partners. Try again."));
  }, [kind, radius, here]);
  const locate = () => navigator.geolocation?.getCurrentPosition((p) => setHere({ lat: +p.coords.latitude.toFixed(6), lng: +p.coords.longitude.toFixed(6) }), () => setErr("Location permission was denied"));
  const chip = (k, l) => (
    <button key={k || "all"} type="button" onClick={() => setKind(k)} data-testid={`nearby-kind-${k || "all"}`}
      className={`px-3.5 py-1.5 rounded-full text-[12.5px] font-semibold border whitespace-nowrap transition-colors ${kind === k ? "bg-[#E11D2E] text-white border-[#E11D2E]" : "bg-white text-[#0B1340] border-[#E5E7EB]"}`}>{l}</button>
  );
  return (
    <div className="px-5 pt-4 pb-6 font-body" data-testid="me-nearby">
      <h1 className="font-display font-black text-[24px] text-[#0B1340]">Nearby</h1>
      <p className="text-[12.5px] text-[#6B7280] mb-3">Rescigo-verified partners around you</p>
      {d && d.kinds.length === 0 ? (
        <div className="rounded-2xl bg-white border border-[#F3F4F6] p-6 text-center" data-testid="nearby-none-open">
          <MapPinLine size={36} className="mx-auto text-[#E11D2E]" /><div className="font-bold text-[#0B1340] mt-2">Coming soon</div>
          <p className="text-[12.5px] text-[#6B7280]">Pharmacies, labs and equipment providers will appear here once these services open in your area.</p>
        </div>
      ) : (<>
        <div className="flex gap-2 overflow-x-auto pb-2 -mx-1 px-1">
          {chip("", "All")}{(d?.kinds || []).map((k) => chip(k, PLURAL[k]))}
        </div>
        <div className="flex items-center gap-2 mb-3">
          <select value={radius} onChange={(e) => setRadius(+e.target.value)} className="h-9 px-3 rounded-xl border border-[#E5E7EB] bg-white text-[13px]" data-testid="nearby-radius" aria-label="Distance">
            {RADII.map((r) => <option key={r} value={r}>Within {r} km</option>)}</select>
          <button type="button" onClick={locate} className="h-9 px-3 rounded-xl border border-[#E5E7EB] bg-white text-[13px] inline-flex items-center gap-1.5 text-[#0B1340]" data-testid="nearby-locate"><Crosshair size={15} />{here ? "Using current location" : "Use current location"}</button>
        </div>
        {err && <div className="text-[12.5px] text-[#B91C1C] mb-2" data-testid="nearby-error">{err}</div>}
        {d?.need_location ? (
          <div className="rounded-2xl bg-white border border-[#F3F4F6] p-5 text-center text-[13px] text-[#6B7280]" data-testid="nearby-need-location">Add a saved location or tap “Use current location” to see partners near you.</div>
        ) : d && (<>
          <NearbyMap center={d.center} radiusKm={d.radius_km} items={d.items} onSelect={setSel} />
          <div className="mt-2 text-[12px] text-[#6B7280]" data-testid="nearby-count">{d.items.length} partner(s) within {d.radius_km} km</div>
          <div className="mt-2 space-y-2">
            {d.items.length === 0 && <div className="rounded-2xl bg-white border border-[#F3F4F6] p-5 text-center text-[13px] text-[#6B7280]" data-testid="nearby-empty">No verified partners nearby yet. Try a wider distance.</div>}
            {d.items.map((i) => (
              <div key={i.id} className={`rounded-2xl bg-white border p-3 flex items-start gap-3 ${sel?.id === i.id ? "border-[#E11D2E]" : "border-[#F3F4F6]"}`} data-testid={`nearby-item-${i.id}`}>
                <span className="w-9 h-9 rounded-xl grid place-items-center text-white font-bold shrink-0" style={{ background: KIND_STYLE[i.kind].color }}>{KIND_STYLE[i.kind].glyph}</span>
                <div className="flex-1 min-w-0">
                  <div className="font-bold text-[14px] text-[#0B1340] truncate">{i.name}</div>
                  <div className="text-[11.5px] text-[#6B7280]">{KIND_STYLE[i.kind].label} · {i.distance_km} km{i.address ? ` · ${i.address}` : ""}</div>
                  <div className="flex gap-2 mt-2">
                    <Link to={i.link} className="h-8 px-3 rounded-lg bg-[#E11D2E] text-white text-[12px] font-semibold inline-flex items-center" data-testid={`nearby-open-${i.id}`}>{i.kind === "equipment" ? "Rent / buy" : i.kind === "lab" ? "Book test" : "Order"}</Link>
                    <a href={`https://www.google.com/maps/dir/?api=1&destination=${i.lat},${i.lng}`} target="_blank" rel="noreferrer" className="h-8 px-3 rounded-lg border border-[#E5E7EB] text-[12px] font-semibold inline-flex items-center gap-1 text-[#0B1340]" data-testid={`nearby-directions-${i.id}`}><NavigationArrow size={13} />Directions</a>
                    {i.phone && <a href={`tel:${i.phone}`} className="h-8 px-3 rounded-lg border border-[#E5E7EB] text-[12px] font-semibold inline-flex items-center gap-1 text-[#0B1340]" data-testid={`nearby-call-${i.id}`}><Phone size={13} />Call</a>}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </>)}
      </>)}
    </div>
  );
}
