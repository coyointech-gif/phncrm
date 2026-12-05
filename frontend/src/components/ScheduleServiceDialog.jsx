import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { toast } from "sonner";
import { api, formatApiError } from "../lib/api";

const inp = "w-full h-9 px-2 border border-[#E5E2D9] rounded-md text-sm bg-white";
const todayIst = () => new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 10);

export function ScheduleServiceDialog({ customer, packages, onClose, onDone }) {
  const [staff, setStaff] = useState([]);
  const [f, setF] = useState({
    package_id: customer.package_id || "", date: todayIst(), slot: "", staff_id: customer.responsible_field_staff_id || "",
    priority: "NORMAL", notes: "",
  });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.value }));
  useEffect(() => {
    api.get("/staff").then((r) => setStaff((Array.isArray(r.data) ? r.data : r.data?.items || [])
      .filter((s) => !["inactive", "terminated", "suspended", "deleted", "resigned"].includes(s.status))
      .sort((a, b) => (a.name || "").localeCompare(b.name || "")))).catch(() => {});
  }, []);
  const submit = async () => {
    if (!f.package_id) return toast.error("Choose a package");
    if (!f.date) return toast.error("Choose a date");
    setBusy(true);
    let sr = null;
    try {
      const pkg = (packages || []).find((p) => p.id === f.package_id) || {};
      sr = (await api.post("/service-requests", {
        customer_id: customer.id, package_id: f.package_id, service_category: "bulk_pickup",
        service_category_type: pkg.service_category_type || "home_service", preferred_date: f.date, preferred_slot: f.slot || null,
        priority: f.priority, description: f.notes || null, override_date: true, source: "admin",
        package_change_reason: f.package_id !== customer.package_id && customer.package_id ? "Scheduled from customer list" : null,
      })).data;
      await api.post(`/service-requests/${sr.id}/schedule`, {
        scheduled_date: f.date, scheduled_slot: f.slot || null, assigned_staff_id: f.staff_id || null,
        auto_create_task: !!f.staff_id,
      });
      toast.success(`${sr.request_no || "Request"} scheduled${f.staff_id ? " and sent to the field staff app" : ""}`);
      onDone?.(sr);
      onClose();
    } catch (e) {
      if (sr?.id) {
        await api.post(`/service-requests/${sr.id}/cancel`, { reason: "Scheduling from customer list failed" }).catch(() => {});
      }
      toast.error(formatApiError(e));
    }
    setBusy(false);
  };
  return createPortal(
    <div className="fixed inset-0 z-[1200] bg-black/40 flex items-center justify-center p-4" data-testid="cust-schedule-dialog">
      <div className="bg-white rounded-lg w-[440px] max-w-full p-5 space-y-3 shadow-2xl">
        <div>
          <div className="font-heading text-lg">Schedule service</div>
          <div className="text-xs text-[#5C5A55]">{customer.name} · {customer.customer_code} · {customer.phone}</div>
        </div>
        <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Package
          <select value={f.package_id} onChange={set("package_id")} className={inp} data-testid="cust-schedule-package">
            <option value="">Choose package</option>
            {(packages || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Date
            <input type="date" value={f.date} onChange={set("date")} className={inp} data-testid="cust-schedule-date"/></label>
          <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Slot (optional)
            <input value={f.slot} onChange={set("slot")} placeholder="09:00-12:00" className={inp} data-testid="cust-schedule-slot"/></label>
        </div>
        <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Field staff
          <select value={f.staff_id} onChange={set("staff_id")} className={inp} data-testid="cust-schedule-staff">
            <option value="">Not assigned yet</option>
            {staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Priority
            <select value={f.priority} onChange={set("priority")} className={inp} data-testid="cust-schedule-priority">
              <option value="NORMAL">Normal</option><option value="HIGH">High</option><option value="URGENT">Urgent</option>
            </select></label>
          <label className="block text-[10px] uppercase tracking-[0.14em] text-[#8A8780]">Note (optional)
            <input value={f.notes} onChange={set("notes")} className={inp} data-testid="cust-schedule-notes"/></label>
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <button onClick={onClose} className="h-9 px-3 rounded-md border border-[#E5E2D9] text-xs" data-testid="cust-schedule-cancel">Cancel</button>
          <button onClick={submit} disabled={busy} data-testid="cust-schedule-submit"
                  className="h-9 px-4 rounded-md bg-[#2D5A27] text-white text-xs font-semibold disabled:opacity-50">
            {busy ? "Scheduling…" : f.staff_id ? "Schedule & assign" : "Schedule"}
          </button>
        </div>
      </div>
    </div>, document.body);
}
