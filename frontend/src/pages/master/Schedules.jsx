import React, { useEffect, useMemo, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Plus, Trash, Clock } from "@phosphor-icons/react";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function Schedules() {
  const [items, setItems] = useState([]);
  const [zones, setZones] = useState([]);
  const [locations, setLocations] = useState([]);
  const [form, setForm] = useState({
    district_id: "", lsgd_id: "", target: "zone",
    zone_id: "", ward_id: "",
    days: new Set(),
    start_time: "06:00", end_time: "10:00",
  });

  const load = async () => {
    try {
      const [s, z, l] = await Promise.all([
        api.get("/schedules"), api.get("/zones"), api.get("/locations"),
      ]);
      setItems(s.data); setZones(z.data); setLocations(l.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); }, []);

  const districts = useMemo(() => locations.filter((x) => x.type === "district"), [locations]);
  const lsgds = useMemo(
    () => locations.filter((x) => x.type === "lsgd" && (!form.district_id || x.parent_id === form.district_id)),
    [locations, form.district_id],
  );
  const lsgdWards = useMemo(
    () => locations.filter((w) => w.type === "ward" && (!form.lsgd_id || w.parent_id === form.lsgd_id)),
    [locations, form.lsgd_id],
  );
  const lsgdZones = useMemo(
    () => zones.filter((z) => !form.lsgd_id || z.lsgd_id === form.lsgd_id),
    [zones, form.lsgd_id],
  );

  const wards = useMemo(() => locations.filter((x) => x.type === "ward"), [locations]);

  const toggleDay = (d) => {
    const s = new Set(form.days);
    if (s.has(d)) s.delete(d); else s.add(d);
    setForm(f => ({ ...f, days: s }));
  };

  const submit = async (e) => {
    e.preventDefault();
    if (!form.lsgd_id) { toast.error("Select LSGD"); return; }
    if (form.days.size === 0) { toast.error("Select at least one day"); return; }
    try {
      const payload = {
        zone_id: form.target === "zone" ? form.zone_id || null : null,
        ward_id: form.target === "ward" ? form.ward_id || null : null,
        days: Array.from(form.days),
        start_time: form.start_time,
        end_time: form.end_time,
      };
      if (!payload.zone_id && !payload.ward_id) {
        toast.error(`Pick a ${form.target}`); return;
      }
      await api.post("/schedules", payload);
      toast.success("Schedule added");
      setForm((f) => ({ ...f, days: new Set(), zone_id: "", ward_id: "" }));
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const del = async (id) => {
    if (!window.confirm("Delete schedule?")) return;
    try { await api.delete(`/schedules/${id}`); toast.success("Deleted"); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };

  const zoneName = (id) => zones.find(z => z.id === id)?.name || "—";
  const wardName = (id) => wards.find(w => w.id === id)?.name || "—";

  return (
    <AppShell title="Collection Schedule" subtitle="Master Control">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md">
          <div className="px-6 py-4 border-b border-[#E5E2D9]">
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">All schedules</div>
            <div className="font-heading text-lg">Pickup days and time slots</div>
          </div>
          <table className="w-full text-sm" data-testid="schedules-table">
            <thead>
              <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
                <th className="px-6 py-3">Target</th>
                <th className="px-6 py-3">Days</th>
                <th className="px-6 py-3">Time</th>
                <th className="px-6 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 && (
                <tr><td colSpan={4} className="px-6 py-12 text-center text-[#8A8780]">No schedules yet.</td></tr>
              )}
              {items.map((s, i) => (
                <tr key={s.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                  <td className="px-6 py-3">
                    {s.zone_id ? <span className="inline-flex items-center gap-1.5"><span className="w-1.5 h-1.5 rounded-full bg-[#2D5A27]" /> Zone: <b>{zoneName(s.zone_id)}</b></span>
                              : <span className="inline-flex items-center gap-1.5"><span className="w-1.5 h-1.5 rounded-full bg-[#C25D38]" /> Ward: <b>{wardName(s.ward_id)}</b></span>}
                  </td>
                  <td className="px-6 py-3">
                    <div className="flex flex-wrap gap-1">
                      {DAYS.map(d => (
                        <span key={d} className={`text-[10px] uppercase tracking-[0.15em] px-1.5 py-0.5 border rounded ${s.days.includes(d) ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "border-[#E5E2D9] text-[#8A8780]"}`}>
                          {d}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-6 py-3 font-mono text-[13px]">{s.start_time} – {s.end_time}</td>
                  <td className="px-6 py-3 text-right">
                    <button data-testid={`sched-del-${s.id}`} onClick={() => del(s.id)}
                            className="text-[#C25D38] inline-flex items-center gap-1 text-xs"><Trash size={12} />Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="bg-white border border-[#E5E2D9] rounded-md p-6">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">New schedule</div>
          <div className="font-heading text-lg mb-4">Assign pickup slot</div>
          <form onSubmit={submit} className="space-y-4" data-testid="schedule-form">
            <div>
              <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">District *</label>
              <select data-testid="sched-district" value={form.district_id}
                      onChange={(e) => setForm(f => ({ ...f, district_id: e.target.value, lsgd_id: "", zone_id: "", ward_id: "" }))}
                      className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
                <option value="">— select district —</option>
                {districts.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </div>
            <div>
              <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">LSGD *</label>
              <select data-testid="sched-lsgd" value={form.lsgd_id}
                      onChange={(e) => setForm(f => ({ ...f, lsgd_id: e.target.value, zone_id: "", ward_id: "" }))}
                      disabled={!form.district_id}
                      className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white disabled:bg-[#F7F6F2]">
                <option value="">{form.district_id ? "— select LSGD —" : "— select district first —"}</option>
                {lsgds.map((l) => <option key={l.id} value={l.id}>{l.name}{l.lsgd_type ? ` (${l.lsgd_type.replace("_", " ")})` : ""}</option>)}
              </select>
            </div>

            <div className="flex gap-2">
              <button type="button" onClick={() => setForm(f => ({ ...f, target: "zone", ward_id: "" }))}
                      data-testid="tgt-zone"
                      className={`flex-1 h-9 rounded-md text-sm border ${form.target === "zone" ? "bg-[#D4E0D1] border-[#2D5A27] text-[#1A3317]" : "border-[#E5E2D9]"}`}>Health Zone</button>
              <button type="button" onClick={() => setForm(f => ({ ...f, target: "ward", zone_id: "" }))}
                      data-testid="tgt-ward"
                      className={`flex-1 h-9 rounded-md text-sm border ${form.target === "ward" ? "bg-[#D4E0D1] border-[#2D5A27] text-[#1A3317]" : "border-[#E5E2D9]"}`}>Ward</button>
            </div>

            {form.target === "zone" ? (
              <select data-testid="sched-zone" value={form.zone_id}
                      onChange={(e) => setForm(f => ({ ...f, zone_id: e.target.value }))}
                      disabled={!form.lsgd_id}
                      className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white disabled:bg-[#F7F6F2]">
                <option value="">{form.lsgd_id ? "— select health zone —" : "— select LSGD first —"}</option>
                {lsgdZones.map(z => <option key={z.id} value={z.id}>{z.name}</option>)}
              </select>
            ) : (
              <select data-testid="sched-ward" value={form.ward_id}
                      onChange={(e) => setForm(f => ({ ...f, ward_id: e.target.value }))}
                      disabled={!form.lsgd_id}
                      className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white disabled:bg-[#F7F6F2]">
                <option value="">{form.lsgd_id ? "— select ward —" : "— select LSGD first —"}</option>
                {lsgdWards.map(w => <option key={w.id} value={w.id}>{w.ward_no ? `#${w.ward_no} ` : ""}{w.name}</option>)}
              </select>
            )}
            <div>
              <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Days</div>
              <div className="grid grid-cols-7 gap-1">
                {DAYS.map(d => (
                  <button type="button" key={d}
                          data-testid={`day-${d}`}
                          onClick={() => toggleDay(d)}
                          className={`h-10 text-xs font-medium rounded border transition-colors ${form.days.has(d) ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "bg-white border-[#E5E2D9] text-[#5C5A55] hover:bg-[#F7F6F2]"}`}>
                    {d}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Start</label>
                <input data-testid="sched-start" type="time" value={form.start_time}
                       onChange={(e) => setForm(f => ({ ...f, start_time: e.target.value }))}
                       className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md" />
              </div>
              <div>
                <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">End</label>
                <input data-testid="sched-end" type="time" value={form.end_time}
                       onChange={(e) => setForm(f => ({ ...f, end_time: e.target.value }))}
                       className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md" />
              </div>
            </div>
            <button data-testid="sched-save" type="submit"
                    className="w-full h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
              <Plus size={14} weight="bold"/>Add schedule
            </button>
          </form>
        </div>
      </div>
    </AppShell>
  );
}
