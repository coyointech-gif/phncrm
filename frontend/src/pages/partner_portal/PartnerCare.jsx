/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { House, Users, VideoCamera, Lightning, CalendarCheck, CheckCircle, CalendarPlus, Gear, UserPlus, ArrowCounterClockwise, Pause, Play, Stop,
  Television, Megaphone, ChartBar, Coins, Ticket, Bell, Copy, ArrowSquareOut, SkipForward, XCircle, GoogleLogo, Trash, Storefront } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr, isPartnerAuthed } from "../../lib/partnerApi";
import { PartnerShell, Stat, Panel, QuickAction, Money } from "../../components/partner/PartnerShell";
import { WalkInDesk } from "../../components/partner/WalkInDesk";

export { doctorNav } from "../../components/partner/partnerNavs";
import { doctorNav } from "../../components/partner/partnerNavs";

export function useCareDash() {
  const nav = useNavigate();
  const [d, setD] = useState(null);
  const load = () => partnerApi.get("/service-partners/me/care/dashboard").then((r) => setD(r.data)).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => {
    if (!isPartnerAuthed()) { nav("/service-partner/login", { replace: true }); return undefined; }
    load(); const id = setInterval(load, 15000); return () => clearInterval(id);
  }, []);
  return [d, load, setD];
}

export const copyText = async (t, msg) => {
  try { await navigator.clipboard.writeText(t); toast.success(msg); } catch { toast.error("Couldn't copy — select and copy the text manually"); }
};

const chime = () => {
  try {
    const a = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.35].forEach((t) => { const o = a.createOscillator(); o.frequency.value = 880; o.connect(a.destination); o.start(a.currentTime + t); o.stop(a.currentTime + t + 0.2); });
  } catch { /* no audio */ }
};

function OnlineSwitch({ d, reload }) {
  const on = !!d?.profile?.instant_online;
  const toggle = async () => {
    try { const { data } = await partnerApi.post("/service-partners/me/care/online", { online: !on }); toast.success(data.online ? "You're online for instant consults" : "You're offline"); reload(); }
    catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  return (
    <button onClick={toggle} data-testid="online-toggle" className={`hidden md:flex items-center gap-3 px-4 py-2 rounded-2xl border transition-colors ${on ? "bg-[#F0FDF4] border-[#BBF7D0]" : "bg-white border-[#E5E7EB]"}`}>
      <span className={`w-2.5 h-2.5 rounded-full ${on ? "bg-[#16A34A]" : "bg-[#9CA3AF]"}`} />
      <span className="text-left leading-tight"><span className="block text-sm font-semibold">Available for Instant Consults</span><span className={`text-xs ${on ? "text-[#16A34A]" : "text-[#6B7280]"}`}>{on ? "Online" : "Offline"}</span></span>
      <span className={`w-11 h-6 rounded-full p-0.5 transition-colors ${on ? "bg-[#16A34A]" : "bg-[#D1D5DB]"}`}><span className={`block w-5 h-5 rounded-full bg-white transition-transform ${on ? "translate-x-5" : ""}`} /></span>
    </button>
  );
}

function Incoming({ online }) {
  const nav = useNavigate();
  const [list, setList] = useState([]);
  const seen = useRef(new Set());
  useEffect(() => {
    if (!online) { setList([]); return undefined; }
    const tick = () => partnerApi.get("/service-partners/me/care/instant/incoming").then((r) => {
      const inc = r.data.incoming || [];
      if (inc.some((x) => !seen.current.has(x.id))) { chime(); inc.forEach((x) => seen.current.add(x.id)); }
      setList(inc);
    }).catch(() => {});
    tick(); const id = setInterval(tick, 4000); return () => clearInterval(id);
  }, [online]);
  const act = async (bid, a) => {
    try { await partnerApi.post(`/service-partners/me/care/instant/${bid}/${a}`); if (a === "accept") nav(`/service-partner/care/consult/${bid}`); else setList((l) => l.filter((x) => x.id !== bid)); }
    catch (e) { toast.error(fmtPartnerErr(e)); setList((l) => l.filter((x) => x.id !== bid)); }
  };
  if (!list.length) return null;
  return (
    <div className="fixed bottom-6 right-6 z-40 w-[360px] max-w-[calc(100vw-2rem)] space-y-2" data-testid="incoming-consults">
      {list.map((c) => (
        <div key={c.id} className="rounded-2xl bg-[#E11D2A] text-white p-4 shadow-2xl" data-testid={`incoming-${c.id}`}>
          <div className="flex items-center gap-2 text-xs uppercase tracking-widest"><Bell size={14} weight="fill" className="animate-bounce" /> Incoming consult · {c.specialty}</div>
          <div className="mt-1 text-sm">{c.patient || "Patient"}{c.age ? `, ${c.age}y` : ""} — {c.reason}</div>
          <div className="flex gap-2 mt-3">
            <button onClick={() => act(c.id, "accept")} className="flex-1 py-2.5 rounded-full bg-white text-[#E11D2A] font-semibold" data-testid={`incoming-accept-${c.id}`}>Accept</button>
            <button onClick={() => act(c.id, "pass")} className="px-5 py-2.5 rounded-full bg-white/20" data-testid={`incoming-pass-${c.id}`}>Pass</button>
          </div>
        </div>
      ))}
    </div>
  );
}

const PAY = (t) => t.payment_status === "exempt" ? <span className="px-2 py-0.5 rounded-md bg-[#F3F4F6] text-xs font-medium">Exempt</span> : t.payment_status === "paid" ? <span className="text-[#16A34A] font-medium">Paid ✓</span> : <span className="px-2 py-0.5 rounded-md bg-[#FFFBEB] text-[#B45309] text-xs font-medium">Pay at Clinic</span>;
const wait = (t) => t.checked_in_at ? `${Math.max(0, Math.round((Date.now() - new Date(t.checked_in_at)) / 60000))} min` : "—";

export function QueueBoard({ compact }) {
  const [q, setQ] = useState(null);
  const [sp] = useSearchParams();
  const [walk, setWalk] = useState(!!sp.get("walkin"));
  const [cash, setCash] = useState(null);
  const [log, setLog] = useState(null);
  const loadCash = () => partnerApi.get("/service-partners/me/care/queue/cash").then((r) => setCash(r.data)).catch(() => {});
  useEffect(() => { loadCash(); }, []);
  const [xfer, setXfer] = useState(null);
  const [docs, setDocs] = useState([]);
  useEffect(() => { if (xfer && !docs.length) partnerApi.get("/service-partners/me/care/queue/doctors").then((r) => setDocs(r.data.doctors)).catch(() => {}); }, [xfer]);
  const withReason = (body, label) => { const r = window.prompt(`${label} — reason`); if (r && r.trim()) act({ ...body, reason: r.trim() }); };
  const load = () => partnerApi.get("/service-partners/me/care/queue").then((r) => setQ(r.data)).catch(() => {});
  useEffect(() => { load(); const id = setInterval(load, 8000); return () => clearInterval(id); }, []);
  const act = async (body) => { try { const { data } = await partnerApi.post("/service-partners/me/care/queue", body); setQ(data); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  useEffect(() => { if (q) loadCash(); }, [q?.tokens?.length]);
  if (!q) return <Panel title="Clinic Queue (OP)" icon={Users}><div className="text-sm text-[#6B7280]">Loading…</div></Panel>;
  const s = q.state || {};
  const waiting = q.tokens.filter((t) => ["booked", "checked_in", "priority", "called"].includes(t.op_status));
  const nextTok = waiting.slice(0, 5);
  const live = s.status === "in_session";
  return (
    <div className="space-y-4" data-testid="op-queue">
      <div className={`grid ${compact ? "" : "xl:grid-cols-[1fr_340px]"} gap-4`}>
        <Panel title="Clinic Queue (OP)" icon={Users} extra={<span className="px-3 py-1 rounded-lg bg-[#FFF1F2] text-[#E11D2A] text-sm font-semibold" data-testid="op-waiting-count">{waiting.length} Waiting</span>}>
          <div className="grid sm:grid-cols-[200px_1fr] gap-3 mb-4">
            <div className="rounded-2xl bg-[#FFF1F2] p-4 text-center"><div className="text-sm font-semibold text-[#E11D2A]">Now Serving</div><div className="text-5xl font-extrabold text-[#E11D2A]" data-testid="op-now-serving">#{s.now_serving || "—"}</div></div>
            <div className="rounded-2xl border border-[#EEE] p-4"><div className="text-sm font-semibold mb-2">Next Tokens</div>
              <div className="flex flex-wrap gap-2">{nextTok.length ? nextTok.map((t) => <span key={t.id} className="px-3 py-1.5 rounded-lg bg-[#FFF1F2] text-[#E11D2A] font-bold">#{t.token_no}</span>) : <span className="text-sm text-[#9CA3AF]">No one waiting</span>}</div></div>
          </div>
          {xfer && (
            <div className="mb-3 p-3 rounded-xl border bg-[#F9FAFB] flex flex-wrap gap-2 items-center text-sm" data-testid="transfer-box">
              <b>Transfer #{xfer.token}</b>
              <select value={xfer.to} onChange={(e) => setXfer({ ...xfer, to: e.target.value })} className="h-9 px-2 rounded-lg border bg-white" data-testid="transfer-doctor">
                <option value="">Choose doctor…</option>{docs.map((x) => <option key={x.id} value={x.id}>{x.name}{x.city ? ` · ${x.city}` : ""}</option>)}</select>
              <input value={xfer.reason} onChange={(e) => setXfer({ ...xfer, reason: e.target.value })} placeholder="Reason" className="h-9 px-2 rounded-lg border flex-1 min-w-[140px]" data-testid="transfer-reason" />
              <button disabled={!xfer.to || !xfer.reason.trim()} onClick={() => { act({ action: "transfer", booking_id: xfer.booking_id, to_partner_id: xfer.to, reason: xfer.reason }); setXfer(null); }} className="h-9 px-3 rounded-lg bg-[#E11D2A] text-white disabled:opacity-50" data-testid="transfer-confirm">Transfer</button>
              <button onClick={() => setXfer(null)} className="h-9 px-3 rounded-lg border" data-testid="transfer-cancel">Cancel</button>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-[#374151] bg-[#F9FAFB]"><tr><th className="p-2">#</th><th>Patient Name</th><th>Type</th><th>Payment</th><th>Status</th><th>Est. wait</th><th className="text-right pr-2">Action</th></tr></thead>
              <tbody>
                {q.tokens.map((t) => (
                  <tr key={t.id} className={`border-t border-[#F3F4F6] ${t.emergency ? "bg-[#FEF2F2]" : ""}`} data-testid={`op-token-${t.token_no}`}>
                    <td className="p-2 font-bold">{t.token_no}</td>
                    <td>{t.patient || "Patient"}{t.walk_in ? <span className="ml-1 text-[11px] text-[#6B7280]">walk-in</span> : null}</td>
                    <td>{t.emergency ? <span className="px-2 py-0.5 rounded-md bg-[#B91C1C] text-white text-xs font-bold" data-testid={`op-emergency-${t.token_no}`}>EMERGENCY</span>
                      : <span className="px-2 py-0.5 rounded-md bg-[#FFF1F2] text-[#E11D2A] text-xs font-semibold">{t.walk_in ? "Walk-in" : "Online"}{t.fast_track ? " · FT" : ""}</span>}</td>
                    <td>{PAY(t)}</td>
                    <td><span className="capitalize text-xs">{({ checked_in: "Arrived", booked: "Booked", in_consult: "In consultation", done: "Completed", no_show: "No-show", priority: "Priority assessment" })[t.op_status] || t.op_status.replace("_", " ")}</span>{t.op_status === "checked_in" && <div className="text-[10px] text-[#9CA3AF]">waiting {wait(t)}</div>}</td>
                    <td>{t.eta_min != null ? `~${t.eta_min} min` : "—"}</td>
                    <td className="text-right pr-2 whitespace-nowrap space-x-1">
                      {t.op_status === "in_consult" && <span className="px-3 py-1 rounded-lg bg-[#EFF6FF] text-[#2563EB] text-xs font-semibold">Serving</span>}
                      {t.op_status === "booked" && <button onClick={() => act({ action: "status", booking_id: t.id, status: "checked_in" })} className="px-2.5 py-1 rounded-lg border text-xs" data-testid={`op-checkin-${t.token_no}`}>Check in</button>}
                      {!["paid", "exempt"].includes(t.payment_status) && <select value="" onChange={(e) => e.target.value && act({ action: "collect", booking_id: t.id, pay_method: e.target.value }).then(loadCash)} className="h-7 px-1 rounded-lg border text-xs bg-white" data-testid={`op-collect-${t.token_no}`}>
                        <option value="">Collect fee…</option><option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option></select>}
                      {["booked", "checked_in", "priority", "called"].includes(t.op_status) && <button onClick={() => act({ action: "status", booking_id: t.id, status: "in_consult" })} className="px-3 py-1 rounded-lg bg-[#E11D2A] text-white text-xs font-semibold" data-testid={`op-callnow-${t.token_no}`}>Call Now</button>}
                      {["booked", "checked_in", "in_consult"].includes(t.op_status) && <>
                        <button onClick={() => act({ action: "status", booking_id: t.id, status: "skipped" })} className="px-2 py-1 rounded-lg border text-xs" data-testid={`op-skip-${t.token_no}`}>Skip</button>
                        <button onClick={() => act({ action: "status", booking_id: t.id, status: "no_show" })} className="px-2 py-1 rounded-lg border text-xs" data-testid={`op-noshow-${t.token_no}`}>No-show</button></>}
                      {t.op_status === "in_consult" && <button onClick={() => act({ action: "status", booking_id: t.id, status: "done" })} className="px-2 py-1 rounded-lg border text-xs" data-testid={`op-done-${t.token_no}`}>Done</button>}
                      {!["done", "cancelled", "referred"].includes(t.op_status) && (
                        <select value="" onChange={(e) => { const v = e.target.value; if (v === "transfer") { setXfer({ booking_id: t.id, token: t.token_no, to: "", reason: "" }); } else if (v) withReason({ action: "status", booking_id: t.id, status: v }, v === "priority" ? "Priority assessment" : v[0].toUpperCase() + v.slice(1)); }}
                                className="h-7 px-1 rounded-lg border text-xs bg-white" data-testid={`op-more-${t.token_no}`}>
                          <option value="">More…</option>{!t.emergency && <option value="priority">Priority assessment</option>}<option value="referred">Refer out</option><option value="cancelled">Cancel</option><option value="transfer">Transfer</option>
                        </select>)}
                      {t.op_status === "skipped" && <button onClick={() => act({ action: "status", booking_id: t.id, status: "checked_in" })} className="px-2 py-1 rounded-lg border text-xs" data-testid={`op-sendback-${t.token_no}`}>Send back</button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {q.tokens.length === 0 && <div className="text-sm text-[#9CA3AF] py-6 text-center" data-testid="op-queue-empty">No clinic tokens today.</div>}
          </div>
        </Panel>
        {!compact && (
          <div className="space-y-4">
            <Panel title="Quick Actions" icon={Lightning}>
              <div className="grid grid-cols-3 gap-2">
                <QuickAction icon={UserPlus} label="Walk-in / Emergency" onClick={() => setWalk(true)} testid="op-qa-walkin" />
                <QuickAction icon={Megaphone} label="Call Next" onClick={() => act({ action: "call_next" })} testid="op-call-next" />
                <QuickAction icon={ArrowCounterClockwise} label="Recall" onClick={() => act({ action: "recall" })} testid="op-recall" />
                {live ? <QuickAction icon={Pause} label="Pause Session" onClick={() => act({ action: "state", status: "break" })} testid="op-state-break" />
                  : <QuickAction icon={Play} label={s.status === "break" ? "Resume" : "Start Session"} onClick={() => act({ action: "state", status: "in_session" })} testid="op-state-start" />}
                <QuickAction icon={Stop} label="End Session" onClick={() => act({ action: "state", status: "ended" })} testid="op-state-end" />
                <QuickAction icon={SkipForward} label="Skip Current" onClick={() => { const c = q.tokens.find((t) => t.op_status === "in_consult"); if (c) act({ action: "status", booking_id: c.id, status: "skipped" }); }} testid="op-qa-skip" />
              </div>
              {walk && <WalkInDesk onClose={() => setWalk(false)} onDone={(d) => { setQ(d); loadCash(); }} />}
            </Panel>
            <TvCard nowServing={s.now_serving} live={live} />
            <Panel title="Today's Collection" icon={Coins} testid="cash-card">
              {cash && <>{Object.entries(cash.by_method).map(([m, v]) => <div key={m} className="flex justify-between text-sm py-1.5 border-b capitalize"><span>{m}</span><b>₹{v}</b></div>)}
                <div className="flex justify-between mt-2 px-3 py-2 rounded-xl bg-[#F0FDF4] font-bold" data-testid="cash-total"><span>Total collected</span><span>₹{cash.total}</span></div></>}
              <button onClick={() => partnerApi.get("/service-partners/me/care/queue/events").then((r) => setLog(r.data.events))} className="mt-3 text-xs underline" data-testid="queue-log-btn">View queue change log</button>
              {log && <div className="mt-2 max-h-48 overflow-y-auto text-xs space-y-1" data-testid="queue-log">{log.map((e) => <div key={e.id}>{e.at.slice(11, 16)} · {e.by} · {e.action}{e.status ? ` → ${e.status}` : ""}{e.reason ? ` (${e.reason})` : ""}</div>)}</div>}
            </Panel>
          </div>
        )}
      </div>
    </div>
  );
}

function TvCard({ nowServing, live }) {
  const [me, setMe] = useState(null);
  useEffect(() => { partnerApi.get("/service-partners/me/care/dashboard").then((r) => setMe(r.data.partner)).catch(() => {}); }, []);
  const tv = me && `${window.location.origin}/op/${me.op_tv_slug || me.id}`;
  return (
    <Panel title="TV Display (Waiting Room)" icon={Television} testid="tv-display-card">
      <div className="grid grid-cols-[1fr_auto] gap-3 items-center">
        <div className="rounded-xl bg-[#111827] text-white text-center py-4 border-b-4 border-[#E11D2A]"><img src="/brand/rescigo-logo-white.png" alt="Rescigo Health" className="h-5 mx-auto opacity-80" /><div className="text-sm font-semibold">Now Serving</div><div className="text-4xl font-extrabold">#{nowServing || "—"}</div></div>
        <div className="space-y-2">
          <div className={`text-xs font-semibold ${live ? "text-[#16A34A]" : "text-[#9CA3AF]"}`}>● {live ? "Live" : "Idle"}</div>
          {tv && <a href={tv} target="_blank" rel="noreferrer" className="flex items-center gap-1 px-3 py-2 rounded-lg border border-[#E11D2A] text-[#E11D2A] text-xs font-semibold" data-testid="tv-display-link">Open Display <ArrowSquareOut size={12} /></a>}
          {tv && <button onClick={() => copyText(`<iframe src="${tv}" width="100%" height="480" style="border:0"></iframe>`, "Embed code copied")} className="flex items-center gap-1 px-3 py-2 rounded-lg border text-xs" data-testid="tv-copy-embed"><Copy size={12} /> Copy embed</button>}
          {tv && <button onClick={() => copyText(tv, "Public link copied")} className="flex items-center gap-1 px-3 py-2 rounded-lg border text-xs" data-testid="tv-copy-link"><Copy size={12} /> Copy link</button>}
        </div>
      </div>
    </Panel>
  );
}

function GoogleCard() {
  const [g, setG] = useState(null);
  const [sp] = useSearchParams();
  const load = () => partnerApi.get("/service-partners/me/care/google/status").then((r) => setG(r.data)).catch(() => {});
  useEffect(() => { load(); if (sp.get("google") === "connected") toast.success("Google account connected"); if (sp.get("google") === "failed") toast.error("Google sign-in didn't complete"); }, []);
  if (!g) return null;
  const connect = async () => { try { const { data } = await partnerApi.post("/service-partners/me/care/google/connect"); window.location.href = data.url; } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const off = async () => { await partnerApi.delete("/service-partners/me/care/google"); load(); };
  return (
    <div className="flex items-center gap-3 text-sm" data-testid="google-meet-card">
      <GoogleLogo size={22} className="text-[#2563EB]" />
      <div className="flex-1">{g.connected ? <>Google Meet connected · {g.email}</> : g.configured ? "Sign in with Google to create a Meet link for each video booking" : "Google Meet links are not switched on yet by Rescigo"}</div>
      {g.configured && (g.connected ? <button onClick={off} className="text-xs underline" data-testid="google-disconnect">Disconnect</button>
        : <button onClick={connect} className="px-3 py-1.5 rounded-lg border text-xs font-semibold" data-testid="google-connect">Connect Google</button>)}
    </div>
  );
}

function DoctorHome({ d }) {
  const nav = useNavigate();
  const st = d.stats || {};
  const groups = [["clinic", "OP Clinic Session", Users, "#E11D2A"], ["teleconsult", "Video Consultations", VideoCamera, "#2563EB"], ["instant", "Instant Consults (Online)", Lightning, "#F59E0B"]];
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
        <Stat icon={CalendarCheck} label="Today's Appointments" value={st.appointments} tone="red" testid="dstat-appointments" />
        <Stat icon={Users} label="Clinic Tokens (OP)" value={st.clinic} tone="blue" testid="dstat-clinic" onClick={() => nav("/service-partner/care/queue")} />
        <Stat icon={VideoCamera} label="Video Consults" value={st.video} tone="violet" testid="dstat-video" onClick={() => nav("/service-partner/care/video")} />
        <Stat icon={Lightning} label="Consult Now Requests" value={st.instant} tone="amber" testid="dstat-instant" />
        <Stat icon={CheckCircle} label="Completed Consults" value={st.completed} tone="green" testid="dstat-completed" />
        <Stat icon={CalendarPlus} label="Pending Follow-ups" value={st.followups} tone="pink" testid="dstat-followups" />
      </div>
      <div className="grid xl:grid-cols-[1fr_1.4fr] gap-4">
        <Panel title="Today's Schedule" icon={CalendarCheck} testid="today-schedule">
          <div className="space-y-3 border-l-2 border-[#F3F4F6] ml-1 pl-4">
            {groups.map(([m, l, I, c]) => {
              const items = d.today.filter((t) => t.mode === m);
              const times = items.map((t) => t.slot_time).filter(Boolean).sort();
              return (
                <button key={m} onClick={() => nav(m === "clinic" ? "/service-partner/care/queue" : "/service-partner/care/video")} className="relative w-full text-left rounded-xl p-3 flex items-center gap-3" style={{ background: `${c}0D` }} data-testid={`sched-${m}`}>
                  <span className="absolute -left-[23px] w-3 h-3 rounded-full" style={{ background: c }} />
                  <I size={26} style={{ color: c }} />
                  <div className="flex-1"><div className="font-semibold">{l}</div><div className="text-xs text-[#6B7280]">{times.length ? (times[0] === times[times.length - 1] ? times[0] : `${times[0]} – ${times[times.length - 1]}`) : m === "instant" ? "On-demand" : "No bookings"} · {items.length} booked</div></div>
                  {items.some((t) => t.status === "in_progress" || t.op_status === "in_consult") ? <span className="px-2.5 py-1 rounded-full bg-[#E11D2A] text-white text-xs font-semibold">Live</span> : <span className="px-2.5 py-1 rounded-full bg-[#F3F4F6] text-xs">{items.length ? "Upcoming" : "—"}</span>}
                </button>
              );
            })}
          </div>
          <div className="mt-4 pt-3 border-t"><GoogleCard /></div>
        </Panel>
        <QueueBoard compact />
      </div>
      <div className="grid lg:grid-cols-3 gap-4">
        <Panel title="Consultation Summary (Today)" icon={ChartBar} testid="consult-summary">
          {[["Clinic Consultations", st.clinic], ["Video Consultations", st.video], ["Instant Consultations", st.instant]].map(([l, v]) => <div key={l} className="flex justify-between py-2 border-b border-[#F3F4F6] text-sm"><span>{l}</span><b>{v}</b></div>)}
          <div className="flex justify-between mt-2 px-3 py-2.5 rounded-xl bg-[#FFF1F2] font-bold"><span>Total Consultations</span><span>{st.appointments}</span></div>
        </Panel>
        <Panel title="Earnings (This Month)" icon={Coins}><Money e={d.earnings} testid="doctor-earnings" /></Panel>
        <Panel title="Quick Actions" icon={Lightning}>
          <div className="grid grid-cols-2 gap-2">
            <QuickAction icon={UserPlus} label="Add Walk-in" to="/service-partner/care/queue?walkin=1" testid="dqa-walkin" />
            <QuickAction icon={VideoCamera} label="Video Consults" to="/service-partner/care/video" testid="dqa-video" />
            <QuickAction icon={UserPlus} label="Staff" to="/service-partner/care/staff" testid="dqa-staff" />
            <QuickAction icon={Gear} label="Manage Availability" to="/service-partner/health" testid="dqa-availability" />
          </div>
        </Panel>
      </div>
    </div>
  );
}

function OpDeskHome({ d }) {
  const st = d.stats || {};
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        <Stat icon={Ticket} label="Today's Tokens" value={st.clinic} tone="red" testid="opstat-tokens" />
        <Stat icon={CheckCircle} label="Checked-in" value={d.today.filter((t) => t.mode === "clinic" && ["checked_in", "in_consult", "done"].includes(t.op_status)).length} tone="blue" testid="opstat-checked" />
        <Stat icon={Users} label="Waiting" value={d.today.filter((t) => t.mode === "clinic" && ["booked", "checked_in"].includes(t.op_status || "booked")).length} tone="amber" testid="opstat-waiting" />
        <Stat icon={XCircle} label="Completed" value={d.today.filter((t) => t.mode === "clinic" && t.op_status === "done").length} tone="green" testid="opstat-done" />
      </div>
      <QueueBoard />
    </div>
  );
}

function Staff() {
  const [rows, setRows] = useState([]);
  const [f, setF] = useState({ name: "", email: "", phone: "", password: "" });
  const load = () => partnerApi.get("/service-partners/me/care/staff").then((r) => setRows(r.data.staff)).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { load(); }, []);
  const add = async (e) => {
    e.preventDefault();
    try { await partnerApi.post("/service-partners/me/care/staff", { ...f, phone: f.phone || null }); toast.success("Staff added — share the email and password with them"); setF({ name: "", email: "", phone: "", password: "" }); load(); }
    catch (er) { toast.error(fmtPartnerErr(er)); }
  };
  const del = async (id) => { await partnerApi.delete(`/service-partners/me/care/staff/${id}`); load(); };
  return (
    <div className="grid lg:grid-cols-[1fr_380px] gap-4">
      <Panel title="OP Desk Staff" icon={Users} testid="staff-list">
        <p className="text-sm text-[#6B7280] mb-3">Staff run the queue, check-ins, walk-ins and pay-at-clinic fees. They can't open consultations, notes or prescriptions.</p>
        {rows.map((s) => (
          <div key={s.id} className="flex items-center gap-3 py-2.5 border-t" data-testid={`staff-${s.id}`}>
            <div className="w-9 h-9 rounded-full bg-[#EFF6FF] text-[#2563EB] font-bold flex items-center justify-center">{s.name[0]}</div>
            <div className="flex-1"><div className="font-medium">{s.name}</div><div className="text-xs text-[#6B7280]">{s.email}{s.phone ? ` · ${s.phone}` : ""}</div></div>
            {s.is_active ? <button onClick={() => del(s.id)} className="p-2 text-[#9CA3AF] hover:text-[#E11D2A]" data-testid={`staff-remove-${s.id}`}><Trash size={16} /></button> : <span className="text-xs text-[#9CA3AF]">Removed</span>}
          </div>
        ))}
        {rows.length === 0 && <div className="text-sm text-[#9CA3AF]">No staff added yet.</div>}
      </Panel>
      <Panel title="Add Staff" icon={UserPlus}>
        <form onSubmit={add} className="space-y-2">
          {[["name", "Full name"], ["email", "Email (used to sign in)"], ["phone", "Phone (optional)"], ["password", "Temporary password (min 8)"]].map(([k, l]) => (
            <input key={k} type={k === "password" ? "password" : "text"} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} placeholder={l} className="w-full h-10 px-3 rounded-xl border text-sm" data-testid={`staff-${k}`} />
          ))}
          <button className="w-full h-10 rounded-xl bg-[#E11D2A] text-white font-semibold text-sm" data-testid="staff-add">Add staff</button>
        </form>
      </Panel>
    </div>
  );
}

/** /service-partner/care[/queue|/staff] — doctor workspace & OP desk. */
export default function PartnerCare({ view = "home" }) {
  const nav = useNavigate();
  const [d, reload] = useCareDash();
  useEffect(() => { if (d && d.kind !== "doctor") nav(d.kind === "pharmacy" ? "/service-partner/rx-quotes" : d.kind === "lab" ? "/service-partner/lab" : "/service-partner/dashboard", { replace: true }); }, [d]);
  const desk = d?.role === "op_desk";
  const title = view === "queue" ? (desk ? "Patient Queue" : "OP Queue") : view === "staff" ? "Staff Management"
    : desk ? "Clinic OP Desk Dashboard" : `Good ${new Date().getHours() < 12 ? "Morning" : new Date().getHours() < 17 ? "Afternoon" : "Evening"}, ${d?.partner?.name || "Doctor"}`;
  const subtitle = desk ? d?.partner?.name : d && [d.profile?.specialty, d.profile?.registration_no && `Reg. No: ${d.profile.registration_no}`].filter(Boolean).join(" • ");
  return (
    <PartnerShell sub={desk ? "Clinic OP Desk" : "Doctor Workspace"} nav={doctorNav(d)} title={title} subtitle={subtitle} testid="partner-care"
                  right={!desk && d ? <OnlineSwitch d={d} reload={reload} /> : null}>
      {!d || d.kind !== "doctor" ? <div className="text-sm text-[#6B7280]">Loading…</div>
        : view === "queue" ? <QueueBoard /> : view === "staff" ? (desk ? <div>Not allowed</div> : <Staff />) : desk ? <OpDeskHome d={d} /> : <DoctorHome d={d} />}
      {!desk && <Incoming online={!!d?.profile?.instant_online} />}
    </PartnerShell>
  );
}
