import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import {
  Play, Stop, CheckCircle, Truck, Scales, Package, ListChecks,
  ArrowRight, Warning, Clock, Coffee, ArrowClockwise,
} from "@phosphor-icons/react";
import { staffApi, getGps, formatStaffErr } from "../../lib/staffApi";

function fmtMs(ms) {
  if (!ms || ms < 0) return "0h 0m";
  const h = Math.floor(ms / 3_600_000);
  const m = Math.floor((ms % 3_600_000) / 60_000);
  return `${h}h ${m}m`;
}

export default function StaffDuty() {
  const [s, setS] = useState(null);
  const [ws, setWs] = useState(null); // workforce session
  const [busy, setBusy] = useState(false);
  const [endOpen, setEndOpen] = useState(false);
  const [endNotes, setEndNotes] = useState("");

  const load = async () => {
    try {
      const [r1, r2] = await Promise.all([
        staffApi.get("/staff-app/summary"),
        staffApi.get("/workforce/duty/current"),
      ]);
      setS(r1.data);
      setWs(r2.data);
    } catch (err) {
      // Silent — polled every 30s, a transient network blip must not spam UI.
      if (process.env.NODE_ENV !== "production") {
        console.debug("[staff] duty summary load failed:", err?.message || err);
      }
    }
  };
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    // Heartbeat every 30s while session is active — enables idle detection
    const hb = setInterval(async () => {
      try {
        const gps = await getGps().catch(() => ({ latitude: 0, longitude: 0 }));
        await staffApi.post("/staff-app/ping", {
          latitude: gps.latitude, longitude: gps.longitude, activity: "active",
        });
      } catch (err) {
        if (process.env.NODE_ENV !== "production") {
          console.debug("[staff] heartbeat ping failed:", err?.message || err);
        }
      }
    }, 30000);
    return () => { clearInterval(t); clearInterval(hb); };
  }, []);

  const start = async () => {
    setBusy(true);
    try {
      const gps = await getGps().catch(() => ({ latitude: 0, longitude: 0 }));
      await staffApi.post("/staff-app/start-duty", { latitude: gps.latitude, longitude: gps.longitude });
      toast.success("Duty started");
      load();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  const takeBreak = async () => {
    setBusy(true);
    try {
      await staffApi.post("/staff-app/break");
      toast.success("Break started");
      load();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  const resume = async () => {
    setBusy(true);
    try {
      await staffApi.post("/staff-app/resume");
      toast.success("Back to duty");
      load();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  const end = async () => {
    setBusy(true);
    try {
      const gps = await getGps().catch(() => ({ latitude: 0, longitude: 0 }));
      const r = await staffApi.post("/staff-app/end-duty", {
        latitude: gps.latitude, longitude: gps.longitude, notes: endNotes,
      });
      toast.success(`Duty ended · ${r.data.bags} bags · ${r.data.total_kg} kg`);
      setEndOpen(false); setEndNotes("");
      load();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  if (!s) return <div className="text-sm text-[#8A8780]">Loading…</div>;
  const onDuty = s.duty && s.duty.start_at && !s.duty.end_at;
  const endedToday = s.duty && s.duty.start_at && s.duty.end_at;
  const dutyState = ws?.status || (onDuty ? "ON_DUTY_ACTIVE" : "OFF_DUTY");
  const onBreak = dutyState === "ON_BREAK";

  return (
    <div className="space-y-5" data-testid="staff-duty">
      {/* Duty status hero */}
      <div className={`rounded-xl p-5 relative overflow-hidden ${onDuty && !onBreak ? "bg-[#2D5A27] text-white" : onBreak ? "bg-[#C89E3E] text-white" : endedToday ? "bg-[#E5E2D9]" : "bg-white border border-[#E5E2D9]"}`} data-testid="duty-hero">
        <div className="text-[10px] uppercase tracking-[0.24em] opacity-80">
          {onBreak ? "On break" : onDuty ? "On duty" : endedToday ? "Duty ended" : "Ready to start"}
        </div>
        <div className="font-heading text-3xl mt-1">
          {onBreak ? "Taking a break" : onDuty ? "Let's roll." : endedToday ? "Well done!" : "Start your day"}
        </div>
        {onDuty && s.duty?.start_at && (
          <div className="text-xs opacity-80 mt-1 flex items-center gap-1.5">
            <Clock size={12} /> Started {new Date(s.duty.start_at).toLocaleTimeString()}
          </div>
        )}

        {ws && (
          <div className="grid grid-cols-3 gap-3 mt-4" data-testid="duty-session-kpis">
            <TinyKpi label="Active" v={fmtMs(ws.active_ms)} inverse={onDuty || onBreak}/>
            <TinyKpi label="Break" v={fmtMs(ws.break_ms)} inverse={onDuty || onBreak}/>
            <TinyKpi label="Idle" v={fmtMs(ws.inactive_ms)} inverse={onDuty || onBreak}/>
          </div>
        )}

        {!onDuty && !endedToday && (
          <button onClick={start} disabled={busy} data-testid="btn-start-duty"
                  className="mt-5 w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <Play size={14} weight="fill" />{busy ? "Starting…" : "Start duty"}
          </button>
        )}
        {onDuty && !onBreak && (
          <div className="flex gap-2 mt-5">
            <button onClick={takeBreak} disabled={busy} data-testid="btn-break"
                    className="flex-1 h-12 bg-white/15 hover:bg-white/25 text-white border border-white/20 rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
              <Coffee size={14}/>{busy ? "…" : "Break"}
            </button>
            <button onClick={() => setEndOpen(true)} data-testid="btn-end-duty"
                    className="flex-1 h-12 bg-white/15 hover:bg-white/25 text-white border border-white/20 rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
              <Stop size={14} weight="fill" />End
            </button>
          </div>
        )}
        {onBreak && (
          <button onClick={resume} disabled={busy} data-testid="btn-resume"
                  className="mt-5 w-full h-12 bg-white/25 hover:bg-white/35 text-white border border-white/30 rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <ArrowClockwise size={14} weight="bold"/>{busy ? "…" : "Resume duty"}
          </button>
        )}
        {endedToday && (
          <div className="mt-4 text-xs opacity-70">
            Started {new Date(s.duty.start_at).toLocaleTimeString()} · Ended {new Date(s.duty.end_at).toLocaleTimeString()}
          </div>
        )}
      </div>

      {/* Task KPIs */}
      <div className="grid grid-cols-3 gap-3" data-testid="staff-kpis">
        <Kpi icon={ListChecks} label="Tasks" value={`${s.tasks.done}/${s.tasks.total}`} sub="today" />
        <Kpi icon={Package} label="Bags" value={s.bags_collected} sub="today" />
        <Kpi icon={Scales} label="Weight" value={`${s.kg_collected}`} sub="kg" />
      </div>

      {/* Pending / In-progress tasks alerts */}
      {s.tasks.in_progress > 0 && (
        <Link to="/staff-app/tasks" className="block">
          <div className="bg-white border border-[#F9E4B7] rounded-lg p-4 flex items-center gap-3" data-testid="staff-wip-alert">
            <div className="w-10 h-10 rounded-md bg-[#F9E4B7]/60 flex items-center justify-center">
              <Truck size={18} color="#7A5A11" weight="fill" />
            </div>
            <div className="flex-1">
              <div className="text-[11px] uppercase tracking-[0.18em] text-[#7A5A11]">In progress</div>
              <div className="text-sm font-medium">{s.tasks.in_progress} pickup{s.tasks.in_progress > 1 ? "s" : ""} to finish</div>
            </div>
            <ArrowRight size={16} weight="bold" className="text-[#5C5A55]" />
          </div>
        </Link>
      )}
      {s.tasks.pending > 0 && onDuty && (
        <Link to="/staff-app/tasks" className="block">
          <div className="bg-white border border-[#E5E2D9] rounded-lg p-4 flex items-center gap-3">
            <div className="w-10 h-10 rounded-md bg-[#D4E0D1] flex items-center justify-center">
              <ListChecks size={18} color="#2D5A27" weight="fill" />
            </div>
            <div className="flex-1">
              <div className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55]">Pending</div>
              <div className="text-sm font-medium">{s.tasks.pending} pickups queued</div>
            </div>
            <ArrowRight size={16} weight="bold" className="text-[#5C5A55]" />
          </div>
        </Link>
      )}

      {!onDuty && s.tasks.total > 0 && !endedToday && (
        <div className="bg-[#F9E4B7]/40 border border-[#F9E4B7] rounded-lg p-4 text-sm text-[#7A5A11] flex items-start gap-2" data-testid="duty-required-alert">
          <Warning size={16} className="mt-0.5 shrink-0" />
          <div>
            You have <strong>{s.tasks.total}</strong> task{s.tasks.total > 1 ? "s" : ""} assigned today. Start duty first to begin collection.
          </div>
        </div>
      )}

      {/* End duty modal */}
      {endOpen && (
        <div className="fixed inset-0 z-40 bg-black/50 flex items-end sm:items-center justify-center" onClick={() => setEndOpen(false)}>
          <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5" onClick={(e) => e.stopPropagation()}>
            <div className="font-heading text-lg mb-2">End duty?</div>
            <div className="text-sm text-[#5C5A55] mb-4">
              You collected <strong>{s.bags_collected}</strong> bags · <strong>{s.kg_collected} kg</strong> today.
            </div>
            <textarea
              data-testid="end-duty-notes"
              value={endNotes}
              onChange={(e) => setEndNotes(e.target.value)}
              placeholder="Notes (optional): e.g., vehicle issue, pending drop-off…"
              rows={3}
              className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"
            />
            <div className="flex gap-2 mt-4">
              <button onClick={() => setEndOpen(false)} className="flex-1 h-11 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
              <button onClick={end} disabled={busy} data-testid="btn-end-duty-confirm"
                      className="flex-1 h-11 bg-[#C25D38] hover:bg-[#A64D2E] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
                <CheckCircle size={14} weight="bold" />{busy ? "Ending…" : "Confirm end"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const Kpi = ({ icon: Icon, label, value, sub }) => (
  <div className="bg-white border border-[#E5E2D9] rounded-lg p-3">
    <Icon size={16} color="#5C5A55" weight="duotone" />
    <div className="font-heading text-2xl mt-1.5 leading-tight">{value}</div>
    <div className="text-[9px] uppercase tracking-[0.18em] text-[#8A8780]">{label} · {sub}</div>
  </div>
);

const TinyKpi = ({ label, v, inverse }) => (
  <div className={`${inverse ? "bg-white/15 border-white/20 text-white" : "bg-white border-[#E5E2D9]"} border rounded px-2 py-1.5`}>
    <div className="text-[9px] uppercase tracking-[0.18em] opacity-70">{label}</div>
    <div className="font-mono text-xs font-semibold">{v}</div>
  </div>
);
