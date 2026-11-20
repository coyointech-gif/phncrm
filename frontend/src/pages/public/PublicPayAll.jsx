import React, { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { CheckCircle, CreditCard, ShieldCheck } from "@phosphor-icons/react";
import { toast } from "sonner";
import { dmy } from "../../lib/dates";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const inr = (v) => `₹${Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const loadRzp = () => new Promise((resolve) => {
  if (window.Razorpay) return resolve(true);
  const s = document.createElement("script");
  s.src = "https://checkout.razorpay.com/v1/checkout.js";
  s.onload = () => resolve(true); s.onerror = () => resolve(false);
  document.body.appendChild(s);
});

export default function PublicPayAll() {
  const { token } = useParams();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const [paying, setPaying] = useState(false);
  const [done, setDone] = useState(false);
  const load = () => axios.get(`${API}/public/pay-all/${token}`).then(r => setD(r.data))
    .catch(e => setErr(e.response?.data?.detail || "Could not load this payment link"));
  useEffect(() => { load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  const pay = async () => {
    setPaying(true);
    try {
      if (!(await loadRzp()) || !window.Razorpay) { toast.error("Could not load the payment window"); setPaying(false); return; }
      const { data: o } = await axios.post(`${API}/payments/razorpay/public-pay-all-order`, { token });
      new window.Razorpay({
        key: o.key_id, amount: o.amount, currency: o.currency, name: d.tenant, description: `Payment for ${o.invoice_no}`,
        order_id: o.order_id, prefill: o.prefill, notes: o.notes, theme: { color: "#2D5A27" },
        modal: { ondismiss: () => setPaying(false) },
        handler: async (resp) => {
          try {
            await axios.post(`${API}/payments/razorpay/public-verify`, resp);
            toast.success("Payment successful"); setDone(true); load();
          } catch (e) { toast.error(e.response?.data?.detail || "Verification failed"); } finally { setPaying(false); }
        },
      }).open();
    } catch (e) { toast.error(e.response?.data?.detail || "Could not start payment"); setPaying(false); }
  };

  if (err) return <div className="min-h-screen flex items-center justify-center p-6 text-sm text-[#B42828]" data-testid="payall-error">{err}</div>;
  if (!d) return <div className="min-h-screen flex items-center justify-center text-sm text-[#8A8780]">Loading…</div>;
  return (
    <div className="min-h-screen bg-[#F7F6F2] py-8 px-4" data-testid="payall-page">
      <div className="max-w-lg mx-auto bg-white rounded-xl border border-[#E5E2D9] overflow-hidden">
        <div className="bg-[#D23247] text-white px-6 py-5">
          <div className="text-[11px] uppercase tracking-[0.2em] opacity-90">{d.tenant}</div>
          <div className="text-xl font-semibold mt-1">Pay all your bills</div>
          <div className="text-sm opacity-90 mt-1" data-testid="payall-customer">{d.customer_name} {d.customer_code ? `· ${d.customer_code}` : ""}</div>
        </div>
        {d.bills.length === 0 ? (
          <div className="p-10 text-center" data-testid="payall-none">
            <CheckCircle size={40} className="mx-auto text-[#2D5A27]" weight="fill"/>
            <div className="mt-3 font-medium">{done ? "Thank you! All bills are paid." : "No unpaid bills. You're all set."}</div>
          </div>
        ) : (
          <>
            <table className="w-full text-sm">
              <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.15em] text-[#5C5A55]">
                <tr><th className="text-left px-5 py-2">Bill</th><th className="text-left px-2">Date</th><th className="text-right px-5">Due</th></tr>
              </thead>
              <tbody>
                {d.bills.map(b => (
                  <tr key={b.invoice_no} className="border-t border-[#F0ECE3]" data-testid={`payall-bill-${b.invoice_no}`}>
                    <td className="px-5 py-2.5 font-mono text-[12px]">{b.invoice_no}</td>
                    <td className="px-2 text-[12px]">{dmy(b.service_date || b.date)}</td>
                    <td className="px-5 text-right font-mono">{inr(b.due)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="px-5 py-4 border-t border-[#E5E2D9] flex items-center justify-between">
              <div className="text-sm text-[#5C5A55]">{d.bills.length} bill{d.bills.length === 1 ? "" : "s"} · Total</div>
              <div className="text-2xl font-semibold text-[#D23247]" data-testid="payall-total">{inr(d.total_due)}</div>
            </div>
            <div className="px-5 pb-6">
              <button onClick={pay} disabled={paying} data-testid="payall-pay-btn"
                      className="w-full h-12 rounded-full bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white font-semibold inline-flex items-center justify-center gap-2">
                <CreditCard size={18}/>{paying ? "Opening…" : `Pay ${inr(d.total_due)} by UPI / card`}
              </button>
              <div className="text-[11px] text-[#8A8780] mt-3 flex items-center gap-1 justify-center"><ShieldCheck size={12}/>Secure payment by Razorpay · all bills are marked paid automatically</div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
