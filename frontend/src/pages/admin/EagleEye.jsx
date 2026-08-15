/**
 * EagleEye · Live map of every actor in the tenant.
 *
 * Superadmin-only. Aggregates the last-known GPS of office staff, field
 * staff, gov users, customers, service partners and in-flight ambulances
 * and renders them as coloured markers on a Leaflet map. Top-bar chips
 * filter which groups are visible. Selecting a marker opens a side
 * panel with actor details and a breadcrumb polyline of the last 30
 * points from `/api/admin/eagleeye/track/{group}:{id}`.
 *
 * Polls `/api/admin/eagleeye/live` every 15s so the operator watches
 * movement in near real-time without WebSockets.
 */
import React, { useEffect, useMemo, useRef, useState } from "react";
import { MapContainer, TileLayer, Marker, Polyline, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet.heat";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Buildings, MapTrifold, ArrowsClockwise, X, User, Ambulance,
  ShieldCheck, Storefront, HeartStraight, Briefcase, Fire,
  ClockCounterClockwise, Play, Pause,
} from "@phosphor-icons/react";

// Base marker fallback
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});

// ── Filter groups with colour + icon ────────────────────────────────
const GROUPS = [
  { key: "office",    label: "Office",    color: "#0F766E", Icon: Briefcase },
  { key: "field",     label: "Field",     color: "#B45309", Icon: ShieldCheck },
  { key: "gov",       label: "Gov",       color: "#4338CA", Icon: Buildings },
  { key: "customer",  label: "Customers", color: "#DC2626", Icon: HeartStraight },
  { key: "partner",   label: "Partners",  color: "#166534", Icon: Storefront },
  { key: "ambulance", label: "Ambulance", color: "#B91C1C", Icon: Ambulance },
];
const GROUP_META = Object.fromEntries(GROUPS.map(g => [g.key, g]));

// Coloured DivIcon per group with a live-pulse when moving
const makeIcon = (color, moving = false) => new L.DivIcon({
  className: "",
  html: `
    <div style="position:relative;width:26px;height:26px;">
      ${moving ? `
        <span style="position:absolute;inset:0;border-radius:50%;
                      background:${color}55;animation:eagle-pulse 1.4s ease-out infinite;"></span>` : ""}
      <div style="position:relative;width:26px;height:26px;background:${color};
                   border:3px solid white;border-radius:50%;
                   box-shadow:0 4px 10px ${color}77;"></div>
    </div>
    <style>@keyframes eagle-pulse{0%{transform:scale(1);opacity:.75}100%{transform:scale(2.4);opacity:0}}</style>`,
  iconSize: [26, 26], iconAnchor: [13, 13],
});

function FitBounds({ points }) {
  const map = useMap();
  useEffect(() => {
    if (!points?.length) return;
    const bounds = L.latLngBounds(points.map(p => [p.lat, p.lng]));
    map.fitBounds(bounds, { padding: [40, 40], maxZoom: 13 });
  }, [points, map]);
  return null;
}

// Leaflet-heat wrapper — attaches / re-attaches the heat layer as the
// underlying points change. Intensity is proportional to group weight
// (customers/field pinged frequently, partners are static bases).
function HeatmapLayer({ points, weightFn }) {
  const map = useMap();
  const layerRef = useRef(null);
  useEffect(() => {
    if (!points?.length) {
      if (layerRef.current) { map.removeLayer(layerRef.current); layerRef.current = null; }
      return;
    }
    const data = points.map(p => [p.lat, p.lng, weightFn ? weightFn(p) : 0.5]);
    if (!layerRef.current) {
      layerRef.current = L.heatLayer(data, {
        radius: 30, blur: 22, maxZoom: 14, minOpacity: 0.35,
        gradient: {
          0.2: "#22d3ee", 0.4: "#4ade80",
          0.6: "#fbbf24", 0.8: "#f97316", 1.0: "#dc2626",
        },
      }).addTo(map);
    } else {
      layerRef.current.setLatLngs(data);
    }
    return () => {
      if (layerRef.current) { map.removeLayer(layerRef.current); layerRef.current = null; }
    };
  }, [points, weightFn, map]);
  return null;
}

const FALLBACK = { lat: 10.8505, lng: 76.2711 };   // Kerala centroid


export default function EagleEye() {
  const [feed, setFeed]         = useState({ people: [], counts: {} });
  const [loading, setLoading]   = useState(true);
  const [visible, setVisible]   = useState(new Set(GROUPS.map(g => g.key)));
  const [selected, setSelected] = useState(null);
  const [track, setTrack]       = useState([]);
  const [lastPos, setLastPos]   = useState({});   // detect movement
  const [heatOn, setHeatOn]     = useState(false);
  const [replay, setReplay]     = useState(null);   // Iter 154 · time-lapse
  const [replayIdx, setReplayIdx] = useState(0);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const timer = useRef(null);
  const playTimer = useRef(null);

  const load = async () => {
    try {
      const r = await api.get("/admin/eagleeye/live", { params: { since_hours: 24 } });
      setFeed(r.data);
      // Diff previous positions so markers pulse when moved.
      setLastPos(prev => {
        const next = {};
        for (const p of r.data.people || []) {
          const key = p.id;
          const before = prev[key];
          const moved = before && (before.lat !== p.lat || before.lng !== p.lng);
          next[key] = { lat: p.lat, lng: p.lng, moved };
        }
        return next;
      });
    } catch (e) { toast.error(formatApiError(e)); }
    finally { setLoading(false); }
  };

  useEffect(() => {
    load();
    timer.current = setInterval(load, 15000);
    return () => { if (timer.current) clearInterval(timer.current); };
  }, []);

  const filtered = useMemo(() => {
    // Replay mode wins — use the frame's snapshot instead of live.
    const source = (replay && replay.frames[replayIdx]?.people) || (feed.people || []);
    return source.filter(p => visible.has(p.group));
  }, [feed.people, visible, replay, replayIdx]);

  const startReplay = async () => {
    try {
      const r = await api.get("/admin/eagleeye/replay",
                                 { params: { since_hours: 24, step_minutes: 15 } });
      setReplay(r.data);
      setReplayIdx(0);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  const stopReplay = () => {
    setReplay(null);
    setReplayPlaying(false);
    if (playTimer.current) { clearInterval(playTimer.current); playTimer.current = null; }
  };

  useEffect(() => {
    if (!replay || !replayPlaying) return;
    playTimer.current = setInterval(() => {
      setReplayIdx((i) => {
        const max = replay.frames.length - 1;
        if (i >= max) { setReplayPlaying(false); return max; }
        return i + 1;
      });
    }, 400);
    return () => { if (playTimer.current) { clearInterval(playTimer.current); playTimer.current = null; } };
  }, [replay, replayPlaying]);

  const openActor = async (p) => {
    setSelected(p);
    setTrack([]);
    try {
      const r = await api.get(`/admin/eagleeye/track/${encodeURIComponent(p.id)}`);
      setTrack(r.data.points || []);
    } catch { /* silent */ }
  };

  const toggleGroup = (k) => setVisible(v => {
    const n = new Set(v);
    if (n.has(k)) n.delete(k); else n.add(k);
    return n;
  });

  const center = filtered[0] ? { lat: filtered[0].lat, lng: filtered[0].lng } : FALLBACK;

  return (
    <div className="flex flex-col h-[calc(100vh-64px)] bg-[#0F172A] text-white"
          data-testid="eagleeye-root">
      {/* ═══ Top bar ═══════════════════════════════════════════════ */}
      <div className="flex flex-wrap items-center gap-3 px-4 py-2.5 border-b border-white/10 bg-[#0B1220]">
        <div className="flex items-center gap-2">
          <MapTrifold size={20} weight="fill" className="text-emerald-300"/>
          <div>
            <div className="font-heading text-[15px] leading-tight">EagleEye</div>
            <div className="text-[10px] text-white/60 leading-tight">
              Live locations of every actor · updated every 15s
            </div>
          </div>
        </div>

        <div className="flex-1 flex flex-wrap items-center gap-1.5">
          {GROUPS.map(g => {
            const count = feed.counts?.[g.key] || 0;
            const on = visible.has(g.key);
            const Icon = g.Icon;
            return (
              <button
                key={g.key}
                onClick={() => toggleGroup(g.key)}
                data-testid={`eye-filter-${g.key}`}
                className={`h-8 pl-1.5 pr-2.5 rounded-full inline-flex items-center gap-1.5 text-[11px] font-bold border transition ${
                  on
                    ? "text-white border-transparent"
                    : "text-white/40 border-white/15 bg-transparent"
                }`}
                style={{ background: on ? `${g.color}` : undefined }}
              >
                <span
                  className="w-5 h-5 rounded-full flex items-center justify-center"
                  style={{ background: on ? "rgba(255,255,255,0.22)" : "rgba(255,255,255,0.08)" }}
                >
                  <Icon size={11} weight="fill"/>
                </span>
                {g.label}
                <span className="opacity-80 font-mono text-[10px]">{count}</span>
              </button>
            );
          })}
        </div>

        <button onClick={() => setHeatOn(v => !v)}
                 data-testid="eye-heatmap-toggle"
                 className={`h-8 px-2.5 inline-flex items-center gap-1 rounded-full text-[11px] font-bold transition ${
                   heatOn
                     ? "bg-gradient-to-r from-amber-500 to-red-600 text-white"
                     : "bg-white/10 hover:bg-white/20 text-white"
                 }`}>
          <Fire size={12} weight={heatOn ? "fill" : "regular"}/>
          Heatmap
        </button>

        <button onClick={replay ? stopReplay : startReplay}
                 data-testid="eye-replay-toggle"
                 className={`h-8 px-2.5 inline-flex items-center gap-1 rounded-full text-[11px] font-bold transition ${
                   replay
                     ? "bg-gradient-to-r from-purple-500 to-indigo-600 text-white"
                     : "bg-white/10 hover:bg-white/20 text-white"
                 }`}>
          <ClockCounterClockwise size={12} weight={replay ? "fill" : "regular"}/>
          {replay ? "Live" : "Replay 24h"}
        </button>

        <button onClick={load}
                 data-testid="eye-refresh"
                 className="h-8 px-2.5 inline-flex items-center gap-1 rounded-full bg-white/10 hover:bg-white/20 text-[11px]">
          <ArrowsClockwise size={12} weight="bold" className={loading ? "animate-spin" : ""}/>
          Refresh
        </button>
      </div>

      {/* ═══ Replay slider (Iter 154) ═══════════════════════════════ */}
      {replay && (
        <div className="flex items-center gap-3 px-4 py-2 bg-indigo-950/80 border-b border-white/10"
              data-testid="eye-replay-strip">
          <button
            onClick={() => setReplayPlaying(p => !p)}
            data-testid="eye-replay-play"
            className="w-8 h-8 rounded-full bg-gradient-to-br from-indigo-500 to-purple-600 flex items-center justify-center shrink-0 hover:scale-105 transition">
            {replayPlaying
              ? <Pause size={14} weight="fill"/>
              : <Play size={14} weight="fill"/>}
          </button>
          <input
            type="range"
            min={0}
            max={Math.max(0, (replay.frames.length || 1) - 1)}
            value={replayIdx}
            onChange={(e) => { setReplayPlaying(false); setReplayIdx(Number(e.target.value)); }}
            data-testid="eye-replay-slider"
            className="flex-1 accent-purple-500"
          />
          <div className="text-[11px] font-mono text-white/85 tabular-nums shrink-0"
                data-testid="eye-replay-time">
            {replay.frames[replayIdx]?.t
              ? new Date(replay.frames[replayIdx].t).toLocaleString("en-IN", {
                  day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
                })
              : "—"}
          </div>
          <div className="text-[10px] text-white/50">
            step {replay.step_minutes}m · frame {replayIdx + 1}/{replay.frames.length}
          </div>
        </div>
      )}

      {/* ═══ Map + optional side panel ══════════════════════════════ */}
      <div className="flex-1 flex overflow-hidden">
        <div className={selected ? "flex-1" : "w-full"} data-testid="eye-map-container">
          <MapContainer
            center={[center.lat, center.lng]}
            zoom={11}
            style={{ height: "100%", width: "100%", background: "#0F172A" }}
            scrollWheelZoom={true}
            attributionControl={false}
          >
            <TileLayer
              url="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png"
              subdomains="abcd"
            />
            {heatOn && (
              <HeatmapLayer
                points={filtered}
                weightFn={(p) => (
                  p.group === "ambulance" ? 1.0
                  : p.group === "field"    ? 0.9
                  : p.group === "customer" ? 0.75
                  : p.group === "office" || p.group === "gov" ? 0.6
                  : 0.4
                )}
              />
            )}
            {filtered.map(p => {
              const moving = lastPos[p.id]?.moved;
              const color = GROUP_META[p.group]?.color || "#EF4444";
              return (
                <Marker
                  key={p.id}
                  position={[p.lat, p.lng]}
                  icon={makeIcon(color, moving)}
                  eventHandlers={{ click: () => openActor(p) }}
                />
              );
            })}
            {selected && track.length >= 2 && (
              <Polyline
                positions={track.map(t => [t.lat, t.lng])}
                pathOptions={{
                  color: GROUP_META[selected.group]?.color || "#EF4444",
                  weight: 4, opacity: 0.75, dashArray: "8 6",
                }}
              />
            )}
            <FitBounds points={filtered}/>
          </MapContainer>
        </div>

        {selected && (
          <ActorPanel actor={selected} track={track}
                       onClose={() => { setSelected(null); setTrack([]); }}/>
        )}
      </div>
    </div>
  );
}


/* ─── Right-side actor detail panel ────────────────────────────── */
function ActorPanel({ actor, track, onClose }) {
  const g = GROUP_META[actor.group] || {};
  const Icon = g.Icon || User;
  const meta = actor.meta || {};
  return (
    <aside className="w-[320px] shrink-0 border-l border-white/10 bg-[#0B1220] flex flex-col"
            data-testid="eye-actor-panel">
      <div className="flex items-start gap-3 p-4 border-b border-white/10">
        <div className="w-11 h-11 rounded-xl flex items-center justify-center shrink-0 shadow-md"
              style={{ background: g.color || "#334155" }}>
          <Icon size={20} weight="fill" color="white"/>
        </div>
        <div className="flex-1 min-w-0">
          <div className="text-[10px] uppercase tracking-[0.2em] text-white/60 font-bold">
            {g.label || actor.group}
          </div>
          <div className="text-[15px] font-semibold truncate" data-testid="eye-actor-name">
            {actor.name}
          </div>
          <div className="text-[11px] text-white/60 truncate">
            {actor.role}{actor.phone ? ` · ${actor.phone}` : ""}
          </div>
        </div>
        <button onClick={onClose}
                 data-testid="eye-actor-close"
                 className="w-7 h-7 rounded-full bg-white/10 hover:bg-white/20 flex items-center justify-center">
          <X size={12}/>
        </button>
      </div>

      <div className="p-4 space-y-3 text-[12px] overflow-y-auto">
        <MetaRow label="Latitude"  value={actor.lat?.toFixed(5)}/>
        <MetaRow label="Longitude" value={actor.lng?.toFixed(5)}/>
        <MetaRow label="Updated"   value={actor.updated_at
          ? new Date(actor.updated_at).toLocaleString("en-IN") : "—"}/>
        {Object.entries(meta).map(([k, v]) => v !== null && v !== undefined && (
          <MetaRow key={k} label={k.replace(/_/g, " ")}
                    value={Array.isArray(v) ? v.join(", ") : String(v)}/>
        ))}
        <div className="pt-3 border-t border-white/10">
          <div className="text-[10px] uppercase tracking-[0.2em] text-white/60 font-bold mb-1.5">
            Recent breadcrumb ({track.length})
          </div>
          {track.length ? (
            <ul className="space-y-0.5 max-h-56 overflow-y-auto font-mono text-[10px] text-white/70">
              {track.slice(-10).reverse().map((t, i) => (
                <li key={i}>
                  {t.ts ? new Date(t.ts).toLocaleTimeString("en-IN") : "—"} ·
                  {" "}{t.lat?.toFixed(4)}, {t.lng?.toFixed(4)}
                </li>
              ))}
            </ul>
          ) : (
            <div className="text-[11px] text-white/40 italic">No history yet</div>
          )}
        </div>
      </div>
    </aside>
  );
}
function MetaRow({ label, value }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <span className="text-[10px] uppercase tracking-[0.18em] text-white/50 font-bold">{label}</span>
      <span className="font-mono text-[11px] text-white/85 text-right truncate max-w-[62%]">{value}</span>
    </div>
  );
}
