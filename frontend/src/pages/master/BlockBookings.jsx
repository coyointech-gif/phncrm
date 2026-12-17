import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, CalendarX, ChartBar } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { RuleCard } from "../../components/booking/RuleCard";
import { RuleDialog, emptyRule } from "../../components/booking/RuleDialog";

const Section = ({ kind, title, hint, Icon, rows, onNew, children }) => (
  <section className="space-y-3" data-testid={`bb-section-${kind}`}>
    <div className="flex items-end justify-between gap-3">
      <div>
        <div className="font-heading text-lg flex items-center gap-2"><Icon size={18} weight="fill" className={kind === "block" ? "text-[#E11D2A]" : "text-[#0B2B66]"} />{title} <span className="text-sm text-[#8A8780]">({rows.length})</span></div>
        <p className="text-xs text-[#5C5A55] mt-0.5">{hint}</p>
      </div>
      <button onClick={onNew} data-testid={`bb-new-${kind}`} className="h-9 px-4 rounded-full bg-[#0B2B66] text-white text-sm inline-flex items-center gap-1.5 hover:-translate-y-0.5 transition-transform"><Plus size={14} />New</button>
    </div>
    {rows.length === 0 ? <div className="rounded-xl border border-dashed border-[#D6D3CB] p-6 text-center text-sm text-[#8A8780]" data-testid={`bb-empty-${kind}`}>Nothing set yet.</div>
      : <div className="grid lg:grid-cols-2 gap-3">{children}</div>}
  </section>
);

export default function BlockBookings({ locations, zones }) {
  const [rows, setRows] = useState([]);
  const [edit, setEdit] = useState(null);
  const load = () => api.get("/booking-rules").then((r) => setRows(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);
  const save = async (r, patch) => {
    try { const { counts, id, tenant_id, created_at, created_by, updated_at, updated_by, ...body } = { ...r, ...patch }; await api.put(`/booking-rules/${id}`, body); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const del = async (r) => {
    if (!window.confirm("Remove this rule? New bookings will no longer be limited by it.")) return;
    try { await api.delete(`/booking-rules/${r.id}`); toast.success("Removed"); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const card = (r) => <RuleCard key={r.id} r={r} locations={locations} zones={zones} onEdit={() => setEdit(r)} onDelete={() => del(r)} onToggle={(v) => save(r, { active: v })} />;
  const blocks = rows.filter((r) => r.kind === "block");
  const limits = rows.filter((r) => r.kind === "limit");
  return (
    <div className="space-y-10" data-testid="block-bookings">
      <Section kind="block" title="Block bookings" Icon={CalendarX} rows={blocks} onNew={() => setEdit(emptyRule("block"))}
        hint="Close all or part of a day for chosen areas, with your own message. Existing bookings stay as they are.">{blocks.map(card)}</Section>
      <Section kind="limit" title="Booking limits" Icon={ChartBar} rows={limits} onNew={() => setEdit(emptyRule("limit"))}
        hint="A daily cap per area. Customers see gentle 'slots filling' messages; when full, only staff can book (as an override).">{limits.map(card)}</Section>
      {edit && <RuleDialog rule={edit} locations={locations} zones={zones} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
    </div>
  );
}
