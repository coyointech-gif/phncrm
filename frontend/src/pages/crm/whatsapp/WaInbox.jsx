import React, { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { WhatsappLogo, CheckCircle, ArrowCounterClockwise } from "@phosphor-icons/react";
import AppShell from "../../../components/layout/AppShell";
import { api, formatApiError } from "../../../lib/api";
import WaTabs from "./WaTabs";
import { ChatList } from "../../../components/whatsapp/ChatList";
import { ChatThread } from "../../../components/whatsapp/ChatThread";
import { Composer } from "../../../components/whatsapp/Composer";
import { ContactPanel } from "../../../components/whatsapp/ContactPanel";
import { TemplateSendDialog } from "../../../components/whatsapp/TemplateSendDialog";
import { LinkContactDialog } from "../../../components/whatsapp/LinkContactDialog";
import { Sheet, SheetContent } from "../../../components/ui/sheet";

const useChats = (filter, q) => {
  const [rows, setRows] = useState([]);
  const prevUnread = useRef(null);
  const load = useCallback(() => api.get("/crm/whatsapp/conversations", { params: { status: filter, q } }).then(r => {
    const list = r.data || [];
    const total = list.reduce((s, c) => s + (c.unread || 0), 0);
    if (prevUnread.current !== null && total > prevUnread.current) new Audio("/sounds/sr-inbox-notify.mp3").play().catch(() => {});
    prevUnread.current = total;
    setRows(list);
  }).catch(() => {}), [filter, q]);
  useEffect(() => { load(); const iv = setInterval(load, 6000); return () => clearInterval(iv); }, [load]);
  return [rows, load];
};

const useThread = (id, onOpened) => {
  const [data, setData] = useState(null);
  const [panel, setPanel] = useState(null);
  const [err, setErr] = useState(null);
  const load = useCallback(() => id && api.get(`/crm/whatsapp/conversations/${id}`).then(r => { if (r.data?.conversation?.id !== id) return; setData(r.data); setErr(null); }).catch((e) => setErr(formatApiError(e))), [id]);
  const loadPanel = useCallback(() => id && api.get(`/crm/whatsapp/conversations/${id}/panel`).then(r => setPanel(r.data)).catch(() => {}), [id]);
  useEffect(() => { setData(null); setPanel(null); setErr(null); load()?.then?.(onOpened); loadPanel(); const iv = setInterval(load, 5000); return () => clearInterval(iv); }, [load, loadPanel]); // eslint-disable-line react-hooks/exhaustive-deps
  return { data, panel, err, load, loadPanel };
};

export default function WaInbox() {
  const [filter, setFilter] = useState("all");
  const [q, setQ] = useState("");
  const [active, setActive] = useState(null);
  const [rows, reloadList] = useChats(filter, q);
  const { data, panel, err, load, loadPanel } = useThread(active, reloadList);
  const [tplOpen, setTplOpen] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [sheet, setSheet] = useState(false);
  const conv = data?.conversation;

  const refresh = () => { load(); reloadList(); };
  const action = async (body) => {
    try { await api.post(`/crm/whatsapp/conversations/${active}/action`, body); toast.success("Sent on WhatsApp"); refresh(); }
    catch (e) { toast.error(formatApiError(e)); refresh(); }
  };
  const setStatus = async (status) => { await api.post(`/crm/whatsapp/conversations/${active}/status`, { status }); refresh(); };

  return (
    <AppShell title="WhatsApp CRM" subtitle="Read and reply to WhatsApp chats — every reply carries your name">
      <WaTabs/>
      <div className="grid grid-cols-1 md:grid-cols-[300px_1fr] xl:grid-cols-[320px_1fr_300px] h-[calc(100vh-250px)] min-h-[560px] mb-4 border border-[#E5E2D9] rounded-lg overflow-hidden" data-testid="wa-inbox">
        <div className={active ? "hidden md:block min-h-0" : "min-h-0"}><ChatList rows={rows} activeId={active} onPick={setActive} filter={filter} setFilter={setFilter} q={q} setQ={setQ}/></div>
        {!conv ? (
          <div className={`${active ? "flex" : "hidden md:flex"} flex-col items-center justify-center bg-[#F7F6F2] text-center p-8 xl:col-span-2`} data-testid="wa-no-chat">
            {active && <button onClick={() => setActive(null)} data-testid="wa-back-to-list-empty" className="md:hidden self-start mb-4 text-xs text-[#0B2B66]">← Chats</button>}
            <WhatsappLogo size={44} className="text-[#2D5A27]"/>
            {active && err ? <><div className="font-heading text-xl mt-3" data-testid="wa-thread-error">This chat didn't load</div>
              <p className="text-sm text-[#5C5A55] mt-1 max-w-xs">{err}</p>
              <button onClick={load} data-testid="wa-thread-retry" className="mt-3 text-xs px-3 py-1.5 rounded-full border border-[#0B2B66] text-[#0B2B66]">Try again</button></>
            : active ? <div className="font-heading text-xl mt-3" data-testid="wa-thread-loading">Opening chat…</div>
            : <><div className="font-heading text-xl mt-3">Pick a chat</div>
            <p className="text-sm text-[#5C5A55] mt-1 max-w-xs">Customer and partner messages land here. Replies show who sent them.</p></>}
          </div>
        ) : <>
          <div className="flex flex-col min-w-0 min-h-0">
            <div className="flex items-center justify-between px-4 py-2.5 bg-white border-b border-[#E5E2D9]">
              <button onClick={() => setActive(null)} data-testid="wa-back-to-list" className="md:hidden mr-2 text-xs text-[#0B2B66]">← Chats</button>
              <div className="min-w-0 flex-1">
                <div className="font-medium truncate" data-testid="wa-thread-name">{conv.name}</div>
                <div className="text-[11px] text-[#8A8780]">+{conv.phone} · {data.session_open ? "24-hour window open" : "Template only"}{conv.opted_out ? " · opted out of broadcasts" : ""}</div>
              </div>
              <div className="flex gap-2">
              <button onClick={() => setSheet(true)} data-testid="wa-details-btn" className="xl:hidden text-xs px-3 py-1.5 rounded-full border border-[#E5E2D9]">Details</button>
              {conv.status === "closed"
                ? <button onClick={() => setStatus("open")} data-testid="wa-reopen-btn" className="inline-flex items-center gap-1 text-xs px-3 py-1.5 rounded-full border border-[#E5E2D9] hover:border-[#0B2B66]"><ArrowCounterClockwise size={13}/>Reopen</button>
                : <button onClick={() => setStatus("closed")} data-testid="wa-close-btn" className="inline-flex items-center gap-1 text-xs px-3 py-1.5 rounded-full border border-[#E5E2D9] hover:border-[#2D5A27]"><CheckCircle size={13}/>Close chat</button>}
              </div>
            </div>
            <ChatThread messages={data.messages}/>
            <Composer conv={conv} lastInId={[...data.messages].reverse().find(m => m.direction === "in" && m.body)?.id} sessionOpen={data.session_open} sessionSupported={data.session_supported} onSent={refresh}
              onTemplate={() => setTplOpen(true)} onAction={action}/>
          </div>
          <div className="hidden xl:block min-w-0 min-h-0 overflow-y-auto">
            <ContactPanel conv={conv} panel={panel} onAction={action} onLink={() => setLinkOpen(true)} onReload={loadPanel}/>
          </div>
        </>}
      </div>
      {conv && <>
        <TemplateSendDialog open={tplOpen} onClose={() => setTplOpen(false)} convId={conv.id} onSent={refresh}/>
        <Sheet open={sheet} onOpenChange={setSheet}><SheetContent className="p-0 w-[320px]"><ContactPanel conv={conv} panel={panel} onAction={action} onLink={() => setLinkOpen(true)} onReload={loadPanel}/></SheetContent></Sheet>
        <LinkContactDialog open={linkOpen} onClose={() => setLinkOpen(false)} conv={conv} onDone={() => { refresh(); loadPanel(); }}/>
      </>}
    </AppShell>
  );
}
