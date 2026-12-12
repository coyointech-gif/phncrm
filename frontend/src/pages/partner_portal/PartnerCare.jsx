/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, Bell, Television, UserPlus, Megaphone, ArrowCounterClockwise, Pause, Stop, Play } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr, isPartnerAuthed } from "../../lib/partnerApi";

const chime = () => {
  try {
    const a = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.35].forEach((t) => { const o = a.createOscillator(); o.frequency.value = 880; o.connect(a.destination); o.start(a.currentTime + t); o.stop(a.currentTime + t + 0.2); });
  } catch { /* no audio */ }
};
const ST = { booked: "bg-[#F4F4F5]", checked_in: "bg-blue-100 text-blue-800", in_consult: "bg-[#DC2626] text-white", done: "bg-green-100 text-green-800", no_show: "bg-[#EEE] line-through", skipped: "bg-amber-100" };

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
    tick();
    const id = setInterval(tick, 4000);
    return () => clearInterval(id);
  }, [online]);
  const act = async (bid, a) => {
    try {
      await partnerApi.post(`/service-partners/me/care/instant/${bid}/${a}`);
      if (a === "accept") nav(`/service-partner/care/consult/${bid}`);
      else setList((l) => l.filter((x) => x.id !== bid));
    } catch (e) { toast.error(fmtPartnerErr(e)); setList((l) => l.filter((x) => x.id !== bid)); }
  };
  if (!list.length) return null;
  return (
    <div className="space-y-2" data-testid="incoming-consults">
      {list.map((c) => (
        <div key={c.id} className="rounded-2xl bg-[#DC2626] text-white p-4 animate-pulse-slow" data-testid={`incoming-${c.id}`}>
          <div className="flex items-center gap-2 text-xs uppercase tracking-widest"><Bell size={14} weight="fill" /> Incoming consult · {c.specialty}</div>
          <div className="mt-1 text-sm">{c.patient_name || "Patient"}{c.patient_age ? `, ${c.patient_age}y` : ""} — {c.reason}</div>
          <div className="flex gap-2 mt-3">
            <button onClick={() => act(c.id, "accept")} className="flex-1 py-2.5 rounded-full bg-white text-[#DC2626] font-semibold" data-testid={`incoming-accept-${c.id}`}>Accept</button>
            <button onClick={() => act(c.id, "pass")} className="px-5 py-2.5 rounded-full bg-white/20" data-testid={`incoming-pass-${c.id}`}>Pass</button>
          </div>
        </div>
      ))}
    </div>
  );
}

function Queue() {
  const [q, setQ] = useState(null);
  const [walk, setWalk] = useState({ name: "", phone: "" });
  const load = () => partnerApi.get("/service-partners/me/care/queue").then((r) => setQ(r.data)).catch(() => {});
  useEffect(() => { load(); const id = setInterval(load, 8000); return () => clearInterval(id); }, []);
  const act = async (body) => {
    try { const { data } = await partnerApi.post("/service-partners/me/care/queue", body); setQ(data); } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  if (!q) return null;
  const s = q.state || {};
  const waiting = q.tokens.filter((t) => ["booked", "checked_in"].includes(t.op_status)).length;
  return (
    <div className="rounded-2xl bg-white border p-4" data-testid="op-queue">
      <div className="flex items-center justify-between">
        <div><div className="text-xs uppercase tracking-widest text-[#999]">Clinic queue · {q.date}</div>
          <div className="text-3xl font-bold" data-testid="op-now-serving">#{s.now_serving || "—"}</div>
          <div className="text-xs text-[#666]">{waiting} waiting · {s.status || "not started"}</div></div>
        <div className="flex gap-1">
          <button title="Start" onClick={() => act({ action: "state", status: "in_session" })} className="p-2 rounded-full border" data-testid="op-state-start"><Play size={16} /></button>
          <button title="Break" onClick={() => act({ action: "state", status: "break" })} className="p-2 rounded-full border" data-testid="op-state-break"><Pause size={16} /></button>
          <button title="End" onClick={() => act({ action: "state", status: "ended" })} className="p-2 rounded-full border" data-testid="op-state-end"><Stop size={16} /></button>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 mt-3">
        <button onClick={() => act({ action: "call_next" })} className="py-4 rounded-2xl bg-[#DC2626] text-white font-semibold text-lg flex items-center justify-center gap-2" data-testid="op-call-next"><Megaphone size={20} /> Call next</button>
        <button onClick={() => act({ action: "recall" })} className="py-4 rounded-2xl border font-medium flex items-center justify-center gap-2" data-testid="op-recall"><ArrowCounterClockwise size={18} /> Recall</button>
      </div>
      <div className="mt-3 space-y-1.5 max-h-96 overflow-y-auto">
        {q.tokens.map((t) => (
          <div key={t.id} className="flex items-center gap-2 text-sm p-2 rounded-xl border" data-testid={`op-token-${t.token_no}`}>
            <span className={`w-12 text-center py-1 rounded-lg font-bold ${ST[t.op_status] || ""}`}>#{t.token_no}</span>
            <div className="flex-1 min-w-0"><div className="truncate">{t.patient || "Patient"}{t.walk_in ? " · walk-in" : ""}</div>
              <div className="text-[11px] text-[#999]">{t.op_status.replace("_", " ")} · {t.payment_status === "paid" ? "paid" : "fee due"}</div></div>
            {t.op_status === "booked" && <button onClick={() => act({ action: "status", booking_id: t.id, status: "checked_in" })} className="text-xs px-2 py-1 rounded-full border" data-testid={`op-checkin-${t.token_no}`}>Check in</button>}
            {t.payment_status !== "paid" && <button onClick={() => act({ action: "collect", booking_id: t.id })} className="text-xs px-2 py-1 rounded-full border" data-testid={`op-collect-${t.token_no}`}>Collect fee</button>}
            {["booked", "checked_in", "in_consult"].includes(t.op_status) && <>
              <button onClick={() => act({ action: "status", booking_id: t.id, status: "skipped" })} className="text-xs px-2 py-1 rounded-full border" data-testid={`op-skip-${t.token_no}`}>Skip</button>
              <button onClick={() => act({ action: "status", booking_id: t.id, status: "no_show" })} className="text-xs px-2 py-1 rounded-full border" data-testid={`op-noshow-${t.token_no}`}>No-show</button>
            </>}
            {t.op_status === "skipped" && <button onClick={() => act({ action: "status", booking_id: t.id, status: "checked_in" })} className="text-xs px-2 py-1 rounded-full border" data-testid={`op-sendback-${t.token_no}`}>Send back</button>}
            {t.op_status === "in_consult" && <Link to={`/service-partner/care/consult/${t.id}`} className="text-xs px-2 py-1 rounded-full bg-[#111] text-white" data-testid={`op-open-${t.token_no}`}>Consult</Link>}
          </div>
        ))}
        {q.tokens.length === 0 && <div className="text-xs text-[#999]" data-testid="op-queue-empty">No clinic tokens today.</div>}
      </div>
      <form className="flex gap-2 mt-3" onSubmit={(e) => { e.preventDefault(); act({ action: "walk_in", ...walk }); setWalk({ name: "", phone: "" }); }}>
        <input value={walk.name} onChange={(e) => setWalk({ ...walk, name: e.target.value })} placeholder="Walk-in name" className="flex-1 p-2 rounded-xl border text-sm" data-testid="op-walkin-name" />
        <input value={walk.phone} onChange={(e) => setWalk({ ...walk, phone: e.target.value })} placeholder="Phone" className="w-28 p-2 rounded-xl border text-sm" data-testid="op-walkin-phone" />
        <button className="px-3 rounded-xl bg-[#111] text-white" data-testid="op-walkin-add"><UserPlus size={16} /></button>
      </form>
    </div>
  );
}

/** /service-partner/care — doctor workspace: online switch, incoming ring, today, clinic queue, earnings. */
export default function PartnerCare() {
  const nav = useNavigate();
  const [today, setToday] = useState(null);
  const [online, setOnline] = useState(false);
  const [earn, setEarn] = useState(null);
  const [me, setMe] = useState(null);
  const load = () => partnerApi.get("/service-partners/me/care/today").then((r) => { setToday(r.data); setOnline(!!r.data.profile?.instant_online); }).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => {
    if (!isPartnerAuthed()) { nav("/service-partner/login", { replace: true }); return; }
    load();
    partnerApi.get("/service-partners/me").then((r) => setMe(r.data.partner)).catch(() => {});
    partnerApi.get("/service-partners/me/care/settlement").then((r) => setEarn(r.data)).catch(() => {});
  }, []);
  const toggle = async () => {
    try { const { data } = await partnerApi.post("/service-partners/me/care/online", { online: !online }); setOnline(data.online); toast.success(data.online ? "You're online for instant consults" : "You're offline"); }
    catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const tv = me && `${window.location.origin}/op/${me.op_tv_slug || me.id}`;
  return (
    <div className="min-h-screen bg-[#FAF7F5] font-body" data-testid="partner-care">
      <div className="max-w-6xl mx-auto px-4 py-5">
        <div className="flex items-center justify-between">
          <Link to="/service-partner/dashboard" className="text-sm inline-flex items-center gap-1" data-testid="partner-care-back"><ArrowLeft size={14} /> Back</Link>
          <Link to="/service-partner/health" className="text-xs underline" data-testid="partner-care-settings">Practice settings (sessions, fees, leave)</Link>
        </div>
        <h1 className="text-2xl font-semibold mt-3">{me?.name || "Doctor"} · Today</h1>
        <div className="grid lg:grid-cols-[1fr_1.2fr] gap-4 mt-4">
          <div className="space-y-4">
            <button onClick={toggle} data-testid="online-toggle"
                    className={`w-full rounded-2xl p-4 text-left border transition-colors ${online ? "bg-green-600 text-white border-green-600" : "bg-white"}`}>
              <div className="text-xs uppercase tracking-widest opacity-80">Instant consults</div>
              <div className="text-lg font-semibold">{online ? "Online — receiving consults" : "Offline — tap to go online"}</div>
            </button>
            <Incoming online={online} />
            <div className="rounded-2xl bg-white border p-4" data-testid="today-timeline">
              <div className="text-xs uppercase tracking-widest text-[#999] mb-2">Video & instant consults</div>
              {(today?.bookings || []).filter((b) => b.details?.mode !== "clinic").map((b) => (
                <Link key={b.id} to={`/service-partner/care/consult/${b.id}`} className="flex justify-between text-sm py-2 border-t first:border-0" data-testid={`today-${b.id}`}>
                  <span>{b.details?.slot_time || "Now"} · {b.details?.patient_name || b.customer_name || "Patient"} {b.details?.instant ? "· instant" : ""}</span>
                  <span className="text-xs capitalize text-[#666]">{b.status.replace("_", " ")}</span>
                </Link>
              ))}
              {today && !today.bookings.some((b) => b.details?.mode !== "clinic") && <div className="text-xs text-[#999]">No video consults today.</div>}
            </div>
            {tv && (
              <div className="rounded-2xl bg-white border p-4 text-sm" data-testid="tv-display-card">
                <div className="flex items-center gap-2 font-medium"><Television size={18} /> Waiting-room TV</div>
                <a href={tv} target="_blank" rel="noreferrer" className="text-[#DC2626] underline break-all text-xs" data-testid="tv-display-link">{tv}</a>
                <textarea readOnly rows={2} className="w-full mt-2 text-[11px] p-2 rounded border bg-[#FAFAFA]" data-testid="tv-embed-code"
                          value={`<iframe src="${tv}" width="100%" height="480" style="border:0"></iframe>`} />
              </div>
            )}
            {earn && (
              <div className="rounded-2xl bg-white border p-4 text-sm" data-testid="earnings-card">
                <div className="font-medium mb-1">Earnings (paid)</div>
                <div className="grid grid-cols-4 gap-2 text-center text-xs">
                  {[["Gross", earn.totals.gross], ["Commission", earn.totals.commission], ["GST", earn.totals.gst], ["Net", earn.totals.partner_net]].map(([l, v]) => (
                    <div key={l} className="rounded-lg bg-[#FAFAFA] p-2"><div className="text-[#999]">{l}</div><div className="font-semibold">₹{v}</div></div>
                  ))}
                </div>
              </div>
            )}
          </div>
          <Queue />
        </div>
      </div>
    </div>
  );
}
