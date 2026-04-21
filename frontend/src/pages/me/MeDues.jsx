import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Download, Receipt, CheckCircle, Warning } from "@phosphor-icons/react";
import { custApi, CUST_API_BASE, CUST_TOKEN_KEY, formatErr } from "../../lib/customerApi";

const STATUS_STYLE = {
  paid: "bg-[#D4E0D1] text-[#1A3317]",
  unpaid: "bg-[#F4C7B9] text-[#7A2E18]",
  refunded: "bg-[#E5E2D9] text-[#5C5A55]",
};

export default function MeDues() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    custApi.get("/me/invoices")
      .then((r) => setItems(r.data))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const totalDue = items.filter((i) => i.payment_status === "unpaid")
                         .reduce((s, i) => s + (i.total || 0), 0);

  const downloadPdf = async (inv) => {
    try {
      const token = localStorage.getItem(CUST_TOKEN_KEY);
      const r = await fetch(`${CUST_API_BASE}/me/invoices/${inv.id}/pdf`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!r.ok) throw new Error("Download failed");
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = `${inv.invoice_no}.pdf`; a.click();
      URL.revokeObjectURL(url);
    } catch (e) { toast.error(formatErr(e)); }
  };

  return (
    <div className="space-y-5" data-testid="me-dues">
      <div>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Dues</div>
        <h1 className="font-heading text-xl text-[#1A1A1A]">Invoices & payments</h1>
      </div>

      {/* Total owing banner */}
      <div className={`rounded-lg p-5 ${totalDue > 0 ? "bg-[#C25D38] text-white" : "bg-[#2D5A27] text-white"}`} data-testid="me-total-due">
        <div className="text-[10px] uppercase tracking-[0.22em] opacity-80">{totalDue > 0 ? "Total due" : "You're all clear"}</div>
        <div className="font-heading text-3xl mt-1">₹{totalDue.toFixed(2)}</div>
        <div className="text-xs opacity-80 mt-1">
          {totalDue > 0 ? "Please settle unpaid invoices below." : "No pending dues at the moment."}
        </div>
      </div>

      {loading && <div className="text-xs text-[#8A8780]">Loading…</div>}
      {!loading && items.length === 0 && (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-8 text-center">
          <Receipt size={30} className="inline-block mb-3 opacity-40" />
          <div className="text-sm text-[#5C5A55]">No invoices yet</div>
        </div>
      )}

      <div className="space-y-2" data-testid="me-inv-list">
        {items.map((inv) => (
          <div key={inv.id} className="bg-white border border-[#E5E2D9] rounded-lg p-4" data-testid={`me-inv-${inv.id}`}>
            <div className="flex items-start gap-3">
              <div className={`w-10 h-10 rounded-md flex items-center justify-center ${inv.payment_status === "paid" ? "bg-[#D4E0D1]" : "bg-[#F4C7B9]/40"}`}>
                {inv.payment_status === "paid" ? <CheckCircle size={16} color="#2D5A27" weight="fill" /> : <Warning size={16} color="#C25D38" weight="fill" />}
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono font-medium text-sm">{inv.invoice_no}</span>
                  <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[inv.payment_status]}`}>
                    {inv.payment_status}
                  </span>
                </div>
                <div className="text-xs text-[#5C5A55] mt-0.5">{inv.date}</div>
                <div className="flex items-center gap-3 mt-2">
                  <div className="font-heading text-lg text-[#1A1A1A]">₹{(inv.total || 0).toFixed(2)}</div>
                  <span className="text-[10px] text-[#8A8780]">incl. GST</span>
                </div>
              </div>
              <button
                data-testid={`me-inv-pdf-${inv.id}`}
                onClick={() => downloadPdf(inv)}
                className="self-start p-2 rounded-md hover:bg-[#F7F6F2] text-[#2D5A27]"
                title="Download PDF"
              ><Download size={16} /></button>
            </div>
          </div>
        ))}
      </div>

      <div className="text-[11px] text-center text-[#8A8780] pt-2">
        Need to pay online? Contact support — online payment will be enabled soon.
      </div>
    </div>
  );
}
