import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Download, Receipt, CheckCircle, Warning, CreditCard } from "@phosphor-icons/react";
import { custApi, CUST_API_BASE, CUST_TOKEN_KEY, formatErr } from "../../lib/customerApi";

const STATUS_STYLE = {
  paid: "bg-[#D4E0D1] text-[#1A3317]",
  unpaid: "bg-[#F4C7B9] text-[#7A2E18]",
  draft: "bg-[#F9E4B7] text-[#7A5A11]",
  refunded: "bg-[#E5E2D9] text-[#5C5A55]",
};

function loadRzpScript() {
  return new Promise((resolve) => {
    if (window.Razorpay) return resolve(true);
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => resolve(true);
    s.onerror = () => resolve(false);
    document.body.appendChild(s);
  });
}

export default function MeDues() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [payingId, setPayingId] = useState(null);
  const [rzpMode, setRzpMode] = useState("test");

  const load = () =>
    custApi.get("/me/invoices")
      .then((r) => setItems(r.data))
      .catch(() => {})
      .finally(() => setLoading(false));

  useEffect(() => {
    load();
    custApi.get("/payments/razorpay/config")
      .then((r) => setRzpMode(r.data?.mode || "test"))
      .catch(() => {});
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

  const payNow = async (inv) => {
    setPayingId(inv.id);
    try {
      const ok = await loadRzpScript();
      if (!ok || !window.Razorpay) {
        toast.error("Could not load payment SDK. Check your connection.");
        setPayingId(null);
        return;
      }
      const { data: order } = await custApi.post("/payments/razorpay/order", { invoice_id: inv.id });
      const rzp = new window.Razorpay({
        key: order.key_id,
        amount: order.amount,
        currency: order.currency,
        name: "Rescigo Health",
        description: `Invoice ${order.invoice_no}`,
        order_id: order.order_id,
        prefill: order.prefill || {},
        notes: order.notes || {},
        theme: { color: "#2D5A27" },
        modal: {
          ondismiss: () => {
            setPayingId(null);
            toast.message("Payment window closed");
          },
        },
        handler: async (resp) => {
          try {
            await custApi.post("/payments/razorpay/verify", {
              razorpay_order_id: resp.razorpay_order_id,
              razorpay_payment_id: resp.razorpay_payment_id,
              razorpay_signature: resp.razorpay_signature,
            });
            toast.success("Payment successful");
            load();
          } catch (e) {
            toast.error(formatErr(e));
          } finally {
            setPayingId(null);
          }
        },
      });
      rzp.on("payment.failed", (resp) => {
        toast.error(`Payment failed: ${resp?.error?.description || "unknown"}`);
        setPayingId(null);
      });
      rzp.open();
    } catch (e) {
      toast.error(formatErr(e));
      setPayingId(null);
    }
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
          {totalDue > 0 ? "Tap Pay now on any invoice below to settle online." : "No pending dues at the moment."}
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
                  <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[inv.payment_status] || STATUS_STYLE.unpaid}`}>
                    {inv.payment_status}
                  </span>
                </div>
                <div className="text-xs text-[#5C5A55] mt-0.5">{inv.date}</div>
                <div className="flex items-center gap-3 mt-2">
                  <div className="font-heading text-lg text-[#1A1A1A]">₹{(inv.total || 0).toFixed(2)}</div>
                  <span className="text-[10px] text-[#8A8780]">incl. GST</span>
                </div>
                {inv.payment_status === "unpaid" && (
                  <button
                    data-testid={`me-inv-pay-${inv.id}`}
                    disabled={payingId === inv.id}
                    onClick={() => payNow(inv)}
                    className="mt-3 inline-flex items-center gap-2 h-9 px-4 rounded-md bg-[#2D5A27] hover:bg-[#3A7033] text-white text-xs font-medium disabled:opacity-60"
                  >
                    <CreditCard size={14} weight="bold" />
                    {payingId === inv.id ? "Opening…" : `Pay ₹${(inv.total || 0).toFixed(2)} now`}
                  </button>
                )}
                {inv.payment_status === "paid" && inv.razorpay_payment_id && (
                  <div className="mt-2 text-[10px] text-[#2D5A27] font-mono break-all">
                    Paid · {inv.razorpay_payment_id}
                  </div>
                )}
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

      <div className="text-[11px] text-center text-[#8A8780] pt-2 space-y-1">
        <div>Powered by Razorpay · UPI · Cards · Netbanking · Wallets</div>
        {rzpMode === "live" && (
          <div className="inline-block px-2 py-0.5 rounded bg-[#FBE7DD] text-[#7A2E18] text-[10px] uppercase tracking-[0.2em]" data-testid="rzp-live-badge">
            Live mode · real charges apply
          </div>
        )}
      </div>
    </div>
  );
}
