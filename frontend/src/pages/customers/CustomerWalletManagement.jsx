/**
 * CustomerWalletManagement — CRM staff wallet operations
 *   • Search customer → show balance + txn history
 *   • Add funds (offline collection) → creates pending_verification entry
 *   • Verify or reject pending entries (two-staff rule — verifier ≠ collector)
 *   • Refund on account cancel
 */
import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../../lib/api";

const MODES = ["cash", "upi", "card", "netbanking", "cheque", "neft", "other"];

export default function CustomerWalletManagement() {
  const [tab, setTab] = useState("pending"); // pending | search
  const [pending, setPending] = useState([]);
  const [cid, setCid] = useState("");
  const [cust, setCust] = useState(null);
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState(blank());

  function blank() {
    return {
      amount: "", collection_date: new Date().toISOString().slice(0, 10),
      transaction_mode: "cash", transaction_id: "", notes: "",
    };
  }

  const loadPending = async () => {
    try {
      const r = await api.get("/api/crm/wallet/pending");
      setPending(r.data.pending || []);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { loadPending(); }, []);

  const search = async () => {
    if (!cid.trim()) return;
    try {
      const r = await api.get(`/api/crm/customers/${cid.trim()}/wallet`);
      setCust(r.data);
    } catch (e) { toast.error(formatApiError(e)); setCust(null); }
  };

  const submitAdd = async () => {
    const amt = Number(form.amount);
    if (!amt || amt < 1) return toast.error("Amount required");
    if (!form.collection_date) return toast.error("Collection date required");
    try {
      await api.post("/api/crm/wallet/staff-credit", {
        customer_id: cust.customer.id,
        amount: amt,
        collection_date: form.collection_date,
        transaction_mode: form.transaction_mode,
        transaction_id: form.transaction_id.trim() || null,
        notes: form.notes.trim() || null,
      });
      toast.success("Pending verification created — another staff must verify");
      setShowAdd(false); setForm(blank());
      search(); loadPending();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const verify = async (tid) => {
    try {
      await api.post(`/api/crm/wallet/${tid}/verify`);
      toast.success("Verified & credited");
      loadPending(); if (cust) search();
    } catch (e) { toast.error(formatApiError(e)); }
  };
  const reject = async (tid) => {
    if (!window.confirm("Reject this entry?")) return;
    try {
      await api.post(`/api/crm/wallet/${tid}/reject`);
      toast.success("Rejected");
      loadPending(); if (cust) search();
    } catch (e) { toast.error(formatApiError(e)); }
  };
  const refundCancel = async () => {
    if (!cust || cust.balance <= 0) return;
    if (!window.confirm(`Refund ₹${cust.balance} and zero out wallet on cancellation?`)) return;
    try {
      await api.post(`/api/crm/customers/${cust.customer.id}/wallet/refund-cancel`);
      toast.success("Refund recorded");
      search();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <div className="p-6 max-w-5xl mx-auto" data-testid="crm-wallet-mgmt">
      <h1 className="text-2xl font-black text-[#111827]">Customer Wallet Management</h1>
      <div className="text-sm text-gray-500 mt-1">
        Two-staff rule: manual credits need a different staff member to verify.
      </div>

      <div className="mt-4 flex gap-2 border-b border-gray-200">
        {[["pending", `Pending verifications (${pending.length})`], ["search", "Look up customer"]].map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)}
                  data-testid={`crm-wallet-tab-${k}`}
                  className={`h-10 px-4 text-sm font-semibold border-b-2 ${
                    tab === k ? "border-[#DC2626] text-[#DC2626]" : "border-transparent text-gray-500"
                  }`}>{l}</button>
        ))}
      </div>

      {tab === "pending" && (
        <div className="mt-4 space-y-2" data-testid="crm-wallet-pending">
          {pending.length === 0 ? (
            <div className="text-center py-10 text-sm text-gray-500 border border-dashed border-gray-200 rounded-md">
              No pending verifications.
            </div>
          ) : (
            pending.map(p => (
              <div key={p.id} className="border border-gray-200 rounded-md p-3 flex items-start gap-3"
                   data-testid={`crm-wallet-p-${p.id}`}>
                <div className="w-12 h-12 rounded-full bg-yellow-100 text-yellow-700 inline-flex items-center justify-center font-bold text-lg">
                  ₹
                </div>
                <div className="flex-1 min-w-0">
                  <div className="text-sm font-semibold text-[#111827]">
                    {p.customer_name || p.customer_id}
                    <span className="ml-2 text-[10px] uppercase tracking-widest text-yellow-700 font-bold">Pending</span>
                  </div>
                  <div className="text-xs text-gray-600">
                    ₹{p.amount.toLocaleString("en-IN")} · {p.transaction_mode}
                    {p.transaction_id ? ` · #${p.transaction_id}` : ""} · collected {p.collection_date}
                  </div>
                  <div className="text-[11px] text-gray-500 mt-0.5">
                    Collected by <b>{p.collected_by_name}</b>
                  </div>
                  {p.notes && <div className="text-[11px] text-gray-500 mt-0.5">{p.notes}</div>}
                </div>
                <div className="flex flex-col gap-1.5 shrink-0">
                  <button onClick={() => verify(p.id)}
                          data-testid={`crm-wallet-verify-${p.id}`}
                          className="h-9 px-3 bg-[#15803D] hover:bg-[#166534] text-white rounded-md text-xs font-semibold">
                    Verify & credit
                  </button>
                  <button onClick={() => reject(p.id)}
                          className="h-9 px-3 border border-gray-300 text-gray-700 rounded-md text-xs font-semibold">
                    Reject
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {tab === "search" && (
        <div className="mt-4 space-y-4">
          <div className="flex gap-2">
            <input value={cid} onChange={e => setCid(e.target.value)}
                   onKeyDown={e => e.key === "Enter" && search()}
                   data-testid="crm-wallet-search"
                   placeholder="Enter customer ID"
                   className="flex-1 h-10 px-3 border border-gray-300 rounded-md text-sm"/>
            <button onClick={search}
                    className="h-10 px-4 bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded-md text-sm font-semibold">
              Search
            </button>
          </div>
          {cust && (
            <div className="border border-gray-200 rounded-md p-4">
              <div className="flex items-center gap-3">
                <div className="flex-1 min-w-0">
                  <div className="text-lg font-black text-[#111827]">{cust.customer.name}</div>
                  <div className="text-xs text-gray-500">{cust.customer.phone}</div>
                </div>
                <div className="text-right">
                  <div className="text-[10px] uppercase tracking-widest text-gray-500 font-bold">Balance</div>
                  <div className="text-2xl font-black text-[#DC2626]" data-testid="crm-wallet-balance">
                    ₹{cust.balance.toLocaleString("en-IN")}
                  </div>
                </div>
              </div>
              <div className="mt-3 flex gap-2">
                <button onClick={() => setShowAdd(true)}
                        data-testid="crm-wallet-addfund-open"
                        className="h-9 px-3 bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded-md text-sm font-semibold">
                  + Add funds
                </button>
                <button onClick={refundCancel}
                        disabled={cust.balance <= 0}
                        data-testid="crm-wallet-refund"
                        className="h-9 px-3 border-2 border-[#DC2626] text-[#DC2626] rounded-md text-sm font-semibold disabled:opacity-50">
                  Refund on cancel
                </button>
              </div>

              {showAdd && (
                <div className="mt-3 border-2 border-dashed border-[#DC2626] rounded-md p-3 bg-[#FEF7F6] space-y-2"
                     data-testid="crm-wallet-addfund-form">
                  <div className="grid grid-cols-3 gap-2">
                    <input type="number" value={form.amount} placeholder="Amount ₹"
                           onChange={e => setForm(s => ({ ...s, amount: e.target.value }))}
                           data-testid="crm-wallet-addfund-amount"
                           className="h-9 px-2 border border-gray-300 rounded text-sm"/>
                    <input type="date" value={form.collection_date}
                           onChange={e => setForm(s => ({ ...s, collection_date: e.target.value }))}
                           data-testid="crm-wallet-addfund-date"
                           className="h-9 px-2 border border-gray-300 rounded text-sm"/>
                    <select value={form.transaction_mode}
                            onChange={e => setForm(s => ({ ...s, transaction_mode: e.target.value }))}
                            data-testid="crm-wallet-addfund-mode"
                            className="h-9 px-2 border border-gray-300 rounded text-sm bg-white">
                      {MODES.map(m => <option key={m} value={m}>{m}</option>)}
                    </select>
                  </div>
                  <input value={form.transaction_id}
                         onChange={e => setForm(s => ({ ...s, transaction_id: e.target.value }))}
                         placeholder="Transaction ID (UPI ref, cheque #, etc.)"
                         data-testid="crm-wallet-addfund-txid"
                         className="w-full h-9 px-2 border border-gray-300 rounded text-sm"/>
                  <input value={form.notes}
                         onChange={e => setForm(s => ({ ...s, notes: e.target.value }))}
                         placeholder="Notes"
                         className="w-full h-9 px-2 border border-gray-300 rounded text-sm"/>
                  <div className="text-[11px] text-gray-500 italic">
                    Balance will reflect only after a <b>different</b> staff verifies.
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <button onClick={submitAdd}
                            data-testid="crm-wallet-addfund-save"
                            className="h-10 bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded-md text-sm font-semibold">
                      Submit for verification
                    </button>
                    <button onClick={() => setShowAdd(false)}
                            className="h-10 border border-gray-300 rounded-md text-sm">Cancel</button>
                  </div>
                </div>
              )}

              <div className="mt-4">
                <div className="text-[11px] uppercase tracking-widest text-gray-500 font-bold mb-2">
                  Transactions ({cust.txns.length})
                </div>
                <div className="space-y-1">
                  {cust.txns.map(t => (
                    <div key={t.id} className="flex items-center justify-between border border-gray-100 rounded p-2 text-xs">
                      <div>
                        <div className="font-semibold text-[#111827]">{t.kind.replace(/_/g, " ")}</div>
                        <div className="text-gray-500">
                          {new Date(t.created_at).toLocaleDateString()}
                          {t.verified_by_name ? ` · verified by ${t.verified_by_name}` : ""}
                        </div>
                      </div>
                      <div className={`font-black ${t.amount >= 0 ? "text-[#15803D]" : "text-[#DC2626]"}`}>
                        {t.amount >= 0 ? "+" : ""}₹{Math.abs(t.amount).toLocaleString("en-IN")}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
