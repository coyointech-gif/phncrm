import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Pulse, CheckCircle, Clock, XCircle, Users, Bell, MapPin, ArrowsClockwise,
} from "@phosphor-icons/react";
import { MapContainer, TileLayer, Marker, Popup } from "react-leaflet";
import L from "leaflet";

delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
  iconRetinaUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png",
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
});

const SEV_STYLE = {
  high: "bg-[#F4C7B9] text-[#7A2E18]",
  medium: "bg-[#F9E4B7] text-[#7A5A11]",
  low: "bg-[#E5E2D9] text-[#5C5A55]",
};

export default function LiveDashboard() {
  const [kpi, setKpi] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [locations, setLocations] = useState([]);
  const [tick, setTick] = useState(0);

  const load = async () => {
    try {
      const [k, a, l] = await Promise.all([
        api.get("/live/kpis"), api.get("/alerts?status=open"), api.get("/live/staff-locations"),
      ]);
      setKpi(k.data); setAlerts(a.data); setLocations(l.data);
    } catch (e) { console.error(e); }
  };
  useEffect(() => {
    load();
    const id = setInterval(() => { setTick(t=>t+1); load(); }, 15000);
    return () => clearInterval(id);
  }, []);

  const ack = async (id, status) => {
    try { await api.post(`/alerts/${id}/ack`, { status }); toast.success("Alert " + status); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };

  const mapCenter = locations.length > 0
    ? [locations[0].latitude, locations[0].longitude]
    : [9.9312, 76.2673]; // Kochi

  return (
    <AppShell title="Live Operations" subtitle="Module 6"
      actions={
        <div className="flex items-center gap-2 text-xs text-[#5C5A55]">
          <span className="w-2 h-2 rounded-full bg-[#2D5A27] animate-pulse"/>
          Live · auto-refresh 15s · tick #{tick}
          <button onClick={load} className="h-9 px-3 border border-[#E5E2D9] rounded-md inline-flex items-center gap-1.5 ml-2"><ArrowsClockwise size={12}/>Refresh</button>
        </div>
      }
    >
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4" data-testid="live-kpis">
        <Kpi label="Tasks today" value={kpi?.total_tasks} icon={Pulse}/>
        <Kpi label="Completed" value={kpi?.completed} accent icon={CheckCircle}/>
        <Kpi label="Completion %" value={kpi ? `${kpi.completion_pct}%` : "—"} icon={Pulse}/>
        <Kpi label="Missed" value={kpi?.missed} danger icon={XCircle}/>
        <Kpi label="On duty staff" value={kpi?.on_duty} icon={Users}/>
        <Kpi label="Active staff" value={kpi?.active_staff} icon={Users}/>
        <Kpi label="Open alerts" value={kpi?.alerts_open} danger icon={Bell}/>
        <Kpi label="In progress" value={kpi?.in_progress} icon={Clock}/>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mt-6">
        <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md overflow-hidden">
          <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-2">
            <MapPin size={16} color="#2D5A27" weight="fill"/>
            <div className="font-heading">Staff live map</div>
            <div className="flex-1"/>
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">{locations.length} active</div>
          </div>
          <div className="h-[440px]" data-testid="live-map">
            <MapContainer center={mapCenter} zoom={11} style={{ height: "100%", width: "100%" }}>
              <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution='&copy; OSM'/>
              {locations.map(loc => (
                <Marker key={loc.staff_id} position={[loc.latitude, loc.longitude]}>
                  <Popup>
                    <div className="font-medium">{loc.staff_name}</div>
                    <div className="text-xs text-[#5C5A55]">{loc.role} · {loc.activity}</div>
                    <div className="text-xs font-mono text-[#8A8780] mt-1">{loc.latitude.toFixed(4)}, {loc.longitude.toFixed(4)}</div>
                  </Popup>
                </Marker>
              ))}
            </MapContainer>
          </div>
          {locations.length === 0 && (
            <div className="px-6 py-3 text-xs text-[#8A8780] bg-[#F7F6F2] border-t border-[#E5E2D9]">
              No live pings yet. Use POST /api/live/ping (or the upcoming staff mobile app) to send locations.
            </div>
          )}
        </div>

        <div className="bg-white border border-[#E5E2D9] rounded-md">
          <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-2">
            <Bell size={16} color="#C25D38" weight="fill"/>
            <div className="font-heading">Alerts</div>
          </div>
          <div className="divide-y divide-[#E5E2D9] max-h-[440px] overflow-y-auto" data-testid="alerts-list">
            {alerts.length === 0 && <div className="px-6 py-10 text-center text-sm text-[#8A8780]">All clear.</div>}
            {alerts.map(a => (
              <div key={a.id} className="px-6 py-3" data-testid={`alert-${a.id}`}>
                <div className="flex items-center justify-between gap-3">
                  <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${SEV_STYLE[a.severity] || SEV_STYLE.low}`}>{a.severity}</span>
                  <span className="text-[10px] text-[#8A8780] font-mono">{new Date(a.created_at).toLocaleTimeString()}</span>
                </div>
                <div className="text-sm mt-1.5 text-[#1A1A1A]">{a.message}</div>
                <div className="text-[11px] text-[#8A8780] mt-0.5 font-mono">{a.type}</div>
                <div className="flex gap-3 mt-2 text-xs">
                  <button onClick={() => ack(a.id, "acknowledged")} className="text-[#2D5A27]">Acknowledge</button>
                  <button onClick={() => ack(a.id, "closed")} className="text-[#C25D38]">Close</button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </AppShell>
  );
}

const Kpi = ({ label, value, icon: Icon, accent, danger }) => (
  <div className="stat-card">
    <div className="flex items-start justify-between">
      <div className={`w-9 h-9 rounded-md flex items-center justify-center ${danger ? "bg-[#C25D38]/10" : accent ? "bg-[#2D5A27]/12" : "bg-[#F7F6F2]"}`}>
        <Icon size={18} color={danger ? "#C25D38" : "#2D5A27"} weight="duotone"/>
      </div>
    </div>
    <div className="mt-6">
      <div className="font-heading text-3xl">{value ?? "—"}</div>
      <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mt-1">{label}</div>
    </div>
  </div>
);
