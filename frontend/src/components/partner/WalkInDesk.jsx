import React, { useState } from "react";
import { toast } from "sonner";
import { MagnifyingGlass, X, Printer, WhatsappLogo, Siren, UserPlus } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

/** Reception walk-in / emergency registration: search by mobile → patient → type → payment → ticket. */
export function WalkInDesk({ onClose, onDone }) {
  const [f, setF] = useState({ phone: "", name: "", age: "", gender: "", kind: "walk_in", pay_method: "cash", reason: "", fast_track: false });
  const [found, setFound] = useState(null);
  const [ticket, setTicket] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const search = async () => {
    try { const { data } = await partnerApi.get("/service-partners/me/care/queue/patient", { params: { phone: f.phone } }); setFound(data.patients); }
    catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const submit = async () => {
    setBusy(true);
    try {
      const { data } = await partnerApi.post("/service-partners/me/care/queue", { action: "walk_in", ...f, age: f.age ? +f.age : null, gender: f.gender || null });
      setTicket(data.ticket); onDone?.(data);
    } catch (e) { toast.error(fmtPartnerErr(e)); }
    setBusy(false);
  };
  const emergency = f.kind === "emergency";
  const wa = ticket && `https://wa.me/91${(f.phone || "").replace(/\D/g, "").slice(-10)}?text=${encodeURIComponent(`Rescigo Health OP ticket\nToken #${ticket.token_no} · ${ticket.doctor}\nDate: ${ticket.date}\nTicket: ${ticket.no}\nPayment: ${ticket.payment}`)}`;
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4" data-testid="walkin-desk">
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="relative w-full max-w-lg bg-white rounded-3xl p-6 max-h-[92vh] overflow-y-auto">
        <div className="flex items-center justify-between mb-4"><h2 className="text-xl font-bold flex items-center gap-2">{emergency ? <Siren size={22} className="text-[#E11D2A]" /> : <UserPlus size={22} />} {ticket ? "OP Ticket" : "Register patient"}</h2>
          <button onClick={onClose} className="p-2 rounded-full bg-[#F3F4F6]" data-testid="walkin-close"><X size={16} /></button></div>
        {ticket ? (
          <div className="text-center" data-testid="walkin-ticket">
            <div id="op-ticket-print" className="rounded-2xl border-2 border-dashed p-5">
              <img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-8 mx-auto" />
              <div className="text-sm mt-2">{ticket.doctor}</div>
              <div className="text-6xl font-extrabold text-[#E11D2A] my-2" data-testid="ticket-token">#{ticket.token_no}</div>
              <div className="font-semibold">{ticket.patient}</div>
              <div className="text-xs text-[#6B7280]">{ticket.no} · {ticket.date}</div>
              {ticket.emergency && <div className="mt-2 inline-block px-3 py-1 rounded-full bg-[#FEE2E2] text-[#B91C1C] text-xs font-bold">PRIORITY ASSESSMENT</div>}
              <div className="mt-2 text-sm">Fee ₹{ticket.amount} · <b className="capitalize">{ticket.payment}</b>{ticket.payment === "paid" ? ` (${ticket.method})` : ""}</div>
            </div>
            <div className="grid grid-cols-2 gap-2 mt-4">
              <button onClick={() => window.print()} className="h-11 rounded-xl border font-semibold inline-flex items-center justify-center gap-2" data-testid="ticket-print"><Printer size={18} /> Print</button>
              {f.phone ? <a href={wa} target="_blank" rel="noreferrer" className="h-11 rounded-xl bg-[#16A34A] text-white font-semibold inline-flex items-center justify-center gap-2" data-testid="ticket-whatsapp"><WhatsappLogo size={18} /> WhatsApp</a> : <span />}
            </div>
            <button onClick={() => { setTicket(null); setF({ phone: "", name: "", age: "", gender: "", kind: "walk_in", pay_method: "cash", reason: "", fast_track: false }); setFound(null); }} className="mt-3 text-sm underline" data-testid="ticket-next">Register next patient</button>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              {[["walk_in", "Walk-in OP"], ["emergency", "Emergency OP"]].map(([k, l]) => (
                <button key={k} onClick={() => setF((x) => ({ ...x, kind: k, pay_method: k === "emergency" ? "exempt" : "cash", fast_track: false }))} className={`h-11 rounded-xl border font-semibold text-sm ${f.kind === k ? (k === "emergency" ? "bg-[#E11D2A] text-white border-[#E11D2A]" : "bg-[#14213D] text-white") : ""}`} data-testid={`walkin-kind-${k}`}>{l}</button>
              ))}
            </div>
            {emergency && <div className="rounded-xl bg-[#FEF2F2] border border-[#FECACA] p-3 text-xs text-[#991B1B]" data-testid="emergency-note">Clinical priority — payment is never required first. For suspected life-threatening symptoms, start emergency care / call 108 immediately.</div>}
            <div className="flex gap-2">
              <input value={f.phone} onChange={(e) => set("phone", e.target.value)} placeholder="Mobile number" className="flex-1 h-11 px-3 rounded-xl border" data-testid="walkin-phone" />
              <button onClick={search} className="px-4 rounded-xl border" data-testid="walkin-search"><MagnifyingGlass size={18} /></button>
            </div>
            {found && (found.length ? (
              <div className="space-y-1" data-testid="walkin-found">{found.map((x, i) => (
                <button key={i} onClick={() => setF({ ...f, name: x.name || "", age: x.age || "", gender: x.gender || "" })} className="w-full text-left p-2.5 rounded-xl border hover:border-[#E11D2A] text-sm" data-testid={`walkin-found-${i}`}>
                  <b>{x.name}</b> <span className="text-xs text-[#6B7280]">· {x.source}{x.age ? ` · ${x.age}y` : ""}</span></button>
              ))}</div>) : <div className="text-xs text-[#6B7280]">No record found — register as new patient below.</div>)}
            <input value={f.name} onChange={(e) => set("name", e.target.value)} placeholder="Patient name" className="w-full h-11 px-3 rounded-xl border" data-testid="walkin-name" />
            <div className="grid grid-cols-2 gap-2">
              <input value={f.age} onChange={(e) => set("age", e.target.value)} placeholder="Age" type="number" className="h-11 px-3 rounded-xl border" data-testid="walkin-age" />
              <select value={f.gender} onChange={(e) => set("gender", e.target.value)} className="h-11 px-3 rounded-xl border bg-white" data-testid="walkin-gender"><option value="">Gender</option><option>Male</option><option>Female</option><option>Other</option></select>
            </div>
            <input value={f.reason} onChange={(e) => set("reason", e.target.value)} placeholder={emergency ? "Presenting complaint (required for triage)" : "Reason for visit (optional)"} className="w-full h-11 px-3 rounded-xl border" data-testid="walkin-reason" />
            <div>
              <div className="text-xs font-semibold mb-1">Payment</div>
              <div className="grid grid-cols-5 gap-1">
                {["cash", "upi", "card", "later", "exempt"].map((m) => <button key={m} onClick={() => set("pay_method", m)} className={`h-9 rounded-lg border text-xs capitalize ${f.pay_method === m ? "bg-[#E11D2A] text-white border-[#E11D2A]" : ""}`} data-testid={`walkin-pay-${m}`}>{m === "later" ? "Pay later" : m}</button>)}
              </div>
            </div>
            {!emergency && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.fast_track} onChange={(e) => set("fast_track", e.target.checked)} data-testid="walkin-fasttrack" /> Optional fast-track slot (if enabled) — never ahead of clinical priority</label>}
            <button disabled={busy || !f.name.trim() || (emergency && !f.reason.trim())} onClick={submit} className={`w-full h-12 rounded-xl text-white font-bold disabled:opacity-50 ${emergency ? "bg-[#B91C1C]" : "bg-[#E11D2A]"}`} data-testid="walkin-submit">{busy ? "Creating…" : emergency ? "Register emergency & add to priority queue" : "Generate OP ticket"}</button>
          </div>
        )}
      </div>
    </div>
  );
}
