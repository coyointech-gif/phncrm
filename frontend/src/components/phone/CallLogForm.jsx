import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { PhoneIncoming, PhoneOutgoing, PhoneX, ArrowsClockwise, FloppyDisk, Ticket, CalendarPlus, Copy } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { Card, G, CALL_TYPES, OUTCOMES, PURPOSES, inp } from "./pc";

const DIRS = [["incoming", "Incoming", PhoneIncoming], ["outgoing", "Outgoing", PhoneOutgoing], ["missed", "Missed", PhoneX], ["callback", "Callback", ArrowsClockwise]];
const tomorrow = () => { const d = new Date(Date.now() + 86400000); return d.toISOString().slice(0, 10); };
const blank = () => ({ call_type: "", outcome: "", purpose: "", notes: "", fu: false, date: tomorrow(), time: "10:00", assign_to: "", priority: "medium" });

/** Log This Call — one form for live calls, synced calls and manual entries. */
export default function CallLogForm({ call, number, setNumber, customer, customerName, unmatched, onSaved }) {
  const nav = useNavigate();
  const [f, setF] = useState(blank());
  const [dir, setDir] = useState("incoming");
  const [staff, setStaff] = useState([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/crm/phone/assignees").then((r) => setStaff(r.data)).catch(() => {}); }, []);
  useEffect(() => {
    const ok = (list, v) => (list.some((x) => x[0] === v) ? v : "");
    setF({ ...blank(), call_type: ok(CALL_TYPES, call?.call_type), outcome: ok(OUTCOMES, call?.outcome), notes: call?.notes || "", purpose: call?.purpose || "" });
    if (call) setDir(call.is_callback ? "callback" : ["missed", "rejected"].includes(call.type) ? "missed" : call.type === "outgoing" ? "outgoing" : "incoming");
  }, [call?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const save = async (then) => {
    if (!f.call_type || !f.outcome) return toast.error("Pick the call type and outcome");
    if (!f.notes.trim()) return toast.error("Add a short note about the call");
    const fu = f.fu || then === "followup";
    setBusy(true);
    try {
      const r = await api.post("/crm/phone/calls/save", {
        client_ref: `web-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`, call_id: call?.id || undefined, number: call ? undefined : number,
        direction: dir, customer_id: customer || undefined, unmatched: !customer && unmatched, call_type: f.call_type, purpose: f.purpose || undefined,
        outcome: f.outcome, notes: f.notes, follow_up: fu ? { date: f.date, time: f.time, assign_to: f.assign_to || undefined, priority: f.priority, reason: f.notes.slice(0, 300) } : undefined,
      });
      toast.success(`Call ${r.data.call.call_no || ""} saved${r.data.callback ? " · follow-up created" : ""}`);
      setF(blank()); setDir("incoming");
      onSaved(r.data.call);
      if (then === "ticket") nav(`/crm/tickets?new_phone=${encodeURIComponent(r.data.call.phone_raw || number || "")}`);
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const chip = (on) => `h-9 px-3 rounded-lg border text-sm transition-colors ${on ? "text-white border-transparent" : "bg-white hover:bg-[#F6FAF7]"}`;
  return (
    <Card title="Log This Call" testid="pc-log" right={call?.call_no && <button onClick={() => navigator.clipboard?.writeText(call.call_no)} className="text-xs text-[#5C5A55] inline-flex items-center gap-1" data-testid="pc-log-callid">Call ID: {call.call_no}<Copy size={13} /></button>}>
      <div className="px-4 pb-4 space-y-3 text-sm">
        <div className="grid grid-cols-2 gap-3">
          <label className="text-xs font-semibold text-[#3A3936]">Customer<input readOnly className={`${inp} mt-1 bg-[#F6F7F6]`} value={call?.customer_name ? `${call.customer_name} (${call.customer_code || ""})` : customer ? customerName || "Selected customer" : unmatched ? "Unmatched caller" : "—"} data-testid="pc-log-customer" /></label>
          <label className="text-xs font-semibold text-[#3A3936]">Phone Number<input className={`${inp} mt-1 ${call ? "bg-[#F6F7F6]" : ""}`} readOnly={!!call} value={call ? call.phone_raw : number}
            onChange={(e) => setNumber(e.target.value)} placeholder="Caller's number" data-testid="pc-log-number" /></label>
        </div>
        <div><div className="text-xs font-semibold text-[#3A3936] mb-1">Call Direction</div>
          <div className="grid grid-cols-4 gap-2">{DIRS.map(([k, l, I]) => (
            <button key={k} type="button" disabled={!!call && k !== dir && k !== "callback"} onClick={() => setDir(k)} className={`${chip(dir === k)} inline-flex items-center justify-center gap-1.5 disabled:opacity-40`}
              style={dir === k ? { background: G.green } : undefined} data-testid={`pc-dir-${k}`}><I size={15} />{l}</button>))}</div></div>
        <div className="grid grid-cols-2 gap-3">
          <label className="text-xs font-semibold text-[#3A3936]">Call Type *<select className={`${inp} mt-1`} value={f.call_type} onChange={(e) => set("call_type", e.target.value)} data-testid="pc-log-type">
            <option value="">Select…</option>{CALL_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label className="text-xs font-semibold text-[#3A3936]">Call Outcome *<select className={`${inp} mt-1`} value={f.outcome} onChange={(e) => { set("outcome", e.target.value); if (e.target.value === "callback") set("fu", true); }} data-testid="pc-log-outcome">
            <option value="">Select…</option>{OUTCOMES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        </div>
        <div><div className="text-xs font-semibold text-[#3A3936] mb-1">Call Purpose</div>
          <div className="flex flex-wrap gap-2">{PURPOSES.map((p) => <button key={p} type="button" onClick={() => set("purpose", f.purpose === p ? "" : p)} className={chip(f.purpose === p)}
            style={f.purpose === p ? { background: G.green } : undefined} data-testid={`pc-purpose-${p.toLowerCase().replace(/\s+/g, "-")}`}>{p}</button>)}</div></div>
        <label className="block text-xs font-semibold text-[#3A3936]">Notes *
          <textarea rows={3} maxLength={500} className={`${inp} h-auto py-2 mt-1`} value={f.notes} onChange={(e) => set("notes", e.target.value)} placeholder="What did the customer need? What did you do?" data-testid="pc-log-notes" />
          <span className="block text-right text-[11px] text-[#8A8780]">{f.notes.length} / 500</span></label>
        <label className="flex items-center gap-2 font-semibold"><input type="checkbox" checked={f.fu} onChange={(e) => set("fu", e.target.checked)} className="w-4 h-4 accent-[#146C3C]" data-testid="pc-log-fu" />Create Follow-up Task</label>
        {f.fu && <div className="grid grid-cols-2 xl:grid-cols-4 gap-2" data-testid="pc-log-fu-fields">
          <input type="date" className={inp} value={f.date} onChange={(e) => set("date", e.target.value)} data-testid="pc-fu-date" />
          <input type="time" className={inp} value={f.time} onChange={(e) => set("time", e.target.value)} data-testid="pc-fu-time" />
          <select className={inp} value={f.assign_to} onChange={(e) => set("assign_to", e.target.value)} data-testid="pc-fu-assign"><option value="">Assign to me</option>{staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
          <select className={inp} value={f.priority} onChange={(e) => set("priority", e.target.value)} data-testid="pc-fu-priority">{["low", "medium", "high", "urgent"].map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}</select>
        </div>}
        <div className="grid grid-cols-3 gap-2 pt-1">
          <button onClick={() => save()} disabled={busy} className="h-11 rounded-lg text-white font-semibold inline-flex items-center justify-center gap-1.5 disabled:opacity-50" style={{ background: G.green }} data-testid="pc-save"><FloppyDisk size={16} />Save Call Log</button>
          <button onClick={() => save("ticket")} disabled={busy} className="h-11 rounded-lg border font-semibold inline-flex items-center justify-center gap-1.5" style={{ borderColor: G.green, color: G.deep }} data-testid="pc-save-ticket"><Ticket size={16} />Save & Create Ticket</button>
          <button onClick={() => save("followup")} disabled={busy} className="h-11 rounded-lg border font-semibold inline-flex items-center justify-center gap-1.5" style={{ borderColor: G.green, color: G.deep }} data-testid="pc-save-followup"><CalendarPlus size={16} />Save & Follow-up</button>
        </div>
      </div>
    </Card>
  );
}
