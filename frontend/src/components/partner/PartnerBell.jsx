import React, { useEffect, useRef, useState } from "react";
import { Bell } from "@phosphor-icons/react";
import { partnerApi } from "../../lib/partnerApi";

export const PartnerBell = () => {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const load = () => partnerApi.get("/service-partners/me/mdb/alerts").then((r) => setItems(r.data || [])).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, []);
  useEffect(() => {
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const unread = items.filter((a) => !a.read).length;
  const toggle = async () => {
    setOpen(!open);
    if (!open && unread) { try { await partnerApi.post("/service-partners/me/mdb/alerts/read"); } catch { /* keep badge */ } }
  };
  return (
    <div className="relative hidden sm:block" ref={ref}>
      <button type="button" onClick={toggle} className="relative p-2" aria-label="Notifications" data-testid="pshell-bell">
        <Bell size={24} />
        {unread > 0 && <span className="absolute top-0.5 right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-[#E11D2A] text-white text-[10px] font-bold grid place-items-center" data-testid="pshell-bell-count">{unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 mt-2 w-[360px] max-h-[420px] overflow-y-auto bg-white rounded-2xl shadow-xl border z-50" data-testid="pshell-bell-panel">
          <div className="px-4 py-3 border-b font-bold text-sm">Notifications</div>
          {items.length === 0 && <div className="px-4 py-6 text-sm text-[#9CA3AF] text-center" data-testid="pshell-bell-empty">You're all caught up.</div>}
          {items.map((a) => (
            <div key={a.id} className={`px-4 py-3 border-b last:border-0 text-sm ${a.read ? "" : "bg-[#FEF2F2]"}`} data-testid={`pshell-alert-${a.id}`}>
              <div className="text-[#111827]">{a.text}</div>
              <div className="text-[11px] text-[#9CA3AF] mt-1">{new Date(a.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</div>
            </div>))}
        </div>
      )}
    </div>
  );
};
