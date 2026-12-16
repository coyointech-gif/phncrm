import React, { useEffect, useRef } from "react";
import { Check, Checks, WarningCircle, FileText, Robot, Megaphone } from "@phosphor-icons/react";
import { API_BASE, api } from "../../lib/api";
import { fmtTime } from "../../pages/crm/whatsapp/WaTabs";

const Ticks = ({ m }) => {
  if (m.status === "failed") return <WarningCircle size={13} className="text-[#C8102E]"/>;
  if (m.status === "read") return <Checks size={13} className="text-[#1E88E5]"/>;
  if (m.status === "delivered") return <Checks size={13} className="text-[#8A8780]"/>;
  if (m.status === "sent") return <Check size={13} className="text-[#8A8780]"/>;
  return null;
};

const openMedia = async (id) => {
  const r = await api.get(`/crm/whatsapp/media/${id}`, { responseType: "blob" });
  window.open(URL.createObjectURL(r.data), "_blank");
};

const Bubble = ({ m }) => {
  if (m.direction === "note") return (
    <div className="flex justify-center my-2" data-testid={`wa-note-${m.id}`}>
      <span className="text-[11px] bg-[#FFF7E0] text-[#7A5A11] px-3 py-1 rounded-md shadow-sm">{m.body}</span>
    </div>
  );
  const out = m.direction === "out";
  const by = m.auto ? "Auto" : m.broadcast_id ? "Broadcast" : m.sent_by_name;
  return (
    <div className={`flex ${out ? "justify-end" : "justify-start"} my-1`} data-testid={`wa-msg-${m.id}`}>
      <div className={`max-w-[75%] rounded-lg px-3 py-2 shadow-sm ${out ? "bg-[#DCEFD6] rounded-tr-none" : "bg-white rounded-tl-none"}`}>
        {m.template_name && <div className="text-[10px] uppercase tracking-wider text-[#2D5A27] mb-1">Template · {m.template_name}</div>}
        {(m.doc_url || m.media_id) && (
          m.direction === "in"
            ? <button onClick={() => openMedia(m.id)} data-testid={`wa-media-${m.id}`} className="flex items-center gap-1.5 text-xs text-[#0B2B66] underline mb-1"><FileText size={14}/>{m.doc_name || m.type || "File"}</button>
            : <a href={m.doc_url} target="_blank" rel="noreferrer" className="flex items-center gap-1.5 text-xs text-[#0B2B66] underline mb-1"><FileText size={14}/>{m.doc_name || "Document"}</a>
        )}
        {m.body && <div className="text-sm whitespace-pre-wrap break-words">{m.body}</div>}
        <div className="flex items-center justify-end gap-1 mt-1 text-[10px] text-[#8A8780]">
          {out && <span className="inline-flex items-center gap-0.5" data-testid={`wa-msg-by-${m.id}`}>
            {m.auto ? <Robot size={11}/> : m.broadcast_id ? <Megaphone size={11}/> : null}
            {m.auto || m.broadcast_id ? by : `Replied by ${by || "Staff"}`} ·
          </span>}
          <span>{fmtTime(m.created_at)}</span>
          {out && <Ticks m={m}/>}
        </div>
        {m.status === "failed" && <div className="text-[11px] text-[#A1121F] mt-1" data-testid={`wa-msg-error-${m.id}`}>{m.error}</div>}
      </div>
    </div>
  );
};

export const ChatThread = ({ messages }) => {
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages.length]);
  return (
    <div className="flex-1 min-h-0 overflow-y-auto px-4 py-3 bg-[#EFEAE2]" data-testid="wa-thread">
      {messages.map(m => <Bubble key={m.id} m={m}/>)}
      <div ref={end}/>
    </div>
  );
};

export { API_BASE };
