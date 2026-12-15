import React, { useState } from "react";
import { toast } from "sonner";
import { Plus, X } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../ui/dialog";
import { PhonePreview } from "./BlankMapper";

const inp = "w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm";
const blanks = (body) => Math.max(0, ...[...body.matchAll(/\{\{\s*(\d+)\s*\}\}/g)].map(m => Number(m[1])));

const Buttons = ({ rows, setRows }) => (
  <div className="space-y-2" data-testid="wa-submit-buttons">
    {rows.map((b, i) => (
      <div key={i} className="flex gap-2">
        <select value={b.type} onChange={e => setRows(rows.map((x, j) => j === i ? { ...x, type: e.target.value } : x))} data-testid={`wa-submit-btn-type-${i}`} className="border border-[#E5E2D9] rounded-md px-2 text-xs">
          <option value="QUICK_REPLY">Quick reply</option><option value="URL">Open link</option><option value="PHONE_NUMBER">Call</option></select>
        <input value={b.text} maxLength={25} onChange={e => setRows(rows.map((x, j) => j === i ? { ...x, text: e.target.value } : x))} placeholder="Button text" data-testid={`wa-submit-btn-text-${i}`} className={inp}/>
        {b.type !== "QUICK_REPLY" && <input value={b.type === "URL" ? b.url || "" : b.phone_number || ""} placeholder={b.type === "URL" ? "https://…" : "+91…"} data-testid={`wa-submit-btn-value-${i}`}
          onChange={e => setRows(rows.map((x, j) => j === i ? { ...x, [b.type === "URL" ? "url" : "phone_number"]: e.target.value } : x))} className={inp}/>}
        <button onClick={() => setRows(rows.filter((_, j) => j !== i))} data-testid={`wa-submit-btn-remove-${i}`} className="text-[#8A8780] hover:text-[#C8102E]"><X size={14}/></button>
      </div>
    ))}
    {rows.length < 3 && <button onClick={() => setRows([...rows, { type: "QUICK_REPLY", text: "" }])} data-testid="wa-submit-add-button" className="text-xs text-[#0B2B66] inline-flex items-center gap-1"><Plus size={12}/>Add a button</button>}
  </div>
);

export const SubmitTemplateDialog = ({ onClose, onDone }) => {
  const [f, setF] = useState({ name: "", language: "en", category: "utility", header_text: "", body: "", footer: "" });
  const [ex, setEx] = useState([]);
  const [btns, setBtns] = useState([]);
  const [busy, setBusy] = useState(false);
  const n = blanks(f.body);
  const insertBlank = () => setF({ ...f, body: `${f.body}{{${n + 1}}}` });
  const preview = [f.header_text && `*${f.header_text}*`, f.body.replace(/\{\{\s*(\d+)\s*\}\}/g, (m, k) => ex[k - 1] || m), f.footer && `_${f.footer}_`,
    btns.filter(b => b.text).map(b => `[ ${b.text} ]`).join("  ")].filter(Boolean).join("\n\n");
  const submit = async () => {
    setBusy(true);
    try {
      const r = await api.post("/crm/whatsapp/templates/submit", { ...f, header_text: f.header_text || null, footer: f.footer || null, examples: ex.slice(0, n), buttons: btns });
      toast.success(`Submitted — Meta status: ${r.data.status}. Approval usually takes from minutes to 48 hours.`); onDone(); onClose();
    } catch (e) { toast.error(formatApiError(e), { duration: 9000 }); } finally { setBusy(false); }
  };
  const ok = /^[a-z0-9_]+$/.test(f.name) && f.body.trim() && Array.from({ length: n }).every((_, i) => (ex[i] || "").trim());
  return (
    <Dialog open onOpenChange={v => !v && onClose()}>
      <DialogContent className="max-w-4xl max-h-[92vh] overflow-y-auto" data-testid="wa-submit-dialog">
        <DialogHeader><DialogTitle>Write a template for Meta approval</DialogTitle></DialogHeader>
        <div className="grid md:grid-cols-[1fr_280px] gap-5">
          <div className="space-y-3">
            <input value={f.name} onChange={e => setF({ ...f, name: e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_") })} placeholder="template_name e.g. invoice_ready" data-testid="wa-submit-name" className={inp + " font-mono"}/>
            <div className="grid grid-cols-2 gap-2">
              <select value={f.language} onChange={e => setF({ ...f, language: e.target.value })} data-testid="wa-submit-language" className={inp}>
                <option value="en">English</option><option value="en_US">English (US)</option><option value="ml">Malayalam</option><option value="hi">Hindi</option><option value="ta">Tamil</option></select>
              <select value={f.category} onChange={e => setF({ ...f, category: e.target.value })} data-testid="wa-submit-category" className={inp}>
                <option value="utility">Utility — invoices, pickups, reminders</option><option value="marketing">Marketing — offers, announcements</option></select>
            </div>
            <input value={f.header_text} maxLength={60} onChange={e => setF({ ...f, header_text: e.target.value })} placeholder="Heading (optional)" data-testid="wa-submit-header" className={inp}/>
            <div>
              <textarea value={f.body} onChange={e => setF({ ...f, body: e.target.value })} rows={5} maxLength={1024} data-testid="wa-submit-body" className={inp}
                placeholder="Hi {{1}}, your Rescigo bill {{2}} for ₹{{3}} is ready. View and pay: {{4}}"/>
              <button onClick={insertBlank} data-testid="wa-submit-insert-blank" className="text-xs text-[#0B2B66] inline-flex items-center gap-1"><Plus size={12}/>Insert blank {`{{${n + 1}}}`}</button>
            </div>
            {n > 0 && <div className="space-y-1.5 bg-[#F7F6F2] rounded-md p-3">
              <div className="text-xs text-[#5C5A55]">Sample value for each blank (Meta reviews with these)</div>
              {Array.from({ length: n }).map((_, i) => <input key={i} value={ex[i] || ""} onChange={e => { const a = [...ex]; a[i] = e.target.value; setEx(a); }}
                placeholder={`{{${i + 1}}} e.g. ${["Anitha", "RSG-INV-2026-000123", "1,180", "https://rescigo.in/ebill/…"][i] || "sample"}`} data-testid={`wa-submit-example-${i + 1}`} className={inp}/>)}
            </div>}
            <input value={f.footer} maxLength={60} onChange={e => setF({ ...f, footer: e.target.value })} placeholder="Footer (optional) e.g. Rescigo Health" data-testid="wa-submit-footer" className={inp}/>
            <Buttons rows={btns} setRows={setBtns}/>
            <p className="text-[11px] text-[#8A8780]">Files (invoice PDF, reports) travel as a link blank — e.g. put the document link in {"{{4}}"}.</p>
          </div>
          <PhonePreview text={preview} testid="wa-submit-preview"/>
        </div>
        <button disabled={!ok || busy} onClick={submit} data-testid="wa-submit-send" className="w-full py-2.5 rounded-md bg-[#0B2B66] text-white text-sm disabled:opacity-50 hover:bg-[#08214F] transition-colors">{busy ? "Submitting…" : "Submit to Meta for approval"}</button>
      </DialogContent>
    </Dialog>
  );
};
