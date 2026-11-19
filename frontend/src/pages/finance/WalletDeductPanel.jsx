import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Wallet, ArrowCounterClockwise } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { dmyhm } from "../../lib/dates";

const inr = (v) => `₹${Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default function WalletDeductPanel({ invoice, onDone }) {
  const { user } = useAuth();
  const [info, setInfo] = useState(null);
  const [amount, setAmount] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.get(`/finance/invoices/${invoice.id}/wallet-info`).then(r => {
    setInfo(r.data);
    setAmount(a => (a === "" ? String(Math.min(r.data.balance, r.data.due).toFixed(2)) : a));
  }).catch(e => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, [invoice.id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!info) return <div className="text-xs text-[#8A8780] p-3">Loading wallet…</div>;
  const max = Math.min(info.balance, info.due);
  const amt = Number(amount) || 0;
  const after = Math.max(info.due - amt, 0);
  const canUndo = ["superadmin", "admin"].includes(user?.role);

  const deduct = async () => {
    setBusy(true);
    try {
      const r = await api.post(`/finance/invoices/${invoice.id}/wallet-deduct`, { amount: amt, notes: notes || null });
      toast.success(r.data.paid ? `Bill fully paid from wallet (${inr(r.data.deducted)})`
        : `${inr(r.data.deducted)} taken from wallet · balance due ${inr(r.data.balance_due)}`);
      onDone();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };

  const reverse = async (d) => {
    if (!window.confirm(`Put ${inr(d.amount)} back into the customer's wallet and add it back to the bill's due?`)) return;
    try {
      await api.post(`/finance/invoices/${invoice.id}/wallet-deductions/${d.wallet_txn_id}/reverse`);
      toast.success("Wallet payment reversed"); onDone();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <div className="space-y-3" data-testid="pm-wallet-panel">
      {!info.has_customer ? (
        <div className="text-xs text-[#7A2E18] bg-[#C25D38]/10 rounded-md p-3">Walk-in bill — no customer wallet.</div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-md border border-[#D4E0D1] bg-[#F4F8F2] p-3">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#2D5A27] flex items-center gap-1"><Wallet size={11}/>Wallet balance</div>
              <div className="font-heading text-xl" data-testid="pm-wallet-balance">{inr(info.balance)}</div>
              {info.wallet_closed && <div className="text-[10px] text-[#C25D38]">Wallet is closed</div>}
            </div>
            <div className="rounded-md border border-[#E5E2D9] p-3">
              <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Due on this bill</div>
              <div className="font-heading text-xl" data-testid="pm-wallet-due">{inr(info.due)}</div>
            </div>
          </div>
          <div>
            <div className="flex items-center justify-between">
              <label className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Amount to take from wallet</label>
              <button onClick={() => setAmount(max.toFixed(2))} className="text-[10px] underline text-[#2D5A27]" data-testid="pm-wallet-max">Use max {inr(max)}</button>
            </div>
            <input type="number" step="0.01" min="0" max={max} value={amount} onChange={e => setAmount(e.target.value)}
                   data-testid="pm-wallet-amount" className="w-full h-10 px-3 mt-1 border border-[#E5E2D9] rounded-md text-sm font-mono"/>
            <div className="text-[11px] text-[#5C5A55] mt-1" data-testid="pm-wallet-after">
              After this: wallet {inr(Math.max(info.balance - amt, 0))} · bill {after > 0.009 ? `balance due ${inr(after)} (customer can pay by UPI / online / wallet)` : "fully paid"}
            </div>
          </div>
          <textarea value={notes} onChange={e => setNotes(e.target.value)} rows={2} placeholder="Notes (optional)"
                    data-testid="pm-wallet-notes" className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-xs"/>
          <button onClick={deduct} disabled={busy || amt <= 0 || amt > max + 0.001 || info.wallet_closed}
                  data-testid="pm-wallet-submit"
                  className="w-full h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <Wallet size={14} weight="bold"/>{busy ? "Deducting…" : `Deduct ${inr(amt)} from wallet`}
          </button>
          {info.balance < info.due && <div className="text-[11px] text-[#8A8780]">Wallet doesn't cover the whole bill — the rest stays as balance due.</div>}
        </>
      )}
      {info.deductions.length > 0 && (
        <div className="border-t border-[#E5E2D9] pt-3" data-testid="pm-wallet-history">
          <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-1">Wallet payments on this bill</div>
          {info.deductions.map(d => (
            <div key={d.wallet_txn_id} className="flex items-center justify-between text-xs py-1">
              <span className={d.reversed_at ? "line-through text-[#8A8780]" : ""}>{inr(d.amount)} · {dmyhm(d.at)} · {d.by_name}</span>
              {d.reversed_at ? <span className="text-[10px] text-[#8A8780]">reversed</span>
                : canUndo && <button onClick={() => reverse(d)} data-testid={`pm-wallet-reverse-${d.wallet_txn_id}`}
                                     className="text-[10px] text-[#C25D38] inline-flex items-center gap-1"><ArrowCounterClockwise size={10}/>Undo</button>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
