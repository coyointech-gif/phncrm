import React, { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { X, Play, Coffee, SignOut, WarningOctagon, ClipboardText, Ticket, CurrencyInr, ListChecks, SunHorizon, Sun } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { dmy } from "../../lib/dates";

const ROLES = new Set(["office", "office_staff"]);
const istNow = () => new Date(Date.now() + 5.5 * 3600e3);
const istDate = () => istNow().toISOString().slice(0, 10);
const istHour = () => istNow().getUTCHours();
const inr = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;

function Section({ icon: Icon, title, count, tone = "#2D5A27", children, testid }) {
  return (
    <div className="border border-[#E5E2D9] rounded-lg overflow-hidden" data-testid={testid}>
      <div className="flex items-center gap-2 px-3 py-2 bg-[#F7F6F2] text-xs font-semibold text-[#1A1A1A]">
        <Icon size={15} color={tone} weight="duotone"/>{title}
        <span className="ml-auto px-2 rounded-full text-[11px] text-white" style={{ background: tone }}>{count}</span>
      </div>
      <div className="max-h-40 overflow-y-auto divide-y divide-[#F0ECE3] text-xs">{children}</div>
    </div>
  );
}

const Empty = ({ text }) => <div className="px-3 py-3 text-[#8A8780] italic">{text}</div>;

function TaskLine({ s, onOpen }) {
  return (
    <button onClick={onOpen} className="w-full text-left px-3 py-1.5 hover:bg-[#FBFAF7] flex gap-2" data-testid={`brief-task-${s.id}`}>
      <span className="font-mono text-[10px] text-[#8A8780] w-24 shrink-0 truncate">{s.request_no}</span>
      <span className="flex-1 truncate">{s.customer_name}</span>
      <span className={`shrink-0 ${s.overdue ? "text-[#B91C1C] font-semibold" : "text-[#5C5A55]"}`}>
        {s.status}{s.due_date ? ` · ${dmy(s.due_date)}` : ""}
      </span>
    </button>
  );
}

function TicketLine({ t, editable, value, onChange, onOpen }) {
  return (
    <div className="px-3 py-1.5 flex items-center gap-2" data-testid={`brief-ticket-${t.id}`}>
      <button onClick={onOpen} className="font-mono text-[10px] text-[#7A2E18] w-24 shrink-0 text-left truncate hover:underline">{t.ticket_no}</button>
      <span className="flex-1 truncate">{t.customer_name} · {t.issue}</span>
      {editable ? (
        <select value={value} onChange={e => onChange(e.target.value)} data-testid={`brief-ticket-status-${t.id}`}
                className="h-7 px-1 border border-[#E5E2D9] rounded text-[11px] bg-white">
          <option value="open">Open</option><option value="in_progress">In progress</option><option value="resolved">Resolved</option>
        </select>
      ) : <span className={`shrink-0 ${t.overdue ? "text-[#B91C1C] font-semibold" : "text-[#5C5A55]"}`}>{t.overdue ? "No update 24h+" : t.status.replace("_", " ")}</span>}
    </div>
  );
}

function SecurityWarning({ last }) {
  if (!last || last.ok) return null;
  const why = !last.ended_properly ? "your duty was not ended with End duty" : "you did not log out after ending duty";
  return (
    <div className="flex gap-3 p-3 rounded-lg border border-[#F5C2B8] bg-[#FDF1EE]" data-testid="brief-security-warning">
      <WarningOctagon size={28} color="#B91C1C" weight="fill" className="shrink-0"/>
      <div className="text-xs text-[#5A1A12] leading-relaxed">
        <div className="font-semibold text-[#B91C1C] text-sm mb-0.5">Your previous session was not closed properly</div>
        On {dmy(last.duty_date)}, {why}. Leaving a session open can expose customer and payment data to others using
        the system, and it counts against your staff performance score. Please end your duty and log out every time you leave.
      </div>
    </div>
  );
}

function DutyGuide({ duty, busy, onStart }) {
  return (
    <div className="p-3 rounded-lg bg-[#F0F7EE] border border-[#CFE3C8] text-xs text-[#1A3317] space-y-1.5" data-testid="brief-duty-guide">
      <div className="font-semibold text-sm">Your working day, the right way</div>
      <div className="flex gap-2"><Play size={14} weight="fill" className="mt-0.5 shrink-0"/>Click <b>Start duty</b> as soon as you begin work, so your time is recorded accurately.</div>
      <div className="flex gap-2"><Coffee size={14} weight="fill" className="mt-0.5 shrink-0"/>Choose <b>Take break</b> whenever you step away from your system, and <b>Resume duty</b> when you return.</div>
      <div className="flex gap-2"><SignOut size={14} weight="fill" className="mt-0.5 shrink-0"/>At the end of the day, click <b>End duty</b> and then <b>Log out</b> before leaving.</div>
      {!duty && (
        <button onClick={onStart} disabled={busy} data-testid="brief-start-duty"
                className="mt-1 h-9 px-4 rounded-md bg-[#2D5A27] text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-50">
          <Play size={13} weight="fill"/>Start duty now
        </button>
      )}
    </div>
  );
}

export default function StaffBriefingPopup({ user }) {
  const nav = useNavigate();
  const [mode, setMode] = useState(null);
  const [b, setB] = useState(null);
  const [busy, setBusy] = useState(false);
  const [summary, setSummary] = useState("");
  const [tStatus, setTStatus] = useState({});
  const on = user && ROLES.has(user.role);
  const key = (m) => `rescigo_brief_${m}_${user?.id}_${istDate()}`;

  const open = useCallback(async (m) => {
    try {
      const r = await api.get("/my-duty/briefing");
      if (m === "evening" && r.data.day_summary) { localStorage.setItem(key("evening"), "1"); return; }
      setB(r.data); setMode(m);
      setTStatus(Object.fromEntries(r.data.tickets.map(t => [t.id, t.status])));
      setSummary(r.data.day_summary?.summary || "");
    } catch { /* ignore */ }
  }, [user?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!on) return undefined;
    const tick = () => {
      if (mode) return;
      if (istHour() >= 17) { if (!localStorage.getItem(key("evening"))) open("evening"); }
      else if (!localStorage.getItem(key("morning"))) open("morning");
    };
    tick();
    const t = setInterval(tick, 60000);
    return () => clearInterval(t);
  }, [on, mode, open]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!on || !mode || !b) return null;
  const close = () => { localStorage.setItem(key(mode), "1"); setMode(null); };
  const go = (path) => { close(); nav(path); };
  const startDuty = async () => {
    setBusy(true);
    try { await api.post("/my-duty/start", {}); toast.success("Duty started"); window.dispatchEvent(new Event("duty-changed")); setB(x => ({ ...x, duty: { status: "ON_DUTY_ACTIVE" } })); }
    catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  const saveEvening = async () => {
    setBusy(true);
    try {
      const updates = b.tickets.filter(t => tStatus[t.id] !== t.status).map(t => ({ id: t.id, status: tStatus[t.id] }));
      const r = await api.post("/my-duty/day-summary", { summary: summary.trim(), ticket_updates: updates });
      toast.success(`Day summary saved${r.data.tickets_updated ? ` · ${r.data.tickets_updated} tickets updated` : ""}`);
      close();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  const evening = mode === "evening";
  const pay = b.due.payments;

  return (
    <div className="fixed inset-0 z-[95] bg-black/45 flex items-center justify-center p-3" data-testid="staff-briefing-popup">
      <div className="bg-white rounded-xl w-full max-w-3xl max-h-[92vh] flex flex-col shadow-2xl overflow-hidden">
        <header className="flex items-center gap-3 px-5 py-4 border-b border-[#E5E2D9]">
          {evening ? <SunHorizon size={26} color="#C25D38" weight="duotone"/> : <Sun size={26} color="#C89E3E" weight="duotone"/>}
          <div className="flex-1">
            <div className="font-heading text-lg text-[#1A1A1A]" data-testid="brief-title">
              {evening ? `Time to wrap up, ${b.name?.split(" ")[0] || ""}` : `Good ${istHour() < 12 ? "morning" : "afternoon"}, ${b.name?.split(" ")[0] || ""}`}
            </div>
            <div className="text-[11px] text-[#8A8780]">{dmy(b.date)} · {b.counts.tasks} tasks · {b.counts.tickets} tickets · {b.counts.overdue} need attention</div>
          </div>
          <button onClick={close} data-testid="brief-close" className="h-8 w-8 rounded-md hover:bg-[#F7F6F2] inline-flex items-center justify-center"><X size={16}/></button>
        </header>
        <div className="overflow-y-auto p-5 space-y-3">
          {!evening && <SecurityWarning last={b.last_duty}/>}
          {!evening && <DutyGuide duty={b.duty} busy={busy} onStart={startDuty}/>}
          <div className="grid md:grid-cols-2 gap-3">
            <Section icon={ClipboardText} title="Assigned tasks (your customers' requests)" count={b.tasks.length} testid="brief-tasks">
              {b.tasks.length ? b.tasks.map(s => <TaskLine key={s.id} s={s} onOpen={() => go(`/operations/service-requests/${s.id}`)}/>) : <Empty text="No open requests."/>}
            </Section>
            <Section icon={Ticket} title={evening ? "Assigned tickets — update status" : "Assigned tickets"} count={b.tickets.length} tone="#7A2E18" testid="brief-tickets">
              {b.tickets.length ? b.tickets.map(t => (
                <TicketLine key={t.id} t={t} editable={evening} value={tStatus[t.id]} onOpen={() => go("/crm/tickets")}
                            onChange={(v) => setTStatus(x => ({ ...x, [t.id]: v }))}/>
              )) : <Empty text="No open tickets."/>}
            </Section>
            <Section icon={WarningOctagon} title="Due today / overdue" count={b.due.tasks.length + b.due.tickets.length} tone="#B91C1C" testid="brief-due">
              {b.due.tasks.map(s => <TaskLine key={s.id} s={s} onOpen={() => go(`/operations/service-requests/${s.id}`)}/>)}
              {b.due.tickets.map(t => <TicketLine key={t.id} t={t} onOpen={() => go("/crm/tickets")}/>)}
              {!b.due.tasks.length && !b.due.tickets.length && <Empty text="Nothing overdue. Well done."/>}
            </Section>
            <Section icon={CurrencyInr} title={`Customer payment dues · ${inr(pay.amount)}`} count={pay.count} tone="#C89E3E" testid="brief-payments">
              {pay.top?.length ? pay.top.map(p => (
                <div key={p.customer_id} className="px-3 py-1.5 flex gap-2"><span className="flex-1 truncate">{p.name}</span>
                  <span className="text-[#5C5A55]">{p.bills} bills</span><b className="font-mono">{inr(p.due)}</b></div>
              )) : <Empty text="No unpaid bills for your customers."/>}
            </Section>
          </div>
          <Section icon={ListChecks} title="To do — waiting for your action" count={b.todo.tasks.length + b.todo.tickets.length} tone="#1E3A5F" testid="brief-todo">
            {b.todo.tasks.map(s => <TaskLine key={s.id} s={s} onOpen={() => go(`/operations/service-requests/${s.id}`)}/>)}
            {b.todo.tickets.map(t => <TicketLine key={t.id} t={t} onOpen={() => go("/crm/tickets")}/>)}
            {!b.todo.tasks.length && !b.todo.tickets.length && <Empty text="All caught up."/>}
          </Section>
          {evening && (
            <div className="space-y-2" data-testid="brief-evening">
              <label className="text-xs font-semibold text-[#1A1A1A]">Today's summary (what you completed, what is pending)</label>
              <textarea value={summary} onChange={e => setSummary(e.target.value)} rows={3} data-testid="brief-summary"
                        className="w-full p-2 border border-[#E5E2D9] rounded-md text-sm" placeholder="e.g. Closed 4 tickets, scheduled 6 pickups, 2 payments followed up…"/>
              <p className="text-[11px] text-[#5C5A55]">Before you leave: click <b>End duty</b>, then <b>Log out</b>.</p>
            </div>
          )}
        </div>
        <footer className="px-5 py-3 border-t border-[#E5E2D9] flex justify-end gap-2">
          <button onClick={close} data-testid="brief-later" className="h-10 px-4 rounded-md border border-[#E5E2D9] text-sm">{evening ? "Remind me tomorrow" : "Got it"}</button>
          {evening && (
            <button onClick={saveEvening} disabled={busy || summary.trim().length < 5} data-testid="brief-save"
                    className="h-10 px-5 rounded-md bg-[#2D5A27] text-white text-sm font-semibold disabled:opacity-50">Save update</button>
          )}
        </footer>
      </div>
    </div>
  );
}
