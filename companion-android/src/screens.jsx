import React, { useEffect, useState } from "react";
import { Ic, Avatar, Member, CALL_TYPES, OUTCOMES, OUT_PILL, TYPE_META, label, dur, dt, day, fmtPhone, inr } from "./ui.jsx";

const WEB = "https://rescigo.in";
const open = (path) => window.open(`${WEB}${path}`, "_blank");

// ── Home ───────────────────────────────────────────────────────────
const KPIS = [["today", "Today's Calls", "phone", "var(--g)"], ["incoming", "Incoming", "in", "var(--g)"], ["attended", "Attended", "check", "#2563EB"],
  ["missed", "Missed", "x", "var(--red)"], ["callback_due", "Callback Due", "clock", "var(--amber)"], ["unmatched", "Unmatched", "users", "#4F46E5"]];

export function Home({ dash, live, pending, onAction }) {
  return (
    <>
      {live && <button className="banner live" style={{ width: "100%" }} onClick={() => onAction("active")} data-testid="home-live">
        <Ic n="phone" /><span className="grow b" style={{ textAlign: "left" }}>Call in progress · {live.customer_name || fmtPhone(live.number || live.phone_raw)}</span><Ic n="ext" s={16} /></button>}
      {pending > 0 && <div className="banner warn"><Ic n="sync" /><span className="grow small">{pending} call log(s) saved offline — will sync automatically.</span></div>}
      <div className="kpis">{KPIS.map(([k, l, n, c]) => (
        <div key={k} className="kpi" data-testid={`kpi-${k}`}><div className="ic" style={{ background: "#F2F6F3", color: c }}><Ic n={n} s={18} /></div>
          <div className="v">{dash?.[k] ?? "—"}</div><div className="l">{l}</div></div>))}</div>
      <div className="h2">Quick actions</div>
      <div className="actions">
        {[["active", "Active Call", "phone", !!live], ["search", "Search Customer", "search"], ["log", "Log a Call", "note"],
          ["missed", "Missed Calls", "x"], ["callbacks", "Callback List", "clock"], ["recent", "Recent Calls", "list"]].map(([k, l, n, hot]) => (
          <button key={k} className={`action ${hot ? "hot" : ""}`} onClick={() => onAction(k)} data-testid={`act-${k}`}><span className="ic"><Ic n={n} /></span>{l}</button>))}
      </div>
    </>
  );
}

// ── Customer identification + quick profile ───────────────────────
export function CustomerPanel({ api, number, selected, onSelect, onDial }) {
  const [ms, setMs] = useState(null);
  const [q, setQ] = useState("");
  const [res, setRes] = useState([]);
  const [p, setP] = useState(null);
  useEffect(() => {
    if (!number) { setMs([]); return; }
    api("/api/crm/phone/identify", { params: { number } }).then((r) => { setMs(r.matches); if (r.matches.length === 1 && !selected) onSelect(r.matches[0]); }).catch(() => setMs([]));
  }, [number]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (q.trim().length < 2) { setRes([]); return undefined; }
    const t = setTimeout(() => api("/api/crm/phone/search", { params: { q: q.trim(), limit: 15 } }).then((r) => setRes(r.results)).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setP(null);
    if (selected?.id) api(`/api/crm/phone/customer/${selected.id}/quick`).then(setP).catch(() => setP(false));
  }, [selected?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (selected?.id && p) return <QuickProfile p={p} onChange={() => onSelect(null)} onDial={onDial} />;
  if (selected?.id) return <div className="card muted">Loading profile…</div>;
  return (
    <div className="card" data-testid="identify">
      {ms === null ? <div className="muted">Looking up {fmtPhone(number)}…</div> : ms.length === 0 && number ? (
        <div style={{ textAlign: "center" }} data-testid="unknown-caller">
          <div className="b" style={{ color: "var(--red)", fontSize: 17 }}>Unknown Caller</div>
          <div className="muted small">{fmtPhone(number)} isn't linked to a Rescigo customer.</div>
        </div>) : ms.length > 1 ? <div className="b" style={{ marginBottom: 6 }}>{ms.length} customers share this number — pick one</div> : null}
      {(ms || []).map((c) => <Match key={c.id} c={c} onPick={() => onSelect(c)} />)}
      <div className="lbl">Search customer</div>
      <input className="input" placeholder="Name, mobile or customer ID" value={q} onChange={(e) => setQ(e.target.value)} data-testid="identify-search" />
      {res.map((c) => <Match key={c.id} c={c} onPick={() => onSelect(c)} />)}
      <div className="grid2" style={{ marginTop: 12 }}>
        <button className="btn sec sm" onClick={() => open(`/customers?new_phone=${encodeURIComponent(number || "")}`)} data-testid="create-customer"><Ic n="plus" s={16} />New Customer</button>
        <button className="btn ghost sm" onClick={() => onSelect({ unmatched: true })} data-testid="save-unmatched">Save as Unmatched</button>
      </div>
    </div>
  );
}

const Match = ({ c, onPick }) => (
  <button className="item" onClick={onPick} data-testid={`match-${c.id}`}>
    <Avatar name={c.name} />
    <span className="grow"><span className="b trunc" style={{ display: "block" }}>{c.name}</span>
      <span className="small muted">{c.customer_code} · {fmtPhone(c.phone)}</span>
      {(c.ward_name || c.address) && <span className="small muted trunc" style={{ display: "block" }}><Ic n="pin" s={11} /> {c.ward_name || c.address}</span>}
      {"membership" in c && <span style={{ display: "block", marginTop: 4 }}><Member m={c.membership} /></span>}</span>
  </button>
);

function QuickProfile({ p, onChange, onDial }) {
  const c = p.customer, m = p.membership;
  const ph = String(c.phone || "").replace(/\D/g, "").slice(-10);
  return (
    <div className="card" data-testid="quick-profile">
      <div className="row"><Avatar name={c.name} lg />
        <div className="grow"><div className="b" style={{ fontSize: 19 }} data-testid="qp-name">{c.name}</div>
          <div className="small muted">{c.customer_code} · <span className="pill g">Existing Customer</span></div>
          <div className="small" style={{ marginTop: 4 }}>{fmtPhone(c.phone)}</div></div>
        <button className="small b" style={{ color: "var(--g)" }} onClick={onChange} data-testid="qp-change">Change</button></div>
      <div className="small muted" style={{ marginTop: 10 }}><Ic n="pin" s={12} /> {[c.house_name, c.address].filter(Boolean).join(", ") || "—"} · Ward {c.ward_name || "—"}</div>
      <div className="grid2" style={{ marginTop: 12 }}>
        <div className="kpi"><div className="l">Happiness membership</div><div className="b" style={{ marginTop: 4 }}>{m ? <Member m={m} /> : "None"}</div>{m && <div className="small muted">till {day(m.expiry_at)}</div>}</div>
        <div className="kpi"><div className="l">Service plan</div><div className="b small" style={{ marginTop: 4 }}>{c.package_name || "Not assigned"}</div></div>
        <div className="kpi"><div className="l">Next pickup</div><div className="b">{day(p.next_pickup?.scheduled_date)}</div></div>
        <div className="kpi"><div className="l">Last service</div><div className="b">{day(p.last_service?.scheduled_date)}</div></div>
        <div className="kpi"><div className="l">Outstanding</div><div className="b" style={{ color: p.outstanding > 0 ? "var(--red)" : "var(--g)" }}>{inr(p.outstanding)}</div></div>
        <div className="kpi"><div className="l">Pending tickets</div><div className="b" style={{ color: p.pending_tickets.length ? "var(--red)" : "inherit" }}>{p.pending_tickets.length}</div></div>
      </div>
      {p.recent_requests.length > 0 && <><div className="lbl">Recent service requests</div>
        {p.recent_requests.slice(0, 3).map((r) => <div key={r.id} className="item small"><Ic n="truck" s={16} c="var(--g)" /><span className="grow">{r.request_no} · {r.service_type}</span><span className="pill n">{(r.status || "").toLowerCase()}</span></div>)}</>}
      <div className="grid3" style={{ marginTop: 12 }}>
        <button className="btn sec sm" onClick={() => open(`/customers/${c.id}`)} data-testid="qp-open"><Ic n="ext" s={14} />Profile</button>
        <button className="btn sec sm" onClick={() => open(`/crm/tickets?new_phone=${encodeURIComponent(c.phone || "")}`)} data-testid="qp-ticket"><Ic n="ticket" s={14} />Ticket</button>
        <button className="btn sec sm" onClick={() => open(`/operations/service-requests/new?customer_id=${c.id}`)} data-testid="qp-sr"><Ic n="truck" s={14} />Request</button>
        <button className="btn sec sm" onClick={() => open(`/crm/chats?start=${c.id}`)} data-testid="qp-chat"><Ic n="chat" s={14} />Chat</button>
        <button className="btn sec sm" onClick={() => window.open(`https://wa.me/91${ph}`, "_blank")} data-testid="qp-wa"><Ic n="wa" s={14} />WhatsApp</button>
        <button className="btn pri sm" onClick={() => onDial(c.phone)} data-testid="qp-call"><Ic n="phone" s={14} />Call back</button>
      </div>
    </div>
  );
}

// ── Live call screen ──────────────────────────────────────────────
export function CallScreen({ call, row, api, onControl, onClose, onLog }) {
  const [now, setNow] = useState(Date.now());
  const [sel, setSel] = useState(null);
  const [speaker, setSpeaker] = useState(false);
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  useEffect(() => { if (row?.customer_id && !sel) setSel({ id: row.customer_id }); }, [row?.customer_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const st = call.state;
  const ringing = st === "ringing" || st === "dialing";
  const ended = ["ended", "missed", "rejected"].includes(st);
  const can = (k) => !call.controls?.length || call.controls.includes(k);
  const secs = row?.answered_at ? (now - new Date(row.answered_at).getTime()) / 1000 : call.answeredAt ? (now - call.answeredAt) / 1000 : 0;
  const lab = ended ? (st === "missed" ? "Missed Call" : "Call Ended") : call.direction === "outgoing" ? (ringing ? "Calling…" : "Outgoing Call") : ringing ? "Incoming Call" : st === "holding" ? "On Hold" : "Call in Progress";
  return (
    <div className="callscr" data-testid="call-screen">
      <div className="in">
        <button onClick={onClose} style={{ color: "#fff" }} className="row small b" data-testid="call-minimise"><Ic n="back" s={16} />Back</button>
        <div className="who">
          <div className="lab" data-testid="call-label">{lab}</div>
          <div className="num" data-testid="call-number">{fmtPhone(call.number)}</div>
          <div style={{ marginTop: 6, fontWeight: 700 }} data-testid="call-who">{row?.customer_name ? `${row.customer_name} · ${row.customer_code || ""}` : row ? "Unknown Caller" : "Identifying…"}</div>
          <div style={{ marginTop: 6 }}><span className={`pill ${row?.customer_name ? "g" : "r"}`}>{row?.customer_name ? "Existing Customer" : "Unknown Caller"}</span></div>
          {!ringing && !ended && <div className="timer" data-testid="call-timer">{dur(secs)}</div>}
          {ended && row && <div className="timer">{dur(row.duration_sec)}</div>}
        </div>
        {!ended && <div className="ctrls">
          {ringing && call.direction === "incoming" && can("answer") && <button className="ctrl ans" onClick={() => onControl("answer")} data-testid="ctl-answer"><span className="c"><Ic n="phone" s={26} /></span>Answer</button>}
          {!ringing && can("mute") && <button className={`ctrl ${call.muted ? "on" : ""}`} onClick={() => onControl(call.muted ? "unmute" : "mute")} data-testid="ctl-mute"><span className="c"><Ic n={call.muted ? "micoff" : "mic"} s={24} /></span>{call.muted ? "Unmute" : "Mute"}</button>}
          {!ringing && can("hold") && <button className={`ctrl ${st === "holding" ? "on" : ""}`} onClick={() => onControl(st === "holding" ? "unhold" : "hold")} data-testid="ctl-hold"><span className="c"><Ic n={st === "holding" ? "play" : "pause"} s={24} /></span>{st === "holding" ? "Resume" : "Hold"}</button>}
          {!ringing && <button className={`ctrl ${speaker ? "on" : ""}`} onClick={() => { onControl(speaker ? "earpiece" : "speaker"); setSpeaker(!speaker); }} data-testid="ctl-speaker"><span className="c"><Ic n="speaker" s={24} /></span>Speaker</button>}
          <button className="ctrl end" onClick={() => onControl("end")} data-testid="ctl-end"><span className="c"><Ic n="end" s={26} /></span>{ringing && call.direction === "incoming" ? "Decline" : "End"}</button>
        </div>}
        <CustomerPanel api={api} number={call.number} selected={sel} onSelect={setSel} onDial={() => {}} />
        <button className="btn pri" onClick={() => onLog(sel)} disabled={!row} data-testid="call-log">{ended ? "Save call log" : "Log notes now"}</button>
      </div>
    </div>
  );
}

// ── Call log form (bottom sheet) ──────────────────────────────────
export function LogSheet({ row, number: num0, customer, staff, onSave, onClose }) {
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  const [f, setF] = useState({ number: num0 || "", direction: row ? (row.type === "outgoing" ? "outgoing" : ["missed", "rejected"].includes(row.type) ? "missed" : "incoming") : "outgoing",
    call_type: "", outcome: "", notes: "", fu: false, date: tomorrow, time: "10:00", assign_to: "", priority: "medium" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const save = async () => {
    if (!row && f.number.replace(/\D/g, "").length < 6) return setErr("Enter the phone number");
    if (!f.call_type || !f.outcome) return setErr("Pick the call type and the outcome");
    setBusy(true); setErr("");
    try {
      await onSave({ call_id: row?.id, number: row ? undefined : f.number, direction: f.direction, customer_id: customer?.id || undefined, unmatched: !!customer?.unmatched,
        call_type: f.call_type, outcome: f.outcome, notes: f.notes, duration_sec: row ? undefined : 0,
        follow_up: f.fu || f.outcome === "callback" ? { date: f.date, time: f.time, assign_to: f.assign_to || undefined, priority: f.priority, reason: f.notes.slice(0, 300) } : undefined });
    } catch (e) { setErr(String(e.message || e)); setBusy(false); }
  };
  return (
    <div className="sheet-bg" onClick={onClose}><div className="sheet" onClick={(e) => e.stopPropagation()} data-testid="log-sheet">
      <div className="row"><div className="b grow" style={{ fontSize: 18 }}>Log this call</div><button onClick={onClose} data-testid="log-close"><Ic n="x" /></button></div>
      {row && <div className="kpi" style={{ marginTop: 10 }}>
        <div className="row small"><span className="grow mono">{row.call_no}</span><span className="pill n">{row.type}</span></div>
        <div className="small muted" style={{ marginTop: 4 }}>{fmtPhone(row.phone_raw)} · started {dt(row.started_at)}{row.answered_at ? ` · answered ${dt(row.answered_at)}` : ""}{row.ended_at ? ` · ended ${dt(row.ended_at)}` : ""} · {dur(row.duration_sec)}</div>
        <div className="small" style={{ marginTop: 2 }}>{row.customer_name || customer?.name || (customer?.unmatched ? "Unmatched caller" : "No customer selected")}</div></div>}
      {!row && <><label className="lbl">Phone number</label><input className="input" inputMode="tel" value={f.number} onChange={(e) => set("number", e.target.value)} data-testid="log-number" />
        <label className="lbl">Direction</label><div className="chips">{["incoming", "outgoing", "missed", "callback"].map((d) => <button key={d} className={`chip ${f.direction === d ? "on" : ""}`} onClick={() => set("direction", d)} data-testid={`log-dir-${d}`}>{d[0].toUpperCase() + d.slice(1)}</button>)}</div></>}
      <label className="lbl">Call type *</label>
      <div className="chips">{CALL_TYPES.map(([k, l]) => <button key={k} className={`chip ${f.call_type === k ? "on" : ""}`} onClick={() => set("call_type", k)} data-testid={`log-type-${k}`}>{l}</button>)}</div>
      <label className="lbl">Call outcome *</label>
      <div className="chips">{OUTCOMES.map(([k, l]) => <button key={k} className={`chip ${f.outcome === k ? "on" : ""}`} onClick={() => { set("outcome", k); if (k === "callback") set("fu", true); }} data-testid={`log-outcome-${k}`}>{l}</button>)}</div>
      <label className="lbl">Call notes</label>
      <textarea className="textarea" maxLength={1000} value={f.notes} onChange={(e) => set("notes", e.target.value)} placeholder="What did the customer need?" data-testid="log-notes" />
      <label className="row" style={{ marginTop: 12 }}><input type="checkbox" checked={f.fu} onChange={(e) => set("fu", e.target.checked)} style={{ width: 20, height: 20, accentColor: "var(--g)" }} data-testid="log-fu" /><span className="b">Follow-up needed</span></label>
      {f.fu && <div className="grid2" style={{ marginTop: 8 }}>
        <input type="date" className="input" value={f.date} onChange={(e) => set("date", e.target.value)} data-testid="log-fu-date" />
        <input type="time" className="input" value={f.time} onChange={(e) => set("time", e.target.value)} data-testid="log-fu-time" />
        <select className="select" value={f.assign_to} onChange={(e) => set("assign_to", e.target.value)} data-testid="log-fu-assign"><option value="">Assign to me</option>{staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <select className="select" value={f.priority} onChange={(e) => set("priority", e.target.value)} data-testid="log-fu-priority">{["low", "medium", "high", "urgent"].map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}</select>
      </div>}
      {err && <div className="err">{err}</div>}
      <button className="btn pri" style={{ marginTop: 16 }} onClick={save} disabled={busy} data-testid="log-save">{busy ? "Saving…" : "SAVE CALL LOG"}</button>
    </div></div>
  );
}

// ── History ───────────────────────────────────────────────────────
const HTABS = [["all", "All"], ["incoming", "Incoming"], ["outgoing", "Outgoing"], ["missed", "Missed"], ["callback", "Callback Due"], ["unmatched", "Unmatched"]];
export function History({ api, tab0 = "all", refresh, onOpen }) {
  const [tab, setTab] = useState(tab0);
  const [d, setD] = useState(null);
  useEffect(() => setTab(tab0), [tab0]);
  useEffect(() => { api("/api/crm/phone/history", { params: { tab, days: 30, limit: 100 } }).then(setD).catch(() => setD({ rows: [], counts: {} })); }, [tab, refresh]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <div className="tabs">{HTABS.map(([k, l]) => <button key={k} className={`tab ${tab === k ? "on" : ""}`} onClick={() => setTab(k)} data-testid={`hist-tab-${k}`}>{l} {d?.counts?.[k] != null ? `(${d.counts[k]})` : ""}</button>)}</div>
      <div className="card" style={{ padding: "4px 14px" }} data-testid="history-list">
        {!d ? <div className="muted" style={{ padding: 14 }}>Loading…</div> : d.rows.length === 0 ? <div className="muted" style={{ padding: 14 }}>No calls here.</div> : d.rows.map((c) => {
          const [n, col] = TYPE_META[c.type] || TYPE_META.incoming;
          return (
            <button key={c.id} className="item" onClick={() => onOpen(c)} data-testid={`hist-${c.id}`}>
              <span className="avatar" style={{ background: "#F2F6F3", color: col }}><Ic n={n} s={18} /></span>
              <span className="grow"><span className="b trunc" style={{ display: "block", color: c.customer_name ? "inherit" : "var(--red)" }}>{c.customer_name || "Unknown Caller"}</span>
                <span className="small muted">{fmtPhone(c.phone_raw)} · {dt(c.started_at)} · {c.duration_sec ? dur(c.duration_sec) : "—"}</span>
                <span className="small muted trunc" style={{ display: "block" }}>{c.staff_name}</span></span>
              {c.outcome ? <span className={`pill ${OUT_PILL[c.outcome] || "n"}`}>{label(OUTCOMES, c.outcome)}</span> : ["missed", "rejected"].includes(c.type) ? <span className="pill r">Missed</span> : <span className="pill n">Log</span>}
            </button>);
        })}
      </div>
    </>
  );
}

// ── Callbacks ─────────────────────────────────────────────────────
export function Callbacks({ api, refresh, onDial, onDone }) {
  const [rows, setRows] = useState(null);
  const [resch, setResch] = useState(null);
  const load = () => api("/api/crm/phone/callbacks", { params: { status: "open" } }).then((r) => setRows(r.rows)).catch(() => setRows([]));
  useEffect(() => { load(); }, [refresh]); // eslint-disable-line react-hooks/exhaustive-deps
  const act = async (id, body) => { await api(`/api/crm/phone/callbacks/${id}`, { method: "POST", body }); setResch(null); load(); onDone?.(); };
  return (
    <div data-testid="callbacks">
      {rows && rows.length === 0 && <div className="card muted">No callbacks due. Nice work!</div>}
      {(rows || []).map((r) => (
        <div key={r.id} className="card" data-testid={`cb-${r.id}`}>
          <div className="row"><Avatar name={r.customer_name || "?"} />
            <div className="grow"><div className="b trunc">{r.customer_name || "Unknown Caller"}</div><div className="small muted">{fmtPhone(r.phone)}</div></div>
            <span className={`pill ${r.priority === "urgent" || r.priority === "high" ? "r" : r.priority === "medium" ? "a" : "n"}`}>{r.priority}</span></div>
          <div className="small" style={{ marginTop: 8 }}>{r.reason}</div>
          <div className="small muted" style={{ marginTop: 4 }}>Due <b style={{ color: r.overdue ? "var(--red)" : "inherit" }}>{dt(r.due_at)}{r.overdue ? " · overdue" : ""}</b> · previous call {dt(r.previous_call_at)} · {r.assigned_to_name || "Unassigned"}</div>
          {resch === r.id ? <Resched onSave={(date, time) => act(r.id, { action: "reschedule", date, time })} onCancel={() => setResch(null)} /> : (
            <div className="grid2" style={{ marginTop: 10 }}>
              <button className="btn pri sm" onClick={() => onDial(r.phone)} data-testid={`cb-call-${r.id}`}><Ic n="phone" s={15} />Call now</button>
              <button className="btn sec sm" onClick={() => act(r.id, { action: "complete" })} data-testid={`cb-done-${r.id}`}><Ic n="check" s={15} />Completed</button>
              <button className="btn ghost sm" onClick={() => setResch(r.id)} data-testid={`cb-resched-${r.id}`}><Ic n="cal" s={15} />Reschedule</button>
              <button className="btn ghost sm" onClick={() => open(`/crm/tickets?new_phone=${encodeURIComponent(r.phone || "")}`)} data-testid={`cb-ticket-${r.id}`}><Ic n="ticket" s={15} />Ticket</button>
            </div>)}
        </div>))}
    </div>
  );
}
const Resched = ({ onSave, onCancel }) => {
  const [d, setD] = useState(new Date(Date.now() + 86400000).toISOString().slice(0, 10));
  const [t, setT] = useState("10:00");
  return (<div className="grid2" style={{ marginTop: 10 }}>
    <input type="date" className="input" value={d} onChange={(e) => setD(e.target.value)} data-testid="resched-date" /><input type="time" className="input" value={t} onChange={(e) => setT(e.target.value)} data-testid="resched-time" />
    <button className="btn ghost sm" onClick={onCancel}>Cancel</button><button className="btn pri sm" onClick={() => onSave(d, t)} data-testid="resched-save">Save</button></div>);
};

// ── Customers: search + keypad ────────────────────────────────────
export function Customers({ api, onDial, focusSearch }) {
  const [mode, setMode] = useState(focusSearch ? "search" : "search");
  const [num, setNum] = useState("");
  const [sel, setSel] = useState(null);
  return (
    <>
      <div className="tabs"><button className={`tab ${mode === "search" ? "on" : ""}`} onClick={() => setMode("search")} data-testid="cust-tab-search">Search</button>
        <button className={`tab ${mode === "keypad" ? "on" : ""}`} onClick={() => setMode("keypad")} data-testid="cust-tab-keypad">Keypad</button></div>
      {mode === "search" ? <CustomerPanel api={api} number="" selected={sel} onSelect={setSel} onDial={onDial} /> : (
        <div className="card" data-testid="keypad">
          <div style={{ fontSize: 30, fontWeight: 800, textAlign: "center", minHeight: 40, letterSpacing: 1 }} data-testid="keypad-number">{num || <span className="muted" style={{ fontSize: 16 }}>Enter number</span>}</div>
          <div className="keypad">{["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"].map((k) => <button key={k} className="key" onClick={() => setNum((n) => (n + k).slice(0, 16))} data-testid={`key-${k}`}>{k}</button>)}</div>
          <div className="grid2"><button className="btn ghost" onClick={() => setNum((n) => n.slice(0, -1))} data-testid="key-del">Delete</button>
            <button className="btn pri" disabled={num.length < 3} onClick={() => onDial(num)} data-testid="key-call"><Ic n="phone" />Call</button></div>
        </div>)}
    </>
  );
}

// ── Profile + permissions ─────────────────────────────────────────
export function Profile({ ctx, perms, status, onSync, onGrant, onSignOut, version }) {
  const P = [["dialer", "phone", "Default phone app", "Lets Rescigo Phone show incoming calls, answer, end, mute and hold. You can switch back to your usual phone app any time in Android Settings."],
    ["callLog", "list", "Call history", "Reads your call log so missed and past calls sync to the Rescigo CRM. No call audio is ever recorded."],
    ["overlay", "shield", "Caller ID over other apps", "Shows the matched customer on top of other apps when a call rings (optional)."],
    ["notifications", "bell", "Notifications", "Shows the incoming-call alert and callback reminders."]];
  return (
    <>
      <div className="card"><div className="row"><Avatar name={ctx.name} lg /><div className="grow"><div className="b" style={{ fontSize: 18 }}>{ctx.name || "Staff"}</div>
        <div className="small muted">{(ctx.role || "").replace(/_/g, " ")} · {ctx.identifier}</div></div></div></div>
      <div className="h2">Permissions</div>
      <div className="card" style={{ padding: "4px 14px" }} data-testid="perms">{P.map(([k, n, t, d]) => (
        <div key={k} className="perm"><span className="ic"><Ic n={n} /></span><div className="grow"><div className="b">{t}</div><div className="small muted">{d}</div></div>
          {perms[k] ? <span className="pill g" data-testid={`perm-${k}-ok`}>On</span> : <button className="btn pri sm" onClick={() => onGrant(k)} data-testid={`perm-${k}`}>{perms[k] === null ? "Settings" : "Allow"}</button>}</div>))}</div>
      <div className="h2">Sync</div>
      <div className="card">
        <div className="small muted">Call history syncs every 2 minutes. Live calls sync instantly.</div>
        {status?.ok && <div className="ok">Last sync: {status.result?.skipped ? "no new calls" : `${status.result?.inserted || 0} new, ${status.result?.updated || 0} updated`}</div>}
        {status?.ok === false && <div className="err">{status.error}</div>}
        <button className="btn sec" style={{ marginTop: 12 }} onClick={onSync} disabled={status?.running} data-testid="sync-now"><Ic n="sync" />{status?.running ? "Syncing…" : "Sync now"}</button>
      </div>
      <button className="btn red" onClick={onSignOut} data-testid="sign-out">Sign out</button>
      <div className="small muted" style={{ textAlign: "center", marginTop: 12 }}>Rescigo Phone CRM {version}</div>
    </>
  );
}
