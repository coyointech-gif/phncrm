import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { toast } from "sonner";
import { Plus, X, Ticket, CheckCircle } from "@phosphor-icons/react";

const STATUS = ["open", "in_progress", "resolved", "closed"];
const PRI_COLOR = { low: "bg-[#E5E2D9] text-[#5C5A55]", medium: "bg-[#F9E4B7] text-[#7A5A11]", high: "bg-[#F4C7B9] text-[#7A2E18]" };
const ST_COLOR = { open: "bg-[#F4C7B9] text-[#7A2E18]", in_progress: "bg-[#F9E4B7] text-[#7A5A11]", resolved: "bg-[#D4E0D1] text-[#1A3317]", closed: "bg-[#E5E2D9] text-[#5C5A55]" };

export default function Tickets() {
  const { can } = useAuth();
  const canEdit = can(["superadmin", "admin", "manager", "service_coordinator", "office_staff", "office"]);
  const [items, setItems] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ customer_id: "", customer_name: "", phone: "", issue: "", priority: "medium", status: "open" });

  const load = async () => {
    const [t, c] = await Promise.all([api.get("/tickets"), api.get("/customers")]);
    setItems(t.data); setCustomers(c.data);
  };
  useEffect(() => { load(); }, []);

  const submit = async (e) => {
    e.preventDefault();
    try {
      await api.post("/tickets", { ...form, customer_id: form.customer_id || null });
      toast.success("Ticket created");
      setOpen(false);
      setForm({ customer_id: "", customer_name: "", phone: "", issue: "", priority: "medium", status: "open" });
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const updateStatus = async (id, status) => {
    try { await api.put(`/tickets/${id}`, { status }); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <AppShell title="Complaint Tickets" subtitle="Module 4 · CRM"
      actions={canEdit &&
        <button data-testid="btn-new-ticket" onClick={() => setOpen(true)}
                className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
          <Plus size={14} weight="bold"/>New ticket
        </button>
      }
    >
      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <table className="w-full text-sm" data-testid="tickets-table">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-6 py-3">Ticket</th>
              <th className="px-6 py-3">Customer</th>
              <th className="px-6 py-3">Issue</th>
              <th className="px-6 py-3">Priority</th>
              <th className="px-6 py-3">Status</th>
              <th className="px-6 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={6} className="px-6 py-14 text-center text-[#8A8780]"><Ticket size={26} className="inline-block mb-3 opacity-40"/><br/>No tickets.</td></tr>}
            {items.map((t, i) => (
              <tr key={t.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                <td className="px-6 py-3 font-mono font-medium">{t.ticket_no}</td>
                <td className="px-6 py-3">{t.customer_name || (customers.find(c => c.id === t.customer_id)?.name) || "—"}</td>
                <td className="px-6 py-3 text-[#5C5A55] max-w-sm truncate">{t.issue}</td>
                <td className="px-6 py-3"><span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${PRI_COLOR[t.priority]}`}>{t.priority}</span></td>
                <td className="px-6 py-3"><span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${ST_COLOR[t.status]}`}>{t.status}</span></td>
                <td className="px-6 py-3 text-right text-xs">
                  {canEdit && STATUS.filter(s => s !== t.status).map(s => (
                    <button key={s} onClick={() => updateStatus(t.id, s)} data-testid={`tkt-${s}-${t.id}`}
                            className="text-[#2D5A27] mr-3">→ {s}</button>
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
              <div className="font-heading text-lg">New ticket</div>
              <button onClick={() => setOpen(false)} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16}/></button>
            </div>
            <form onSubmit={submit} className="space-y-3" data-testid="ticket-form">
              <div>
                <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">Customer</label>
                <select value={form.customer_id} onChange={e => setForm(f => ({ ...f, customer_id: e.target.value }))}
                        className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
                  <option value="">— walk-in / manual —</option>
                  {customers.map(c => <option key={c.id} value={c.id}>{c.name} · {c.phone}</option>)}
                </select>
              </div>
              {!form.customer_id && (
                <>
                  <input data-testid="tkt-name" placeholder="Customer name" required value={form.customer_name}
                         onChange={e => setForm(f => ({ ...f, customer_name: e.target.value }))}
                         className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
                  <input placeholder="Phone" value={form.phone}
                         onChange={e => setForm(f => ({ ...f, phone: e.target.value }))}
                         className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
                </>
              )}
              <textarea data-testid="tkt-issue" required placeholder="Describe the issue" value={form.issue}
                        onChange={e => setForm(f => ({ ...f, issue: e.target.value }))}
                        className="w-full min-h-[100px] p-3 border border-[#E5E2D9] rounded-md"/>
              <select value={form.priority} onChange={e => setForm(f => ({ ...f, priority: e.target.value }))}
                      className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
                {["low", "medium", "high"].map(p => <option key={p}>{p}</option>)}
              </select>
              <button data-testid="tkt-save" type="submit" className="w-full h-10 bg-[#2D5A27] text-white rounded-md text-sm font-medium">Create</button>
            </form>
          </div>
        </div>
      )}
    </AppShell>
  );
}
