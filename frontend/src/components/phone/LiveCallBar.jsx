import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Broadcast, Microphone, MicrophoneSlash, Pause, Play, PhoneDisconnect, Phone, Timer } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { G, dur, dt, fmtPhone } from "./pc";

/** Green incoming/ongoing call strip; controls are sent to the staff member's Rescigo Phone app. */
export default function LiveCallBar({ call }) {
  const [now, setNow] = useState(Date.now());
  const [busy, setBusy] = useState("");
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  if (!call) return null;
  const ringing = ["ringing", "dialing"].includes(call.live_state);
  const held = call.live_state === "holding";
  const secs = call.answered_at ? (now - new Date(call.answered_at).getTime()) / 1000 : (now - new Date(call.started_at).getTime()) / 1000;
  const can = (k) => !call.controls?.length || call.controls.includes(k);
  const send = async (action) => {
    setBusy(action);
    try { await api.post(`/crm/phone/live/${call.id}/command`, { action }); toast.success("Sent to the phone"); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(""); }
  };
  const btn = "h-10 px-4 rounded-lg border bg-white text-sm font-semibold inline-flex items-center gap-2 disabled:opacity-50 hover:bg-[#F6FAF7]";
  return (
    <div className="rounded-2xl border px-4 py-3 mb-5 flex flex-wrap items-center gap-x-6 gap-y-3" style={{ background: "#EAF6EE", borderColor: "#BFE0CB" }} data-testid="live-call-bar">
      <div className="flex items-center gap-2"><Broadcast size={26} color={G.green} weight="bold" className="animate-pulse" />
        <span className="font-heading text-xl italic" style={{ color: G.deep }} data-testid="live-call-label">
          {call.direction === "outgoing" ? "Outgoing Call" : ringing ? "Incoming Call" : held ? "Call on Hold" : "Call in Progress"}</span></div>
      <span className="inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-white text-sm font-bold" style={{ background: G.deep }} data-testid="live-call-timer">
        <Timer size={15} />{ringing ? "Ringing" : dur(secs)}</span>
      <span className="font-heading text-xl text-[#13241B]" data-testid="live-call-number">{fmtPhone(call.phone_raw)}</span>
      <span className="text-sm text-[#3A3936]">Call started: {dt(call.started_at)}{call.staff_name ? ` · ${call.staff_name}` : ""}</span>
      <div className="ml-auto flex flex-wrap gap-2">
        {ringing && call.direction === "incoming" && can("answer") && <button onClick={() => send("answer")} disabled={!!busy} className={`${btn} text-white border-transparent`} style={{ background: G.green }} data-testid="live-answer"><Phone size={16} />Answer</button>}
        {!ringing && can("mute") && <button onClick={() => send(call.muted ? "unmute" : "mute")} disabled={!!busy} className={btn} data-testid="live-mute">
          {call.muted ? <MicrophoneSlash size={16} /> : <Microphone size={16} />}{call.muted ? "Unmute" : "Mute"}</button>}
        {!ringing && can("hold") && <button onClick={() => send(held ? "unhold" : "hold")} disabled={!!busy} className={btn} data-testid="live-hold">
          {held ? <Play size={16} /> : <Pause size={16} />}{held ? "Resume" : "Hold"}</button>}
        {can("end") && <button onClick={() => send("end")} disabled={!!busy} className="h-10 px-5 rounded-lg text-white text-sm font-semibold inline-flex items-center gap-2" style={{ background: G.red }} data-testid="live-end">
          <PhoneDisconnect size={16} weight="fill" />{ringing ? "Decline" : "End Call"}</button>}
      </div>
    </div>
  );
}
