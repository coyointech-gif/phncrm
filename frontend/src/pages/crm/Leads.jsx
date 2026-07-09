import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { toast } from "sonner";
import { Plus, X, Phone, Envelope, PencilSimple, Trash } from "@phosphor-icons/react";

const STATUSES = ["new", "contacted", "interested", "converted", "lost"];
const STATUS_COLOR = {
  new: "#D4E0D1", contacted: "#F9E4B7", interested: "#C25D38",
  converted: "#2D5A27", lost: "#8A8780",
};

export default function Leads() {
  const { can } = useAuth();
  const canEdit = can(["superadmin", "admin", "manager", "service_coordinator", "office_staff", "office"]);
  const [leads, setLeads] = useState([]);
  const [pipeline, setPipeline] = useState([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    name: "", phone: "", email: "", source: "website",
    location: "", notes: "", status: "new",
  });

  const load = async () => {
    const [l, p] = await Promise.all([api.get("/leads"), api.get("/leads/pipeline")]);
    setLeads(l.data); setPipeline(p.data);
  };
  useEffect(() => { load(); }, []);

  const create = async (e) => {
    e.preventDefault();
    try {
      await api.post("/leads", form);
      toast.success("Lead created");
      setOpen(false);
      setForm({ name: "", phone: "", email: "", source: "website", location: "", notes: "", status: "new" });
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const move = async (id, status) => {
    try { await api.post(`/leads/${id}/status`, { status }); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const del = async (id) => {
    if (!window.confirm("Delete lead?")) return;
    try { await api.delete(`/leads/${id}`); load(); } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <AppShell title="Leads Pipeline" subtitle="Module 4 · CRM"
      actions={canEdit &&
        <button data-testid="btn-new-lead" onClick={() => setOpen(true)}
                className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
          <Plus size={14} weight="bold"/>New lead
        </button>
      }
    >
      <div className="grid grid-cols-5 gap-4 overflow-x-auto" data-testid="kanban">
        {STATUSES.map(s => {
          const items = leads.filter(l => l.status === s);
          const total = pipeline.find(p => p.status === s)?.count || 0;
          return (
            <div key={s} className="bg-white border border-[#E5E2D9] rounded-md flex flex-col min-w-[220px]">
              <div className="px-4 py-3 border-b border-[#E5E2D9] flex items-center gap-2">
                <span className="w-2.5 h-2.5 rounded-sm" style={{ background: STATUS_COLOR[s] }}/>
                <span className="text-[11px] uppercase tracking-[0.18em] font-medium text-[#1A1A1A]">{s}</span>
                <span className="ml-auto text-[10px] font-mono text-[#8A8780]">{total}</span>
              </div>
              <div className="p-2 space-y-2 flex-1 min-h-[200px]">
                {items.length === 0 && <div className="text-xs text-[#8A8780] text-center py-6">—</div>}
                {items.map(l => (
                  <div key={l.id} className="border border-[#E5E2D9] rounded-md p-3 hover:bg-[#F7F6F2]" data-testid={`lead-${l.id}`}>
                    <div className="font-medium text-sm">{l.name}</div>
                    <div className="text-xs text-[#5C5A55] flex items-center gap-1 mt-0.5"><Phone size={10}/>{l.phone}</div>
                    <div className="flex gap-2 mt-2 flex-wrap">
                      {canEdit && STATUSES.filter(x => x !== s).map(nx => (
                        <button key={nx} onClick={() => move(l.id, nx)}
                                className="text-[10px] px-2 py-0.5 border border-[#E5E2D9] rounded hover:bg-[#2D5A27] hover:text-white hover:border-[#2D5A27]">
                          → {nx}
                        </button>
                      ))}
                      {canEdit && <button onClick={() => del(l.id)} className="text-[10px] px-2 py-0.5 text-[#C25D38]"><Trash size={10}/></button>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      {open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={() => setOpen(false)}>
          <div className="bg-white rounded-md w-full max-w-md p-6" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <div className="font-heading text-lg">New lead</div>
              <button onClick={() => setOpen(false)} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16}/></button>
            </div>
            <form onSubmit={create} className="space-y-3" data-testid="lead-form">
              {[
                ["name", "Name", true], ["phone", "Phone", true],
                ["email", "Email", false], ["location", "Location", false],
                ["notes", "Notes", false],
              ].map(([k, lbl, req]) => (
                <div key={k}>
                  <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">{lbl}</label>
                  <input data-testid={`lead-${k}`} required={req} value={form[k]} onChange={e => setForm(f => ({ ...f, [k]: e.target.value }))}
                         className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
                </div>
              ))}
              <div>
                <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">Source</label>
                <select value={form.source} onChange={e => setForm(f => ({ ...f, source: e.target.value }))}
                        className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
                  {["website", "referral", "walk-in", "social", "event"].map(x => <option key={x}>{x}</option>)}
                </select>
              </div>
              <button data-testid="lead-save" type="submit" className="w-full h-10 bg-[#2D5A27] text-white rounded-md text-sm font-medium">Create</button>
            </form>
          </div>
        </div>
      )}
    </AppShell>
  );
}
