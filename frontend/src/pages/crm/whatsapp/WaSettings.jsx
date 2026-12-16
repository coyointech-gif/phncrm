import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Copy, ArrowsClockwise, Trash, PencilSimple, CheckCircle, WarningCircle } from "@phosphor-icons/react";
import AppShell from "../../../components/layout/AppShell";
import { api, formatApiError } from "../../../lib/api";
import WaTabs, { fmtDate, usable, Pill } from "./WaTabs";
import { SubmitTemplateDialog } from "../../../components/whatsapp/SubmitTemplateDialog";
import { Switch } from "../../../components/ui/switch";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../../components/ui/dialog";

const inp = "w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm";
const Status = ({ ok, label, testid }) => (
  <div className="flex items-center gap-2 text-sm" data-testid={testid}>{ok ? <CheckCircle size={16} className="text-[#2D5A27]" weight="fill"/> : <WarningCircle size={16} className="text-[#C8102E]"/>}{label}</div>
);
const copy = (t) => { navigator.clipboard?.writeText(t); toast.success("Copied"); };

const Connection = ({ s, setS }) => {
  const [form, setForm] = useState({ mode: s.mode, sender: s.sender, cloud_base: s.cloud_base });
  const [test, setTest] = useState({ phone: "", template_id: "" });
  const [tpls, setTpls] = useState([]);
  const [num, setNum] = useState(null);
  useEffect(() => { api.get("/crm/whatsapp/templates").then(r => setTpls((r.data || []).filter(usable))).catch(() => {}); }, []);
  const check = async () => { try { const r = await api.get("/crm/whatsapp/settings/check"); setNum(r.data); } catch (e) { setNum({ ok: false, message: formatApiError(e) }); } };
  const save = async () => { try { const r = await api.put("/crm/whatsapp/settings", form); setS({ ...s, ...r.data }); toast.success("Saved"); } catch (e) { toast.error(formatApiError(e)); } };
  const rotate = async () => { if (!window.confirm("Create a new webhook address? The old one stops working.")) return; const r = await api.post("/crm/whatsapp/settings/rotate-webhook"); setS({ ...s, ...r.data }); };
  const runTest = async () => { try { const r = await api.post("/crm/whatsapp/settings/test", test); r.data.ok ? toast.success(r.data.message) : toast.error(r.data.message); setS({ ...s, last_test: r.data }); } catch (e) { toast.error(formatApiError(e)); } };
  return (
    <div className="grid lg:grid-cols-2 gap-4">
      <div className="bg-white border border-[#E5E2D9] rounded-lg p-5 space-y-3" data-testid="wa-settings-connection">
        <div className="font-heading text-lg">2Factor connection</div>
        <Status ok={s.key_set} label={s.key_set ? "API key saved securely" : "API key not added yet"} testid="wa-key-status"/>
        <Status ok={s.waba_set} label={s.waba_set ? `WABA ID saved ${s.waba_hint}` : "WABA ID not added yet"} testid="wa-waba-status"/>
        <Status ok={s.phone_id_set} label={s.phone_id_set ? `Phone Number ID saved ${s.phone_id_hint}` : "Phone Number ID not added yet"} testid="wa-phoneid-status"/>
        <p className="text-xs text-[#5C5A55]">Keys are entered through the secure key card in the builder chat — never in this page.</p>
        <label className="block text-xs text-[#5C5A55]">Connection type
          <select value={form.mode} onChange={e => setForm({ ...form, mode: e.target.value })} data-testid="wa-mode-select" className={inp + " mt-1"}>
            <option value="cloud">2Factor WhatsApp API — two-way chat, files (recommended)</option><option value="2factor">2Factor legacy template path</option></select></label>
        {form.mode === "2factor"
          ? <label className="block text-xs text-[#5C5A55]">WhatsApp sender number<input value={form.sender} onChange={e => setForm({ ...form, sender: e.target.value })} placeholder="91XXXXXXXXXX" data-testid="wa-sender-input" className={inp + " mt-1"}/></label>
          : <label className="block text-xs text-[#5C5A55]">API base address (default https://api.2factor.in)<input value={form.cloud_base} onChange={e => setForm({ ...form, cloud_base: e.target.value })} data-testid="wa-cloud-base-input" className={inp + " mt-1"}/></label>}
        <div className="flex flex-wrap gap-2">
          <button onClick={save} data-testid="wa-settings-save" className="px-4 py-2 rounded-md bg-[#0B2B66] text-white text-sm">Save connection</button>
          <button onClick={check} data-testid="wa-check-number" className="px-4 py-2 rounded-md border border-[#0B2B66] text-[#0B2B66] text-sm">Check number</button>
        </div>
        {num && <div className={`text-xs rounded-md px-3 py-2 ${num.ok ? "bg-[#DCEFD6] text-[#2D5A27]" : "bg-[#FBE3E3] text-[#A1121F]"}`} data-testid="wa-number-result">
          {num.ok ? `Connected · ${num.verified_name} · ${num.number} · quality ${num.quality} · ${num.status}` : num.message}</div>}
        <div className="flex items-center justify-between border-t border-[#F0EEE6] pt-3 text-sm">
          <span>Rigo suggested replies in the inbox</span>
          <Switch checked={s.ai_suggest !== false} data-testid="wa-ai-suggest-switch"
            onCheckedChange={async (v) => { try { await api.put("/crm/whatsapp/settings/ai-suggest", { on: v }); setS({ ...s, ai_suggest: v }); toast.success(v ? "Suggestions on" : "Suggestions off"); } catch (e) { toast.error(formatApiError(e)); } }}/>
        </div>
        <div className="border-t border-[#F0EEE6] pt-3 space-y-2">
          <div className="text-sm font-medium">Connection test</div>
          <div className="flex gap-2">
            <select value={test.template_id} onChange={e => setTest({ ...test, template_id: e.target.value })} data-testid="wa-test-template" className={inp}><option value="">Template…</option>{tpls.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select>
            <input value={test.phone} onChange={e => setTest({ ...test, phone: e.target.value })} placeholder="Phone" data-testid="wa-test-phone" className={inp}/>
          </div>
          <button disabled={!test.template_id || test.phone.replace(/\D/g, "").length < 10} onClick={runTest} data-testid="wa-test-send" className="px-4 py-2 rounded-md border border-[#0B2B66] text-[#0B2B66] text-sm disabled:opacity-40">Send test message</button>
          {s.last_test && <div className={`text-xs ${s.last_test.ok ? "text-[#2D5A27]" : "text-[#A1121F]"}`} data-testid="wa-last-test">{s.last_test.message} · {fmtDate(s.last_test.at)}</div>}
        </div>
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-lg p-5 space-y-3" data-testid="wa-settings-webhook">
        <div className="font-heading text-lg">Incoming messages (webhook)</div>
        <p className="text-xs text-[#5C5A55]">Give this address to 2Factor so customer replies and delivery ticks reach the inbox. Use the verify token if they ask for one.</p>
        <div className="flex gap-2"><input readOnly value={s.webhook_url} data-testid="wa-webhook-url" className={inp + " font-mono text-xs bg-[#F7F6F2]"}/><button onClick={() => copy(s.webhook_url)} data-testid="wa-copy-webhook" className="px-3 rounded-md border border-[#E5E2D9]"><Copy size={14}/></button></div>
        <div className="flex gap-2"><input readOnly value={s.verify_token} data-testid="wa-verify-token" className={inp + " font-mono text-xs bg-[#F7F6F2]"}/><button onClick={() => copy(s.verify_token)} data-testid="wa-copy-token" className="px-3 rounded-md border border-[#E5E2D9]"><Copy size={14}/></button></div>
        <button onClick={rotate} data-testid="wa-rotate-webhook" className="inline-flex items-center gap-1 text-xs text-[#0B2B66] underline"><ArrowsClockwise size={12}/>Create a new address</button>
        <Status ok={s.two_way_live} label={s.two_way_live ? `Two-way chat live since ${fmtDate(s.first_inbound_at)}` : "Waiting for the first real incoming message"} testid="wa-two-way-status"/>
        <div className="text-xs text-[#8A8780]">Last webhook: {fmtDate(s.last_webhook_at)}</div>
        {(s.recent_webhooks || []).length > 0 && <details className="text-xs"><summary className="cursor-pointer text-[#0B2B66]">Recent webhook data ({s.recent_webhooks.length})</summary>
          <div className="max-h-48 overflow-y-auto mt-2 space-y-1.5">{s.recent_webhooks.map((w, i) => <pre key={i} className="bg-[#F7F6F2] p-2 rounded whitespace-pre-wrap break-all text-[10px]">{fmtDate(w.at)} · {w.body}</pre>)}</div></details>}
      </div>
    </div>
  );
};

const EMPTY = { name: "", language: "en", category: "utility", header_type: "none", body: "" };
const TemplateForm = ({ initial, onClose, onSaved }) => {
  const [f, setF] = useState(initial || EMPTY);
  const save = async () => {
    try { initial?.id ? await api.put(`/crm/whatsapp/templates/${initial.id}`, f) : await api.post("/crm/whatsapp/templates", f); toast.success("Template saved"); onSaved(); onClose(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <Dialog open onOpenChange={v => !v && onClose()}>
      <DialogContent className="max-w-lg" data-testid="wa-template-form">
        <DialogHeader><DialogTitle>{initial?.id ? "Edit template" : "Add an approved template"}</DialogTitle></DialogHeader>
        <p className="text-xs text-[#5C5A55]">Copy the name, language and text exactly as Meta approved them in 2Factor. Blanks are written {"{{1}}"}, {"{{2}}"}…</p>
        <input value={f.name} onChange={e => setF({ ...f, name: e.target.value })} placeholder="template_name" data-testid="wa-tpl-name" className={inp + " font-mono"}/>
        {f.name && !/^[a-z0-9_]+$/.test(f.name) && <p className="text-[11px] text-[#A1121F]" data-testid="wa-tpl-name-hint">Use only lowercase letters, numbers and underscores — exactly as approved.</p>}
        <div className="grid grid-cols-3 gap-2">
          <input value={f.language} onChange={e => setF({ ...f, language: e.target.value })} placeholder="en" data-testid="wa-tpl-language" className={inp}/>
          <select value={f.category} onChange={e => setF({ ...f, category: e.target.value })} data-testid="wa-tpl-category" className={inp}><option value="utility">Utility</option><option value="marketing">Marketing</option><option value="authentication">Authentication</option></select>
          <select value={f.header_type} onChange={e => setF({ ...f, header_type: e.target.value })} data-testid="wa-tpl-header" className={inp}><option value="none">No file</option><option value="document">PDF header</option><option value="image">Image header</option></select>
        </div>
        <textarea value={f.body} onChange={e => setF({ ...f, body: e.target.value })} rows={5} placeholder="Hi {{1}}, your Rescigo bill {{2}} for ₹{{3}} is ready. Pay: {{4}}" data-testid="wa-tpl-body" className={inp}/>
        <button disabled={!/^[a-z0-9_]+$/.test(f.name) || !f.body.trim()} onClick={save} data-testid="wa-tpl-save" className="w-full py-2.5 rounded-md bg-[#0B2B66] text-white text-sm disabled:opacity-50">Save template</button>
      </DialogContent>
    </Dialog>
  );
};

const Templates = () => {
  const [rows, setRows] = useState([]);
  const [edit, setEdit] = useState(null);
  const [submit, setSubmit] = useState(false);
  const load = () => api.get("/crm/whatsapp/templates").then(r => setRows(r.data || [])).catch(() => {});
  useEffect(() => { load(); }, []);
  const sync = async () => {
    try { const r = await api.post("/crm/whatsapp/templates/sync"); toast.success(r.data.total_approved ? `${r.data.total_approved} approved template(s) synced` : "No approved templates found in your WhatsApp account yet"); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const del = async (t) => { if (!window.confirm(`Remove template ${t.name}?`)) return; await api.delete(`/crm/whatsapp/templates/${t.id}`); load(); };
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-lg mt-4" data-testid="wa-templates">
      <div className="flex items-center justify-between p-4 border-b border-[#E5E2D9]">
        <div className="font-heading text-lg">Templates</div>
        <div className="flex gap-2">
          <button onClick={() => setSubmit(true)} data-testid="wa-submit-template-btn" className="px-3 py-1.5 rounded-full bg-[#2D5A27] text-white text-xs">Write & submit for approval</button>
          <button onClick={sync} data-testid="wa-sync-templates-btn" className="px-3 py-1.5 rounded-full border border-[#0B2B66] text-[#0B2B66] text-xs">Sync approved from WhatsApp</button>
          <button onClick={() => setEdit({})} data-testid="wa-add-template-btn" className="px-3 py-1.5 rounded-full bg-[#0B2B66] text-white text-xs">Add manually</button>
        </div>
      </div>
      <div className="overflow-x-auto"><table className="w-full text-sm">
        <thead className="bg-[#F7F6F2] text-[11px] uppercase tracking-wider text-[#8A8780]"><tr><th className="text-left p-3">Name</th><th className="text-left p-3">Language</th><th className="text-left p-3">Category</th><th className="text-left p-3">Status</th><th className="text-left p-3">Blanks</th><th className="text-left p-3">Text</th><th className="p-3"/></tr></thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={7} className="p-6 text-center text-[#8A8780]">No templates yet.</td></tr>}
          {rows.map(t => <tr key={t.id} className="border-t border-[#F0EEE6]" data-testid={`wa-tpl-row-${t.id}`}>
            <td className="p-3 font-mono text-xs">{t.name}</td><td className="p-3 text-xs">{t.language}</td><td className="p-3 text-xs capitalize">{t.category}</td>
            <td className="p-3"><Pill status={(t.status || "approved").toLowerCase()} testid={`wa-tpl-status-${t.id}`}/>{t.rejected_reason && t.rejected_reason !== "NONE" && <div className="text-[10px] text-[#A1121F]">{t.rejected_reason}</div>}</td>
            <td className="p-3 text-xs">{t.var_count}{t.header_type !== "none" ? ` + ${t.header_type}` : ""}{t.extras?.length ? ` + ${t.extras.length} button/header` : ""}{t.unsupported_button ? ` · ${t.unsupported_button.toLowerCase()} button not supported` : ""}</td>
            <td className="p-3 text-xs text-[#5C5A55] max-w-sm truncate">{t.body}</td>
            <td className="p-3 text-right whitespace-nowrap">
              <button onClick={() => setEdit(t)} data-testid={`wa-tpl-edit-${t.id}`} className="p-1.5 text-[#0B2B66]"><PencilSimple size={14}/></button>
              <button onClick={() => del(t)} data-testid={`wa-tpl-del-${t.id}`} className="p-1.5 text-[#C8102E]"><Trash size={14}/></button></td>
          </tr>)}
        </tbody></table></div>
      {submit && <SubmitTemplateDialog onClose={() => setSubmit(false)} onDone={load}/>}
      {edit && <TemplateForm initial={edit.id ? edit : null} onClose={() => setEdit(null)} onSaved={load}/>}
    </div>
  );
};

export default function WaSettings() {
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/crm/whatsapp/settings").then(r => setS(r.data)).catch(e => toast.error(formatApiError(e))); }, []);
  return (
    <AppShell title="WhatsApp CRM" subtitle="Connect your 2Factor WhatsApp number">
      <WaTabs/>
      {!s ? <div className="text-sm text-[#8A8780]">Loading…</div> : <><Connection s={s} setS={setS}/><Templates/></>}
    </AppShell>
  );
}
