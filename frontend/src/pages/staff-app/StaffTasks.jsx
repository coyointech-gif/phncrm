import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { MapPin, Phone, Truck, CheckCircle, Package } from "@phosphor-icons/react";
import { staffApi } from "../../lib/staffApi";

const STATUS_STYLE = {
  pending: "bg-[#F9E4B7] text-[#7A5A11]",
  in_progress: "bg-[#D4E0D1] text-[#1A3317]",
  completed: "bg-[#E5E2D9] text-[#5C5A55]",
  missed: "bg-[#F4C7B9] text-[#7A2E18]",
};

export default function StaffTasks() {
  const [tasks, setTasks] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    staffApi.get("/staff-app/tasks")
      .then((r) => setTasks(r.data))
      .finally(() => setLoading(false));
  }, []);

  const pending = tasks.filter((t) => t.status === "pending");
  const inProg = tasks.filter((t) => t.status === "in_progress");
  const done = tasks.filter((t) => t.status === "completed" || t.status === "missed");

  return (
    <div className="space-y-5" data-testid="staff-tasks">
      <div>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Today</div>
        <h1 className="font-heading text-xl text-[#1A1A1A]">My pickups</h1>
      </div>

      {loading && <div className="text-xs text-[#8A8780]">Loading…</div>}
      {!loading && tasks.length === 0 && (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-8 text-center">
          <Truck size={30} className="inline-block mb-3 opacity-40" />
          <div className="text-sm text-[#5C5A55]">No tasks assigned today</div>
          <div className="text-xs text-[#8A8780] mt-1">Check back later — your supervisor will assign.</div>
        </div>
      )}

      {inProg.length > 0 && <Section title="In progress" tasks={inProg} />}
      {pending.length > 0 && <Section title="Pending" tasks={pending} />}
      {done.length > 0 && <Section title="Done" tasks={done} muted />}
    </div>
  );
}

const Section = ({ title, tasks, muted }) => (
  <section>
    <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">{title} <span className="text-[#8A8780]">· {tasks.length}</span></div>
    <div className="space-y-2">
      {tasks.map((t) => (
        <Link to={`/staff-app/tasks/${t.id}`} key={t.id}
              className={`block bg-white border border-[#E5E2D9] rounded-lg p-4 ${muted ? "opacity-80" : "hover:border-[#2D5A27]"} transition-colors`}
              data-testid={`staff-task-${t.id}`}>
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-md bg-[#D4E0D1] flex items-center justify-center shrink-0">
              {t.status === "completed" ? <CheckCircle size={16} color="#2D5A27" weight="fill" />
                : t.status === "in_progress" ? <Truck size={16} color="#2D5A27" weight="fill" />
                : <Package size={16} color="#2D5A27" weight="fill" />}
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-mono text-[10px] text-[#8A8780]">#{t.sequence || "—"}</span>
                <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[t.status] || "bg-[#E5E2D9]"}`}>
                  {t.status.replace("_", " ")}
                </span>
                {t.bags_count > 0 && (
                  <span className="text-[10px] text-[#2D5A27] font-semibold">· {t.bags_count} bag{t.bags_count > 1 ? "s" : ""}</span>
                )}
              </div>
              <div className="font-heading text-base mt-1 truncate">{t.customer?.name || "Unknown"}</div>
              {t.customer?.address && (
                <div className="text-xs text-[#5C5A55] mt-0.5 truncate flex items-center gap-1">
                  <MapPin size={10} />{t.customer.landmark ? `${t.customer.landmark} · ` : ""}{t.customer.address}
                </div>
              )}
              {t.customer?.phone && (
                <div className="text-xs text-[#2D5A27] mt-1 font-mono flex items-center gap-1">
                  <Phone size={10} weight="fill" />{t.customer.phone}
                </div>
              )}
              {t.nav_url && (
                <a href={t.nav_url} target="_blank" rel="noreferrer"
                   onClick={(e) => e.stopPropagation()}
                   data-testid={`staff-nav-${t.id}`}
                   className="inline-flex items-center gap-1 mt-2 px-2 py-1 bg-[#2D5A27] text-white rounded text-[11px] font-medium">
                  <MapPin size={10} weight="fill" />Navigate
                </a>
              )}
            </div>
          </div>
        </Link>
      ))}
    </div>
  </section>
);
