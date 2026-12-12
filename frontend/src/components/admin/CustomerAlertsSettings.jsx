import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { BellRinging } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";

const OPTIONS = [
  { v: "auto", label: "Auto", note: "Firebase when its keys are set, otherwise browser push" },
  { v: "browser", label: "Browser push", note: "No account needed" },
  { v: "firebase", label: "Firebase", note: "Uses your Firebase project keys" },
];

/** Customer App settings: how phone alerts reach customers + last-24h delivery. */
export default function CustomerAlertsSettings({ canEdit }) {
  const [d, setD] = useState(null);
  const load = () => api.get("/crm/customer-alerts/settings").then((r) => setD(r.data)).catch(() => setD(null));
  useEffect(() => { load(); }, []);
  if (!d) return null;
  const pick = async (v) => {
    try { await api.put("/crm/customer-alerts/settings", { provider: v }); toast.success("Saved"); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const h = d.last_24h || {};
  return (
    <section className="rounded-md border border-[#E5E2D9] bg-white p-4 mb-4" data-testid="cust-alerts-settings">
      <div className="flex items-center gap-2">
        <BellRinging size={18} className="text-[#DC2626]"/>
        <div className="font-heading text-base flex-1">Customer alerts &amp; phone push</div>
        <span className="text-xs text-[#5C5A55]" data-testid="cust-alerts-active-mode">Sending via: <b>{d.active_mode === "firebase" ? "Firebase" : "Browser push"}</b></span>
      </div>
      <p className="text-xs text-[#8A8780] mt-1">Every booking, partner, schedule, payment and wallet change sends an alert to the customer's bell, a pop-up for important ones, and a phone push.</p>
      <div className="grid sm:grid-cols-3 gap-2 mt-3">
        {OPTIONS.map((o) => {
          const off = o.v === "firebase" && !d.firebase_ready;
          return (
            <button key={o.v} type="button" disabled={!canEdit || off} onClick={() => pick(o.v)} data-testid={`cust-alerts-provider-${o.v}`}
                    className={`text-left rounded-md border px-3 py-2 text-sm transition-colors disabled:opacity-50 ${d.provider === o.v ? "border-[#DC2626] bg-[#FEF2F2]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
              <div className="font-semibold">{o.label}</div>
              <div className="text-[11px] text-[#8A8780]">{off ? "Add your Firebase keys first" : o.note}</div>
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap gap-4 mt-3 text-xs text-[#5C5A55]" data-testid="cust-alerts-stats">
        <span>Firebase keys: <b className={d.firebase_ready ? "text-[#2D5A27]" : "text-[#B42318]"}>{d.firebase_ready ? "set" : "not set"}</b></span>
        <span>Phones: <b>{(d.devices?.browser || 0) + (d.devices?.firebase || 0)}</b></span>
        <span>Alerts (24h): <b>{h.total || 0}</b></span>
        <span>Pushed: <b>{h.sent || 0}</b></span>
        <span>Push failed: <b className={h.failed ? "text-[#B42318]" : ""}>{h.failed || 0}</b></span>
        <span>No phone yet: <b>{h.no_device || 0}</b></span>
        <span data-testid="cust-alerts-wa">WhatsApp: <b className={d.whatsapp?.enabled ? "text-[#2D5A27]" : ""}>{d.whatsapp?.enabled ? "On" : "Off"}</b>
          {d.whatsapp?.enabled && <> · sent {d.whatsapp.wa_sent || 0} · failed {d.whatsapp.wa_failed || 0}</>}
          <span className="text-[#8A8780]"> (set up in OTP &amp; SMS settings)</span></span>
      </div>
    </section>
  );
}
