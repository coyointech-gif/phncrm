import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { PencilSimple, PaperPlaneTilt, Power } from "@phosphor-icons/react";
import AppShell from "../../../components/layout/AppShell";
import { api, formatApiError } from "../../../lib/api";
import WaTabs, { Pill, fmtDate, usable } from "./WaTabs";
import { Switch } from "../../../components/ui/switch";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../../components/ui/dialog";
import { BlankMapper, PhonePreview, slotCount } from "../../../components/whatsapp/BlankMapper";

const EditDialog = ({ ev, meta, cfg, labels, tpls, onClose, onSave }) => {
  const [tid, setTid] = useState(cfg?.template_id || "");
  const [mapping, setMapping] = useState(cfg?.mapping || []);
  const [preview, setPreview] = useState("");
  const [phone, setPhone] = useState("");
  const tpl = tpls.find(t => t.id === tid);
  useEffect(() => {
    if (!tid) { setPreview(""); return; }
    const t = setTimeout(() => api.post("/crm/whatsapp/auto/preview", { event: ev, template_id: tid, mapping }).then(r => setPreview(r.data.text)).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [ev, tid, mapping]);
  const test = async () => {
    try { const r = await api.post("/crm/whatsapp/auto/test", { event: ev, template_id: tid, mapping, phone }); r.data.ok ? toast.success(r.data.message) : toast.error(r.data.message); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <Dialog open onOpenChange={v => !v && onClose()}>
      <DialogContent className="max-w-3xl" data-testid={`wa-auto-edit-${ev}`}>
        <DialogHeader><DialogTitle>{meta.label} · message</DialogTitle></DialogHeader>
        <div className="grid md:grid-cols-[1fr_270px] gap-5">
          <div className="space-y-3">
            <select value={tid} onChange={e => { setTid(e.target.value); setMapping([]); }} data-testid="wa-auto-template" className="w-full border border-[#E5E2D9] rounded-md px-3 py-2 text-sm">
              <option value="">Choose an approved template…</option>{tpls.map(t => <option key={t.id} value={t.id}>{t.name} · {t.language}</option>)}</select>
            {tpl && <><div className="text-xs text-[#5C5A55]">Fill each blank with app data:</div>
              <BlankMapper count={slotCount(tpl)} extras={tpl.extras} body={tpl.var_count || 0} mapping={mapping} setMapping={setMapping} fields={meta.fields} labels={labels} testPrefix="wa-auto-blank"/></>}
            {tpl && <div className="flex gap-2 pt-2 border-t border-[#F0EEE6]">
              <input value={phone} onChange={e => setPhone(e.target.value)} placeholder="Phone for a test" data-testid="wa-auto-test-phone" className="flex-1 border border-[#E5E2D9] rounded-md px-3 py-2 text-sm"/>
              <button disabled={phone.replace(/\D/g, "").length < 10} onClick={test} data-testid="wa-auto-test-btn" className="inline-flex items-center gap-1 px-3 rounded-md border border-[#0B2B66] text-[#0B2B66] text-sm disabled:opacity-40"><PaperPlaneTilt size={13}/>Send test</button>
            </div>}
          </div>
          <PhonePreview text={preview} attachment={tpl && tpl.header_type !== "none" ? "Document" : null} testid="wa-auto-preview"/>
        </div>
        <button disabled={!tid} onClick={() => onSave({ ...cfg, template_id: tid, mapping })} data-testid="wa-auto-save-msg" className="w-full py-2.5 rounded-md bg-[#0B2B66] text-white text-sm disabled:opacity-50">Use this message</button>
      </DialogContent>
    </Dialog>
  );
};

const Log = () => {
  const [rows, setRows] = useState([]);
  const [status, setStatus] = useState("");
  useEffect(() => { api.get("/crm/whatsapp/log", { params: { status: status || undefined } }).then(r => setRows(r.data || [])).catch(() => {}); }, [status]);
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-lg mt-6" data-testid="wa-auto-log">
      <div className="flex items-center justify-between p-4 border-b border-[#E5E2D9]">
        <div className="font-heading text-lg">Message log</div>
        <select value={status} onChange={e => setStatus(e.target.value)} data-testid="wa-log-status" className="border border-[#E5E2D9] rounded-md px-2 py-1.5 text-xs">
          <option value="">All</option><option value="sent">Sent</option><option value="delivered">Delivered</option><option value="read">Read</option><option value="failed">Failed</option><option value="skipped">Skipped</option></select>
      </div>
      <div className="overflow-x-auto max-h-[420px]"><table className="w-full text-sm">
        <thead className="bg-[#F7F6F2] text-[11px] uppercase tracking-wider text-[#8A8780] sticky top-0"><tr><th className="text-left p-3">When</th><th className="text-left p-3">Message</th><th className="text-left p-3">To</th><th className="text-left p-3">Status</th><th className="text-left p-3">Reason</th></tr></thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={5} className="p-6 text-center text-[#8A8780]">No automatic messages yet.</td></tr>}
          {rows.map(r => <tr key={r.id} className="border-t border-[#F0EEE6]" data-testid={`wa-log-row-${r.id}`}>
            <td className="p-3 text-xs">{fmtDate(r.created_at)}</td><td className="p-3 text-xs">{r.event}</td>
            <td className="p-3 text-xs">{r.name || "—"}<div className="text-[#8A8780]">{r.phone ? `+${r.phone}` : ""}</div></td>
            <td className="p-3"><Pill status={r.status}/></td><td className="p-3 text-xs text-[#A1121F]">{r.error || ""}</td></tr>)}
        </tbody></table></div>
    </div>
  );
};

export default function WaAuto() {
  const [data, setData] = useState(null);
  const [tpls, setTpls] = useState([]);
  const [edit, setEdit] = useState(null);
  useEffect(() => {
    api.get("/crm/whatsapp/auto").then(r => setData(r.data)).catch(e => toast.error(formatApiError(e)));
    api.get("/crm/whatsapp/templates").then(r => setTpls((r.data || []).filter(usable))).catch(() => {});
  }, []);
  const save = async (auto) => {
    try { const r = await api.put("/crm/whatsapp/auto", auto); setData(r.data); toast.success("Saved"); return true; }
    catch (e) { toast.error(formatApiError(e)); return false; }
  };
  if (!data) return <AppShell title="WhatsApp CRM"><WaTabs/><div className="text-sm text-[#8A8780]">Loading…</div></AppShell>;
  const a = data.auto;
  const setEv = (k, cfg) => save({ ...a, events: { ...a.events, [k]: cfg } });
  const tplName = (id) => tpls.find(t => t.id === id)?.name;
  return (
    <AppShell title="WhatsApp CRM" subtitle="Automatic WhatsApp messages — nothing goes out while the master switch is off">
      <WaTabs/>
      <div className={`rounded-lg p-5 flex items-center justify-between mb-4 transition-colors ${a.master ? "bg-[#2D5A27] text-white" : "bg-[#F0EEE6]"}`} data-testid="wa-auto-master-card">
        <div className="flex items-center gap-3"><Power size={26}/><div><div className="font-heading text-xl">Auto-WhatsApp</div>
          <div className="text-xs opacity-80">{a.master ? "On — switched-on messages below go out automatically" : "Off — no automatic WhatsApp is sent"}</div></div></div>
        <Switch checked={a.master} onCheckedChange={v => save({ ...a, master: v })} data-testid="wa-auto-master-switch"/>
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-lg divide-y divide-[#F0EEE6]">
        {Object.entries(data.events).map(([k, meta]) => {
          const cfg = a.events[k];
          return (
            <div key={k} className="p-4 flex flex-col md:flex-row md:items-center gap-3" data-testid={`wa-auto-row-${k}`}>
              <div className="flex-1">
                <div className="font-medium">{meta.label}</div>
                <div className="text-xs text-[#5C5A55]">{meta.hint}</div>
                <div className="text-[11px] mt-1 text-[#8A8780]">Template: <span className="text-[#0B2B66]" data-testid={`wa-auto-tpl-${k}`}>{tplName(cfg.template_id) || "not chosen"}</span></div>
                {k === "due" && <div className="flex flex-wrap items-center gap-2 mt-2 text-xs" data-testid="wa-due-rules">
                  Send <input type="number" min={0} max={30} value={a.due.before_days} onChange={e => setData({ ...data, auto: { ...a, due: { ...a.due, before_days: Number(e.target.value) } } })} data-testid="wa-due-before" className="w-14 border border-[#E5E2D9] rounded px-1.5 py-1"/>
                  days before, on the due date, then every <input type="number" min={1} max={60} value={a.due.after_every_days} onChange={e => setData({ ...data, auto: { ...a, due: { ...a.due, after_every_days: Number(e.target.value) } } })} data-testid="wa-due-after" className="w-14 border border-[#E5E2D9] rounded px-1.5 py-1"/>
                  days after, at <input type="number" min={6} max={21} value={a.due.hour} onChange={e => setData({ ...data, auto: { ...a, due: { ...a.due, hour: Number(e.target.value) } } })} data-testid="wa-due-hour" className="w-14 border border-[#E5E2D9] rounded px-1.5 py-1"/>:00 IST
                  <button onClick={() => save(a)} data-testid="wa-due-save" className="px-2.5 py-1 rounded-full bg-[#0B2B66] text-white">Save</button>
                </div>}
              </div>
              <button onClick={() => setEdit(k)} data-testid={`wa-auto-edit-btn-${k}`} className="inline-flex items-center gap-1 text-xs px-3 py-1.5 rounded-full border border-[#E5E2D9] hover:border-[#0B2B66]"><PencilSimple size={12}/>Edit message</button>
              <Switch checked={cfg.on} onCheckedChange={v => setEv(k, { ...cfg, on: v })} data-testid={`wa-auto-switch-${k}`}/>
            </div>
          );
        })}
      </div>
      <Log/>
      {edit && <EditDialog ev={edit} meta={data.events[edit]} cfg={a.events[edit]} labels={data.labels} tpls={tpls} onClose={() => setEdit(null)}
        onSave={async (cfg) => { if (await setEv(edit, cfg)) setEdit(null); }}/>}
    </AppShell>
  );
}
