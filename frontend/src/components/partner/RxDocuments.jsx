import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Pill, Flask, FilePdf, PaperPlaneTilt, Users, CheckCircle } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

const KIND = {
  pharmacy: { title: "Medicine Prescription", part: "medicines", icon: Pill, color: "#E11D2A", who: "pharmacy", list: (rx) => (rx.medicines || []).map((m) => m.name) },
  lab: { title: "Lab Test Order", part: "tests", icon: Flask, color: "#2563EB", who: "lab", list: (rx) => rx.tests || [] },
};

const DocCard = ({ rx, kind, onChanged }) => {
  const k = KIND[kind];
  const route = rx[`${kind}_route`] || { mode: "patient" };
  const [mode, setMode] = useState(route.mode === "partner" ? "partner" : "patient");
  const [q, setQ] = useState("");
  const [opts, setOpts] = useState([]);
  const [pick, setPick] = useState(route.partner_id || "");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (mode !== "partner") return;
    const t = setTimeout(() => partnerApi.get("/service-partners/me/care/rx-partners", { params: { kind, q } }).then((r) => setOpts(r.data.partners)).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [mode, q, kind]);
  const pdf = async () => {
    const w = window.open("", "_blank");
    try { const { data } = await partnerApi.get(`/service-partners/me/care/rx/${rx.id}/pdf`, { params: { part: k.part }, responseType: "blob" }); const u = URL.createObjectURL(data); if (w) w.location.href = u; else window.location.assign(u); }
    catch { if (w) w.close(); toast.error("Couldn't open the PDF"); }
  };
  const send = async () => {
    if (mode === "partner" && !pick) return toast.error(`Choose a ${k.who}`);
    setBusy(true);
    try {
      await partnerApi.post(`/service-partners/me/care/rx/${rx.id}/route`, { kind, mode, partner_id: mode === "partner" ? pick : null });
      toast.success(mode === "partner" ? `Sent to ${opts.find((o) => o.id === pick)?.name || `the ${k.who}`}` : `Patient can take this to any ${k.who}`);
      onChanged();
    } catch (e) { toast.error(fmtPartnerErr(e)); } finally { setBusy(false); }
  };
  const I = k.icon;
  return (
    <div className="border rounded-2xl p-4 space-y-3" data-testid={`rxdoc-${kind}`}>
      <div className="flex items-center gap-2"><I size={22} style={{ color: k.color }} /><div className="font-bold">{k.title}</div>
        <button type="button" onClick={pdf} className="ml-auto h-9 px-3 rounded-lg border text-sm font-semibold inline-flex items-center gap-1" data-testid={`rxdoc-pdf-${kind}`}><FilePdf size={15} />PDF</button></div>
      <div className="text-xs text-[#6B7280]">{k.list(rx).join(", ")}</div>
      {route.partner_name && <div className="text-xs text-[#166534] inline-flex items-center gap-1" data-testid={`rxdoc-sent-${kind}`}><CheckCircle size={14} />Sent to {route.partner_name}</div>}
      <div className="grid grid-cols-2 gap-2">
        {[["patient", Users, "Patient chooses", `Any ${k.who} can find it by mobile / MR no.`], ["partner", PaperPlaneTilt, `Send to a ${k.who}`, "They get it straight away"]].map(([m, MI, t, s]) => (
          <button key={m} type="button" onClick={() => setMode(m)} className={`text-left rounded-xl border-2 p-2.5 transition-colors ${mode === m ? "border-[#E11D2A] bg-[#FEF2F2]" : "border-[#E5E7EB]"}`} data-testid={`rxdoc-mode-${kind}-${m}`}>
            <MI size={16} className="text-[#E11D2A]" /><div className="text-[13px] font-semibold">{t}</div><div className="text-[11px] text-[#6B7280]">{s}</div></button>))}
      </div>
      {mode === "partner" && <div className="space-y-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Search ${k.who} by name or city`} className="w-full h-9 px-2 rounded-lg border text-sm" data-testid={`rxdoc-search-${kind}`} />
        <div className="max-h-40 overflow-y-auto space-y-1">
          {opts.map((o) => <label key={o.id} className={`flex items-center gap-2 text-sm p-2 rounded-lg border cursor-pointer ${pick === o.id ? "border-[#E11D2A] bg-[#FEF2F2]" : ""}`} data-testid={`rxdoc-opt-${kind}-${o.id}`}>
            <input type="radio" checked={pick === o.id} onChange={() => setPick(o.id)} /><span className="font-semibold">{o.name}</span><span className="text-xs text-[#6B7280]">{[o.city, o.km != null && `${o.km} km`].filter(Boolean).join(" · ")}</span></label>)}
          {!opts.length && <div className="text-xs text-[#9CA3AF]">No {k.who} found.</div>}
        </div>
      </div>}
      <button type="button" disabled={busy} onClick={send} className="w-full h-10 rounded-xl bg-[#0B2B66] text-white text-sm font-semibold disabled:opacity-50" data-testid={`rxdoc-send-${kind}`}>{busy ? "Saving…" : mode === "partner" ? `Send to ${k.who}` : "Let patient choose"}</button>
    </div>
  );
};

export const RxDocuments = ({ rx, onChanged }) => {
  const kinds = [(rx.medicines || []).length && "pharmacy", (rx.tests || []).length && "lab"].filter(Boolean);
  if (!kinds.length) return null;
  return (
    <div className="bg-white rounded-2xl border p-4 mt-4" data-testid="rx-documents">
      <div className="font-bold mb-1">Generate documents</div>
      <div className="text-sm text-[#6B7280] mb-3">The patient section is complete. Issue the medicine prescription and lab test order separately and choose where each goes.</div>
      <div className="grid md:grid-cols-2 gap-3">{kinds.map((k) => <DocCard key={k} rx={rx} kind={k} onChanged={onChanged} />)}</div>
    </div>
  );
};
