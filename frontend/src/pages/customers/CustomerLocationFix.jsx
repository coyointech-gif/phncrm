import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { MapPin, MagnifyingGlass, CheckCircle } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";

const useLoc = (type, parent) => {
  const [list, setList] = useState([]);
  useEffect(() => {
    if (type !== "district" && !parent) { setList([]); return; }
    api.get("/locations", { params: { type, ...(parent ? { parent_id: parent } : {}) } })
      .then(r => setList(r.data || [])).catch(() => setList([]));
  }, [type, parent]);
  return list;
};

function FixRow({ c, districts, onSaved }) {
  const [dist, setDist] = useState(c.district_id || "");
  const [lsgd, setLsgd] = useState(c.lsgd_id || "");
  const [ward, setWard] = useState(c.ward_id || "");
  const [addr, setAddr] = useState(c.address || "");
  const [busy, setBusy] = useState(false);
  const lsgds = useLoc("lsgd", dist);
  const wards = useLoc("ward", lsgd);
  const sel = "h-8 border border-[#E5E2D9] rounded text-xs px-1 w-full";
  const save = async () => {
    setBusy(true);
    try {
      const r = await api.patch(`/customers-location-fix/${c.id}`, { district_id: dist || null, lsgd_id: lsgd, ward_id: ward, address: addr || null });
      toast.success(r.data.customer_code !== r.data.old_customer_code
        ? `${c.name}: ${r.data.lsgd} / ${r.data.ward} · new ID ${r.data.customer_code} (old ${r.data.old_customer_code})`
        : `${c.name}: ${r.data.lsgd} / ${r.data.ward} saved`);
      onSaved(c.id);
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const map = c.latitude && c.longitude ? `https://www.google.com/maps/search/?api=1&query=${c.latitude},${c.longitude}` : null;
  return (
    <tr className="border-t border-[#F0ECE3] align-top" data-testid={`locfix-row-${c.id}`}>
      <td className="px-3 py-2">
        <div className="text-sm font-medium">{c.name}</div>
        <div className="text-[10px] font-mono text-[#C25D38]">{c.customer_code}</div>
        <div className="text-[11px] text-[#5C5A55]">{c.phone}</div>
      </td>
      <td className="px-3 py-2 text-[11px] text-[#5C5A55] max-w-[220px]">
        {[c.house_name, c.landmark].filter(Boolean).join(", ") || "—"}
        {map && <div><a href={map} target="_blank" rel="noreferrer" className="text-[#1A73E8] inline-flex items-center gap-1" data-testid={`locfix-map-${c.id}`}><MapPin size={10}/>See on map</a></div>}
      </td>
      <td className="px-3 py-2 w-[150px]">
        <select value={dist} onChange={e => { setDist(e.target.value); setLsgd(""); setWard(""); }} className={sel} data-testid={`locfix-district-${c.id}`}>
          <option value="">District…</option>{districts.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
      </td>
      <td className="px-3 py-2 w-[170px]">
        <select value={lsgd} onChange={e => { setLsgd(e.target.value); setWard(""); }} disabled={!dist} className={sel} data-testid={`locfix-lsgd-${c.id}`}>
          <option value="">LSGD…</option>{lsgds.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select>
      </td>
      <td className="px-3 py-2 w-[170px]">
        <select value={ward} onChange={e => setWard(e.target.value)} disabled={!lsgd} className={sel} data-testid={`locfix-ward-${c.id}`}>
          <option value="">Ward…</option>{wards.map(d => <option key={d.id} value={d.id}>{d.ward_no ? `${d.ward_no} · ` : ""}{d.name}</option>)}
        </select>
      </td>
      <td className="px-3 py-2 w-[200px]">
        <input value={addr} onChange={e => setAddr(e.target.value)} placeholder="Address (optional)" className="h-8 border border-[#E5E2D9] rounded text-xs px-2 w-full" data-testid={`locfix-address-${c.id}`}/>
      </td>
      <td className="px-3 py-2">
        <button onClick={save} disabled={busy || !lsgd || !ward} data-testid={`locfix-save-${c.id}`}
                className="h-8 px-3 rounded bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-40 text-white text-xs inline-flex items-center gap-1">
          <CheckCircle size={12}/>{busy ? "…" : "Save"}
        </button>
      </td>
    </tr>
  );
}

export default function CustomerLocationFix() {
  const [d, setD] = useState(null);
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [qq, setQq] = useState("");
  const districts = useLoc("district");
  const load = () => api.get("/customers-location-fix", { params: { page, page_size: 50, q: qq || undefined } })
    .then(r => setD(r.data)).catch(e => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, [page, qq]); // eslint-disable-line react-hooks/exhaustive-deps
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;

  return (
    <AppShell title="Fix customer locations" subtitle="Customer Management">
      <div className="space-y-4" data-testid="locfix-page">
        <p className="text-sm text-[#5C5A55] max-w-3xl">
          Customers imported without an LSGD or ward. Pick the District, LSGD and Ward and press Save.
          Customers with an <b>XX…</b> ID get a proper ID from their LSGD. The old ID stays searchable.
        </p>
        {d && <div className="flex flex-wrap gap-3 text-xs" data-testid="locfix-stats">
          <span className="px-3 py-1.5 rounded-full bg-[#C25D38]/10 text-[#7A2E18]">{d.stats.xx_codes} with XX ID</span>
          <span className="px-3 py-1.5 rounded-full bg-[#F9E4B7] text-[#7A5A11]">{d.stats.no_lsgd_or_ward} missing LSGD / ward</span>
          <span className="px-3 py-1.5 rounded-full bg-[#F7F6F2]">{d.total} to fix</span>
        </div>}
        <form onSubmit={e => { e.preventDefault(); setPage(1); setQq(q.trim()); }} className="flex gap-2 max-w-md">
          <div className="flex-1 relative">
            <MagnifyingGlass size={13} className="absolute left-2.5 top-2.5 text-[#8A8780]"/>
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search name, phone or ID" data-testid="locfix-search"
                   className="w-full h-9 pl-8 pr-2 border border-[#E5E2D9] rounded-md text-sm"/>
          </div>
          <button className="h-9 px-3 rounded-md border border-[#1A1A1A] text-xs" data-testid="locfix-search-btn">Search</button>
        </form>
        <div className="bg-white border border-[#E5E2D9] rounded-md overflow-x-auto">
          {!d ? <div className="p-6 text-sm text-[#8A8780]">Loading…</div> : d.rows.length === 0 ? (
            <div className="p-10 text-center text-sm text-[#8A8780]" data-testid="locfix-empty">All customers have an LSGD and ward.</div>
          ) : (
            <table className="w-full text-sm" data-testid="locfix-table">
              <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
                <tr>{["Customer", "House / landmark", "District", "LSGD", "Ward", "Address", ""].map(h => <th key={h} className="text-left px-3 py-2">{h}</th>)}</tr>
              </thead>
              <tbody>
                {d.rows.map(c => <FixRow key={c.id} c={c} districts={districts}
                                         onSaved={(id) => setD(x => ({ ...x, total: x.total - 1, rows: x.rows.filter(r => r.id !== id) }))}/>)}
              </tbody>
            </table>
          )}
        </div>
        {d && pages > 1 && (
          <div className="flex items-center gap-2 text-xs" data-testid="locfix-pager">
            <button disabled={page <= 1} onClick={() => setPage(p => p - 1)} className="h-8 px-3 border rounded disabled:opacity-40" data-testid="locfix-prev">Prev</button>
            <span>Page {page} of {pages}</span>
            <button disabled={page >= pages} onClick={() => setPage(p => p + 1)} className="h-8 px-3 border rounded disabled:opacity-40" data-testid="locfix-next">Next</button>
          </div>
        )}
      </div>
    </AppShell>
  );
}
