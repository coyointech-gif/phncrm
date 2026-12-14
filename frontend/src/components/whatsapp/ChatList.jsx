import React from "react";
import { MagnifyingGlass } from "@phosphor-icons/react";
import { fmtTime } from "../../pages/crm/whatsapp/WaTabs";

const FILTERS = [["all", "All"], ["unread", "Unread"], ["open", "Open"], ["closed", "Closed"]];
const KIND = { customer: "Customer", partner: "Partner", lead: "Lead", unknown: "Unknown" };

export const ChatList = ({ rows, activeId, onPick, filter, setFilter, q, setQ }) => (
  <div className="flex flex-col h-full bg-white border-r border-[#E5E2D9]" data-testid="wa-chat-list">
    <div className="p-3 border-b border-[#E5E2D9] space-y-2">
      <div className="relative">
        <MagnifyingGlass size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[#8A8780]"/>
        <input value={q} onChange={e => setQ(e.target.value)} placeholder="Name, phone or MR number"
          data-testid="wa-search-input" className="w-full pl-8 pr-3 py-2 text-sm rounded-md border border-[#E5E2D9] bg-[#F7F6F2] focus:outline-none focus:border-[#0B2B66]"/>
      </div>
      <div className="flex gap-1">
        {FILTERS.map(([k, l]) => (
          <button key={k} onClick={() => setFilter(k)} data-testid={`wa-filter-${k}`}
            className={`px-2.5 py-1 rounded-full text-xs transition-colors ${filter === k ? "bg-[#0B2B66] text-white" : "bg-[#F0EEE6] text-[#5C5A55] hover:bg-[#E5E2D9]"}`}>{l}</button>
        ))}
      </div>
    </div>
    <div className="flex-1 overflow-y-auto">
      {rows.length === 0 && <div className="p-6 text-center text-sm text-[#8A8780]" data-testid="wa-chat-empty">No chats yet. Incoming WhatsApp messages appear here.</div>}
      {rows.map(c => (
        <button key={c.id} onClick={() => onPick(c.id)} data-testid={`wa-chat-row-${c.id}`}
          className={`w-full text-left px-3 py-3 border-b border-[#F0EEE6] flex gap-3 transition-colors ${activeId === c.id ? "bg-[#E8EEF9]" : "hover:bg-[#F7F6F2]"}`}>
          <div className="w-10 h-10 rounded-full bg-[#0B2B66] text-white flex items-center justify-center text-sm font-semibold shrink-0">
            {(c.name || "?").trim().charAt(0).toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-sm truncate">{c.name}</span>
              <span className="text-[10px] text-[#8A8780] shrink-0">{fmtTime(c.last_message_at)}</span>
            </div>
            <div className="flex items-center justify-between gap-2 mt-0.5">
              <span className="text-xs text-[#5C5A55] truncate">{c.last_direction === "out" ? "You: " : ""}{c.last_preview}</span>
              {c.unread > 0 && <span data-testid={`wa-unread-${c.id}`} className="min-w-[18px] h-[18px] px-1 rounded-full bg-[#C8102E] text-white text-[10px] font-bold flex items-center justify-center">{c.unread}</span>}
            </div>
            <div className="flex gap-1.5 mt-1 text-[10px] text-[#8A8780]">
              <span>{KIND[c.contact_type] || "Unknown"}{c.partner_kind ? ` · ${c.partner_kind}` : ""}</span>
              {c.mr_no && <span>· {c.mr_no}</span>}
              {c.status === "closed" && <span>· closed</span>}
              {c.opted_out && <span className="text-[#A1121F]">· STOP</span>}
            </div>
          </div>
        </button>
      ))}
    </div>
  </div>
);
