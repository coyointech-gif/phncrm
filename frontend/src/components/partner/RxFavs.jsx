import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { PushPin, PushPinSlash, Lightning } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

export const useRxFavs = () => {
  const [favs, setFavs] = useState({ pinned: [], frequent: { medicine: [], test: [] } });
  useEffect(() => { partnerApi.get("/service-partners/me/care/rx-favs").then(r => setFavs(r.data)).catch(() => {}); }, []);
  const pin = async (kind, name, data = {}) => {
    try { const r = await partnerApi.post("/service-partners/me/care/rx-favs", { kind, name, data }); setFavs(r.data); toast.success(`Pinned ${name}`); } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const unpin = async (id) => { try { const r = await partnerApi.delete(`/service-partners/me/care/rx-favs/${id}`); setFavs(r.data); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const pinnedOf = (kind, name) => favs.pinned.find(p => p.kind === kind && p.name === name);
  return { favs, pin, unpin, pinnedOf };
};

/** Chips of pinned + frequently prescribed items; click a chip to add it. */
export const FavChips = ({ kind, favs, onAdd, unpin, testid }) => {
  const pinned = favs.pinned.filter(p => p.kind === kind);
  const freq = (favs.frequent[kind] || []).filter(f => !pinned.some(p => p.name === f.name));
  if (!pinned.length && !freq.length) return null;
  const chip = "inline-flex items-center gap-1 text-[11.5px] px-2.5 py-1 rounded-full border transition-colors";
  return (
    <div className="flex flex-wrap gap-1.5" data-testid={testid}>
      {pinned.map(p => (
        <span key={p.id} className={`${chip} border-[#E11D2A] bg-[#FFF1F2] text-[#B91C1C]`}>
          <button type="button" onClick={() => onAdd(p.data?.name ? p.data : { name: p.name })} data-testid={`${testid}-pin-${p.name.replace(/\W+/g, "-").toLowerCase()}`} className="inline-flex items-center gap-1"><PushPin size={11} weight="fill"/>{p.name}</button>
          <button type="button" onClick={() => unpin(p.id)} aria-label={`Unpin ${p.name}`} data-testid={`${testid}-unpin-${p.name.replace(/\W+/g, "-").toLowerCase()}`}><PushPinSlash size={11}/></button>
        </span>
      ))}
      {freq.map(f => (
        <button key={f.name} type="button" onClick={() => onAdd(f.data?.name ? f.data : { name: f.name })} data-testid={`${testid}-freq-${f.name.replace(/\W+/g, "-").toLowerCase()}`}
          className={`${chip} border-[#E5E7EB] hover:border-[#14213D]`} title={`Prescribed ${f.count}×`}><Lightning size={11}/>{f.name}</button>
      ))}
    </div>
  );
};

/** Test input with auto-suggest from the lab test master and the doctor's past orders. */
export const TestSuggest = ({ onAdd, inp }) => {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return undefined; }
    const t = setTimeout(() => partnerApi.get("/service-partners/me/care/test-suggest", { params: { q } }).then(r => setRows(r.data || [])).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [q]);
  const add = (n) => { if (n.trim()) { onAdd(n.trim()); setQ(""); setRows([]); } };
  return (
    <div className="relative">
      <input value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); add(q); } }}
        placeholder="Search or type a test, press Enter" className={inp} data-testid="rx-test-custom"/>
      {rows.length > 0 && <div className="absolute z-20 left-0 right-0 mt-1 bg-white border rounded-lg shadow-lg max-h-48 overflow-y-auto" data-testid="rx-test-suggest">
        {rows.map(n => <button key={n} type="button" onClick={() => add(n)} className="block w-full text-left px-3 py-1.5 text-[12.5px] hover:bg-[#F3F4F6]" data-testid={`rx-test-suggest-${n.replace(/\W+/g, "-").toLowerCase()}`}>{n}</button>)}
      </div>}
    </div>
  );
};
