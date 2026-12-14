import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { Btn, StatusBadge, inputCls, label } from "../../components/mdb/MdbKit";
import { NearbyMap, KIND_STYLE } from "../../components/mdb/NearbyMap";

export default function MdbMap() {
  const [d, setD] = useState(null);
  const [kind, setKind] = useState("");
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  useEffect(() => { api.get("/mdb/map").then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e))); }, []);
  const pins = useMemo(() => (d?.pins || []).filter((p) => (!kind || p.kind === kind) && (!verifiedOnly || (p.verified && p.active))), [d, kind, verifiedOnly]);
  return (
    <AppShell title="Partner Map" subtitle="Master Database" actions={<Link to="/master-db"><Btn tone="ghost" data-testid="map-back"><ArrowLeft size={14} />Control Centre</Btn></Link>}>
      {!d ? <div className="text-sm">Loading…</div> : (
        <div className="space-y-4" data-testid="mdb-map">
          <div className="flex flex-wrap gap-2 items-center">
            <select value={kind} onChange={(e) => setKind(e.target.value)} className={`${inputCls} w-44`} data-testid="map-kind"><option value="">All partner types</option>{Object.entries(KIND_STYLE).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select>
            <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={verifiedOnly} onChange={(e) => setVerifiedOnly(e.target.checked)} data-testid="map-verified-only" />Show only what customers see (verified & active)</label>
            <span className="text-[12px] text-[#6B7280]" data-testid="map-count">{pins.length} pin(s) · grey = not verified</span>
            <span className="text-[12px] text-[#6B7280]">Open to customers: {d.open_kinds.length ? d.open_kinds.map(label).join(", ") : "none (sections are Coming soon)"}</span>
          </div>
          <NearbyMap items={pins} height={480} testid="admin-partner-map" renderPopup={(p) => (
            <div className="text-[12px]"><b>{p.name}</b><br />{KIND_STYLE[p.kind].label} · {label(p.status)}{!p.active && " · inactive"}<br />{p.address}</div>
          )} />
          <div className="grid lg:grid-cols-2 gap-4">
            <section className="bg-white border border-[#E5E7EB] rounded-xl p-4" data-testid="map-coverage">
              <h3 className="font-bold text-[#14213D] text-[15px] mb-2">Verified coverage by district</h3>
              <table className="w-full text-[13px]"><thead className="text-[11px] uppercase text-[#6B7280]"><tr><th className="text-left py-1">District</th>{Object.values(KIND_STYLE).map((k) => <th key={k.label} className="text-left">{k.label}</th>)}</tr></thead>
                <tbody>{d.coverage.map((c) => <tr key={c.district} className="border-t border-[#F1F5F9]"><td className="py-1.5">{c.district}</td>{Object.keys(KIND_STYLE).map((k) => <td key={k} className={c[k] ? "font-semibold" : "text-[#C2410C]"}>{c[k]}</td>)}</tr>)}</tbody></table>
            </section>
            <section className="bg-white border border-[#E5E7EB] rounded-xl p-4" data-testid="map-missing-gps">
              <h3 className="font-bold text-[#14213D] text-[15px] mb-2">Partners without a GPS pin ({d.missing_gps.length})</h3>
              {d.missing_gps.map((p) => (
                <div key={p.id} className="flex items-center gap-2 py-1.5 border-t border-[#F1F5F9] text-[13px]"><span className="flex-1">{p.name} <span className="text-[#6B7280]">· {KIND_STYLE[p.kind].label}</span></span><StatusBadge s={p.status} /></div>
              ))}
              {!d.missing_gps.length && <div className="text-[13px] text-[#6B7280]">Every partner has a pin.</div>}
            </section>
          </div>
        </div>
      )}
    </AppShell>
  );
}
