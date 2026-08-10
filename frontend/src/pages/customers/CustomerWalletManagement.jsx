/**
 * CustomerWalletManagement — CRM staff wallet operations (Desktop web UI)
 *   • KPI header (pending verifications, pending ₹, total customers with balance)
 *   • Tab 1: Pending verifications queue (two-staff rule)
 *   • Tab 2: Look up customer by name/phone/ID → balance + transactions
 *     - Add funds (offline collection) → creates pending_verification entry
 *     - Refund on account cancel → zero-out with ledger row
 */
import React, { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import {
  Wallet, MagnifyingGlass, CheckCircle, XCircle, Clock, Plus,
  ArrowsClockwise, User, CurrencyInr, Receipt, ShieldCheck, Warning,
} from "@phosphor-icons/react";

const MODES = ["cash", "upi", "card", "netbanking", "cheque", "neft", "other"];
const MIN_BOOK = 1000;

export default function CustomerWalletManagement() {
  const [tab, setTab] = useState("pending"); // pending | search
  const [pending, setPending] = useState([]);
  const [q, setQ] = useState("");
  const [results, setResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [cust, setCust] = useState(null);
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState(blank());
  const [loading, setLoading] = useState(false);

  function blank() {
    return {
      amount: "", collection_date: new Date().toISOString().slice(0, 10),
      transaction_mode: "cash", transaction_id: "", notes: "",
    };
  }

  const loadPending = async () => {
    setLoading(true);
    try {
      const r = await api.get("/crm/wallet/pending");
      setPending(r.data.pending || []);
    } catch (e) { toast.error(formatApiError(e)); }
    finally { setLoading(false); }
  };
  useEffect(() => { loadPending(); }, []);

  // Debounced customer search by name/phone/ID
  useEffect(() => {
    if (!q.trim() || q.trim().length < 2) { setResults([]); return; }
    const t = setTimeout(async () => {
      setSearching(true);
      try {
        const r = await api.get(`/customers?q=${encodeURIComponent(q.trim())}`);
        const rows = (r.data || []).slice(0, 12);
        setResults(rows);
      } catch { setResults([]); }
      finally { setSearching(false); }
    }, 300);
    return () => clearTimeout(t);
  }, [q]);

  const loadCust = async (cid) => {
    try {
      const r = await api.get(`/crm/customers/${cid}/wallet`);
      setCust(r.data);
      setResults([]);
      setQ(r.data.customer?.name || "");
    } catch (e) { toast.error(formatApiError(e)); setCust(null); }
  };

  const submitAdd = async () => {
    const amt = Number(form.amount);
    if (!amt || amt < 1) return toast.error("Amount required");
    if (!form.collection_date) return toast.error("Collection date required");
    try {
      await api.post("/crm/wallet/staff-credit", {
        customer_id: cust.customer.id,
        amount: amt,
        collection_date: form.collection_date,
        transaction_mode: form.transaction_mode,
        transaction_id: form.transaction_id.trim() || null,
        notes: form.notes.trim() || null,
      });
      toast.success("Pending verification created — another staff must verify");
      setShowAdd(false); setForm(blank());
      loadCust(cust.customer.id); loadPending();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const verify = async (tid) => {
    try {
      await api.post(`/crm/wallet/${tid}/verify`);
      toast.success("Verified & credited");
      loadPending(); if (cust) loadCust(cust.customer.id);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  const reject = async (tid) => {
    if (!window.confirm("Reject this entry?")) return;
    try {
      await api.post(`/crm/wallet/${tid}/reject`);
      toast.success("Rejected");
      loadPending(); if (cust) loadCust(cust.customer.id);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  const refundCancel = async () => {
    if (!cust || cust.balance <= 0) return;
    if (!window.confirm(`Refund ₹${cust.balance} and zero out wallet on cancellation?`)) return;
    try {
      await api.post(`/crm/customers/${cust.customer.id}/wallet/refund-cancel`);
      toast.success("Refund recorded");
      loadCust(cust.customer.id);
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const kpi = useMemo(() => {
    const pendingAmt = pending.reduce((s, p) => s + Number(p.amount || 0), 0);
    return {
      pending_count: pending.length,
      pending_amount: pendingAmt,
      current_customer_balance: cust?.balance || 0,
    };
  }, [pending, cust]);

  const belowMin = cust && cust.balance < MIN_BOOK;

  return (
    <AppShell
      title="Wallet Management"
      subtitle="Customer Management · Prepaid wallet console"
      actions={
        <div className="flex gap-2">
          <button
            onClick={() => { loadPending(); if (cust) loadCust(cust.customer.id); }}
            className="inline-flex items-center gap-2 h-10 px-3 border border-[#E5E2D9] rounded-md text-xs hover:bg-[#F7F6F2]"
            data-testid="crm-wallet-refresh"
          >
            <ArrowsClockwise size={12} weight="bold" /> Refresh
          </button>
        </div>
      }
    >
      <div className="space-y-5" data-testid="crm-wallet-mgmt">
        {/* KPI strip */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <KpiCard
            icon={Clock}
            label="Pending Verifications"
            value={kpi.pending_count}
            sub="Awaiting second-staff approval"
            tone="amber"
          />
          <KpiCard
            icon={CurrencyInr}
            label="Pending Amount"
            value={`₹${kpi.pending_amount.toLocaleString("en-IN")}`}
            sub="Collected but not yet credited"
            tone="red"
          />
          <KpiCard
            icon={ShieldCheck}
            label="Two-Staff Rule"
            value="Enforced"
            sub="Collector ≠ Verifier · min balance ₹1,000 to book"
            tone="green"
          />
        </div>

        {/* Tabs */}
        <div className="bg-white border border-[#E5E2D9] rounded-md overflow-hidden">
          <div className="flex border-b border-[#E5E2D9] bg-[#FAFAF7]">
            {[
              ["pending", `Pending verifications (${pending.length})`, Clock],
              ["search", "Look up customer", MagnifyingGlass],
            ].map(([k, l, Icon]) => (
              <button
                key={k}
                onClick={() => setTab(k)}
                data-testid={`crm-wallet-tab-${k}`}
                className={`h-12 px-5 text-sm font-semibold border-b-2 inline-flex items-center gap-2 transition-colors ${
                  tab === k
                    ? "border-[#DC2626] text-[#DC2626] bg-white"
                    : "border-transparent text-[#5C5A55] hover:text-[#111827]"
                }`}
              >
                <Icon size={14} weight="bold" /> {l}
              </button>
            ))}
          </div>

          {tab === "pending" && (
            <div className="p-5" data-testid="crm-wallet-pending">
              {loading ? (
                <div className="py-12 text-center text-sm text-[#8A8780]">Loading…</div>
              ) : pending.length === 0 ? (
                <div className="py-14 text-center border border-dashed border-[#E5E2D9] rounded-md">
                  <CheckCircle size={32} className="inline-block mb-2 text-[#15803D]" weight="duotone" />
                  <div className="text-sm text-[#5C5A55]">All caught up — no pending verifications.</div>
                </div>
              ) : (
                <div className="overflow-hidden border border-[#E5E2D9] rounded-md">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="bg-[#F7F6F2] text-left text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
                        <th className="px-4 py-3">Customer</th>
                        <th className="px-4 py-3">Amount</th>
                        <th className="px-4 py-3">Mode</th>
                        <th className="px-4 py-3">Collected</th>
                        <th className="px-4 py-3">Collected By</th>
                        <th className="px-4 py-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {pending.map((p, i) => (
                        <tr
                          key={p.id}
                          className={i % 2 ? "bg-[#FAFAF7]" : "bg-white"}
                          data-testid={`crm-wallet-p-${p.id}`}
                        >
                          <td className="px-4 py-3">
                            <div className="font-semibold text-[#111827]">{p.customer_name || p.customer_id}</div>
                            {p.notes && <div className="text-[11px] text-[#8A8780] mt-0.5">{p.notes}</div>}
                          </td>
                          <td className="px-4 py-3 font-mono font-bold text-[#DC2626]">
                            ₹{Number(p.amount || 0).toLocaleString("en-IN")}
                          </td>
                          <td className="px-4 py-3">
                            <span className="px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] rounded bg-[#F7F6F2] text-[#5C5A55] font-semibold">
                              {p.transaction_mode}
                            </span>
                            {p.transaction_id && (
                              <div className="text-[10px] font-mono text-[#8A8780] mt-0.5">#{p.transaction_id}</div>
                            )}
                          </td>
                          <td className="px-4 py-3 text-xs text-[#5C5A55]">{p.collection_date}</td>
                          <td className="px-4 py-3 text-xs text-[#5C5A55]">{p.collected_by_name}</td>
                          <td className="px-4 py-3">
                            <div className="flex gap-2 justify-end">
                              <button
                                onClick={() => verify(p.id)}
                                data-testid={`crm-wallet-verify-${p.id}`}
                                className="h-8 px-3 bg-[#15803D] hover:bg-[#166534] text-white rounded-md text-xs font-semibold"
                              >
                                Verify
                              </button>
                              <button
                                onClick={() => reject(p.id)}
                                className="h-8 px-3 border border-[#E5E2D9] text-[#5C5A55] hover:bg-[#F7F6F2] rounded-md text-xs font-semibold"
                              >
                                Reject
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {tab === "search" && (
            <div className="p-5">
              <div className="grid grid-cols-12 gap-5">
                {/* Left: search + customer card */}
                <div className="col-span-12 lg:col-span-5 space-y-4">
                  <div>
                    <label className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55] font-bold">
                      Search customer (name, phone or ID)
                    </label>
                    <div className="relative mt-1">
                      <MagnifyingGlass size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]" />
                      <input
                        value={q}
                        onChange={(e) => setQ(e.target.value)}
                        placeholder="Type at least 2 characters…"
                        data-testid="crm-wallet-search"
                        className="w-full h-10 pl-9 pr-3 border border-[#E5E2D9] rounded-md text-sm focus:border-[#DC2626] focus:ring-1 focus:ring-[#DC2626] outline-none"
                      />
                    </div>
                    {results.length > 0 && (
                      <div className="mt-1 border border-[#E5E2D9] rounded-md max-h-72 overflow-y-auto bg-white shadow-sm">
                        {results.map((r) => (
                          <button
                            key={r.id}
                            onClick={() => loadCust(r.id)}
                            className="w-full text-left px-3 py-2 border-b border-[#F0EEE7] last:border-b-0 hover:bg-[#FEF7F6] flex items-center gap-2"
                            data-testid={`crm-wallet-result-${r.id}`}
                          >
                            <User size={14} className="text-[#8A8780] shrink-0" weight="bold" />
                            <div className="min-w-0 flex-1">
                              <div className="text-sm font-semibold text-[#111827] truncate">{r.name}</div>
                              <div className="text-[11px] text-[#8A8780] truncate">
                                {r.phone || "—"} · {r.customer_code || r.id}
                              </div>
                            </div>
                          </button>
                        ))}
                      </div>
                    )}
                    {searching && (
                      <div className="text-[11px] text-[#8A8780] mt-1">Searching…</div>
                    )}
                  </div>

                  {cust ? (
                    <div
                      className={`rounded-xl overflow-hidden border ${
                        belowMin ? "border-[#F4C7B9]" : "border-[#E5E2D9]"
                      }`}
                      data-testid="crm-wallet-customer-card"
                    >
                      <div
                        className={`px-5 py-4 ${
                          belowMin
                            ? "bg-gradient-to-r from-[#FEF2F2] to-[#FEE2E2]"
                            : "bg-gradient-to-r from-[#FEF7F6] to-[#FDECEA]"
                        }`}
                      >
                        <div className="flex items-center gap-3">
                          <div className="w-12 h-12 rounded-full bg-white shadow-sm inline-flex items-center justify-center">
                            <Wallet size={22} weight="fill" className="text-[#DC2626]" />
                          </div>
                          <div className="flex-1 min-w-0">
                            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] font-bold">
                              Wallet Balance
                            </div>
                            <div className="text-3xl font-black text-[#DC2626]" data-testid="crm-wallet-balance">
                              ₹{cust.balance.toLocaleString("en-IN")}
                            </div>
                          </div>
                        </div>
                        <div className="mt-3">
                          <div className="text-sm font-semibold text-[#111827]">{cust.customer.name}</div>
                          <div className="text-xs text-[#5C5A55]">{cust.customer.phone || "—"}</div>
                        </div>
                        {belowMin && (
                          <div className="mt-3 flex items-start gap-2 text-[11px] text-[#B91C1C] bg-white/70 border border-[#F4C7B9] rounded px-2 py-1.5">
                            <Warning size={14} weight="fill" className="shrink-0 mt-0.5" />
                            Below ₹1,000 — customer cannot book new service requests until balance is topped up.
                          </div>
                        )}
                      </div>
                      <div className="p-4 bg-white flex gap-2">
                        <button
                          onClick={() => setShowAdd(true)}
                          data-testid="crm-wallet-addfund-open"
                          className="flex-1 h-10 bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded-md text-sm font-semibold inline-flex items-center justify-center gap-1"
                        >
                          <Plus size={14} weight="bold" /> Add funds
                        </button>
                        <button
                          onClick={refundCancel}
                          disabled={cust.balance <= 0}
                          data-testid="crm-wallet-refund"
                          className="flex-1 h-10 border-2 border-[#DC2626] text-[#DC2626] rounded-md text-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          Refund on cancel
                        </button>
                      </div>

                      {showAdd && (
                        <div
                          className="p-4 border-t border-dashed border-[#DC2626] bg-[#FEF7F6] space-y-2"
                          data-testid="crm-wallet-addfund-form"
                        >
                          <div className="grid grid-cols-3 gap-2">
                            <input
                              type="number"
                              value={form.amount}
                              placeholder="Amount ₹"
                              onChange={(e) => setForm((s) => ({ ...s, amount: e.target.value }))}
                              data-testid="crm-wallet-addfund-amount"
                              className="h-9 px-2 border border-[#E5E2D9] rounded text-sm"
                            />
                            <input
                              type="date"
                              value={form.collection_date}
                              onChange={(e) => setForm((s) => ({ ...s, collection_date: e.target.value }))}
                              data-testid="crm-wallet-addfund-date"
                              className="h-9 px-2 border border-[#E5E2D9] rounded text-sm"
                            />
                            <select
                              value={form.transaction_mode}
                              onChange={(e) => setForm((s) => ({ ...s, transaction_mode: e.target.value }))}
                              data-testid="crm-wallet-addfund-mode"
                              className="h-9 px-2 border border-[#E5E2D9] rounded text-sm bg-white"
                            >
                              {MODES.map((m) => (
                                <option key={m} value={m}>
                                  {m}
                                </option>
                              ))}
                            </select>
                          </div>
                          <input
                            value={form.transaction_id}
                            onChange={(e) => setForm((s) => ({ ...s, transaction_id: e.target.value }))}
                            placeholder="Transaction ID (UPI ref, cheque #, etc.)"
                            data-testid="crm-wallet-addfund-txid"
                            className="w-full h-9 px-2 border border-[#E5E2D9] rounded text-sm"
                          />
                          <input
                            value={form.notes}
                            onChange={(e) => setForm((s) => ({ ...s, notes: e.target.value }))}
                            placeholder="Notes"
                            className="w-full h-9 px-2 border border-[#E5E2D9] rounded text-sm"
                          />
                          <div className="text-[11px] text-[#8A8780] italic">
                            Balance will reflect only after a <b>different</b> staff verifies.
                          </div>
                          <div className="grid grid-cols-2 gap-2">
                            <button
                              onClick={submitAdd}
                              data-testid="crm-wallet-addfund-save"
                              className="h-10 bg-[#DC2626] hover:bg-[#B91C1C] text-white rounded-md text-sm font-semibold"
                            >
                              Submit for verification
                            </button>
                            <button
                              onClick={() => setShowAdd(false)}
                              className="h-10 border border-[#E5E2D9] rounded-md text-sm"
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="border border-dashed border-[#E5E2D9] rounded-md py-10 text-center">
                      <User size={28} className="inline-block text-[#8A8780] mb-2" weight="duotone" />
                      <div className="text-sm text-[#5C5A55]">Search a customer to view their wallet.</div>
                    </div>
                  )}
                </div>

                {/* Right: transactions */}
                <div className="col-span-12 lg:col-span-7">
                  <div className="border border-[#E5E2D9] rounded-md overflow-hidden">
                    <div className="px-4 py-3 border-b border-[#E5E2D9] bg-[#FAFAF7] flex items-center gap-2">
                      <Receipt size={14} weight="bold" className="text-[#5C5A55]" />
                      <div className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] font-bold">
                        Transactions {cust ? `(${cust.txns.length})` : ""}
                      </div>
                    </div>
                    {!cust ? (
                      <div className="py-14 text-center text-sm text-[#8A8780]">
                        Select a customer to view their transaction history.
                      </div>
                    ) : cust.txns.length === 0 ? (
                      <div className="py-14 text-center text-sm text-[#8A8780]">
                        No transactions yet.
                      </div>
                    ) : (
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="bg-white text-left text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] border-b border-[#F0EEE7]">
                            <th className="px-4 py-2">Date</th>
                            <th className="px-4 py-2">Kind</th>
                            <th className="px-4 py-2">Status</th>
                            <th className="px-4 py-2">Verified by</th>
                            <th className="px-4 py-2 text-right">Amount</th>
                          </tr>
                        </thead>
                        <tbody>
                          {cust.txns.map((t, i) => (
                            <tr
                              key={t.id}
                              className={i % 2 ? "bg-[#FAFAF7]" : "bg-white"}
                              data-testid={`crm-wallet-txn-${t.id}`}
                            >
                              <td className="px-4 py-2 text-xs text-[#5C5A55] whitespace-nowrap">
                                {t.created_at ? new Date(t.created_at).toLocaleString() : "—"}
                              </td>
                              <td className="px-4 py-2 text-xs text-[#111827] capitalize font-semibold">
                                {(t.kind || "").replace(/_/g, " ")}
                              </td>
                              <td className="px-4 py-2 text-xs">
                                <StatusPill status={t.status} />
                              </td>
                              <td className="px-4 py-2 text-xs text-[#5C5A55]">
                                {t.verified_by_name || "—"}
                              </td>
                              <td
                                className={`px-4 py-2 text-right font-mono font-black ${
                                  (t.amount || 0) >= 0 ? "text-[#15803D]" : "text-[#DC2626]"
                                }`}
                              >
                                {(t.amount || 0) >= 0 ? "+" : ""}₹
                                {Math.abs(t.amount || 0).toLocaleString("en-IN")}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}

const KpiCard = ({ icon: Icon, label, value, sub, tone }) => {
  const tones = {
    red: { bg: "bg-gradient-to-br from-[#FEF7F6] to-[#FDECEA]", ring: "border-[#F4C7B9]", ic: "text-[#DC2626]" },
    amber: { bg: "bg-gradient-to-br from-[#FFF8E6] to-[#FCEDBF]", ring: "border-[#F9E4B7]", ic: "text-[#B45309]" },
    green: { bg: "bg-gradient-to-br from-[#EEF7EC] to-[#D4E0D1]", ring: "border-[#C6D4C2]", ic: "text-[#15803D]" },
  };
  const t = tones[tone] || tones.red;
  return (
    <div className={`rounded-xl border ${t.ring} ${t.bg} p-5`}>
      <div className="flex items-start gap-3">
        <div className="w-10 h-10 rounded-full bg-white shadow-sm inline-flex items-center justify-center">
          <Icon size={20} weight="fill" className={t.ic} />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] font-bold">{label}</div>
          <div className="font-heading text-2xl mt-0.5 text-[#111827]">{value}</div>
          {sub && <div className="text-[11px] text-[#5C5A55] mt-0.5">{sub}</div>}
        </div>
      </div>
    </div>
  );
};

const StatusPill = ({ status }) => {
  const map = {
    verified: { bg: "bg-[#D4E0D1]", fg: "text-[#1A3317]", label: "Verified" },
    pending_verification: { bg: "bg-[#F9E4B7]", fg: "text-[#7A5A11]", label: "Pending" },
    rejected: { bg: "bg-[#F4C7B9]", fg: "text-[#7A2E18]", label: "Rejected" },
  };
  const s = map[status] || { bg: "bg-[#F7F6F2]", fg: "text-[#5C5A55]", label: status || "—" };
  return (
    <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.16em] rounded ${s.bg} ${s.fg} font-semibold`}>
      {s.label}
    </span>
  );
};
