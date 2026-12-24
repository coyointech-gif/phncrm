import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { MagnifyingGlass, MapPin, Plus, UserCircleMinus } from "@phosphor-icons/react";
import { api } from "../../lib/api";
import { Card, Avatar, MemberBadge, G, fmtPhone } from "./pc";

/** Find / Select Customer: auto-matches the caller's number, else free search. */
export default function CustomerFinder({ number, selected, onSelect, onCreate, onUnmatched }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  const [auto, setAuto] = useState(true);
  const [more, setMore] = useState(false);
  const [looking, setLooking] = useState(false);
  useEffect(() => {
    setAuto(true); setQ(""); setMore(false);
    setRows([]);
    if ((number || "").replace(/\D/g, "").length < 6) { setLooking(false); return undefined; }
    let stale = false;
    setLooking(true);
    const t = setTimeout(() => api.get("/crm/phone/identify", { params: { number } }).then((r) => {
      if (stale) return;
      setLooking(false);
      setRows(r.data.matches);
      if (r.data.matches.length === 1 && !selected) onSelect(r.data.matches[0]);
    }).catch(() => { if (!stale) { setRows([]); setLooking(false); } }), 300);
    return () => { stale = true; clearTimeout(t); };
  }, [number]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (q.trim().length < 2) return undefined;
    const t = setTimeout(() => api.get("/crm/phone/search", { params: { q: q.trim(), limit: 20 } }).then((r) => { setAuto(false); setRows(r.data.results); }).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [q]);
  const shown = more ? rows : rows.slice(0, 3);
  return (
    <Card title="Find / Select Customer" testid="pc-finder" className="flex flex-col">
      <div className="px-4 pb-3"><div className="relative"><MagnifyingGlass size={16} className="absolute left-3 top-3 text-[#6B6A66]" />
        <input className="w-full h-10 pl-9 pr-3 rounded-lg border border-[#DCE3DE] text-sm focus:outline-none focus:border-[#146C3C]" placeholder="Search by mobile, name, customer ID, address…"
          value={q} onChange={(e) => setQ(e.target.value)} data-testid="pc-finder-search" /></div></div>
      <div className="px-3 space-y-2 flex-1">
        {looking && <div className="text-sm text-[#6B6A66] px-1 py-2" data-testid="pc-looking">Looking up {fmtPhone(number)}…</div>}
        {number && auto && !looking && rows.length === 0 && (
          <div className="rounded-xl border border-dashed border-[#F3C7C7] bg-[#FFF7F7] p-4 text-center" data-testid="pc-unknown">
            <div className="font-semibold text-[#B4141F]">Unknown Caller</div>
            <div className="text-sm text-[#5C5A55]">{fmtPhone(number)} isn't linked to any customer.</div>
            <button onClick={onUnmatched} className="mt-2 text-sm font-semibold text-[#5C5A55] inline-flex items-center gap-1" data-testid="pc-save-unmatched"><UserCircleMinus size={15} />Save as unmatched call</button>
          </div>)}
        {shown.map((c) => {
          const on = selected === c.id;
          return (
            <button key={c.id} onClick={() => onSelect(c)} className="w-full text-left rounded-xl border p-3 flex gap-3 transition-colors"
              style={{ borderColor: on ? "#9FD3B3" : G.line, background: on ? "#EEF8F1" : "#fff" }} data-testid={`pc-match-${c.id}`}>
              <Avatar name={c.name} />
              <span className="flex-1 min-w-0">
                <span className="flex items-center gap-2"><span className="font-semibold text-[#13241B] truncate">{c.name}</span>
                  {auto && number && <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-[#E8F5EE] text-[#0E6B43]">Existing Customer</span>}</span>
                <span className="block text-xs text-[#3A3936]">{c.customer_code} | {fmtPhone(c.phone)}</span>
                {(c.ward_name || c.address) && <span className="block text-xs text-[#6B6A66] truncate"><MapPin size={11} className="inline mr-0.5" />{c.ward_name || c.address}</span>}
                {"membership" in c && <span className="block mt-1"><MemberBadge m={c.membership} testid={`pc-match-badge-${c.id}`} /></span>}
              </span>
              <span className="w-5 h-5 rounded-full border-2 mt-1 grid place-items-center" style={{ borderColor: on ? G.green : "#C9CFCB" }}>{on && <span className="w-2.5 h-2.5 rounded-full" style={{ background: G.green }} />}</span>
            </button>);
        })}
        {rows.length > 3 && <button onClick={() => setMore(!more)} className="text-sm font-semibold px-1" style={{ color: G.green }} data-testid="pc-show-more">{more ? "Show less" : `Show more results (${rows.length - 3})`}</button>}
      </div>
      <div className="p-3 space-y-2">
        <button onClick={onCreate} className="w-full h-10 rounded-lg border font-semibold text-sm inline-flex items-center justify-center gap-2" style={{ borderColor: G.green, color: G.green }} data-testid="pc-create-customer"><Plus size={15} />Create New Customer</button>
        <Link to="/customers" className="w-full h-10 rounded-lg border font-semibold text-sm inline-flex items-center justify-center gap-2" style={{ borderColor: G.green, color: G.green }} data-testid="pc-search-all"><MagnifyingGlass size={15} />Search All Customers</Link>
      </div>
    </Card>
  );
}
