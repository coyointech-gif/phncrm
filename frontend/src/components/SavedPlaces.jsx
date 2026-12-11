import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { toast } from "sonner";
import { Star, Plus, Trash, X, MapPin } from "@phosphor-icons/react";
import { custApi, formatErr, CUST_USER_KEY } from "../lib/customerApi";
import { PlaceMapEditor, placeIcon } from "./PlaceMapEditor";

const syncLocal = (customer) => {
  if (!customer) return;
  const prev = JSON.parse(localStorage.getItem(CUST_USER_KEY) || "{}");
  localStorage.setItem(CUST_USER_KEY, JSON.stringify({ ...prev, ...customer }));
};

export function useSavedPlaces() {
  const [data, setData] = useState({ places: [], default_place_id: null, ready: false });
  const load = () => custApi.get("/me/saved-places").then((r) => setData({ ...r.data, ready: true })).catch(() => setData((d) => ({ ...d, ready: true })));
  useEffect(() => { load(); }, []);
  return { ...data, reload: load, setData };
}

export function AddPlaceSheet({ open, onClose, onSaved }) {
  if (!open) return null;
  const save = async (body) => {
    try {
      const r = await custApi.post("/me/saved-places", body);
      syncLocal(r.data.customer);
      toast.success(`Saved “${r.data.place.name}”`);
      onSaved(r.data);
    } catch (e) { toast.error(formatErr(e)); }
  };
  return createPortal(
    <div className="fixed inset-0 z-[2000] bg-black/40 flex items-end sm:items-center justify-center" data-testid="add-place-sheet">
      <div className="w-full max-w-[460px] bg-white rounded-t-3xl sm:rounded-3xl p-5 max-h-[95vh] overflow-y-auto">
        <div className="flex items-center mb-3">
          <div className="font-display font-black text-[20px] text-[#0B1340] flex-1">Add a place</div>
          <button onClick={onClose} className="p-1" data-testid="add-place-close"><X size={22}/></button>
        </div>
        <PlaceMapEditor onSave={save} saveText="Save place" showDefault testid="add-place"/>
      </div>
    </div>, document.body);
}

/** Chips to switch between saved places in a booking form; fills the address with the default on load. */
export function SavedPlacesBar({ value, onPick, testidPrefix = "addr", autoFill = true }) {
  const sp = useSavedPlaces();
  const [adding, setAdding] = useState(false);
  const [autoDone, setAutoDone] = useState(false);
  useEffect(() => {
    if (!sp.ready || autoDone) return;
    setAutoDone(true);
    const def = sp.places.find((p) => p.id === sp.default_place_id);
    if (autoFill && def && !value?.address && value?.latitude == null) onPick(def, true);
  }, [sp.ready]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!sp.ready) return null;
  const active = sp.places.find((p) => value?.latitude === p.latitude && value?.longitude === p.longitude);
  return (
    <div className="mt-1 mb-1 flex gap-2 overflow-x-auto pb-1 -mx-1 px-1" data-testid={`${testidPrefix}-places`}>
      {sp.places.map((p) => {
        const Icon = placeIcon(p.label);
        const on = active?.id === p.id;
        return (
          <button key={p.id} type="button" onClick={() => onPick(p)} data-testid={`${testidPrefix}-place-${p.id}`}
                  className={`h-9 px-3 rounded-full text-xs font-semibold inline-flex items-center gap-1.5 border whitespace-nowrap transition-colors ${
                    on ? "bg-[#FFF1F2] border-[#E11D2E] text-[#E11D2E]" : "bg-white border-[#E5E2D9] text-[#1A1A1A]"}`}>
            <Icon size={13} weight={on ? "fill" : "bold"}/>{p.name}
            {p.id === sp.default_place_id && <Star size={11} weight="fill" className="text-[#F5A623]"/>}
          </button>
        );
      })}
      <button type="button" onClick={() => setAdding(true)} data-testid={`${testidPrefix}-place-add`}
              className="h-9 px-3 rounded-full text-xs font-semibold inline-flex items-center gap-1 border border-dashed border-[#E11D2E] text-[#E11D2E] whitespace-nowrap">
        <Plus size={12} weight="bold"/>{sp.places.length ? "New place" : "Save a place"}
      </button>
      <AddPlaceSheet open={adding} onClose={() => setAdding(false)}
                     onSaved={(d) => { setAdding(false); sp.setData({ ...d, ready: true }); onPick(d.place); }}/>
    </div>
  );
}

/** Profile section: list saved places, choose the default, delete, add. */
export function SavedPlacesManager() {
  const sp = useSavedPlaces();
  const [adding, setAdding] = useState(false);
  const setDefault = async (id) => {
    try {
      const r = await custApi.post(`/me/saved-places/${id}/default`);
      syncLocal(r.data.customer);
      sp.setData({ ...r.data, ready: true });
      toast.success("Default location updated");
    } catch (e) { toast.error(formatErr(e)); }
  };
  const remove = async (p) => {
    if (!window.confirm(`Remove “${p.name}”?`)) return;
    try {
      const r = await custApi.delete(`/me/saved-places/${p.id}`);
      syncLocal(r.data.customer);
      sp.setData({ ...r.data, ready: true });
      toast.success(`Removed “${p.name}”`);
    } catch (e) { toast.error(formatErr(e)); }
  };
  return (
    <section className="bg-white rounded-3xl border border-gray-100 p-4 shadow-[0_8px_24px_rgba(0,0,0,0.04)]" data-testid="saved-places">
      <div className="flex items-center gap-2 mb-3">
        <MapPin size={16} weight="fill" className="text-[#E11D2E]"/>
        <div className="font-display font-bold text-[16px] flex-1">Saved places</div>
        <button onClick={() => setAdding(true)} data-testid="saved-places-add"
                className="h-8 px-3 rounded-full bg-[#E11D2E] text-white text-xs font-semibold inline-flex items-center gap-1"><Plus size={12} weight="bold"/>Add</button>
      </div>
      {sp.ready && sp.places.length === 0 && (
        <div className="text-[13px] text-[#6B7280]" data-testid="saved-places-empty">Save Home, Office or Hostel to book doctors, labs and ambulances faster.</div>
      )}
      <div className="space-y-2">
        {sp.places.map((p) => {
          const Icon = placeIcon(p.label);
          const isDef = p.id === sp.default_place_id;
          return (
            <div key={p.id} className={`flex items-start gap-3 rounded-2xl border p-3 ${isDef ? "border-[#FECDD3] bg-[#FFF7F7]" : "border-[#F3F4F6]"}`}
                 data-testid={`saved-place-${p.id}`}>
              <div className="w-9 h-9 rounded-xl bg-[#FFF1F2] text-[#E11D2E] flex items-center justify-center shrink-0"><Icon size={18} weight="fill"/></div>
              <div className="flex-1 min-w-0">
                <div className="text-[14px] font-bold flex items-center gap-1.5">{p.name}
                  {isDef && <span className="text-[10px] font-bold uppercase tracking-wider text-[#E11D2E] bg-white border border-[#FECDD3] rounded-full px-1.5" data-testid={`saved-place-default-${p.id}`}>Default</span>}</div>
                <div className="text-[12px] text-[#6B7280] line-clamp-2">{p.address || `${p.latitude.toFixed(5)}, ${p.longitude.toFixed(5)}`}</div>
                {!isDef && <button onClick={() => setDefault(p.id)} className="mt-1 text-[12px] font-semibold text-[#E11D2E] inline-flex items-center gap-1"
                                   data-testid={`saved-place-set-default-${p.id}`}><Star size={12}/>Set as default</button>}
              </div>
              <button onClick={() => remove(p)} className="p-1.5 text-[#9CA3AF] hover:text-[#E11D2E]" data-testid={`saved-place-delete-${p.id}`} aria-label="Remove"><Trash size={16}/></button>
            </div>
          );
        })}
      </div>
      <AddPlaceSheet open={adding} onClose={() => setAdding(false)} onSaved={(d) => { setAdding(false); sp.setData({ ...d, ready: true }); }}/>
    </section>
  );
}
