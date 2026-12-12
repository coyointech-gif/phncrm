import React, { useEffect, useRef, useState } from "react";
import { Microphone, MicrophoneSlash, VideoCamera, Phone, PhoneDisconnect, CameraRotate, PaperPlaneRight, Paperclip, WifiLow } from "@phosphor-icons/react";

function Vid({ stream, muted, className, testid }) {
  const r = useRef(null);
  useEffect(() => { if (r.current) r.current.srcObject = stream || null; }, [stream]);
  return <video ref={r} autoPlay playsInline muted={muted} className={className} data-testid={testid} />;
}

function FileMsg({ api, base, m }) {
  const [url, setUrl] = useState(null);
  const open = async () => {
    const { data } = await api.get(`${base}/file/${m.id}`, { responseType: "blob" });
    const u = URL.createObjectURL(data); setUrl(u); window.open(u, "_blank");
  };
  return (
    <button type="button" onClick={open} className="underline text-left" data-testid={`chat-file-${m.id}`}>
      {url && m.file_type?.startsWith("image/") ? <img src={url} alt="" className="max-h-32 rounded" /> : `Attachment: ${m.text || "file"}`}
    </button>
  );
}

export function CareChat({ call, api, base, me, disabled, compact }) {
  const [t, setT] = useState("");
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [call.chat.length]);
  const sendMsg = async (e) => { e.preventDefault(); if (!t.trim()) return; await call.say(t.trim()).catch(() => {}); setT(""); };
  return (
    <div className={`flex flex-col bg-white rounded-2xl border border-[#EEE] ${compact ? "h-64" : "h-80"}`} data-testid="care-chat">
      <div className="flex-1 overflow-y-auto p-3 space-y-2 text-sm">
        {call.chat.length === 0 && <div className="text-xs text-[#999]">No messages yet.</div>}
        {call.chat.map((m) => (
          <div key={m.id} className={`max-w-[80%] px-3 py-2 rounded-xl ${m.from === me ? "ml-auto bg-[#DC2626] text-white" : "bg-[#F4F4F5]"}`} data-testid={`chat-msg-${m.id}`}>
            <div className="text-[10px] opacity-70">{m.name}</div>
            {m.file_path ? <FileMsg api={api} base={base} m={m} /> : m.text}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={sendMsg} className="flex items-center gap-2 p-2 border-t">
        <label className="p-2 cursor-pointer text-[#666]" data-testid="chat-attach-btn">
          <Paperclip size={18} />
          <input type="file" accept="image/*,application/pdf" className="hidden" disabled={disabled}
                 onChange={(e) => e.target.files[0] && call.share(e.target.files[0]).catch(() => {})} data-testid="chat-file-input" />
        </label>
        <input value={t} onChange={(e) => setT(e.target.value)} disabled={disabled} placeholder={disabled ? "Chat window closed" : "Type a message"}
               className="flex-1 text-sm px-3 py-2 rounded-full bg-[#F4F4F5] outline-none" data-testid="chat-input" />
        <button className="p-2 rounded-full bg-[#DC2626] text-white" disabled={disabled} data-testid="chat-send-btn"><PaperPlaneRight size={16} /></button>
      </form>
    </div>
  );
}

const Btn = ({ on, onClick, children, red, testid, label }) => (
  <button type="button" onClick={onClick} aria-label={label} data-testid={testid}
          className={`w-12 h-12 rounded-full flex items-center justify-center transition-transform active:scale-95 ${red ? "bg-[#DC2626] text-white" : on ? "bg-white text-[#111]" : "bg-white/15 text-white"}`}>
    {children}
  </button>
);

export function CallStage({ call, peerName, peerPhoto }) {
  const live = ["connecting", "live"].includes(call.state);
  return (
    <div className="relative rounded-3xl overflow-hidden bg-[#0B0B0F] aspect-[3/4] sm:aspect-video" data-testid="call-stage">
      {call.remote && !call.audioOnly ? <Vid stream={call.remote} className="w-full h-full object-cover" testid="remote-video" /> : (
        <div className="absolute inset-0 flex flex-col items-center justify-center text-white">
          {call.remote && <audio autoPlay ref={(a) => { if (a) a.srcObject = call.remote; }} />}
          <div className="w-24 h-24 rounded-full bg-white/10 overflow-hidden flex items-center justify-center text-3xl font-semibold">
            {peerPhoto ? <img src={peerPhoto} alt="" className="w-full h-full object-cover" /> : (peerName || "?").replace(/^Dr\.?\s*/, "")[0]}
          </div>
          <div className="mt-3 font-medium">{peerName}</div>
          <div className="text-xs text-white/60 mt-1" data-testid="call-state-label">{{ idle: "Not started", ringing: "Doctor is calling — tap Join", waiting: "Waiting for the doctor to start", connecting: "Connecting…", live: call.audioOnly ? "Audio call" : "Connected", ended: "Call ended" }[call.state]}</div>
        </div>
      )}
      {call.local && !call.audioOnly && <Vid stream={call.local} muted className="absolute top-3 right-3 w-24 sm:w-36 rounded-xl border border-white/30 object-cover" testid="local-video" />}
      {call.weak && live && !call.audioOnly && (
        <button type="button" onClick={call.toggleAudioOnly} className="absolute top-3 left-3 flex items-center gap-1 text-xs bg-amber-500 text-white px-3 py-1.5 rounded-full" data-testid="weak-network-audio-btn">
          <WifiLow size={14} /> Weak network — switch to audio
        </button>
      )}
      {live && (
        <div className="absolute bottom-4 inset-x-0 flex justify-center gap-3">
          <Btn on={call.muted} onClick={call.toggleMute} testid="call-mute-btn" label="Mute">{call.muted ? <MicrophoneSlash size={20} /> : <Microphone size={20} />}</Btn>
          <Btn on={call.audioOnly} onClick={call.toggleAudioOnly} testid="call-audio-only-btn" label="Audio only">{call.audioOnly ? <VideoCamera size={20} /> : <Phone size={20} />}</Btn>
          {!call.audioOnly && <Btn onClick={call.switchCamera} testid="call-switch-camera-btn" label="Switch camera"><CameraRotate size={20} /></Btn>}
          <Btn red onClick={call.end} testid="call-end-btn" label="End"><PhoneDisconnect size={20} /></Btn>
        </div>
      )}
    </div>
  );
}
