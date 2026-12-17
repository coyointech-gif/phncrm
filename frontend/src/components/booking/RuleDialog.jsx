import React, { useState } from "react";
import { toast } from "sonner";
import { Plus, Trash } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../ui/dialog";
import { Calendar } from "../ui/calendar";
import { AreaPicker } from "./AreaPicker";
import { NoticeStrip } from "./BookingNotice";

export const DEFAULT_MSGS = { m20: "Slots are filling fast", m50: "Only limited slots left", m70: "Last few slots left — book soon", few: "Only {left} slots left", full: "All slots booked for this date" };
const MSG_ROWS = [["m20", "20–49% booked", "amber"], ["m50", "50–69% booked", "orange"], ["m70", "70% and above", "orange"], ["few", "Only 1–2 left ({left} = slots left)", "deep"], ["full", "100% booked", "red"]];
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const fmt = (d) => new Date(`${d}T00:00:00`).toLocaleDateString("en-GB");
const inp = "w-full h-10 px-3 rounded-md border border-[#E5E2D9] text-sm focus:outline-none focus:border-[#0B2B66]";

export const emptyRule = (kind) => ({ kind, scope: {}, dates: [], message: "All slots booked", block_pct: 100, max_bookings: 20, messages: { ...DEFAULT_MSGS }, active: true });

const Preview = ({ f }) => {
  const d = f.dates[0];
  const text = f.kind === "block" ? f.message : f.messages.m50;
  return (
    <div className="rounded-2xl border border-[#E5E2D9] bg-white p-3 space-y-2" data-testid="rule-preview">
      <div className="text-[11px] uppercase tracking-wider text-[#8A8780]">Customer sees under the date</div>
      <div className="h-[54px] w-28 rounded-xl border-2 border-[#E11D2E] bg-[#FFF1F2] grid place-items-center text-xs font-semibold">{d ? fmt(d) : "Pick a date"}</div>
      <NoticeStrip tone={f.kind === "block" ? "red" : "orange"} message={text || "…"} testid="rule-preview-strip" />
    </div>
  );
};

export const RuleDialog = ({ rule, onClose, onSaved, locations, zones }) => {
  const [f, setF] = useState(rule);
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const block = f.kind === "block";
  const save = async () => {
    if (!f.dates.length) return toast.error("Tick at least one date");
    setBusy(true);
    try {
      const body = { ...f, scope: { state_ids: [], district_ids: [], lsgd_ids: [], zone_ids: [], ward_ids: [], ...f.scope } };
      delete body.counts;
      if (f.id) await api.put(`/booking-rules/${f.id}`, body); else await api.post("/booking-rules", body);
      toast.success("Saved"); onSaved();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-4xl max-h-[92vh] overflow-y-auto" data-testid="rule-dialog">
        <DialogHeader><DialogTitle>{f.id ? "Edit" : "New"} {block ? "block booking" : "booking limit"}</DialogTitle></DialogHeader>
        <div className="grid md:grid-cols-[1fr_300px] gap-6">
          <div className="space-y-4">
            <AreaPicker value={f.scope} onChange={(v) => set("scope", v)} locations={locations} zones={zones} />
            <div>
              <div className="text-xs font-semibold text-[#5C5A55] mb-1">Dates <span className="font-normal text-[#8A8780]">— tick as many as you need</span></div>
              <div className="flex flex-col sm:flex-row gap-3">
                <div className="rounded-md border border-[#E5E2D9] w-fit" data-testid="rule-calendar">
                  <Calendar mode="multiple" selected={f.dates.map((d) => new Date(`${d}T00:00:00`))}
                    onSelect={(ds) => set("dates", (ds || []).map(iso).sort())} disabled={{ before: new Date(new Date().toDateString()) }} />
                </div>
                <div className="flex flex-wrap content-start gap-1.5" data-testid="rule-dates">
                  {f.dates.length === 0 && <span className="text-xs text-[#8A8780]">No dates yet</span>}
                  {f.dates.map((d) => (
                    <span key={d} className="inline-flex items-center gap-1 h-7 px-2.5 rounded-full bg-[#0B2B66] text-white text-xs" data-testid={`rule-date-${d}`}>
                      {fmt(d)}<button type="button" onClick={() => set("dates", f.dates.filter((x) => x !== d))} data-testid={`rule-date-remove-${d}`}><Trash size={11} /></button>
                    </span>
                  ))}
                  <span className="w-full text-[11px] text-[#8A8780] inline-flex items-center gap-1"><Plus size={10} />Add another date by ticking it on the calendar</span>
                </div>
              </div>
            </div>
            {block ? (
              <div className="grid sm:grid-cols-[1fr_140px] gap-3">
                <label className="text-xs font-semibold text-[#5C5A55]">Message
                  <input value={f.message} onChange={(e) => set("message", e.target.value)} className={`${inp} mt-1`} data-testid="rule-message" /></label>
                <label className="text-xs font-semibold text-[#5C5A55]">Block %
                  <input type="number" min={1} max={100} value={f.block_pct} onChange={(e) => set("block_pct", Math.min(100, Math.max(1, Number(e.target.value) || 1)))} className={`${inp} mt-1`} data-testid="rule-block-pct" /></label>
                <p className="sm:col-span-2 text-[11px] text-[#8A8780]">100% closes the day. Lower closes that share of the day's slots (of the booking limit, or 20 if none) — the message shows once the rest are used.</p>
              </div>
            ) : (
              <div className="space-y-2">
                <label className="text-xs font-semibold text-[#5C5A55] block">Maximum bookings per date
                  <input type="number" min={1} value={f.max_bookings} onChange={(e) => set("max_bookings", Math.max(1, Number(e.target.value) || 1))} className={`${inp} mt-1 max-w-[160px]`} data-testid="rule-max" /></label>
                <div className="text-xs font-semibold text-[#5C5A55]">Messages as the day fills <span className="font-normal text-[#8A8780]">(under 20%: no message)</span></div>
                {MSG_ROWS.map(([k, label, tone]) => (
                  <div key={k} className="grid grid-cols-[150px_1fr] items-center gap-2">
                    <span className="text-[11px] text-[#5C5A55] inline-flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: { amber: "#E8A317", orange: "#EA7A2C", deep: "#D9480F", red: "#E11D2A" }[tone] }} />{label}</span>
                    <input value={f.messages[k]} onChange={(e) => set("messages", { ...f.messages, [k]: e.target.value })} className={inp} data-testid={`rule-msg-${k}`} />
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="space-y-3">
            <Preview f={f} />
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.active} onChange={(e) => set("active", e.target.checked)} className="accent-[#E11D2A]" data-testid="rule-active" />Switched on</label>
            <button onClick={save} disabled={busy} className="w-full h-11 rounded-md bg-[#E11D2A] text-white font-semibold disabled:opacity-50 hover:bg-[#C81825] transition-colors" data-testid="rule-save">{busy ? "Saving…" : "Save"}</button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
};
