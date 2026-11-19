import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { X, Wallet } from "@phosphor-icons/react";
import { api, formatApiError } from "../../../lib/api";
import { dmy } from "../../../lib/dates";
import { PaymentModal } from "../Invoices";
import { inr } from "./iaUtils";

const dueOf = (i) => Number(i.balance_due != null ? i.balance_due : i.total || 0);

export function CustomerBillsDialog({ customer, onClose, onPaid }) {
  const [bills, setBills] = useState(null);
  const [payFor, setPayFor] = useState(null);
  const [changed, setChanged] = useState(false);
  const [wallet, setWallet] = useState(customer.wallet_balance || 0);
  const load = () => api.get("/finance/invoices", { params: { customer_id: customer.customer_id, payment_status: "unpaid", sort: "invoice_no_asc", limit: 500 } })
    .then(r => setBills(Array.isArray(r.data) ? r.data : r.data.items || []))
    .catch(e => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, [customer.customer_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { if (changed) onPaid?.(); onClose(); };
  const total = (bills || []).reduce((s, b) => s + dueOf(b), 0);

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={close} data-testid="ia-bills-dialog">
      <div className="bg-white w-full max-w-2xl rounded-lg max-h-[85vh] flex flex-col" onClick={e => e.stopPropagation()}>
        <div className="px-5 py-4 border-b border-[#E5E2D9] flex items-start gap-3">
          <div className="flex-1">
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Unpaid bills</div>
            <div className="font-heading text-lg">{customer.name}</div>
            <div className="text-[11px] text-[#5C5A55] mt-0.5">
              {customer.code || ""} · <Wallet size={11} className="inline"/> Wallet <b className="text-[#2D5A27]" data-testid="ia-bills-wallet">{inr(wallet)}</b>
              {bills && <> · Total due <b className="text-[#B42828]" data-testid="ia-bills-total">{inr(total)}</b></>}
            </div>
          </div>
          <button onClick={close} className="p-1.5 rounded hover:bg-[#F7F6F2]" data-testid="ia-bills-close"><X size={14}/></button>
        </div>
        <div className="overflow-y-auto">
          {!bills ? <div className="p-6 text-sm text-[#8A8780]">Loading…</div> : bills.length === 0 ? (
            <div className="p-8 text-center text-sm text-[#8A8780]" data-testid="ia-bills-empty">No unpaid bills.</div>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
                <tr><th className="text-left px-4 py-2">Invoice</th><th className="text-left px-4 py-2">Date</th><th className="text-left px-4 py-2">Service date</th><th className="text-right px-4 py-2">Total</th><th className="text-right px-4 py-2">Due</th><th className="px-4"/></tr>
              </thead>
              <tbody>
                {bills.map(b => (
                  <tr key={b.id} className="border-t border-[#F0ECE3]" data-testid={`ia-bill-${b.id}`}>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-[#2D5A27]">{b.invoice_no}</td>
                    <td className="px-4 py-2.5 text-[11px]">{dmy(b.date)}</td>
                    <td className="px-4 py-2.5 text-[11px]">{dmy(b.service_date || b.service_completed_at)}</td>
                    <td className="px-4 py-2.5 text-right font-mono text-[12px]">{inr(b.total)}</td>
                    <td className="px-4 py-2.5 text-right font-mono text-[12px] text-[#B42828] font-semibold">{inr(dueOf(b))}</td>
                    <td className="px-4 py-2.5 text-right">
                      <button onClick={() => setPayFor(b)} data-testid={`ia-bill-verify-${b.id}`}
                              className="h-7 px-3 rounded bg-[#2D5A27] hover:bg-[#3A7033] text-white text-[11px] font-medium">Verify</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
      {payFor && <div onClick={e => e.stopPropagation()}>
        <PaymentModal invoice={payFor} onClose={() => setPayFor(null)} onDone={() => {
          const id = payFor.id;
          setChanged(true); setPayFor(null); load();
          api.get(`/finance/invoices/${id}/wallet-info`).then(r => setWallet(r.data.balance)).catch(() => {});
        }}/>
      </div>}
    </div>
  );
}
