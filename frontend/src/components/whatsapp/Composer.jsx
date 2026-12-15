import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { PaperPlaneRight, ChatText, Lightning, CurrencyInr, Ticket, X } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../ui/dialog";
import { SuggestionCard } from "./SuggestionCard";

const QuickReplies = ({ onPick }) => {
  const [rows, setRows] = useState([]);
  const [t, setT] = useState(""); const [x, setX] = useState("");
  const load = () => api.get("/crm/whatsapp/quick-replies").then(r => setRows(r.data || [])).catch(() => {});
  useEffect(() => { load(); }, []);
  const add = async () => { try { await api.post("/crm/whatsapp/quick-replies", { title: t, text: x }); setT(""); setX(""); load(); } catch (e) { toast.error(formatApiError(e)); } };
  const del = async (id) => { await api.delete(`/crm/whatsapp/quick-replies/${id}`); load(); };
  return (
    <div className="space-y-2" data-testid="wa-quick-replies">
      <div className="max-h-48 overflow-y-auto divide-y divide-[#F0EEE6]">
        {rows.length === 0 && <div className="text-xs text-[#8A8780] py-2">No saved replies yet.</div>}
        {rows.map(r => (
          <div key={r.id} className="flex items-start gap-1 py-1.5">
            <button onClick={() => onPick(r.text)} data-testid={`wa-quick-${r.id}`} className="flex-1 text-left text-xs hover:text-[#0B2B66]">
              <div className="font-semibold">{r.title}</div><div className="text-[#5C5A55] line-clamp-2">{r.text}</div>
            </button>
            <button onClick={() => del(r.id)} data-testid={`wa-quick-del-${r.id}`} className="text-[#8A8780] hover:text-[#C8102E]"><X size={12}/></button>
          </div>
        ))}
      </div>
      <input value={t} onChange={e => setT(e.target.value)} placeholder="Title" data-testid="wa-quick-title" className="w-full border border-[#E5E2D9] rounded px-2 py-1 text-xs"/>
      <textarea value={x} onChange={e => setX(e.target.value)} rows={2} placeholder="Reply text" data-testid="wa-quick-text" className="w-full border border-[#E5E2D9] rounded px-2 py-1 text-xs"/>
      <button disabled={!t.trim() || !x.trim()} onClick={add} data-testid="wa-quick-add-btn" className="w-full py-1.5 rounded bg-[#0B2B66] text-white text-xs disabled:opacity-50">Save reply</button>
    </div>
  );
};

const TicketDialog = ({ open, onClose, convId, onDone }) => {
  const [issue, setIssue] = useState(""); const [pri, setPri] = useState("medium");
  const save = async () => {
    try { const r = await api.post(`/crm/whatsapp/conversations/${convId}/ticket`, { issue, priority: pri }); toast.success(`Ticket ${r.data.ticket_no} raised`); setIssue(""); onDone(); onClose(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <Dialog open={open} onOpenChange={v => !v && onClose()}>
      <DialogContent className="max-w-md" data-testid="wa-ticket-dialog">
        <DialogHeader><DialogTitle>Raise a complaint ticket</DialogTitle></DialogHeader>
        <textarea value={issue} onChange={e => setIssue(e.target.value)} rows={4} placeholder="Describe the complaint" data-testid="wa-ticket-issue" className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm"/>
        <select value={pri} onChange={e => setPri(e.target.value)} data-testid="wa-ticket-priority" className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm">
          <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
        </select>
        <button disabled={issue.trim().length < 3} onClick={save} data-testid="wa-ticket-save-btn" className="w-full py-2.5 rounded-md bg-[#C8102E] text-white text-sm disabled:opacity-50">Raise ticket</button>
      </DialogContent>
    </Dialog>
  );
};

export const Composer = ({ conv, lastInId, sessionOpen, sessionSupported, onSent, onTemplate, onAction }) => {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [ticket, setTicket] = useState(false);
  const canType = sessionOpen && sessionSupported;
  const send = async () => {
    setBusy(true);
    try { await api.post(`/crm/whatsapp/conversations/${conv.id}/reply`, { text }); setText(""); onSent(); }
    catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const btn = "inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full text-xs bg-white border border-[#E5E2D9] hover:border-[#0B2B66] hover:text-[#0B2B66] transition-colors";
  return (
    <div className="border-t border-[#E5E2D9] bg-[#F7F6F2] p-3 space-y-2" data-testid="wa-composer">
      {!canType && (
        <div className="text-[11px] bg-[#FFF7E0] text-[#7A5A11] rounded-md px-3 py-2" data-testid="wa-session-banner">
          {!sessionSupported ? "Free-text replies switch on once 2Factor enables session messages (WhatsApp Settings). Use an approved template for now."
            : "More than 24 hours since their last message — WhatsApp only allows an approved template."}
        </div>
      )}
      <SuggestionCard key={conv.id} conv={conv} lastInId={lastInId} onUse={setText}/>
      <div className="flex flex-wrap gap-1.5">
        <button onClick={onTemplate} data-testid="wa-send-template-btn" className={btn}><ChatText size={13}/>Send template</button>
        <Popover>
          <PopoverTrigger asChild><button data-testid="wa-quick-replies-btn" className={btn}><Lightning size={13}/>Quick replies</button></PopoverTrigger>
          <PopoverContent className="w-72"><QuickReplies onPick={setText}/></PopoverContent>
        </Popover>
        {conv.contact_type === "customer" && <button onClick={() => onAction({ action: "due_link" })} data-testid="wa-due-link-btn" className={btn}><CurrencyInr size={13}/>Send due pay link</button>}
        <button onClick={() => setTicket(true)} data-testid="wa-ticket-btn" className={btn}><Ticket size={13}/>Raise ticket</button>
      </div>
      <div className="flex gap-2 items-end">
        <textarea value={text} onChange={e => setText(e.target.value)} rows={2} disabled={!canType}
          onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && text.trim()) { e.preventDefault(); send(); } }}
          placeholder={canType ? "Type a reply…" : !sessionSupported ? "Free-text replies need session-message access — send a template" : "Replies need an open 24-hour window"} data-testid="wa-reply-input"
          className="flex-1 resize-none border border-[#E5E2D9] rounded-lg px-3 py-2 text-sm bg-white disabled:bg-[#F0EEE6] focus:outline-none focus:border-[#0B2B66]"/>
        <button disabled={!canType || !text.trim() || busy} onClick={send} data-testid="wa-reply-send-btn"
          className="h-10 w-10 rounded-full bg-[#2D5A27] text-white flex items-center justify-center disabled:opacity-40 hover:scale-105 transition-transform"><PaperPlaneRight size={18} weight="fill"/></button>
      </div>
      <TicketDialog open={ticket} onClose={() => setTicket(false)} convId={conv.id} onDone={onSent}/>
    </div>
  );
};
