import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  MapPin, Phone, Truck, CheckCircle, Package, Lock, Lightning, Clock,
  ArrowRight, House,
} from "@phosphor-icons/react";
import { staffApi } from "../../lib/staffApi";

const PRIORITY_STYLE = {
  NORMAL: "bg-[#D4E0D1] text-[#1A3317]",
  HIGH: "bg-[#F9E4B7] text-[#7A5A11]",
  URGENT: "bg-[#F4C7B9] text-[#7A2E18]",
  EMERGENCY: "bg-[#F4C7B9] text-[#7A2E18]",
};

export default function StaffTasks() {
  const [tasks, setTasks] = useState([]);
  const [deliveries, setDeliveries] = useState([]);
  const [loading, setLoading] = useState(true);

  const loadDeliveries = () =>
    staffApi.get("/staff-app/deliveries")
      .then((r) => setDeliveries(r.data || []))
      .catch(() => {});
  useEffect(() => {
    Promise.all([
      staffApi.get("/staff-app/tasks").then((r) => setTasks(r.data)),
      loadDeliveries(),
    ]).finally(() => setLoading(false));
  }, []);

  const markDelivered = async (cid) => {
    // Iter 64 — capture live GPS at handover for audit trail + invoice
    // detailed-report directions map.
    let gps = null;
    try {
      gps = await new Promise((resolve) => {
        if (!navigator.geolocation) return resolve(null);
        navigator.geolocation.getCurrentPosition(
          (p) => resolve({
            latitude: p.coords.latitude, longitude: p.coords.longitude,
            accuracy: Math.round(p.coords.accuracy),
          }),
          () => resolve(null),
          { enableHighAccuracy: true, timeout: 8000, maximumAge: 0 },
        );
      });
    } catch { /* no gps, proceed anyway */ }
    const signer = window.prompt("Signed by (name — Customer / Family / Security / Caretaker)");
    if (signer === null) return;
    const payload = { signed_by_name: signer || null,
                       signed_by_relation: "customer", ...(gps || {}) };
    try {
      await staffApi.post(`/staff-app/deliveries/${cid}/complete`, payload);
      loadDeliveries();
    } catch (e) {
      // eslint-disable-next-line no-alert
      alert(e?.response?.data?.detail || "Could not mark delivered");
    }
  };

  const backlog = tasks.filter(
    (t) => t.is_backlog && (t.status === "pending" || t.status === "in_progress"),
  );
  const current = tasks.find(
    (t) => !t.is_backlog && (t.status === "pending" || t.status === "in_progress") && t.is_current,
  );
  const upcoming = tasks.filter(
    (t) =>
      !t.is_backlog &&
      (t.status === "pending" || t.status === "in_progress") &&
      (!current || t.id !== current.id),
  );
  const done = tasks.filter(
    (t) => !t.is_backlog && (t.status === "completed" || t.status === "missed"),
  );

  return (
    <div className="space-y-5" data-testid="staff-tasks">
      <div>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">
          Today · {tasks.length} stop{tasks.length === 1 ? "" : "s"}
        </div>
        <h1 className="font-heading text-xl text-[#1A1A1A]">My route</h1>
      </div>

      {loading && <div className="text-xs text-[#8A8780]">Loading…</div>}
      {!loading && tasks.length === 0 && (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-8 text-center" data-testid="staff-no-tasks">
          <Truck size={30} className="inline-block mb-3 opacity-40" />
          <div className="text-sm text-[#5C5A55]">No tasks assigned today</div>
          <div className="text-xs text-[#8A8780] mt-1">
            Your supervisor will assign your route shortly.
          </div>
        </div>
      )}

      {backlog.length > 0 && (
        <section data-testid="staff-backlog-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#7A2E18] font-semibold mb-2 inline-flex items-center gap-1.5">
            <Clock size={12} weight="fill" />
            Backlog · {backlog.length} pending from earlier days
          </div>
          <div className="space-y-2">
            {backlog.map((t) => <Card key={t.id} t={t} backlog />)}
          </div>
        </section>
      )}

      {/* Iter 60 — Bag delivery challans assigned to this staff. Styled
          in blue to visually distinguish from waste-collection tasks. */}
      {deliveries.length > 0 && (
        <section data-testid="staff-deliveries">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#0D47A1] font-semibold mb-2 inline-flex items-center gap-1.5">
            <Package size={12} weight="fill" />
            Bag deliveries · {deliveries.length}
          </div>
          <div className="space-y-2">
            {deliveries.map((d) => (
              <div key={d.id} data-testid={`staff-delivery-${d.id}`}
                   className="bg-[#DDE9F6]/40 border border-[#BBDEFB] rounded-lg p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex-1 min-w-0">
                    <div className="text-[10px] text-[#0D47A1] font-mono">{d.challan_no}</div>
                    <div className="font-semibold text-sm text-[#1A1A1A] truncate">
                      {d.customer_name || "—"}
                    </div>
                    <div className="text-[11px] text-[#5C5A55] mt-0.5">
                      {d.waste_category}
                      {d.colour_code ? ` · ${d.colour_code.toUpperCase()}` : ""}
                      {" · "}{d.count} bags{" · "}₹{(d.total_cost || 0).toFixed(2)}
                    </div>
                    <div className="text-[11px] text-[#5C5A55]">
                      {d.customer_phone || ""}{d.customer_address ? ` · ${d.customer_address}` : ""}
                    </div>
                    {/* Iter 64 — show QR bag range for staff verification */}
                    {d.first_code && (
                      <div className="text-[10px] text-[#0D47A1] font-mono mt-1 bg-white/60 rounded px-1.5 py-0.5 inline-block">
                        {d.first_code} → {d.last_code}
                      </div>
                    )}
                  </div>
                  <button onClick={() => markDelivered(d.id)}
                          data-testid={`staff-delivery-complete-${d.id}`}
                          className="h-9 px-3 bg-[#0D47A1] hover:bg-[#0B3B85] text-white text-xs rounded font-medium inline-flex items-center gap-1 flex-shrink-0">
                    <CheckCircle size={12} weight="fill"/>Delivered
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {current && (
        <section data-testid="staff-current-task">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#2D5A27] font-semibold mb-2 inline-flex items-center gap-1.5">
            <Lightning size={12} weight="fill" />
            Current job
          </div>
          <Card t={current} primary />
        </section>
      )}

      {upcoming.length > 0 && (
        <section data-testid="staff-upcoming-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">
            Upcoming queue · {upcoming.length}
          </div>
          <div className="space-y-2">
            {upcoming.map((t) => <Card key={t.id} t={t} locked />)}
          </div>
        </section>
      )}

      {done.length > 0 && (
        <section data-testid="staff-done-tasks">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">
            Completed · {done.length}
          </div>
          <div className="space-y-2">
            {done.map((t) => <Card key={t.id} t={t} muted />)}
          </div>
        </section>
      )}
    </div>
  );
}

const Card = ({ t, primary, locked, muted, backlog }) => {
  const c = t.customer || {};
  const isLocked = locked && t.locked;
  const cardCls = primary
    ? "bg-white border-2 border-[#2D5A27] shadow-sm hover:shadow-md"
    : backlog
      ? "bg-[#F9EDE7] border border-[#F4C7B9] hover:border-[#C25D38]"
      : isLocked
        ? "bg-[#F7F6F2] border border-dashed border-[#E5E2D9] opacity-80"
        : muted
          ? "bg-white border border-[#E5E2D9] opacity-75"
          : "bg-white border border-[#E5E2D9] hover:border-[#2D5A27]";
  const Inner = (
    <div className={`block rounded-lg p-4 transition-all ${cardCls}`}>
      <div className="flex items-start gap-3">
        <div className={`w-10 h-10 rounded-md flex items-center justify-center shrink-0 ${primary ? "bg-[#2D5A27] text-white" : isLocked ? "bg-[#E5E2D9]" : "bg-[#D4E0D1]"}`}>
          {isLocked ? (
            <Lock size={16} color="#5C5A55" weight="fill" />
          ) : t.status === "completed" ? (
            <CheckCircle size={16} color="#2D5A27" weight="fill" />
          ) : t.status === "in_progress" ? (
            <Truck size={16} color={primary ? "white" : "#2D5A27"} weight="fill" />
          ) : (
            <Package size={16} color={primary ? "white" : "#2D5A27"} weight="fill" />
          )}
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-mono text-[10px] text-[#8A8780]">
              #{t.sequence ?? "—"}
            </span>
            {t.sr_priority && (
              <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded font-semibold ${PRIORITY_STYLE[t.sr_priority] || "bg-[#E5E2D9]"}`}>
                {t.sr_priority}
              </span>
            )}
            {t.sr_service_category_type === "drop" ? (
              <span className="text-[9px] uppercase tracking-[0.16em] text-[#5C5A55] inline-flex items-center gap-0.5">
                <Truck size={9} />Drop
              </span>
            ) : (
              <span className="text-[9px] uppercase tracking-[0.16em] text-[#5C5A55] inline-flex items-center gap-0.5">
                <House size={9} />Home
              </span>
            )}
            {t.bags_count > 0 && (
              <span className="text-[10px] text-[#2D5A27] font-semibold">
                · {t.bags_count} bag{t.bags_count > 1 ? "s" : ""}
              </span>
            )}
            {/* Iter 66 — count only non-delivered attached challans so
                the badge stays honest after partial handovers. */}
            {t.has_attached_delivery && (t.attached_deliveries || []).filter(d => d.status !== "delivered").length > 0 && (
              <span className="text-[9px] uppercase tracking-[0.16em] px-1.5 py-0.5 rounded font-semibold bg-[#DDE9F6] text-[#0D47A1] inline-flex items-center gap-1"
                    data-testid={`task-delivery-badge-${t.id}`}>
                <Package size={9} weight="fill"/>
                +{(t.attached_deliveries || []).filter(d => d.status !== "delivered").reduce((n, d) => n + (d.count || 0), 0)} to deliver
              </span>
            )}
            {backlog && t.date && (
              <span className="text-[9px] uppercase tracking-[0.16em] text-[#7A2E18] font-semibold ml-1">
                {t.date}
              </span>
            )}
            {isLocked && (
              <span className="ml-auto text-[9px] uppercase tracking-[0.18em] text-[#8A8780] font-semibold inline-flex items-center gap-1">
                <Lock size={9} weight="fill" />Locked
              </span>
            )}
          </div>
          <div className={`mt-1 truncate ${primary ? "font-heading text-lg" : "font-heading text-base"}`}>
            {c.name || "Unknown"}
          </div>
          {c.address && (
            <div className="text-xs text-[#5C5A55] mt-0.5 truncate flex items-center gap-1">
              <MapPin size={10} />
              {c.landmark ? `${c.landmark} · ` : ""}{c.address}
            </div>
          )}
          {c.phone && !isLocked && (
            <div className="text-xs text-[#2D5A27] mt-1 font-mono flex items-center gap-1">
              <Phone size={10} weight="fill" />{c.phone}
            </div>
          )}
          {t.sr_package_name && (
            <div className="text-[10px] text-[#5C5A55] mt-1 inline-flex items-center gap-1">
              <Package size={10} />Package: <strong className="text-[#1A1A1A]">{t.sr_package_name}</strong>
              {t.sr_waste_category && (
                <span className="text-[#8A8780]">· {t.sr_waste_category}</span>
              )}
            </div>
          )}
          {primary && (
            <div className="mt-3 inline-flex items-center gap-1 text-[11px] text-[#2D5A27] font-semibold">
              Start collection <ArrowRight size={11} weight="bold" />
            </div>
          )}
          {muted && t.completed_at && (
            <div className="text-[10px] text-[#8A8780] mt-1 inline-flex items-center gap-1">
              <Clock size={9} />Completed {new Date(t.completed_at).toLocaleTimeString()}
              {t.draft_invoice_no && (
                <span className="text-[#2D5A27] font-mono ml-1">· {t.draft_invoice_no}</span>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
  if (isLocked) {
    return (
      <div data-testid={`staff-task-${t.id}`} className="cursor-not-allowed">
        {Inner}
      </div>
    );
  }
  return (
    <Link to={`/staff-app/tasks/${t.id}`} data-testid={`staff-task-${t.id}`}>
      {Inner}
    </Link>
  );
};
