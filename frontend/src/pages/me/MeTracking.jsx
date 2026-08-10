import React, { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { custApi } from "../../lib/customerApi";
import { ArrowLeft, Truck, MapPin, User, Phone, Clock, CheckCircle, Circle } from "@phosphor-icons/react";

const STATUS_STEPS = ["pending", "in_progress", "completed"];
const STATUS_LABEL = {
  pending: "Scheduled",
  in_progress: "Out for pickup",
  completed: "Completed",
  missed: "Missed",
};
const STATUS_STYLE = {
  pending: "bg-[#F9E4B7] text-[#7A5A11]",
  in_progress: "bg-[#FEE2E2] text-[#7F1D1D]",
  completed: "bg-[#E5E2D9] text-[#5C5A55]",
  missed: "bg-[#F4C7B9] text-[#7A2E18]",
};

export function MeTrackingList() {
  const [tasks, setTasks] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    custApi.get("/me/tasks").then((r) => setTasks(r.data)).finally(() => setLoading(false));
  }, []);

  return (
    <div className="space-y-5 px-4 py-4" data-testid="me-tracking-list">
      <div>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Tracking</div>
        <h1 className="font-heading text-xl text-[#1A1A1A]">My pickups</h1>
      </div>
      {loading && <div className="text-xs text-[#8A8780]">Loading…</div>}
      {!loading && tasks.length === 0 && (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-8 text-center">
          <Truck size={30} className="inline-block mb-3 opacity-40" />
          <div className="text-sm text-[#5C5A55]">No pickups yet</div>
          <div className="text-xs text-[#8A8780] mt-1">Your collection history will appear here.</div>
        </div>
      )}
      <div className="space-y-2">
        {tasks.map((t) => (
          <Link to={`/me/tracking/${t.id}`} key={t.id}
                className="bg-white border border-[#E5E2D9] rounded-lg p-4 block hover:border-[#DC2626] transition-colors"
                data-testid={`me-task-${t.id}`}>
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-md bg-[#FEE2E2] flex items-center justify-center">
                <Truck size={16} color="#DC2626" weight="fill" />
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[t.status] || "bg-[#E5E2D9]"}`}>
                    {STATUS_LABEL[t.status] || t.status}
                  </span>
                  <span className="font-mono text-[11px] text-[#5C5A55]">{t.date}</span>
                </div>
                <div className="text-xs text-[#8A8780] mt-1">
                  {t.assigned_staff_id ? "Staff assigned" : "Awaiting assignment"}
                </div>
              </div>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}

export default function MeTracking() {
  const { id } = useParams();
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    let timer;
    const load = () => {
      custApi.get(`/me/tasks/${id}/tracking`)
        .then((r) => setData(r.data))
        .catch((e) => setErr(e?.response?.data?.detail || "Unable to load"));
    };
    load();
    timer = setInterval(load, 20000); // poll every 20s
    return () => clearInterval(timer);
  }, [id]);

  if (err) return (
    <div>
      <Link to="/me/tracking" className="text-xs text-[#DC2626] inline-flex items-center gap-1"><ArrowLeft size={12} />Back</Link>
      <div className="mt-4 text-sm text-[#C25D38]">{err}</div>
    </div>
  );
  if (!data) return <div className="text-sm text-[#8A8780]">Loading…</div>;

  // Pending-scheduling state — SR exists but no task yet
  if (data.pending_scheduling || !data.task) {
    const sr = data.service_request || {};
    return (
      <div className="space-y-5" data-testid="me-tracking-pending">
        <Link to="/me/requests" className="text-xs text-[#DC2626] inline-flex items-center gap-1">
          <ArrowLeft size={12} /> All requests
        </Link>
        <div className="rounded-2xl bg-gradient-to-br from-[#FFF8E6] to-[#FCEDBF] border border-[#F9E4B7] p-5">
          <div className="flex items-center gap-3">
            <div className="w-12 h-12 rounded-full bg-white flex items-center justify-center shadow-sm">
              <Clock size={22} weight="fill" className="text-[#B45309]"/>
            </div>
            <div className="min-w-0 flex-1">
              <div className="text-[10px] uppercase tracking-[0.22em] text-[#7A5A11] font-bold">Pending review</div>
              <div className="font-heading text-lg text-[#111827] mt-0.5">Awaiting scheduling</div>
            </div>
          </div>
          <div className="mt-4 text-sm text-[#5C5A55] leading-relaxed">
            {data.message || "Your request is pending review and scheduling. You'll see live tracking here once a pickup is assigned."}
          </div>
          {sr.request_no && (
            <div className="mt-4 bg-white rounded-md border border-[#F9E4B7] px-3 py-2 flex items-center justify-between">
              <div>
                <div className="text-[9px] uppercase tracking-[0.2em] text-[#8A8780]">Request No.</div>
                <div className="font-mono text-sm text-[#DC2626] font-bold">{sr.request_no}</div>
              </div>
              {sr.status && (
                <span className="text-[9px] px-2 py-0.5 rounded uppercase tracking-wider bg-[#FEE2E2] text-[#7F1D1D]">
                  {sr.status}
                </span>
              )}
            </div>
          )}
        </div>
        <div className="text-[11px] text-center text-[#8A8780] italic">
          This page updates automatically every 20 seconds.
        </div>
      </div>
    );
  }

  const task = data.task;
  const currentStep = STATUS_STEPS.indexOf(task.status);

  return (
    <div className="space-y-5" data-testid="me-tracking-detail">
      <Link to="/me/tracking" className="text-xs text-[#DC2626] inline-flex items-center gap-1">
        <ArrowLeft size={12} /> All pickups
      </Link>

      <div className="bg-white border border-[#E5E2D9] rounded-lg p-5">
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Pickup on</div>
        <div className="font-heading text-xl mt-0.5">{task.date}</div>
        <div className="mt-2">
          <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[task.status]}`}>
            {STATUS_LABEL[task.status] || task.status}
          </span>
        </div>

        {/* Steps */}
        <div className="mt-5 space-y-3" data-testid="me-tracking-steps">
          {STATUS_STEPS.map((s, i) => {
            const done = i <= currentStep;
            return (
              <div key={s} className="flex items-center gap-3">
                {done ? <CheckCircle size={18} color="#DC2626" weight="fill" />
                     : <Circle size={18} color="#8A8780" />}
                <div className={`text-sm ${done ? "text-[#1A1A1A] font-medium" : "text-[#8A8780]"}`}>
                  {STATUS_LABEL[s]}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Staff + ETA */}
      {data.staff && (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-5" data-testid="me-staff-card">
          <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Assigned collector</div>
          <div className="mt-2 flex items-start gap-3">
            <div className="w-11 h-11 rounded-full bg-[#F7F6F2] border border-[#E5E2D9] flex items-center justify-center">
              <User size={18} color="#DC2626" weight="duotone" />
            </div>
            <div className="flex-1">
              <div className="font-heading text-lg leading-tight">{data.staff.name}</div>
              <div className="text-xs text-[#5C5A55] capitalize">{data.staff.role?.replace("_", " ")}</div>
              {data.staff.phone && (
                <a href={`tel:${data.staff.phone}`} className="mt-2 inline-flex items-center gap-1.5 text-xs text-[#DC2626] font-medium">
                  <Phone size={12} weight="fill" /> {data.staff.phone}
                </a>
              )}
            </div>
          </div>

          {data.eta_minutes != null && (
            <div className="mt-4 border-t border-[#E5E2D9] pt-4 grid grid-cols-2 gap-3">
              <div>
                <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Distance</div>
                <div className="font-heading text-xl" data-testid="me-distance">{data.distance_km} km</div>
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">ETA</div>
                <div className="font-heading text-xl text-[#DC2626]" data-testid="me-eta">~{data.eta_minutes} min</div>
              </div>
            </div>
          )}

          {data.staff_location && (
            <div className="mt-3 flex items-center gap-2 text-[11px] text-[#8A8780]">
              <MapPin size={12} /> Last location update: {new Date(data.staff_location.updated_at).toLocaleTimeString()}
              <Clock size={12} className="ml-1" /> auto-refresh 20s
            </div>
          )}
        </div>
      )}

      {!data.staff && task.status !== "completed" && (
        <div className="bg-[#F9E4B7]/40 border border-[#F9E4B7] rounded-lg p-4 text-sm text-[#7A5A11]" data-testid="me-no-staff">
          Staff is being assigned. You'll see their details here once on the way.
        </div>
      )}
    </div>
  );
}
