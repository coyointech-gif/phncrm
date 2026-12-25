import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Switch } from "../ui/switch";
import { api, formatApiError } from "../../lib/api";
import { inp } from "./bcui";

const hours = Array.from({ length: 24 }, (_, h) => [h, `${String(h).padStart(2, "0")}:00`]);

export default function PushSettings() {
  const [c, setC] = useState(null);
  useEffect(() => { api.get("/crm/push-broadcasts/settings").then((r) => setC(r.data)).catch((e) => toast.error(formatApiError(e))); }, []);
  if (!c) return null;
  const save = async (next) => {
    setC(next);
    try { await api.put("/crm/push-broadcasts/settings", { groups: next.groups, promo_quiet_from: next.promo_quiet_from, promo_quiet_to: next.promo_quiet_to }); toast.success("Saved"); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div className="space-y-6 max-w-2xl" data-testid="bc-settings">
      <div className="grid grid-cols-2 gap-3">
        <div className="rounded-xl border border-[#E5E2D9] p-4"><div className="text-xs text-[#8A8780]">Android app devices</div><div className="text-2xl font-heading" data-testid="bc-app-devices">{c.app_devices}</div></div>
        <div className="rounded-xl border border-[#E5E2D9] p-4"><div className="text-xs text-[#8A8780]">Customers with phone alerts on</div><div className="text-2xl font-heading" data-testid="bc-push-customers">{c.push_customers}</div></div>
      </div>
      <section className="rounded-xl border border-[#E5E2D9] divide-y divide-[#F0EEE6]">
        <div className="px-4 py-3 font-heading text-[#0B1340]">Send these to customers' phones</div>
        {Object.entries(c.labels).map(([k, l]) => (
          <label key={k} className="flex items-center justify-between px-4 py-3 text-sm cursor-pointer">
            <span>{l}</span>
            <Switch checked={!!c.groups[k]} onCheckedChange={(v) => save({ ...c, groups: { ...c.groups, [k]: v } })} data-testid={`bc-group-${k}`}/>
          </label>
        ))}
        <div className="px-4 py-3 text-xs text-[#8A8780]">Switched-off types still appear in the customer's bell inbox, just without a phone alert.</div>
      </section>
      <section className="rounded-xl border border-[#E5E2D9] p-4 space-y-2">
        <div className="font-heading text-[#0B1340]">Quiet hours for offers &amp; ads</div>
        <p className="text-xs text-[#8A8780]">Broadcasts sent during these hours wait until quiet hours end (India time). Service alerts are never delayed.</p>
        <div className="flex items-center gap-2 text-sm">
          From <select className={`${inp} w-28`} value={c.promo_quiet_from} onChange={(e) => save({ ...c, promo_quiet_from: Number(e.target.value) })} data-testid="bc-quiet-from">
            {hours.map(([h, l]) => <option key={h} value={h}>{l}</option>)}</select>
          to <select className={`${inp} w-28`} value={c.promo_quiet_to} onChange={(e) => save({ ...c, promo_quiet_to: Number(e.target.value) })} data-testid="bc-quiet-to">
            {hours.map(([h, l]) => <option key={h} value={h}>{l}</option>)}</select>
        </div>
      </section>
    </div>
  );
}
