import React, { useEffect, useState } from "react";
import { custApi, formatErr } from "../../lib/customerApi";
import { toast } from "sonner";
import { Plus, PaperPlaneTilt, CheckCircle, XCircle, Clock, CurrencyInr } from "@phosphor-icons/react";

const CATEGORIES = ["bulk_pickup", "biomedical", "organic", "recyclable",
                     "hazardous", "e_waste", "construction", "other"];
const PRIORITIES = ["NORMAL", "HIGH", "URGENT", "LOW"];

const STATE_STYLE = {
  NEW: "bg-[#F9E4B7] text-[#7A5A11]",
  QUOTED: "bg-[#D4E0D1] text-[#1A3317]",
  APPROVED: "bg-[#C8E6C9] text-[#1B5E20]",
  REJECTED: "bg-[#F4C7B9] text-[#7A2E18]",
  SCHEDULED: "bg-[#BBDEFB] text-[#0D47A1]",
  IN_PROGRESS: "bg-[#F9E4B7] text-[#7A5A11]",
  COMPLETED: "bg-[#2D5A27] text-white",
  CANCELLED: "bg-[#E5E2D9] text-[#5C5A55]",
};

export default function MeRequests() {
  const [items, setItems] = useState([]);
  const [packages, setPackages] = useState([]);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    service_category: "bulk_pickup", preferred_date: "",
    address: "", priority: "NORMAL", package_id: "", description: "",
  });
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const [a, p, me] = await Promise.all([
        custApi.get("/me/service-requests"),
        custApi.get("/me/packages"),
        custApi.get("/me"),
      ]);
      setItems(a.data);
      setPackages(p.data || []);
      if (me.data?.address) {
        setForm(f => ({...f, address: f.address || me.data.address,
                         package_id: f.package_id || me.data.package_id || ""}));
      }
    } catch (e) { toast.error(formatErr(e)); }
  };
  useEffect(() => { load(); }, []);

  const submit = async (e) => {
    e.preventDefault();
    if (!form.package_id) { toast.error("Select package"); return; }
    if (!form.preferred_date) { toast.error("Pick date"); return; }
    setBusy(true);
    try {
      await custApi.post("/me/service-requests", {...form, photos: []});
      toast.success("Request submitted");
      setOpen(false);
      load();
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  const act = async (rid, endpoint, body, msg) => {
    try {
      await custApi.post(`/me/service-requests/${rid}/${endpoint}`, body || {});
      toast.success(msg);
      load();
    } catch (e) { toast.error(formatErr(e)); }
  };

  return (
    <div className="space-y-4" data-testid="me-requests">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-heading text-2xl">Service Requests</h1>
          <p className="text-xs text-[#5C5A55]">Ad-hoc pickups outside schedule</p>
        </div>
        <button onClick={() => setOpen(true)} data-testid="me-req-new"
                className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
          <Plus size={14} weight="bold"/>Request pickup
        </button>
      </div>

      <div className="space-y-2">
        {items.length === 0 && (
          <div className="bg-white border border-[#E5E2D9] rounded-md p-8 text-center text-sm text-[#8A8780]">
            <PaperPlaneTilt size={36} color="#8A8780" weight="duotone" className="mx-auto mb-3"/>
            No requests yet. Tap "Request pickup" to ask for a special service.
          </div>
        )}
        {items.map(r => (
          <div key={r.id} className="bg-white border border-[#E5E2D9] rounded-md p-4" data-testid={`me-req-${r.id}`}>
            <div className="flex items-center justify-between mb-1">
              <div className="font-mono text-xs text-[#8A8780]">{r.request_no}</div>
              <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${STATE_STYLE[r.status]}`}>{r.status}</span>
            </div>
            <div className="font-medium text-sm capitalize">{r.service_category.replace(/_/g, " ")}</div>
            <div className="text-xs text-[#5C5A55] mt-0.5">
              <Clock size={10} className="inline mr-1"/>{r.preferred_date}{r.preferred_slot ? ` · ${r.preferred_slot}` : ""}
            </div>
            <div className="text-xs text-[#5C5A55] mt-0.5 truncate">{r.address}</div>
            {r.status === "QUOTED" && r.quote_amount != null && (
              <div className="mt-2 p-3 bg-[#F7F6F2] border border-[#E5E2D9] rounded" data-testid={`me-req-quote-${r.id}`}>
                <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] flex items-center gap-1">
                  <CurrencyInr size={10}/>Quote received
                </div>
                <div className="font-heading text-2xl">₹{r.quote_amount}</div>
                {r.quote_notes && <div className="text-xs text-[#5C5A55] mt-1">{r.quote_notes}</div>}
                <div className="flex gap-2 mt-3">
                  <button onClick={() => act(r.id, "approve", null, "Approved")} data-testid={`me-approve-${r.id}`}
                          className="flex-1 h-9 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded text-xs inline-flex items-center justify-center gap-1">
                    <CheckCircle size={12}/>Approve
                  </button>
                  <button onClick={() => {
                    const reason = window.prompt("Reason for rejection:");
                    if (reason) act(r.id, "reject", {reason}, "Rejected");
                  }} data-testid={`me-reject-${r.id}`}
                          className="flex-1 h-9 border border-[#C25D38] text-[#C25D38] rounded text-xs inline-flex items-center justify-center gap-1">
                    <XCircle size={12}/>Reject
                  </button>
                </div>
              </div>
            )}
            {!["COMPLETED","CANCELLED","REJECTED","IN_PROGRESS"].includes(r.status) && r.status !== "QUOTED" && (
              <button onClick={() => {
                const reason = window.prompt("Reason for cancel:");
                if (reason) act(r.id, "cancel", {reason}, "Cancelled");
              }} className="mt-2 text-xs text-[#C25D38]">Cancel request</button>
            )}
          </div>
        ))}
      </div>

      {open && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-end sm:items-center justify-center" onClick={() => setOpen(false)}>
          <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5 max-h-[90vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
            <div className="font-heading text-xl mb-4">Request a pickup</div>
            <form onSubmit={submit} className="space-y-3" data-testid="me-req-form">
              <div>
                <L>Service</L>
                <select value={form.service_category} data-testid="mer-category"
                        onChange={e => setForm(f => ({...f, service_category: e.target.value}))}
                        className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
                  {CATEGORIES.map(c => <option key={c} value={c}>{c.replace(/_/g, " ")}</option>)}
                </select>
              </div>
              <div>
                <L>Package</L>
                <select value={form.package_id} data-testid="mer-package"
                        onChange={e => setForm(f => ({...f, package_id: e.target.value}))}
                        className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
                  <option value="">— select —</option>
                  {packages.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <L>Date</L>
                  <input type="date" value={form.preferred_date} data-testid="mer-date"
                         onChange={e => setForm(f => ({...f, preferred_date: e.target.value}))}
                         className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm"/>
                </div>
                <div>
                  <L>Priority</L>
                  <select value={form.priority}
                          onChange={e => setForm(f => ({...f, priority: e.target.value}))}
                          className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm">
                    {PRIORITIES.map(p => <option key={p} value={p}>{p}</option>)}
                  </select>
                </div>
              </div>
              <div>
                <L>Address</L>
                <textarea value={form.address} data-testid="mer-address"
                          onChange={e => setForm(f => ({...f, address: e.target.value}))} rows={2}
                          className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
              </div>
              <div>
                <L>Notes (optional)</L>
                <textarea value={form.description}
                          onChange={e => setForm(f => ({...f, description: e.target.value}))} rows={2}
                          className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
              </div>
              <div className="flex gap-2 pt-2">
                <button type="button" onClick={() => setOpen(false)} className="flex-1 h-11 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
                <button type="submit" disabled={busy} data-testid="mer-save"
                        className="flex-1 h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium">
                  {busy ? "Submitting…" : "Submit"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

const L = ({ children }) => (
  <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-1">{children}</label>
);
