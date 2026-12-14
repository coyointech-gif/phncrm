import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { X, ClockCounterClockwise } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { Btn, Field, FieldInput, StatusBadge, clearOptions, label } from "./MdbKit";

const adminFetch = (cat) => api.get(`/mdb/c/${cat}/options`);

export function HistoryList({ rows }) {
  if (!rows?.length) return <div className="text-[13px] text-[#6B7280]">No changes recorded.</div>;
  const show = (o) => (o ? Object.entries(o).map(([k, v]) => `${label(k)}: ${Array.isArray(v) ? v.length + " item(s)" : typeof v === "object" && v ? JSON.stringify(v) : String(v ?? "—")}`).join(" · ") : "");
  return (
    <ol className="space-y-2" data-testid="history-list">
      {rows.map((h) => (
        <li key={h.id} className="border border-[#F3F4F6] rounded-lg p-2.5 text-[12px]">
          <div className="flex justify-between"><b className="text-[#14213D]">{label(h.action)}{h.version ? ` · v${h.version}` : ""}</b><span className="text-[#6B7280]">{new Date(h.at).toLocaleString("en-IN")}</span></div>
          <div className="text-[#6B7280]">by {h.by_name || h.by}</div>
          {h.before && <div className="mt-1"><span className="text-[#B91C1C]">Before:</span> {show(h.before)}</div>}
          {h.after && <div><span className="text-[#166534]">After:</span> {show(h.after)}</div>}
          {h.note && <div className="italic text-[#374151] mt-0.5">{h.note}</div>}
        </li>
      ))}
    </ol>
  );
}

export function RecordPanel({ cat, schema, rec, canWrite, onClose, onSaved }) {
  const def = schema.catalogs[cat];
  const [form, setForm] = useState(() => Object.fromEntries(def.fields.map((f) => [f.k, rec?.[f.k] ?? (f.type === "refs" || f.type === "multiselect" || f.type === "tags" ? [] : f.type === "bool" ? false : "")])));
  const [hist, setHist] = useState(null);
  const [busy, setBusy] = useState(false);
  const reg = def.regulatory || [];
  useEffect(() => { if (rec) api.get(`/mdb/c/${cat}/${rec.id}/history`).then((r) => setHist(r.data)); }, [cat, rec]);
  const save = async () => {
    setBusy(true);
    try {
      const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" ? null : v]));
      if (rec) {
        const r = await api.put(`/mdb/c/${cat}/${rec.id}`, body);
        toast.success(r.data.change_request_id ? "Saved. Regulatory changes are waiting for a second approval." : r.data.changed ? "Saved as a new version" : "No changes");
      } else {
        await api.post(`/mdb/c/${cat}`, body);
        toast.success("Draft created");
      }
      clearOptions(cat);
      onSaved();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const act = async (status, verify) => {
    try { await api.post(`/mdb/c/${cat}/${rec.id}/status`, { status, verify }); toast.success(verify ? "Marked verified" : `Moved to ${label(status)}`); clearOptions(cat); onSaved(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const del = async () => {
    if (!window.confirm("Delete this unused draft?")) return;
    try { await api.delete(`/mdb/c/${cat}/${rec.id}`); toast.success("Deleted"); onSaved(); } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/30" data-testid="record-panel">
      <div className="w-full max-w-xl h-full bg-white shadow-2xl flex flex-col">
        <div className="px-5 py-4 border-b border-[#E5E7EB] flex items-start gap-3">
          <div className="flex-1">
            <div className="text-[11px] uppercase tracking-wider text-[#E11D2A] font-bold">{def.label}</div>
            <h3 className="text-lg font-bold text-[#14213D]" data-testid="record-panel-title">{rec ? rec.name : "New record"}</h3>
            {rec && <div className="flex flex-wrap gap-1.5 mt-1 items-center text-[11.5px] text-[#6B7280]">
              <StatusBadge s={rec.status} testid="record-status" /> v{rec.version} · source {label(rec.source)} · {rec.last_verified_at ? `verified ${new Date(rec.last_verified_at).toLocaleDateString("en-IN")}` : "not verified"}
              {rec.needs_verification && <StatusBadge s="pending" text="Needs verification" />}
            </div>}
          </div>
          <button type="button" onClick={onClose} className="p-1.5 rounded-lg hover:bg-[#F3F4F6]" data-testid="record-panel-close" aria-label="Close"><X size={18} /></button>
        </div>
        <div className="flex-1 overflow-auto p-5 space-y-3">
          {rec?.note && <div className="text-[11.5px] bg-[#F8FAFC] rounded-lg p-2 text-[#475569]">{rec.note}</div>}
          {def.fields.map((f) => (
            <Field key={f.k} label={f.label} required={f.required} hint={reg.includes(f.k) && rec && rec.status !== "draft" ? "Regulatory field — changes need a second approval" : null}>
              <FieldInput f={f} value={form[f.k]} onChange={(v) => setForm((s) => ({ ...s, [f.k]: v }))} fetcher={adminFetch} disabled={!canWrite} />
            </Field>
          ))}
          {rec && <div className="pt-3"><div className="flex items-center gap-1.5 text-[13px] font-bold text-[#14213D] mb-2"><ClockCounterClockwise size={15} />Change history</div><HistoryList rows={hist} /></div>}
        </div>
        {canWrite && (
          <div className="px-5 py-3 border-t border-[#E5E7EB] flex flex-wrap gap-2">
            <Btn onClick={save} disabled={busy} data-testid="record-save">{rec ? "Save changes" : "Create draft"}</Btn>
            {rec?.status === "draft" && <Btn tone="ghost" onClick={() => act("pending")} data-testid="record-submit">Submit for approval</Btn>}
            {rec && ["draft", "pending", "inactive"].includes(rec.status) && <Btn tone="green" onClick={() => act("active")} data-testid="record-approve">Approve & activate</Btn>}
            {rec?.status === "active" && <Btn tone="danger" onClick={() => act("inactive")} data-testid="record-deactivate">Deactivate</Btn>}
            {rec && (rec.needs_verification || !rec.last_verified_at) && <Btn tone="ghost" onClick={() => act(null, true)} data-testid="record-verify">Mark verified</Btn>}
            {rec && ["draft", "pending"].includes(rec.status) && <Btn tone="danger" onClick={del} data-testid="record-delete">Delete draft</Btn>}
          </div>
        )}
      </div>
    </div>
  );
}
