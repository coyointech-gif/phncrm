import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { ArrowClockwise, CurrencyInr } from "@phosphor-icons/react";

const STATUS_STYLE = {
  created: "bg-[#F9E4B7] text-[#7A5A11]",
  paid: "bg-[#D4E0D1] text-[#1A3317]",
  refunded: "bg-[#F4C7B9] text-[#7A2E18]",
  failed: "bg-[#F4C7B9] text-[#7A2E18]",
};

export default function Transactions() {
  const [items, setItems] = useState([]);
  const [status, setStatus] = useState("");

  const load = async () => {
    try {
      const q = new URLSearchParams();
      if (status) q.set("status", status);
      const r = await api.get(`/finance/transactions?${q}`);
      setItems(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [status]);

  const refund = async (txnId, amount) => {
    const amt = window.prompt(`Refund amount (max ₹${amount}):`, amount);
    if (!amt) return;
    try {
      await api.post(`/finance/transactions/${txnId}/refund`, { amount: Number(amt) });
      toast.success("Refunded");
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <AppShell title="Transactions" subtitle="Module 12 · Finance">
      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-3">
          <select value={status} onChange={e => setStatus(e.target.value)} data-testid="txn-filter"
                  className="h-9 px-3 border border-[#E5E2D9] rounded-md text-xs bg-white">
            <option value="">All statuses</option>
            {Object.keys(STATUS_STYLE).map(s => <option key={s} value={s}>{s}</option>)}
          </select>
          <div className="flex-1"/>
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">{items.length} records</div>
        </div>
        <table className="w-full text-sm" data-testid="txns-table">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-6 py-3">Txn No</th>
              <th className="px-6 py-3">Invoice</th>
              <th className="px-6 py-3">Provider</th>
              <th className="px-6 py-3 text-right">Amount</th>
              <th className="px-6 py-3">Status</th>
              <th className="px-6 py-3">Date</th>
              <th className="px-6 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={7} className="px-6 py-16 text-center text-[#8A8780]">No transactions yet.</td></tr>}
            {items.map((t, i) => (
              <tr key={t.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                <td className="px-6 py-3 font-mono font-medium">{t.txn_no}</td>
                <td className="px-6 py-3 font-mono text-xs text-[#5C5A55]">{t.invoice_no}</td>
                <td className="px-6 py-3">
                  <span className="px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] bg-[#D4E0D1] text-[#1A3317] rounded">{t.provider}</span>
                  {t.demo && <span className="ml-1 text-[9px] uppercase tracking-[0.18em] text-[#C25D38]">demo</span>}
                </td>
                <td className="px-6 py-3 font-mono text-right">₹{t.amount?.toFixed(2)}</td>
                <td className="px-6 py-3">
                  <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[t.status]}`}>{t.status}</span>
                </td>
                <td className="px-6 py-3 font-mono text-xs text-[#5C5A55]">{t.date}</td>
                <td className="px-6 py-3 text-right">
                  {t.status === "paid" && (
                    <button onClick={() => refund(t.id, t.amount)} data-testid={`refund-${t.id}`}
                            className="text-[#C25D38] text-xs inline-flex items-center gap-1">
                      <ArrowClockwise size={12}/>Refund
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AppShell>
  );
}
