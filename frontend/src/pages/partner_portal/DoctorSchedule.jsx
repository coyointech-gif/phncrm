import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { CalendarDots, Gear, AirplaneTilt, Prohibit, Copy, Plus, Trash, CaretLeft, CaretRight, Users, VideoCamera, Lightning, Coffee, Clock } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

const WD = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const MODE = { clinic: ["Clinic OP", Users, "#16A34A", "#F0FDF4"], teleconsult: ["Video Consult", VideoCamera, "#2563EB", "#EFF6FF"], instant: ["Instant Consult", Lightning, "#7C3AED", "#F5F3FF"] };
const STATUS = { available: ["Available", "#16A34A", "#DCFCE7"], busy: ["Busy", "#DC2626", "#FEE2E2"], leave: ["Leave", "#7C3AED", "#EDE9FE"], unavailable: ["Unavailable", "#6B7280", "#F3F4F6"] };
const inp = "h-10 px-3 rounded-xl border border-[#E5E7EB] bg-white text-sm";
const Toggle = ({ on, onClick, testid }) => (
  <button type="button" onClick={onClick} data-testid={testid} aria-pressed={on} className={`w-11 h-6 rounded-full relative transition-colors ${on ? "bg-[#16A34A]" : "bg-[#D1D5DB]"}`}>
    <span className={`absolute left-0 top-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${on ? "translate-x-5" : "translate-x-0.5"}`} /></button>
);
const fmt = (d) => new Date(d + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" });
const shift = (d, n) => { const x = new Date(d + "T00:00"); x.setDate(x.getDate() + n); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };

function SessionEditor({ s, setS }) {
  const [day, setDay] = useState("mon");
  const [w, setW] = useState({ start_time: "09:00", end_time: "12:00", modes: ["clinic"] });
  const [b, setB] = useState({ start_time: "13:00", end_time: "14:00" });
  const add = () => setS({ ...s, windows: [...s.windows, { weekday: day, ...w }] });
  return (
    <div className="space-y-4" data-testid="session-editor">
      <div className="flex flex-wrap gap-2 items-end">
        <select value={day} onChange={(e) => setDay(e.target.value)} className={inp} data-testid="sess-day" aria-label="Day">{WD.map((d) => <option key={d} value={d}>{d.toUpperCase()}</option>)}</select>
        <input type="time" value={w.start_time} onChange={(e) => setW({ ...w, start_time: e.target.value })} className={inp} data-testid="sess-start" aria-label="Start" />
        <input type="time" value={w.end_time} onChange={(e) => setW({ ...w, end_time: e.target.value })} className={inp} data-testid="sess-end" aria-label="End" />
        {Object.entries(MODE).map(([k, [l]]) => (
          <label key={k} className="flex items-center gap-1 text-sm"><input type="checkbox" checked={w.modes.includes(k)} data-testid={`sess-mode-${k}`}
            onChange={(e) => setW({ ...w, modes: e.target.checked ? [...w.modes, k] : w.modes.filter((x) => x !== k) })} />{l}</label>
        ))}
        <button type="button" onClick={add} className="h-10 px-4 rounded-xl bg-[#E11D2A] text-white text-sm font-semibold inline-flex items-center gap-1" data-testid="sess-add"><Plus size={14} />Add session</button>
        <span className="mx-2 text-[#D1D5DB]">|</span>
        <input type="time" value={b.start_time} onChange={(e) => setB({ ...b, start_time: e.target.value })} className={inp} data-testid="break-start" aria-label="Break start" />
        <input type="time" value={b.end_time} onChange={(e) => setB({ ...b, end_time: e.target.value })} className={inp} data-testid="break-end" aria-label="Break end" />
        <button type="button" onClick={() => setS({ ...s, breaks: [...s.breaks, { weekday: day, ...b }] })} className="h-10 px-4 rounded-xl border text-sm font-semibold inline-flex items-center gap-1" data-testid="break-add"><Coffee size={14} />Add break</button>
      </div>
      <div className="grid md:grid-cols-7 gap-2">
        {WD.map((d) => (
          <div key={d} className="rounded-xl border border-[#F3F4F6] p-2 min-h-[90px]" data-testid={`sess-col-${d}`}>
            <div className="text-xs font-bold text-[#111827] mb-1">{d.toUpperCase()}</div>
            {s.windows.map((x, i) => x.weekday === d && (
              <div key={i} className="text-[11px] rounded-lg bg-[#F8FAFC] px-2 py-1 mb-1 flex items-center gap-1">
                <span className="flex-1">{x.start_time}–{x.end_time}<br /><span className="text-[#6B7280]">{x.modes.map((m) => MODE[m]?.[0] || m).join(", ")}</span></span>
                <button type="button" onClick={() => setS({ ...s, windows: s.windows.filter((_, j) => j !== i) })} aria-label="Remove session" data-testid={`sess-del-${d}-${i}`}><Trash size={12} className="text-[#DC2626]" /></button>
              </div>
            ))}
            {s.breaks.map((x, i) => x.weekday === d && (
              <div key={`b${i}`} className="text-[11px] rounded-lg bg-[#FFF7ED] text-[#C2410C] px-2 py-1 mb-1 flex items-center gap-1">
                <span className="flex-1">Break {x.start_time}–{x.end_time}</span>
                <button type="button" onClick={() => setS({ ...s, breaks: s.breaks.filter((_, j) => j !== i) })} aria-label="Remove break" data-testid={`break-del-${d}-${i}`}><Trash size={12} /></button>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function DoctorSchedule() {
  const [d, setD] = useState(null);
  const [edit, setEdit] = useState(null);
  const [tab, setTab] = useState("calendar");
  const [week, setWeek] = useState(null);
  const [leave, setLeave] = useState({ from_date: "", to_date: "", reason: "" });
  const [blk, setBlk] = useState({ date: "", start_time: "", end_time: "", reason: "" });
  const [copy, setCopy] = useState({ from_day: "mon", to_days: [] });
  const load = (w = week) => partnerApi.get("/service-partners/me/care/schedule", { params: { week_start: w || undefined } }).then((r) => { setD(r.data); setEdit({ windows: r.data.windows, breaks: r.data.breaks, settings: r.data.settings }); }).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const go = (n) => { const w = shift(d.week_start, n); setWeek(w); load(w); };
  const save = async (body = edit) => { try { const r = await partnerApi.put("/service-partners/me/care/schedule", body); setD(r.data); setEdit({ windows: r.data.windows, breaks: r.data.breaks, settings: r.data.settings }); toast.success("Schedule saved"); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const post = async (url, body, msg) => { try { const r = await partnerApi.post(url, body); toast.success(msg + (r.data.affected_bookings ? ` · ${r.data.affected_bookings} booking(s) on these days need rescheduling` : "")); load(); return true; } catch (e) { toast.error(fmtPartnerErr(e)); return false; } };
  const del = async (url) => { try { await partnerApi.delete(url); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const avail = async (v) => { try { await partnerApi.put("/service-partners/me/care/schedule/availability", { availability: v }); setD({ ...d, availability: v }); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  if (!d || !edit) return <AutoShell title="My Schedule & Availability" testid="doctor-schedule"><div className="text-sm text-[#6B7280]">Loading…</div></AutoShell>;
  const st = edit.settings;
  const setSt = (patch) => setEdit({ ...edit, settings: { ...st, ...patch } });
  const tabs = [["calendar", "Calendar & Schedule", CalendarDots], ["sessions", "Session Settings", Gear], ["leave", "Holidays & Leave", AirplaneTilt]];
  return (
    <AutoShell title="My Schedule & Availability" subtitle="Manage your clinic, video and instant consultation schedule, slots, breaks, leaves and availability." testid="doctor-schedule"
      right={<select value={d.availability} onChange={(e) => avail(e.target.value)} className="h-10 px-3 rounded-xl border border-[#BBF7D0] bg-[#F0FDF4] text-sm font-semibold text-[#166534]" data-testid="sched-availability" aria-label="Availability">
        {[["available", "Available"], ["busy", "Busy"], ["on_break", "On break"], ["unavailable", "Unavailable"]].map(([k, l]) => <option key={k} value={k}>Availability: {l}</option>)}</select>}>
      <div className="flex flex-wrap gap-2 mb-4">
        {tabs.map(([k, l, I]) => <button key={k} type="button" onClick={() => setTab(k)} className={`h-11 px-5 rounded-xl text-sm font-semibold border inline-flex items-center gap-2 ${tab === k ? "bg-[#E11D2A] text-white border-[#E11D2A]" : "bg-white"}`} data-testid={`sched-tab-${k}`}><I size={18} />{l}</button>)}
      </div>
      {tab === "calendar" && (
        <div className="grid xl:grid-cols-[1fr_340px] gap-4">
          <Panel testid="sched-week">
            <div className="flex items-center gap-2 px-5 pt-4 pb-3">
              <button type="button" onClick={() => go(-7)} className="w-9 h-9 rounded-lg border grid place-items-center" aria-label="Previous week" data-testid="sched-prev"><CaretLeft /></button>
              <h2 className="font-bold text-lg flex-1" data-testid="sched-range">{fmt(d.days[0].date)} – {fmt(d.days[6].date)}</h2>
              <button type="button" onClick={() => { setWeek(null); load(null); }} className="h-9 px-3 rounded-lg border text-sm" data-testid="sched-today">Today</button>
              <button type="button" onClick={() => go(7)} className="w-9 h-9 rounded-lg border grid place-items-center" aria-label="Next week" data-testid="sched-next"><CaretRight /></button>
            </div>
            <div className="grid grid-cols-7 gap-2 px-4 pb-4 overflow-x-auto min-w-[760px]">
              {d.days.map((day) => {
                const [sl, sc, sb] = STATUS[day.status];
                return (
                  <div key={day.date} className="space-y-2" data-testid={`sched-day-${day.date}`}>
                    <div className="text-center"><div className="font-bold text-sm">{day.weekday.toUpperCase()}</div><div className="text-xs text-[#6B7280]">{fmt(day.date)}</div>
                      <span className="inline-block mt-1 px-2 py-0.5 rounded-md text-[11px] font-semibold" style={{ color: sc, background: sb }} data-testid={`sched-status-${day.date}`}>{sl}</span></div>
                    {day.leave ? <div className="rounded-xl bg-[#EDE9FE] text-[#6D28D9] p-3 text-center text-xs font-semibold min-h-[140px] grid place-items-center"><span><AirplaneTilt size={22} className="mx-auto" />Leave<br /><span className="font-normal">{day.leave}</span></span></div> : <>
                      {day.sessions.map((s, i) => {
                        const m = MODE[s.modes[0]] || MODE.clinic;
                        const I = m[1];
                        return <div key={i} className="rounded-xl p-2 text-[11px] border" style={{ background: s.full ? "#FEE2E2" : m[3], borderColor: "#F3F4F6" }}>
                          <I size={16} style={{ color: m[2] }} /><div className="font-bold">{s.modes.map((x) => MODE[x]?.[0] || x).join(" + ")}</div>
                          <div>{s.start_time} – {s.end_time}</div><div className="text-[#6B7280]">{s.full ? "Full" : `${s.booked}/${s.slots} booked`}</div></div>;
                      })}
                      {day.breaks.map((b, i) => <div key={`b${i}`} className="rounded-xl p-2 text-[11px] bg-[#FFF7ED] text-[#C2410C]"><Coffee size={14} />Break {b.start_time}–{b.end_time}</div>)}
                      {day.blocks.map((b) => <div key={b.id} className="rounded-xl p-2 text-[11px] bg-[#F3F4F6] flex items-start gap-1"><span className="flex-1"><Prohibit size={14} />Blocked {b.start_time}–{b.end_time}{b.reason ? ` · ${b.reason}` : ""}</span>
                        <button type="button" onClick={() => del(`/service-partners/me/care/schedule/blocks/${b.id}`)} aria-label="Remove block" data-testid={`block-del-${b.id}`}><Trash size={12} /></button></div>)}
                      {!day.sessions.length && <div className="rounded-xl border border-dashed p-3 text-center text-[11px] text-[#9CA3AF]">No sessions</div>}
                    </>}
                  </div>
                );
              })}
            </div>
            <div className="flex flex-wrap gap-6 px-5 py-3 border-t text-sm" data-testid="sched-summary">
              <b>This week</b><span>Clinic OP <b>{d.summary.clinic} slots</b></span><span>Video <b>{d.summary.teleconsult} slots</b></span><span>Instant <b>{d.summary.instant} slots</b></span><span>Leave <b>{d.leave_days} day(s)</b></span>
            </div>
          </Panel>
          <div className="space-y-4">
            <Panel title="Consultation Modes" icon={Gear} testid="sched-modes">
              <div className="px-5 pb-4 space-y-3">
                {Object.entries(MODE).map(([k, [l, I]]) => (
                  <div key={k} className="flex items-center gap-2 text-sm"><I size={18} /><span className="flex-1">{l}</span>
                    <Toggle on={st.modes_enabled[k] !== false} onClick={() => { const n = { ...edit, settings: { ...st, modes_enabled: { ...st.modes_enabled, [k]: st.modes_enabled[k] === false } } }; setEdit(n); save(n); }} testid={`mode-toggle-${k}`} /></div>
                ))}
              </div>
            </Panel>
            <Panel title="Weekly Availability" icon={Clock} testid="sched-weekly">
              <table className="w-full text-sm mx-1 mb-3"><thead className="text-xs text-[#6B7280]"><tr><th className="text-left px-4">Day</th><th>Clinic</th><th>Video</th><th>Instant</th></tr></thead>
                <tbody>{WD.map((w) => { const ms = new Set(d.windows.filter((x) => x.weekday === w).flatMap((x) => x.modes)); return (
                  <tr key={w} className="border-t"><td className="px-4 py-1.5 font-semibold">{w.toUpperCase()}</td>{["clinic", "teleconsult", "instant"].map((m) => <td key={m} className="text-center">{ms.has(m) ? <span className="text-[#16A34A] font-bold">✓</span> : "–"}</td>)}</tr>); })}</tbody></table>
            </Panel>
            <Panel title="Quick Actions" icon={Plus} testid="sched-quick">
              <div className="px-5 pb-4 space-y-3 text-sm">
                <div className="font-semibold">Block time</div>
                <div className="grid grid-cols-2 gap-2">
                  <input type="date" value={blk.date} onChange={(e) => setBlk({ ...blk, date: e.target.value })} className={inp} data-testid="block-date" aria-label="Block date" />
                  <input value={blk.reason} onChange={(e) => setBlk({ ...blk, reason: e.target.value })} placeholder="Reason" className={inp} data-testid="block-reason" />
                  <input type="time" value={blk.start_time} onChange={(e) => setBlk({ ...blk, start_time: e.target.value })} className={inp} data-testid="block-start" aria-label="Block start" />
                  <input type="time" value={blk.end_time} onChange={(e) => setBlk({ ...blk, end_time: e.target.value })} className={inp} data-testid="block-end" aria-label="Block end" />
                </div>
                <button type="button" disabled={!blk.date || !blk.start_time || !blk.end_time} onClick={async () => (await post("/service-partners/me/care/schedule/blocks", blk, "Time blocked")) && setBlk({ date: "", start_time: "", end_time: "", reason: "" })}
                  className="w-full h-10 rounded-xl border font-semibold inline-flex items-center justify-center gap-1 disabled:opacity-50" data-testid="block-add"><Prohibit size={15} />Block time</button>
                <div className="font-semibold pt-2">Copy schedule</div>
                <div className="flex flex-wrap gap-1 items-center">
                  <select value={copy.from_day} onChange={(e) => setCopy({ ...copy, from_day: e.target.value })} className={inp} data-testid="copy-from" aria-label="Copy from">{WD.map((w) => <option key={w} value={w}>{w.toUpperCase()}</option>)}</select>
                  <span>to</span>{WD.filter((w) => w !== copy.from_day).map((w) => <label key={w} className="text-xs flex items-center gap-0.5"><input type="checkbox" checked={copy.to_days.includes(w)} data-testid={`copy-to-${w}`}
                    onChange={(e) => setCopy({ ...copy, to_days: e.target.checked ? [...copy.to_days, w] : copy.to_days.filter((x) => x !== w) })} />{w}</label>)}
                </div>
                <button type="button" disabled={!copy.to_days.length} onClick={async () => (await post("/service-partners/me/care/schedule/copy", copy, "Schedule copied")) && setCopy({ ...copy, to_days: [] })}
                  className="w-full h-10 rounded-xl border font-semibold inline-flex items-center justify-center gap-1 disabled:opacity-50" data-testid="copy-apply"><Copy size={15} />Copy schedule</button>
              </div>
            </Panel>
          </div>
        </div>
      )}
      {tab === "sessions" && (
        <div className="space-y-4">
          <Panel title="Session & Slot Settings" icon={Clock} testid="sched-slot-settings">
            <div className="px-5 pb-4 grid md:grid-cols-4 gap-4 text-sm">
              <label>Appointment duration<select value={st.duration_min} onChange={(e) => setSt({ duration_min: +e.target.value })} className={`${inp} w-full mt-1`} data-testid="set-duration">{[5, 10, 15, 20, 30, 45, 60].map((n) => <option key={n} value={n}>{n} minutes</option>)}</select></label>
              <label>Max appointments per session<input type="number" min={1} max={200} value={st.max_per_session} onChange={(e) => setSt({ max_per_session: +e.target.value })} className={`${inp} w-full mt-1`} data-testid="set-max" /></label>
              <div className="flex items-center gap-2 pt-6">Prevent double booking<Toggle on={st.prevent_double_booking} onClick={() => setSt({ prevent_double_booking: !st.prevent_double_booking })} testid="set-double" /></div>
            </div>
          </Panel>
          <Panel title="Weekly Sessions & Breaks" icon={CalendarDots}><div className="px-5 pb-5"><SessionEditor s={edit} setS={setEdit} /></div></Panel>
          <button type="button" onClick={() => save()} className="h-11 px-6 rounded-xl bg-[#E11D2A] text-white font-semibold" data-testid="sched-save">Save schedule</button>
        </div>
      )}
      {tab === "leave" && (
        <Panel title="Holidays & Leave" icon={AirplaneTilt} testid="sched-leave">
          <div className="px-5 pb-5 space-y-4">
            <div className="flex flex-wrap gap-2 items-end text-sm">
              <label>From<input type="date" value={leave.from_date} onChange={(e) => setLeave({ ...leave, from_date: e.target.value })} className={`${inp} block mt-1`} data-testid="leave-from" /></label>
              <label>To<input type="date" value={leave.to_date} onChange={(e) => setLeave({ ...leave, to_date: e.target.value })} className={`${inp} block mt-1`} data-testid="leave-to" /></label>
              <label>Reason<input value={leave.reason} onChange={(e) => setLeave({ ...leave, reason: e.target.value })} className={`${inp} block mt-1`} placeholder="Personal, conference…" data-testid="leave-reason" /></label>
              <button type="button" disabled={!leave.from_date || !leave.to_date} onClick={async () => (await post("/service-partners/me/care/schedule/leaves", leave, "Leave applied — patients can't book these days")) && setLeave({ from_date: "", to_date: "", reason: "" })}
                className="h-10 px-4 rounded-xl bg-[#E11D2A] text-white font-semibold disabled:opacity-50" data-testid="leave-apply">Apply leave</button>
            </div>
            {d.leaves.length === 0 ? <div className="text-sm text-[#6B7280]">No leave planned.</div> : d.leaves.map((l) => (
              <div key={l.id} className="flex items-center gap-3 border-t py-2 text-sm" data-testid={`leave-${l.id}`}><AirplaneTilt size={18} className="text-[#7C3AED]" />
                <span className="flex-1">{fmt(l.from)} – {fmt(l.to)} {l.reason && <span className="text-[#6B7280]">· {l.reason}</span>}</span>
                <button type="button" onClick={() => del(`/service-partners/me/care/schedule/leaves/${l.id}`)} className="text-[#DC2626] text-sm font-semibold" data-testid={`leave-del-${l.id}`}>Remove</button></div>
            ))}
          </div>
        </Panel>
      )}
    </AutoShell>
  );
}
