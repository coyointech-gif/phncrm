import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Phone, PhoneIncoming, PhoneOutgoing, PhoneX, Clock, UsersThree, ArrowClockwise, Plus, ChartLineUp, Key, Robot } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { G } from "../../components/phone/pc";
import LiveCallBar from "../../components/phone/LiveCallBar";
import CustomerFinder from "../../components/phone/CustomerFinder";
import QuickProfile from "../../components/phone/QuickProfile";
import CallLogForm from "../../components/phone/CallLogForm";
import CallTable from "../../components/phone/CallTable";
import CustomerForm from "../customers/CustomerForm";

const KPIS = [["today", "Today's Calls", Phone, G.green], ["incoming", "Incoming", PhoneIncoming, G.green], ["outgoing", "Outgoing", PhoneOutgoing, "#D97706"],
  ["missed", "Missed", PhoneX, G.red], ["callback_due", "Callback Due", Clock, "#D97706"], ["unmatched", "Unmatched", UsersThree, "#4F46E5"]];

const Kpis = ({ d }) => (
  <div className="flex flex-wrap rounded-2xl border bg-white divide-x" style={{ borderColor: G.line }} data-testid="pc-kpis">
    {KPIS.map(([k, l, I, c]) => (
      <div key={k} className="flex items-center gap-2.5 px-4 py-2.5 min-w-[120px]" data-testid={`pc-kpi-${k}`}>
        <span className="w-9 h-9 rounded-full grid place-items-center" style={{ background: `${c}14`, color: c }}><I size={19} weight="bold" /></span>
        <div><div className="text-xs text-[#3A3936]">{l}</div><div className="font-heading text-xl leading-none mt-0.5">{d?.[k] ?? "—"}</div></div>
      </div>))}
  </div>
);

export default function PhoneCRM() {
  const [dash, setDash] = useState(null);
  const [auto, setAuto] = useState(null);
  const [live, setLive] = useState(null);
  const [current, setCurrent] = useState(null);
  const [number, setNumber] = useState("");
  const [customer, setCustomer] = useState(null);
  const [custName, setCustName] = useState("");
  const [unmatched, setUnmatched] = useState(false);
  const [newCust, setNewCust] = useState(false);
  const [rk, setRk] = useState(0);
  const cur = useRef(null);
  cur.current = current;

  const pick = useCallback((call) => {
    setCurrent(call); setNumber(call?.phone_raw || ""); setCustomer(call?.customer_id || null); setCustName(call?.customer_name || ""); setUnmatched(false);
  }, []);
  const loadDash = () => api.get("/crm/phone/dashboard").then((r) => setDash(r.data)).catch(() => {});
  useEffect(() => {
    loadDash();
    api.get("/crm/phone/settings").then((r) => setAuto(r.data.auto_ticket_enabled)).catch(() => {});
    const t = setInterval(loadDash, 30000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    let stop = false;
    const poll = async () => {
      try {
        const r = await api.get("/crm/phone/live");
        if (stop) return;
        const top = r.data.calls[0] || null;
        setLive(top);
        const c = cur.current;
        if (top && top.id !== c?.id) { pick(top); toast(`${top.direction === "outgoing" ? "Outgoing" : "Incoming"} call · ${top.customer_name || top.phone_raw}`); loadDash(); }
        else if (top) setCurrent((x) => ({ ...x, ...top }));
        else if (c?.live) {
          const d = await api.get(`/crm/phone/calls/${c.id}/detail`);
          setCurrent(d.data.call); setRk((k) => k + 1); loadDash();
        }
      } catch { /* keep polling */ }
    };
    poll();
    const t = setInterval(poll, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [pick]);
  const toggleAuto = async () => {
    try { const r = await api.put("/crm/phone/settings", { enabled: !auto }); setAuto(r.data.auto_ticket_enabled); toast.success(`Auto-ticket ${r.data.auto_ticket_enabled ? "on" : "off"}`); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const manual = () => { pick(null); toast("Log a call: enter the number on the right"); };
  const btn = "h-10 px-3 rounded-lg border bg-white text-sm font-semibold inline-flex items-center gap-1.5 whitespace-nowrap hover:bg-[#F6FAF7]";
  return (
    <AppShell title="Phone CRM" subtitle="Incoming calls, customer identification and callback management">
      <div className="flex flex-wrap justify-end gap-2 mb-4" data-testid="pc-toolbar">
        <button onClick={toggleAuto} className={`${btn} ${auto ? "text-white border-transparent" : ""}`} style={auto ? { background: G.green } : undefined} data-testid="phone-autoticket-toggle"><Robot size={15} />Auto-ticket: {auto ? "ON" : "OFF"}</button>
        <Link to="/crm/phone/report" className={btn} data-testid="phone-report-link"><ChartLineUp size={15} />Analytics</Link>
        <Link to="/crm/phone/passcodes" className={btn} data-testid="phone-passcodes-link"><Key size={15} />Passcodes</Link>
        <button onClick={() => { loadDash(); setRk((k) => k + 1); }} className={btn} data-testid="phone-refresh"><ArrowClockwise size={15} />Refresh</button>
        <button onClick={manual} className={`${btn} text-white border-transparent`} style={{ background: G.green }} data-testid="phone-log-open"><Plus size={15} />Log a Call</button>
      </div>
      <div className="mb-5"><Kpis d={dash} /></div>
      <LiveCallBar call={live} />
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(260px,0.8fr)_minmax(0,1.25fr)_minmax(0,1.1fr)] gap-5 items-start">
        <CustomerFinder number={number} selected={customer} onSelect={(c) => { setCustomer(c?.id || null); setCustName(c?.name || ""); setUnmatched(false); }}
          onCreate={() => setNewCust(true)} onUnmatched={() => { setUnmatched(true); setCustomer(null); toast("Will be saved as an unmatched call"); }} />
        <QuickProfile customerId={customer} refreshKey={rk} />
        <CallLogForm call={current} number={number} setNumber={(n) => { setNumber(n); setCustomer(null); setCustName(""); setUnmatched(false); }}
          customer={customer} customerName={custName} unmatched={unmatched}
          onSaved={(c) => { setCurrent(c.live ? c : null); if (!c.live) { setCustomer(null); setCustName(""); setNumber(""); setUnmatched(false); } setRk((k) => k + 1); loadDash(); }} />
      </div>
      <CallTable refreshKey={rk} onLog={pick} />
      {newCust && <CustomerForm initial={{ phone: (number || "").replace(/\D/g, "").slice(-10) }} onClose={() => setNewCust(false)}
        onSaved={() => { setNewCust(false); const n = number; setNumber(""); setTimeout(() => setNumber(n), 50); }} />}
    </AppShell>
  );
}
