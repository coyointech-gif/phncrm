import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CheckCircle, Circle } from "@phosphor-icons/react";
import { custApi } from "../../../lib/customerApi";
import { useCareCall } from "../../../lib/careCall";
import { CallStage, CareChat } from "../../../components/care/CallStage";
import { BackButton } from "../../../components/BackButton";

function DeviceCheck() {
  const [c, setC] = useState({ camera: null, mic: null, net: navigator.onLine });
  useEffect(() => {
    navigator.mediaDevices?.enumerateDevices().then((d) => setC((x) => ({ ...x, camera: d.some((i) => i.kind === "videoinput"), mic: d.some((i) => i.kind === "audioinput") }))).catch(() => {});
  }, []);
  return (
    <div className="flex gap-4 text-xs mt-3" data-testid="device-check">
      {[["Camera", c.camera], ["Microphone", c.mic], ["Network", c.net]].map(([l, ok]) => (
        <span key={l} className="flex items-center gap-1" data-testid={`device-${l.toLowerCase()}`}>
          {ok ? <CheckCircle size={14} weight="fill" className="text-green-600" /> : <Circle size={14} className="text-[#999]" />}{l}
        </span>
      ))}
    </div>
  );
}

/** /me/care/call/:bid — waiting room + call + chat (also the follow-up chat after the consult). */
export default function MeCallRoom() {
  const { bid } = useParams();
  const base = `/me/care/calls/${bid}`;
  const call = useCareCall({ api: custApi, base, role: "patient" });
  const b = call.info?.booking;
  const done = b?.status === "completed";
  return (
    <div className="px-4 py-4 font-body pb-24" data-testid="call-room">
      <BackButton fallback="/me/care/consults" />
      <div className="mt-2 mb-3">
        <div className="text-lg font-semibold" data-testid="call-room-doctor">{b?.doctor || (b?.instant ? "Finding your doctor…" : "Consultation")}</div>
        <div className="text-xs text-[#666]">{b?.no} · {b?.instant ? "Consult now" : `${b?.slot_date || ""} ${b?.slot_time || ""}`}</div>
      </div>
      {!done && b?.meet_link && <a href={b.meet_link} target="_blank" rel="noreferrer" className="mb-3 flex items-center justify-center gap-2 w-full py-3 rounded-full border border-[#2563EB] text-[#2563EB] font-medium" data-testid="join-google-meet">Join on Google Meet instead</a>}
      {!done && <CallStage call={call} peerName={b?.doctor} />}
      {!done && ["idle", "ringing", "waiting"].includes(call.state) && (
        <div className="mt-3 rounded-2xl bg-white border p-4" data-testid="waiting-room">
          <div className="text-sm font-medium">{call.state === "ringing" ? "The doctor has started the call" : "Waiting room"}</div>
          <p className="text-xs text-[#666]">{call.state === "ringing" ? "Tap Join to connect." : "Join lights up when the doctor starts the call. Keep this screen open."}</p>
          <DeviceCheck />
          <button onClick={() => call.join().catch(() => {})} data-testid="call-join-btn"
                  className={`mt-3 w-full py-3 rounded-full font-medium ${call.state === "ringing" ? "bg-[#DC2626] text-white animate-pulse" : "bg-[#F4F4F5] text-[#333]"}`}>
            {call.state === "ringing" ? "Join call" : call.state === "waiting" ? "Ready — waiting for doctor" : "Get ready (allow camera & mic)"}
          </button>
        </div>
      )}
      {done && (
        <div className="rounded-2xl bg-green-50 border border-green-200 p-4 text-sm" data-testid="consult-done">
          Consultation complete. {b?.erx_id && <Link className="text-[#DC2626] underline font-medium" to={`/me/care/rx/${b.erx_id}`} data-testid="view-erx-link">View prescription</Link>}
          <div className="text-xs text-[#666] mt-1">Free follow-up chat stays open for a few days below.</div>
        </div>
      )}
      <div className="mt-4"><CareChat call={call} api={custApi} base={base} me="patient" /></div>
    </div>
  );
}
