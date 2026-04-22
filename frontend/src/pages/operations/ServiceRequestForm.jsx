import React, { useEffect, useState, useMemo } from "react";
import { useNavigate, useParams } from "react-router-dom";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { ArrowLeft, MagnifyingGlass, MapPin, Calendar, Warning } from "@phosphor-icons/react";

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
  const [autofill, setAutofill] = useState(null);
  const [form, setForm] = useState({
    customer_id: "", service_category: "bulk_pickup",
    preferred_date: "", preferred_slot: "",
    priority: "NORMAL", package_id: "",
    description: "", estimated_weight_kg: "",
    override_date: false,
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
          priority: d.priority, package_id: d.package_id,
          description: d.description || "",
          estimated_weight_kg: d.estimated_weight_kg || "",
          override_date: d.date_override || false,
        });
      }).catch(e => toast.error(formatApiError(e)));
    }
  }, [isEdit, id]);

  // Fetch autofill when customer selected
  useEffect(() => {
    if (!form.customer_id) { setAutofill(null); return; }
    api.get(`/service-requests-autofill/${form.customer_id}`).then(r => {
      setAutofill(r.data);
      // Auto-populate package + date if blank
      setForm(f => ({
        ...f,
        package_id: f.package_id || r.data.package_id || "",
        preferred_date: f.preferred_date || r.data.next_collection_date || "",
      }));
    }).catch(e => toast.error(formatApiError(e)));
  }, [form.customer_id]);

  const filteredCustomers = useMemo(() => {
    const q = custSearch.toLowerCase();
    if (!q) return customers.slice(0, 50);
    return customers.filter(c =>
      (c.name || "").toLowerCase().includes(q) ||
      (c.customer_code || "").toLowerCase().includes(q) ||
      (c.phone || "").includes(q)
    ).slice(0, 50);
  }, [custSearch, customers]);

  const dateMismatch = autofill?.next_collection_date && form.preferred_date &&
    form.preferred_date !== autofill.next_collection_date;
  const noSchedule = !!autofill && !autofill.next_collection_date;

  const submit = async (e) => {
    e.preventDefault();
    if (!form.customer_id) { toast.error("Select a customer"); return; }
    if (!form.package_id) { toast.error("Select a package"); return; }
    if (!form.preferred_date) { toast.error("Collection date not set"); return; }
    setBusy(true);
    try {
      const payload = {
        customer_id: form.customer_id, service_category: form.service_category,
        preferred_date: form.preferred_date || null,
        preferred_slot: form.preferred_slot || null,
        priority: form.priority, package_id: form.package_id,
        description: form.description || null,
        estimated_weight_kg: form.estimated_weight_kg ? Number(form.estimated_weight_kg) : null,
        photos: [], override_date: !!form.override_date,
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
      subtitle="Operations · auto-filled from customer"
      actions={
        <button onClick={() => nav("/operations/service-requests")} className="h-10 px-3 inline-flex items-center gap-2 border border-[#E5E2D9] rounded-md text-sm">
          <ArrowLeft size={14}/>Back
        </button>
      }>
      <form onSubmit={submit} className="max-w-3xl bg-white border border-[#E5E2D9] rounded-md p-6 grid grid-cols-2 gap-5" data-testid="sr-form">
        <div className="col-span-2">
          <L>Customer *</L>
          {!form.customer_id && (
            <div className="relative">
              <MagnifyingGlass size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]"/>
              <input data-testid="sr-cust-search" placeholder="Search by name / code / phone"
                     value={custSearch} onChange={e => setCustSearch(e.target.value)}
                     className="w-full h-10 pl-8 pr-3 border border-[#E5E2D9] rounded-md text-sm"/>
            </div>
          )}
          {!form.customer_id && custSearch && (
            <div className="mt-1 max-h-48 overflow-y-auto border border-[#E5E2D9] rounded-md bg-white">
              {filteredCustomers.length === 0 && <div className="px-3 py-2 text-xs text-[#8A8780]">No matches</div>}
              {filteredCustomers.map(c => (
                <button key={c.id} type="button" data-testid={`cust-opt-${c.id}`}
                        onClick={() => { setForm(f => ({...f, customer_id: c.id})); setCustSearch(""); }}
                        className="w-full text-left px-3 py-2 text-xs hover:bg-[#F7F6F2] border-b border-[#F7F6F2]">
                  <div className="font-medium">{c.name} <span className="font-mono text-[#8A8780]">{c.customer_code}</span></div>
                  <div className="text-[10px] text-[#8A8780]">{c.phone}</div>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* AUTO-FILL PANEL */}
        {autofill && (
          <div className="col-span-2 bg-[#D4E0D1]/30 border border-[#D4E0D1] rounded-md p-4" data-testid="autofill-panel">
            <div className="flex items-center justify-between mb-2">
              <div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#2D5A27]">Auto-filled from profile</div>
                <div className="font-medium">{autofill.name} · <span className="font-mono text-xs">{autofill.customer_code}</span></div>
              </div>
              {!isEdit && (
                <button type="button" onClick={() => { setForm(f => ({...f, customer_id: ""})); setAutofill(null); }}
                        className="text-[#C25D38] text-xs">change</button>
              )}
            </div>
            <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-xs">
              <InfoRow k="Address" v={autofill.address || "—"}/>
              <InfoRow k="Phone" v={autofill.phone || "—"}/>
              <InfoRow k="Health Zone" v={autofill.zone_name || <span className="text-[#C25D38]">⚠ not mapped</span>}/>
              <InfoRow k="Vehicle access" v={autofill.vehicle_access === true ? "Yes" : autofill.vehicle_access === false ? "No" : "—"}/>
              <InfoRow k="Next collection" v={autofill.next_collection_date || <span className="text-[#C25D38]">⚠ no schedule</span>}/>
              <InfoRow k="GPS" v={autofill.latitude && autofill.longitude
                ? <a href={autofill.map_url} target="_blank" rel="noreferrer" className="text-[#2D5A27] inline-flex items-center gap-1 underline">
                    <MapPin size={10}/>{autofill.latitude.toFixed(4)}, {autofill.longitude.toFixed(4)}
                  </a>
                : "—"}/>
            </div>
          </div>
        )}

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
          <L>
            <Calendar size={10} className="inline mr-1"/>Collection Date *
            {autofill?.next_collection_date && (
              <span className="ml-2 text-[#2D5A27] normal-case tracking-normal">system: {autofill.next_collection_date}</span>
            )}
          </L>
          <input type="date" value={form.preferred_date} onChange={e => setForm(f=>({...f, preferred_date: e.target.value}))}
                 data-testid="sr-date" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
          {dateMismatch && (
            <label className="flex items-center gap-2 text-xs mt-2 text-[#C25D38] cursor-pointer" data-testid="sr-override">
              <input type="checkbox" checked={form.override_date} onChange={e => setForm(f=>({...f, override_date: e.target.checked}))}/>
              <Warning size={12}/>Override system schedule (admin only — reason will be logged)
            </label>
          )}
        </div>

        <div>
          <L>Priority *</L>
          <select value={form.priority} onChange={e => setForm(f=>({...f, priority: e.target.value}))}
                  data-testid="sr-priority" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
            {PRIORITIES.map(p => <option key={p} value={p}>{p}</option>)}
          </select>
        </div>

        <div>
          <L>Preferred Slot (optional)</L>
          <input placeholder="09:00-12:00" value={form.preferred_slot} onChange={e => setForm(f=>({...f, preferred_slot: e.target.value}))}
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>

        <div>
          <L>Estimated Weight (kg)</L>
          <input type="number" step="0.1" value={form.estimated_weight_kg}
                 onChange={e => setForm(f=>({...f, estimated_weight_kg: e.target.value}))}
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>

        <div className="col-span-2">
          <L>Description / Notes</L>
          <textarea value={form.description} onChange={e => setForm(f=>({...f, description: e.target.value}))} rows={2}
                    className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>
        <button type="submit" disabled={busy || !form.customer_id || (noSchedule && !form.preferred_date)} data-testid="sr-save"
                className="col-span-2 h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium">
          {busy ? "Saving…" : noSchedule && !form.preferred_date ? "Customer has no schedule — pick a date to override" : isEdit ? "Update request" : "Create request"}
        </button>
      </form>
    </AppShell>
  );
}

const L = ({ children }) => (
  <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{children}</label>
);
const InfoRow = ({ k, v }) => (
  <div className="flex gap-2">
    <span className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55] min-w-[90px]">{k}</span>
    <span className="flex-1 text-[#2D2B26]">{v}</span>
  </div>
);
