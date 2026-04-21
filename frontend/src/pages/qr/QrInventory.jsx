import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { QrCode, Plus, CheckCircle, Package, WarningCircle, X } from "@phosphor-icons/react";

const STATUS_COLORS = {
  generated: "bg-[#E5E2D9] text-[#5C5A55]",
  assigned: "bg-[#F9E4B7] text-[#7A5A11]",
  collected: "bg-[#F9E4B7] text-[#7A5A11]",
  received: "bg-[#D4E0D1] text-[#1A3317]",
  processed: "bg-[#2D5A27] text-white",
};

export default function QrInventory() {
  const [tab, setTab] = useState("batches");
  return (
    <AppShell title="QR Bag & Inventory" subtitle="Module 9">
      <div className="flex gap-1 mb-6 border-b border-[#E5E2D9]">
        {["batches", "codes", "assign"].map(t => (
          <button key={t} onClick={() => setTab(t)} data-testid={`qr-tab-${t}`}
                  className={`px-5 py-2.5 text-sm capitalize border-b-2 transition-colors ${tab === t ? "border-[#2D5A27] text-[#1A1A1A] font-medium" : "border-transparent text-[#5C5A55]"}`}>
            {t}
          </button>
        ))}
      </div>
      {tab === "batches" && <BatchesTab/>}
      {tab === "codes" && <CodesTab/>}
      {tab === "assign" && <AssignTab/>}
    </AppShell>
  );
}

function BatchesTab() {
  const [inv, setInv] = useState(null);
  const [batches, setBatches] = useState([]);
  const [open, setOpen] = useState(false);
  const [wasteTypes, setWasteTypes] = useState([]);
  const [form, setForm] = useState({ count: 100, batch_label: "", waste_type_id: "" });

  const load = async () => {
    const [i, b, w] = await Promise.all([
      api.get("/qr/inventory"), api.get("/qr/batches"), api.get("/waste-types"),
    ]);
    setInv(i.data); setBatches(b.data); setWasteTypes(w.data);
  };
  useEffect(() => { load(); }, []);

  const gen = async (e) => {
    e.preventDefault();
    try {
      const r = await api.post("/qr/generate", {
        count: Number(form.count),
        batch_label: form.batch_label || null,
        waste_type_id: form.waste_type_id || null,
      });
      toast.success(`Batch ${r.data.batch_label} · ${r.data.count} QRs (${r.data.first_code}…${r.data.last_code})`);
      setOpen(false); load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-6 gap-4" data-testid="qr-inventory">
        {inv && Object.entries(inv.by_status).map(([k, v]) => (
          <div key={k} className="stat-card">
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780]">{k}</div>
            <div className="font-heading text-3xl mt-3">{v}</div>
          </div>
        ))}
        {inv && (
          <div className="stat-card border-[#C25D38]/40">
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#C25D38] flex items-center gap-1"><WarningCircle size={12} weight="fill"/>Missing</div>
            <div className="font-heading text-3xl mt-3 text-[#C25D38]">{inv.estimated_missing}</div>
          </div>
        )}
      </div>

      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center justify-between">
          <div className="flex items-center gap-2"><QrCode size={18} color="#2D5A27" weight="fill"/><div className="font-heading">Batches</div></div>
          <button data-testid="btn-generate-qr" onClick={() => setOpen(true)}
                  className="h-9 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
            <Plus size={14} weight="bold"/>Generate batch
          </button>
        </div>
        <table className="w-full text-sm" data-testid="qr-batches">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-6 py-3">Batch</th>
              <th className="px-6 py-3">Total</th>
              <th className="px-6 py-3">By status</th>
            </tr>
          </thead>
          <tbody>
            {batches.length === 0 && <tr><td colSpan={3} className="px-6 py-10 text-center text-[#8A8780]">No batches yet.</td></tr>}
            {batches.map(b => (
              <tr key={b.batch_id}>
                <td className="px-6 py-3 font-mono">{b.batch_label}</td>
                <td className="px-6 py-3 font-medium">{b.total}</td>
                <td className="px-6 py-3 flex flex-wrap gap-2">
                  {Object.entries(b.by_status).map(([s, c]) => (
                    <span key={s} className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${STATUS_COLORS[s] || "bg-[#E5E2D9]"}`}>{s}: {c}</span>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={() => setOpen(false)}>
          <div className="bg-white rounded-md w-full max-w-md p-6" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <div className="font-heading text-lg">Generate QR batch</div>
              <button onClick={() => setOpen(false)} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16}/></button>
            </div>
            <form onSubmit={gen} className="space-y-4" data-testid="qr-gen-form">
              <div>
                <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Count</label>
                <input type="number" min="1" max="5000" data-testid="qr-count" required value={form.count}
                       onChange={e=>setForm(f=>({...f,count:e.target.value}))}
                       className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
              </div>
              <div>
                <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Batch label (optional)</label>
                <input value={form.batch_label} onChange={e=>setForm(f=>({...f,batch_label:e.target.value}))}
                       className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
              </div>
              <div>
                <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Waste type (optional)</label>
                <select value={form.waste_type_id} onChange={e=>setForm(f=>({...f,waste_type_id:e.target.value}))}
                        className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
                  <option value="">— any —</option>
                  {wasteTypes.map(w => <option key={w.id} value={w.id}>{w.waste_name}</option>)}
                </select>
              </div>
              <button data-testid="qr-gen-submit" type="submit" className="w-full h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
                <Plus size={14} weight="bold"/>Generate
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

function CodesTab() {
  const [rows, setRows] = useState([]);
  const [status, setStatus] = useState("");

  const load = async () => {
    const q = new URLSearchParams();
    if (status) q.set("status", status);
    q.set("limit", 200);
    const r = await api.get(`/qr?${q}`); setRows(r.data);
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [status]);

  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md">
      <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-3">
        <div className="font-heading">QR codes</div>
        <select value={status} onChange={e=>setStatus(e.target.value)} data-testid="qr-status-filter"
                className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs bg-white">
          <option value="">All statuses</option>
          {Object.keys(STATUS_COLORS).map(s=><option key={s} value={s}>{s}</option>)}
        </select>
      </div>
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
            <th className="px-6 py-3">Code</th>
            <th className="px-6 py-3">Batch</th>
            <th className="px-6 py-3">Status</th>
            <th className="px-6 py-3">Customer</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={4} className="px-6 py-10 text-center text-[#8A8780]">No codes.</td></tr>}
          {rows.map((r,i) => (
            <tr key={r.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
              <td className="px-6 py-3 font-mono">{r.qr_code}</td>
              <td className="px-6 py-3 font-mono text-xs text-[#8A8780]">{r.batch_label}</td>
              <td className="px-6 py-3"><span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${STATUS_COLORS[r.status]}`}>{r.status}</span></td>
              <td className="px-6 py-3 text-xs text-[#5C5A55]">{r.customer_id || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AssignTab() {
  const [qrs, setQrs] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [qrId, setQrId] = useState("");
  const [custId, setCustId] = useState("");

  const load = async () => {
    const [q, c] = await Promise.all([
      api.get("/qr?status=generated&limit=200"), api.get("/customers?status=approved"),
    ]);
    setQrs(q.data); setCustomers(c.data);
  };
  useEffect(() => { load(); }, []);

  const assign = async (e) => {
    e.preventDefault();
    try {
      await api.post("/qr/assign", { qr_id: qrId, customer_id: custId });
      toast.success("Assigned");
      setQrId(""); setCustId(""); load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <div className="max-w-xl bg-white border border-[#E5E2D9] rounded-md p-6">
      <div className="flex items-center gap-2 mb-4"><Package size={18} color="#2D5A27" weight="fill"/><div className="font-heading text-lg">Assign QR to customer</div></div>
      <form onSubmit={assign} className="space-y-4" data-testid="qr-assign-form">
        <div>
          <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Available QR ({qrs.length})</label>
          <select data-testid="qr-assign-qr" required value={qrId} onChange={e=>setQrId(e.target.value)}
                  className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
            <option value="">Select QR code</option>
            {qrs.map(q => <option key={q.id} value={q.id}>{q.qr_code}</option>)}
          </select>
        </div>
        <div>
          <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">Customer</label>
          <select data-testid="qr-assign-cust" required value={custId} onChange={e=>setCustId(e.target.value)}
                  className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
            <option value="">Select customer</option>
            {customers.map(c => <option key={c.id} value={c.id}>{c.name} · {c.phone}</option>)}
          </select>
        </div>
        <button type="submit" data-testid="qr-assign-submit" className="w-full h-10 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
          <CheckCircle size={14} weight="bold"/>Assign QR
        </button>
      </form>
    </div>
  );
}
