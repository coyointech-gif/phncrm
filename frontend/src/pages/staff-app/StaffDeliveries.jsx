import React, { useEffect, useState, useCallback } from "react";
import {
  MapPin, Phone, Package, CheckCircle, Clock, ArrowsClockwise,
} from "@phosphor-icons/react";
import { staffApi } from "../../lib/staffApi";

const COLOR_SWATCH = {
  yellow: "#F5C518", blue: "#1E5FA0", red: "#C0392B",
  white: "#F4F4F4", black: "#1A1A1A", grey: "#7A7A7A",
};

function todayIsoLocal() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export default function StaffDeliveries() {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState(null);

  const load = useCallback(async () => {
    try {
      const r = await staffApi.get("/staff-app/deliveries");
      setRows(r.data || []);
    } catch {
      setRows([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const markDelivered = async (cid) => {
    // capture GPS at handover for audit trail + invoice map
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
    const signer = window.prompt(
      "Signed by (name — Customer / Family / Security / Caretaker)",
    );
    if (signer === null) return;
    const payload = {
      signed_by_name: signer || null,
      signed_by_relation: "customer",
      ...(gps || {}),
    };
    setBusyId(cid);
    try {
      await staffApi.post(`/staff-app/deliveries/${cid}/complete`, payload);
      await load();
    } catch (e) {
      alert(e?.response?.data?.detail || "Could not mark delivered");
    }
    setBusyId(null);
  };

  const today = todayIsoLocal();
  const todayRows = rows.filter((d) => (d.delivery_date || "") === today);
  const backlogRows = rows.filter(
    (d) => (d.delivery_date || "") && d.delivery_date < today,
  );
  const upcomingRows = rows.filter(
    (d) => !d.delivery_date || d.delivery_date > today,
  );

  return (
    <div className="space-y-5" data-testid="staff-deliveries-page">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">
            Bag deliveries · {rows.length} pending
          </div>
          <h1 className="font-heading text-xl text-[#1A1A1A]">My deliveries</h1>
        </div>
        <button onClick={load} data-testid="staff-deliveries-reload"
                className="h-9 px-3 border border-[#E5E2D9] rounded text-[11px] uppercase tracking-[0.16em] text-[#5C5A55] inline-flex items-center gap-1.5">
          <ArrowsClockwise size={12} />Refresh
        </button>
      </div>

      {loading && <div className="text-xs text-[#8A8780]">Loading…</div>}

      {!loading && rows.length === 0 && (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-8 text-center"
              data-testid="staff-deliveries-empty">
          <Package size={30} className="inline-block mb-3 opacity-40" />
          <div className="text-sm text-[#5C5A55]">No pending deliveries</div>
          <div className="text-xs text-[#8A8780] mt-1">
            Assigned bag delivery challans will show up here.
          </div>
        </div>
      )}

      {backlogRows.length > 0 && (
        <Section
          testId="staff-deliveries-backlog"
          title={`Backlog · ${backlogRows.length} from earlier days`}
          tone="warn">
          {backlogRows.map((d) => (
            <DeliveryCard key={d.id} d={d} onDeliver={markDelivered}
                          busy={busyId === d.id} tone="warn" />
          ))}
        </Section>
      )}

      {todayRows.length > 0 && (
        <Section
          testId="staff-deliveries-today"
          title={`Today · ${todayRows.length}`}
          tone="primary">
          {todayRows.map((d) => (
            <DeliveryCard key={d.id} d={d} onDeliver={markDelivered}
                          busy={busyId === d.id} tone="primary" />
          ))}
        </Section>
      )}

      {upcomingRows.length > 0 && (
        <Section
          testId="staff-deliveries-upcoming"
          title={`Upcoming · ${upcomingRows.length}`}
          tone="muted">
          {upcomingRows.map((d) => (
            <DeliveryCard key={d.id} d={d} onDeliver={markDelivered}
                          busy={busyId === d.id} tone="muted" />
          ))}
        </Section>
      )}
    </div>
  );
}

const Section = ({ title, testId, tone, children }) => {
  const toneCls = tone === "warn"
    ? "text-[#7A2E18]"
    : tone === "muted"
      ? "text-[#5C5A55]"
      : "text-[#0D47A1]";
  const Icon = tone === "warn" ? Clock : Package;
  return (
    <section data-testid={testId}>
      <div className={`text-[11px] uppercase tracking-[0.2em] font-semibold mb-2 inline-flex items-center gap-1.5 ${toneCls}`}>
        <Icon size={12} weight="fill" />{title}
      </div>
      <div className="space-y-2">{children}</div>
    </section>
  );
};

const DeliveryCard = ({ d, onDeliver, busy, tone }) => {
  const cardCls = tone === "warn"
    ? "bg-[#F9EDE7] border border-[#F4C7B9]"
    : tone === "muted"
      ? "bg-white border border-[#E5E2D9] opacity-90"
      : "bg-[#DDE9F6]/40 border border-[#BBDEFB]";
  const swatch = COLOR_SWATCH[d.colour_code] || "#7A7A7A";
  const navUrl = d.customer_latitude && d.customer_longitude
    ? `https://www.google.com/maps/dir/?api=1&destination=${d.customer_latitude},${d.customer_longitude}`
    : null;
  return (
    <div data-testid={`staff-delivery-${d.id}`}
          className={`rounded-lg p-4 ${cardCls}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <div className="text-[10px] text-[#0D47A1] font-mono">{d.challan_no}</div>
            {d.delivery_date && (
              <div className="text-[10px] uppercase tracking-[0.16em] text-[#5C5A55]">
                {d.delivery_date}
              </div>
            )}
          </div>
          <div className="font-semibold text-sm text-[#1A1A1A] truncate mt-0.5">
            {d.customer_name || "—"}
          </div>
          <div className="text-[11px] text-[#5C5A55] mt-0.5 flex items-center gap-1.5">
            {d.colour_code && (
              <span className="w-2.5 h-2.5 rounded-full border border-black/10"
                    style={{ background: swatch }}/>
            )}
            {d.waste_category}
            {d.colour_code ? ` · ${d.colour_code.toUpperCase()}` : ""}
            {" · "}{d.count} bag{d.count > 1 ? "s" : ""}
            {" · "}₹{Number(d.total_cost || 0).toFixed(2)}
          </div>
          {d.customer_phone && (
            <a href={`tel:${d.customer_phone}`}
                className="text-[11px] text-[#2D5A27] mt-1 font-mono inline-flex items-center gap-1">
              <Phone size={10} weight="fill" />{d.customer_phone}
            </a>
          )}
          {d.customer_address && (
            <div className="text-[11px] text-[#5C5A55] mt-0.5 flex items-start gap-1">
              <MapPin size={10} className="mt-0.5 shrink-0" />
              <span className="min-w-0">{d.customer_address}</span>
            </div>
          )}
          {d.first_code && (
            <div className="text-[10px] text-[#0D47A1] font-mono mt-1.5 bg-white/60 rounded px-1.5 py-0.5 inline-block">
              {d.first_code} → {d.last_code}
            </div>
          )}
        </div>
        <div className="flex flex-col gap-1.5 flex-shrink-0">
          {navUrl && (
            <a href={navUrl} target="_blank" rel="noreferrer"
                data-testid={`staff-delivery-nav-${d.id}`}
                className="h-9 px-3 border border-[#0D47A1] text-[#0D47A1] text-xs rounded font-medium inline-flex items-center gap-1">
              <MapPin size={12} />Navigate
            </a>
          )}
          <button onClick={() => onDeliver(d.id)} disabled={busy}
                  data-testid={`staff-delivery-complete-${d.id}`}
                  className="h-9 px-3 bg-[#0D47A1] hover:bg-[#0B3B85] disabled:opacity-60 text-white text-xs rounded font-medium inline-flex items-center gap-1">
            <CheckCircle size={12} weight="fill" />
            {busy ? "Saving…" : "Delivered"}
          </button>
        </div>
      </div>
    </div>
  );
};
