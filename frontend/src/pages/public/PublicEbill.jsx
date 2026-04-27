import React, { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { CheckCircle, Clock, Receipt, ArrowDown, Printer } from "@phosphor-icons/react";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

export default function PublicEbill() {
  const { invoiceNo } = useParams();
  const [bill, setBill] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    axios.get(`${API}/ebill/${invoiceNo}`)
      .then(r => setBill(r.data))
      .catch(e => setErr(e.response?.data?.detail || "Could not load invoice"));
  }, [invoiceNo]);

  if (err) return <Center>{err}</Center>;
  if (!bill) return <Center>Loading…</Center>;

  const paid = bill.payment_status === "paid";

  return (
    <div className="min-h-screen bg-[#FAF9F4] py-10 px-4 print:bg-white print:py-0">
      <div className="max-w-3xl mx-auto bg-white border border-[#E5E2D9] rounded-md shadow-sm print:shadow-none print:border-none">
        <div className="px-8 py-6 border-b border-[#E5E2D9] flex items-center justify-between">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Tax Invoice / e-Bill</div>
            <div className="font-mono text-2xl font-medium mt-1">{bill.invoice_no}</div>
            <div className="text-xs text-[#5C5A55] mt-1">{bill.date}</div>
          </div>
          <div className="text-right">
            <div className="font-heading text-xl text-[#2D5A27]">{bill.tenant?.name || "Rescigo Health"}</div>
            {bill.tenant?.gstin && <div className="text-[10px] text-[#5C5A55] mt-1 font-mono">GSTIN · {bill.tenant.gstin}</div>}
            {bill.tenant?.address && <div className="text-[10px] text-[#5C5A55] mt-0.5">{bill.tenant.address}</div>}
          </div>
        </div>

        <div className="px-8 py-5 grid grid-cols-2 gap-6 border-b border-[#E5E2D9]">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Bill To</div>
            <div className="font-medium">{bill.customer?.name}</div>
            {bill.customer?.customer_code && <div className="text-xs font-mono text-[#5C5A55]">{bill.customer.customer_code}</div>}
            {bill.customer?.phone && <div className="text-xs text-[#5C5A55]">{bill.customer.phone}</div>}
            {bill.customer?.address && <div className="text-xs text-[#5C5A55] mt-1">{bill.customer.address}</div>}
          </div>
          <div className="text-right">
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Status</div>
            {paid ? (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 bg-[#2D5A27] text-white rounded-md text-sm font-medium">
                <CheckCircle size={14} weight="fill"/>Paid
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 bg-[#FDE7C3] text-[#7A5A11] rounded-md text-sm font-medium">
                <Clock size={14} weight="fill"/>Unpaid
              </span>
            )}
          </div>
        </div>

        <table className="w-full text-sm">
          <thead className="bg-[#F7F6F2] text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">
            <tr>
              <th className="text-left px-8 py-3">Description</th>
              <th className="text-right px-4 py-3 w-20">Qty</th>
              <th className="text-right px-4 py-3 w-24">Rate</th>
              <th className="text-right px-8 py-3 w-32">Amount</th>
            </tr>
          </thead>
          <tbody>
            {(bill.items || []).map((it, i) => (
              <tr key={i} className="border-t border-[#F0ECE3]">
                <td className="px-8 py-3">
                  <div className="font-medium">{it.name || it.label || it.description}</div>
                  {it.transaction_type === "PAY" && <div className="text-[10px] text-[#2D5A27]">Customer payout (waste sale)</div>}
                </td>
                <td className="px-4 py-3 text-right">{it.qty || 1}</td>
                <td className="px-4 py-3 text-right">₹{(it.rate ?? 0).toFixed(2)}</td>
                <td className="px-8 py-3 text-right font-medium">₹{(it.amount ?? 0).toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>

        <div className="px-8 py-5 border-t border-[#E5E2D9]">
          <div className="ml-auto max-w-xs space-y-2 text-sm">
            <Row k="Subtotal" v={bill.subtotal}/>
            <Row k={`GST @ ${bill.gst_rate}%`} v={bill.gst_amount}/>
            <div className="border-t border-[#E5E2D9] pt-2"/>
            <Row k="Total" v={bill.total} bold/>
          </div>
        </div>

        <div className="px-8 py-4 border-t border-[#E5E2D9] flex items-center justify-between bg-[#FAFAF7] rounded-b-md print:hidden">
          <div className="text-[10px] text-[#8A8780] flex items-center gap-1.5">
            <Receipt size={12}/>{bill.ebill_url}
          </div>
          <button onClick={() => window.print()} data-testid="ebill-print"
                  className="h-9 px-3 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-xs font-medium inline-flex items-center gap-1.5">
            <Printer size={12} weight="bold"/>Print / Save PDF
          </button>
        </div>
      </div>

      <div className="max-w-3xl mx-auto mt-6 text-center text-[11px] text-[#8A8780] print:hidden">
        Powered by Rescigo Health · This is a public verifiable e-bill.
      </div>
    </div>
  );
}

const Row = ({ k, v, bold }) => (
  <div className={`flex justify-between ${bold ? "text-base font-semibold" : ""}`}>
    <span className="text-[#5C5A55]">{k}</span>
    <span className="font-mono">₹{(v ?? 0).toFixed(2)}</span>
  </div>
);

const Center = ({ children }) => (
  <div className="min-h-screen flex items-center justify-center text-sm text-[#5C5A55]">{children}</div>
);
