import React, { useEffect, useState, useMemo } from "react";
import { useNavigate, useParams } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { ArrowLeft, MagnifyingGlass } from "@phosphor-icons/react";

const CATEGORIES = [
  "bulk_pickup", "biomedical", "organic", "recyclable",
  "hazardous", "e_waste", "construction", "other",
];
const PRIORITIES = ["LOW", "NORMAL", "HIGH", "URGENT"];

export default function ServiceRequestForm() {
  const { id } = useParams();
  const isEdit = Boolean(id);
  const nav = useNavigate();

  const [customers, setCustomers] = useState([]);
  const [custSearch, setCustSearch] = useState("");
  const [packages, setPackages] = useState([]);
  const [form, setForm] = useState({
    customer_id: "", service_category: "bulk_pickup", preferred_date: "",
    preferred_slot: "", address: "", priority: "NORMAL", package_id: "",
    description: "", estimated_weight_kg: "",
  });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const [c, p] = await Promise.all([
          api.get("/customers?limit=1000"),
          api.get("/packages"),
        ]);
        setCustomers(c.data);
        setPackages(p.data);
      } catch (e) { toast.error(formatApiError(e)); }
    })();
    if (isEdit) {
      api.get(`/service-requests/${id}`).then(r => {
        const d = r.data;
        setForm({
          customer_id: d.customer_id, service_category: d.service_category,
          preferred_date: d.preferred_date, preferred_slot: d.preferred_slot || "",
          address: d.address, priority: d.priority, package_id: d.package_id,
          description: d.description || "",
          estimated_weight_kg: d.estimated_weight_kg || "",
        });
      }).catch(e => toast.error(formatApiError(e)));
    }
  }, [isEdit, id]);

  const filteredCustomers = useMemo(() => {
    const q = custSearch.toLowerCase();
    if (!q) return customers.slice(0, 50);
    return customers.filter(c =>
      (c.name || "").toLowerCase().includes(q) ||
      (c.customer_code || "").toLowerCase().includes(q) ||
      (c.phone || "").includes(q)
    ).slice(0, 50);
  }, [custSearch, customers]);

  const selectedCustomer = customers.find(c => c.id === form.customer_id);

  const submit = async (e) => {
    e.preventDefault();
    if (!form.customer_id) { toast.error("Select a customer"); return; }
    if (!form.package_id) { toast.error("Select a package"); return; }
    if (!form.preferred_date) { toast.error("Select preferred date"); return; }
    if (!form.address.trim()) { toast.error("Address required"); return; }
    setBusy(true);
    try {
      const payload = {
        ...form,
        preferred_slot: form.preferred_slot || null,
        description: form.description || null,
        estimated_weight_kg: form.estimated_weight_kg ? Number(form.estimated_weight_kg) : null,
        photos: [],
      };
      if (isEdit) await api.put(`/service-requests/${id}`, payload);
      else await api.post("/service-requests", payload);
      toast.success(isEdit ? "Updated" : "Request created");
      nav("/operations/service-requests");
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };

  return (
    <AppShell title={isEdit ? "Edit Service Request" : "New Service Request"}
      subtitle="Operations"
      actions={
        <button onClick={() => nav("/operations/service-requests")} className="h-10 px-3 inline-flex items-center gap-2 border border-[#E5E2D9] rounded-md text-sm">
          <ArrowLeft size={14}/>Back
        </button>
      }>
      <form onSubmit={submit} className="max-w-3xl bg-white border border-[#E5E2D9] rounded-md p-6 grid grid-cols-2 gap-5" data-testid="sr-form">
        <div className="col-span-2">
          <L>Customer *</L>
          <div className="relative">
            <MagnifyingGlass size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]"/>
            <input data-testid="sr-cust-search" disabled={isEdit}
                   placeholder="Search by name / code / phone"
                   value={custSearch} onChange={e => setCustSearch(e.target.value)}
                   className="w-full h-10 pl-8 pr-3 border border-[#E5E2D9] rounded-md text-sm disabled:bg-[#F7F6F2]"/>
          </div>
          {!form.customer_id && custSearch && (
            <div className="mt-1 max-h-48 overflow-y-auto border border-[#E5E2D9] rounded-md bg-white">
              {filteredCustomers.length === 0 && <div className="px-3 py-2 text-xs text-[#8A8780]">No matches</div>}
              {filteredCustomers.map(c => (
                <button key={c.id} type="button" data-testid={`cust-opt-${c.id}`}
                        onClick={() => { setForm(f => ({...f, customer_id: c.id, address: c.address || "" })); setCustSearch(""); }}
                        className="w-full text-left px-3 py-2 text-xs hover:bg-[#F7F6F2] border-b border-[#F7F6F2]">
                  <div className="font-medium">{c.name} <span className="font-mono text-[#8A8780]">{c.customer_code}</span></div>
                  <div className="text-[10px] text-[#8A8780]">{c.phone}</div>
                </button>
              ))}
            </div>
          )}
          {selectedCustomer && (
            <div className="mt-1 px-3 py-2 bg-[#D4E0D1]/40 border border-[#D4E0D1] rounded text-xs flex items-center justify-between">
              <span><strong>{selectedCustomer.name}</strong> · {selectedCustomer.customer_code} · {selectedCustomer.phone}</span>
              {!isEdit && <button type="button" onClick={() => setForm(f => ({...f, customer_id: ""}))} className="text-[#C25D38]">change</button>}
            </div>
          )}
        </div>

        <div>
          <L>Service Category *</L>
          <select value={form.service_category} onChange={e => setForm(f=>({...f, service_category: e.target.value}))}
                  data-testid="sr-category" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
            {CATEGORIES.map(c => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
          </select>
        </div>

        <div>
          <L>Package *</L>
          <select value={form.package_id} onChange={e => setForm(f=>({...f, package_id: e.target.value}))}
                  data-testid="sr-package" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
            <option value="">— select —</option>
            {packages.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </div>

        <div>
          <L>Preferred Date *</L>
          <input type="date" value={form.preferred_date} onChange={e => setForm(f=>({...f, preferred_date: e.target.value}))}
                 data-testid="sr-date" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>

        <div>
          <L>Preferred Slot (optional)</L>
          <input placeholder="09:00-12:00" value={form.preferred_slot} onChange={e => setForm(f=>({...f, preferred_slot: e.target.value}))}
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>

        <div>
          <L>Priority *</L>
          <select value={form.priority} onChange={e => setForm(f=>({...f, priority: e.target.value}))}
                  data-testid="sr-priority" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
            {PRIORITIES.map(p => <option key={p} value={p}>{p}</option>)}
          </select>
        </div>

        <div>
          <L>Estimated Weight (kg)</L>
          <input type="number" step="0.1" value={form.estimated_weight_kg}
                 onChange={e => setForm(f=>({...f, estimated_weight_kg: e.target.value}))}
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>

        <div className="col-span-2">
          <L>Pickup Address *</L>
          <textarea value={form.address} onChange={e => setForm(f=>({...f, address: e.target.value}))} rows={2}
                    data-testid="sr-address" className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>
        <div className="col-span-2">
          <L>Description / Notes</L>
          <textarea value={form.description} onChange={e => setForm(f=>({...f, description: e.target.value}))} rows={2}
                    className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>
        <button type="submit" disabled={busy} data-testid="sr-save"
                className="col-span-2 h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium">
          {busy ? "Saving…" : isEdit ? "Update request" : "Create request"}
        </button>
      </form>
    </AppShell>
  );
}

const L = ({ children }) => (
  <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{children}</label>
);
