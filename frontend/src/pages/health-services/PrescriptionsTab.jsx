/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { MagnifyingGlass, ArrowClockwise, X, FilePdf, Prescription } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { RX_STATUS, RxStatus } from "../../components/RxStatus";

const STATUSES = Object.keys(RX_STATUS);

function Toggle({ on, onChange, label, note, testid, disabled }) {
  return (
    <label className={`flex items-start gap-3 ${disabled ? "opacity-50" : "cursor-pointer"}`} data-testid={testid}>
      <button type="button" disabled={disabled} onClick={() => onChange(!on)} data-testid={`${testid}-switch`}
              className={`relative mt-0.5 w-11 h-6 rounded-full shrink-0 transition-colors ${on ? "bg-[#DC2626]" : "bg-[#D6D3CC]"}`}>
        <span className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${on ? "translate-x-5" : ""}`}/>
      </button>
      <span><span className="block text-sm font-medium text-[#1A1A1A]">{label}</span><span className="block text-xs text-[#5C5A55]">{note}</span></span>
    </label>
  );
}

function RxSettings() {
  const { user } = useAuth();
  const canEdit = ["superadmin", "admin"].includes(user?.role);
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/crm/prescriptions/settings").then((r) => setS(r.data)).catch(() => setS({ enabled: true, required_for_rx_items: false })); }, []);
  const save = async (next) => {
    const prev = s; setS(next);
    try { await api.put("/crm/prescriptions/settings", next); toast.success("Prescription settings saved"); }
    catch (e) { setS(prev); toast.error(formatApiError(e)); }
  };
  if (!s) return null;
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-lg p-4 space-y-3" data-testid="rx-settings">
      <div className="text-[10px] uppercase tracking-[0.22em] text-[#5C5A55]">Customer app · Pharmacy prescriptions</div>
      <Toggle on={s.enabled} disabled={!canEdit} testid="rx-set-enabled" onChange={(v) => save({ ...s, enabled: v })}
              label="Prescription upload" note="Customers can upload or photograph a prescription in the Pharmacy and at Checkout."/>
      <Toggle on={s.required_for_rx_items} disabled={!canEdit || !s.enabled} testid="rx-set-required" onChange={(v) => save({ ...s, required_for_rx_items: v })}
              label="Required for prescription medicines" note="Checkout is blocked until a prescription is attached when the cart has prescription medicines."/>
      {!canEdit && <div className="text-[11px] text-[#8A8780]">Only admins can change these.</div>}
    </div>
  );
}

function FileView({ rx, idx }) {
  const [url, setUrl] = useState(null);
  const f = rx.files[idx];
  useEffect(() => {
    let u;
    api.get(`/crm/prescriptions/${rx.id}/file/${idx}`, { responseType: "blob" }).then((r) => { u = URL.createObjectURL(r.data); setUrl(u); }).catch(() => {});
    return () => u && URL.revokeObjectURL(u);
  }, [rx.id, idx]);
  if (!url) return <div className="w-full h-40 bg-[#F3F4F6] rounded animate-pulse"/>;
  return f.content_type === "application/pdf"
    ? <a href={url} target="_blank" rel="noreferrer" className="flex items-center gap-2 p-3 border rounded text-sm text-[#DC2626]" data-testid={`rx-admin-file-${idx}`}><FilePdf size={20}/>Open PDF ({f.name})</a>
    : <a href={url} target="_blank" rel="noreferrer" data-testid={`rx-admin-file-${idx}`}><img src={url} alt={f.name} className="w-full max-h-[420px] object-contain rounded border"/></a>;
}

function RxDrawer({ rx, onClose, onSaved }) {
  const [status, setStatus] = useState(rx.status);
  const [note, setNote] = useState(rx.reply_note || "");
  const [quote, setQuote] = useState(rx.quote_amount ?? "");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const r = await api.patch(`/crm/prescriptions/${rx.id}`, { status, reply_note: note, quote_amount: quote === "" ? null : Number(quote) });
      toast.success("Prescription updated"); onSaved(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex justify-end" onClick={onClose} data-testid="rx-drawer">
      <div className="w-full max-w-lg bg-white h-full overflow-y-auto p-5 space-y-4" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start">
          <div className="flex-1">
            <div className="font-mono text-xs text-[#8A8780]">{rx.rx_no}{rx.order_no ? ` · ${rx.order_no}` : ""}</div>
            <div className="font-heading text-xl">{rx.patient_name}{rx.patient_age ? `, ${rx.patient_age}` : ""}</div>
            <div className="text-sm text-[#5C5A55]">Dr. {rx.doctor_name.replace(/^dr\.?\s*/i, "")}</div>
          </div>
          <button type="button" onClick={onClose} className="p-1" data-testid="rx-drawer-close"><X size={18}/></button>
        </div>
        <div className="text-xs text-[#5C5A55] space-y-0.5">
          <div>Customer: <b className="text-[#1A1A1A]">{rx.customer_name}</b> · {rx.customer_phone}</div>
          <div>Type: {rx.mode === "order" ? "Attached to cart order" : "Upload only — pharmacy prepares the order"}{rx.partner_name ? ` · ${rx.partner_name}` : ""}</div>
          {rx.notes && <div>Notes: {rx.notes}</div>}
        </div>
        <div className="space-y-2">{rx.files.map((_, i) => <FileView key={i} rx={rx} idx={i}/>)}</div>
        <div className="space-y-2 border-t pt-3">
          <label className="block text-xs text-[#5C5A55]">Status
            <select value={status} onChange={(e) => setStatus(e.target.value)} className="mt-1 w-full h-10 border rounded px-2 text-sm" data-testid="rx-drawer-status">
              {STATUSES.map((s) => <option key={s} value={s}>{RX_STATUS[s][0]}</option>)}
            </select>
          </label>
          <label className="block text-xs text-[#5C5A55]">Reply to customer
            <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} className="mt-1 w-full border rounded px-2 py-1.5 text-sm" data-testid="rx-drawer-note"
                      placeholder="e.g. All 3 medicines available, delivery today by 6 pm"/>
          </label>
          <label className="block text-xs text-[#5C5A55]">Quoted amount (₹)
            <input type="number" min="0" value={quote} onChange={(e) => setQuote(e.target.value)} className="mt-1 w-full h-10 border rounded px-2 text-sm" data-testid="rx-drawer-quote"/>
          </label>
          <button type="button" onClick={save} disabled={busy} className="w-full h-10 rounded bg-[#DC2626] text-white text-sm font-medium disabled:opacity-50" data-testid="rx-drawer-save">
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
}

/** Health Operations → Prescriptions: settings + every customer prescription. */
export default function PrescriptionsTab() {
  const [data, setData] = useState({ prescriptions: [], counts: {} });
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(null);
  const load = () => api.get("/crm/prescriptions", { params: { status: status || undefined, q: q || undefined } })
    .then((r) => setData(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, [status]);
  return (
    <div className="space-y-4" data-testid="rx-tab">
      <RxSettings/>
      <div className="flex flex-wrap items-center gap-2">
        <form onSubmit={(e) => { e.preventDefault(); load(); }} className="flex items-center gap-2 bg-white border border-[#E5E2D9] rounded px-2 h-9">
          <MagnifyingGlass size={14} className="text-[#8A8780]"/>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Rx no, patient, doctor, phone, order" className="text-sm outline-none w-60" data-testid="rx-search"/>
        </form>
        <button type="button" onClick={() => setStatus("")} className={`h-8 px-3 rounded-full text-xs border ${!status ? "bg-[#1A1A1A] text-white" : "bg-white"}`} data-testid="rx-filter-all">All</button>
        {STATUSES.map((s) => (
          <button key={s} type="button" onClick={() => setStatus(s)} data-testid={`rx-filter-${s}`}
                  className={`h-8 px-3 rounded-full text-xs border ${status === s ? "bg-[#1A1A1A] text-white" : "bg-white"}`}>{RX_STATUS[s][0]} · {data.counts?.[s] || 0}</button>
        ))}
        <button type="button" onClick={load} className="ml-auto h-8 px-3 rounded border bg-white text-xs inline-flex items-center gap-1" data-testid="rx-refresh"><ArrowClockwise size={12}/>Refresh</button>
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-lg overflow-x-auto">
        <table className="w-full text-sm" data-testid="rx-table">
          <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">
            <tr>{["Rx", "Date", "Patient", "Doctor", "Customer", "Type", "Order", "Status"].map((h) => <th key={h} className="text-left px-3 py-2">{h}</th>)}</tr>
          </thead>
          <tbody>
            {data.prescriptions.map((rx) => (
              <tr key={rx.id} onClick={() => setOpen(rx)} className="border-t border-[#F0ECE3] hover:bg-[#FFF8F6] cursor-pointer" data-testid={`rx-row-${rx.id}`}>
                <td className="px-3 py-2 font-mono text-xs">{rx.rx_no}</td>
                <td className="px-3 py-2 text-xs">{new Date(rx.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</td>
                <td className="px-3 py-2">{rx.patient_name}{rx.patient_age ? `, ${rx.patient_age}` : ""}</td>
                <td className="px-3 py-2">{rx.doctor_name}</td>
                <td className="px-3 py-2 text-xs">{rx.customer_name}<div className="text-[#8A8780]">{rx.customer_phone}</div></td>
                <td className="px-3 py-2 text-xs">{rx.mode === "order" ? "With order" : "Upload only"}</td>
                <td className="px-3 py-2 font-mono text-xs">{rx.order_no || "—"}</td>
                <td className="px-3 py-2"><RxStatus s={rx.status}/></td>
              </tr>
            ))}
            {!data.prescriptions.length && (
              <tr><td colSpan={8} className="px-3 py-10 text-center text-[#8A8780]" data-testid="rx-empty"><Prescription size={26} className="mx-auto mb-1"/>No prescriptions yet.</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {open && <RxDrawer rx={open} onClose={() => setOpen(null)} onSaved={(r) => { setOpen(null); load(); void r; }}/>}
    </div>
  );
}
