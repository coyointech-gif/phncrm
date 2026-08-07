import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import {
  Download, Receipt, CheckCircle, Warning, CreditCard, X,
  WhatsappLogo, ArrowRight, CircleNotch, Copy, ShieldCheck, Info,
} from "@phosphor-icons/react";
import { custApi, CUST_API_BASE, CUST_TOKEN_KEY, formatErr } from "../../lib/customerApi";
import { MePageTitle, MeCard, MeSection, MeEmpty, MeStagger } from "./MeUI";

const STATUS_STYLE = {
  paid: "bg-[#FEE2E2] text-[#7F1D1D]",
  unpaid: "bg-[#F4C7B9] text-[#7A2E18]",
  draft: "bg-[#F9E4B7] text-[#7A5A11]",
  refunded: "bg-[#E5E2D9] text-[#5C5A55]",
  pending_verification: "bg-[#F9E4B7] text-[#7A5A11]",
};
const STATUS_LABEL = {
  paid: "Paid",
  unpaid: "Unpaid",
  draft: "Draft",
  refunded: "Refunded",
  pending_verification: "Verifying UPI",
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
  const [payingId, setPayingId] = useState(null);        // per-invoice pay
  const [payingAll, setPayingAll] = useState(false);      // bundle pay
  const [rzpMode, setRzpMode] = useState("test");
  const [chooserOpen, setChooserOpen] = useState(null);    // "all" | invoice-object
  const [manualUpi, setManualUpi] = useState(null);        // { amount, invoiceIds, invoiceLabel }
  const [upiCfg, setUpiCfg] = useState({ vpa: "", payee_name: "Rescigo Health" });
  const [myManual, setMyManual] = useState([]);

  const load = () =>
    Promise.all([
      custApi.get("/me/invoices").then((r) => setItems(r.data)),
      custApi.get("/payments/razorpay/manual-upi/mine")
             .then((r) => setMyManual(r.data)).catch(() => {}),
    ])
    .catch(() => {})
    .finally(() => setLoading(false));

  useEffect(() => {
    load();
    custApi.get("/payments/razorpay/config").then((r) => setRzpMode(r.data?.mode || "test")).catch(() => {});
    custApi.get("/payments/razorpay/upi-details").then((r) => setUpiCfg(r.data)).catch(() => {});
  }, []);

  const unpaidItems = items.filter((i) => i.payment_status === "unpaid");
  const pendingItems = items.filter((i) => i.payment_status === "pending_verification");
  const totalDue = unpaidItems.reduce((s, i) => s + (i.total || 0), 0);
  const pendingTotal = pendingItems.reduce((s, i) => s + (i.total || 0), 0);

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

  // ────────────────────────────────────────────────────────────
  // Razorpay flows — single invoice + bundle
  // ────────────────────────────────────────────────────────────
  const razorpayCheckout = async ({ endpoint, body, invId }) => {
    const ok = await loadRzpScript();
    if (!ok || !window.Razorpay) {
      toast.error("Could not load payment SDK. Check your connection.");
      return;
    }
    const { data: order } = await custApi.post(endpoint, body || {});
    const rzp = new window.Razorpay({
      key: order.key_id,
      amount: order.amount,
      currency: order.currency,
      name: "Rescigo Health",
      description: `Invoice ${order.invoice_no}`,
      order_id: order.order_id,
      prefill: order.prefill || {},
      notes: order.notes || {},
      theme: { color: "#D91F1F" },
      modal: {
        ondismiss: () => {
          setPayingId(null); setPayingAll(false);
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
        } catch (e) { toast.error(formatErr(e)); }
        finally { setPayingId(null); setPayingAll(false); }
      },
    });
    rzp.on("payment.failed", (resp) => {
      toast.error(`Payment failed: ${resp?.error?.description || "unknown"}`);
      setPayingId(null); setPayingAll(false);
    });
    rzp.open();
  };

  const payInvoiceRzp = async (inv) => {
    setPayingId(inv.id); setChooserOpen(null);
    try {
      await razorpayCheckout({
        endpoint: "/payments/razorpay/order",
        body: { invoice_id: inv.id },
        invId: inv.id,
      });
    } catch (e) { toast.error(formatErr(e)); setPayingId(null); }
  };
  const payAllRzp = async () => {
    setPayingAll(true); setChooserOpen(null);
    try {
      await razorpayCheckout({ endpoint: "/payments/razorpay/pay-all-order" });
    } catch (e) { toast.error(formatErr(e)); setPayingAll(false); }
  };

  // ────────────────────────────────────────────────────────────
  // UPI flow — open device UPI app + manual txn ID entry
  // ────────────────────────────────────────────────────────────
  const openUpiApp = ({ amount, invoiceIds, invoiceLabel }) => {
    if (!upiCfg.vpa) {
      toast.error("UPI ID not configured yet. Please use Razorpay instead.");
      return;
    }
    const tr = `RSG${Date.now().toString(36).toUpperCase()}`;
    const params = new URLSearchParams({
      pa: upiCfg.vpa,
      pn: upiCfg.payee_name,
      am: Number(amount).toFixed(2),
      cu: "INR",
      tn: `Rescigo ${invoiceLabel}`,
      tr,
    });
    const upiUrl = `upi://pay?${params.toString()}`;
    // On mobile this opens the UPI app picker; on desktop it does nothing —
    // in that case the user can copy the VPA + amount and pay from their phone.
    window.location.href = upiUrl;
    setManualUpi({ amount, invoiceIds, invoiceLabel, tr });
    setChooserOpen(null);
    toast.message("Complete payment in your UPI app, then come back to submit the transaction ID.");
  };

  const copy = (text) => {
    navigator.clipboard?.writeText(text);
    toast.success("Copied");
  };

  return (
    <div className="font-body" data-testid="me-dues">
      <MePageTitle
        eyebrow="Rescigo · Dues"
        title="Invoices & payments"
        subtitle="Pay in one shot or invoice-by-invoice — UPI, cards, wallet."
      />

      {/* Total owing banner + Pay full amount */}
      <MeSection className="mt-2">
        <div className={`rounded-3xl p-5 relative overflow-hidden shadow-[0_20px_50px_rgba(15,31,12,0.14)] ${
          totalDue > 0
            ? "bg-gradient-to-br from-[#F97316] via-[#EA580C] to-[#C2410C] text-white"
            : "bg-gradient-to-br from-[#7F1D1D] via-[#1B3B18] to-[#DC2626] text-white"
        }`} data-testid="me-total-due">
          <div className="absolute -top-14 -right-10 w-40 h-40 rounded-full bg-white/10 blur-2xl"/>
          <div className="relative">
            <div className="text-[10px] uppercase tracking-[0.22em] text-white/80 font-bold">
              {totalDue > 0 ? "Total due" : "You're all clear"}
            </div>
            <div className="font-display font-black text-4xl mt-1 tracking-tight">₹{totalDue.toFixed(2)}</div>
            <div className="text-[12px] text-white/80 mt-1">
              {totalDue > 0
                ? `${unpaidItems.length} invoice${unpaidItems.length !== 1 ? "s" : ""} pending — clear it in one tap.`
                : "No pending dues at the moment."}
            </div>
            {totalDue > 0 && (
              <button
                data-testid="btn-pay-full"
                disabled={payingAll}
                onClick={() => setChooserOpen("all")}
                className="mt-4 h-12 px-6 rounded-full bg-white text-[#C2410C] text-[13px] font-bold inline-flex items-center gap-2 shadow-md active:scale-[0.97] transition-transform disabled:opacity-60">
                {payingAll ? <CircleNotch size={16} className="animate-spin"/> : <CreditCard size={16} weight="bold"/>}
                {payingAll ? "Opening…" : `Pay full ₹${totalDue.toFixed(2)}`}
                <ArrowRight size={14} weight="bold"/>
              </button>
            )}
          </div>
        </div>
      </MeSection>

      {pendingTotal > 0 && (
        <MeSection className="mt-4">
          <div className="rounded-2xl border border-[#FDE68A] bg-[#FEF3C7] p-4 flex items-start gap-3" data-testid="pending-verif-banner">
            <div className="w-10 h-10 rounded-xl bg-[#FEF3C7] border border-[#FDE68A] flex items-center justify-center shrink-0">
              <ShieldCheck size={18} color="#B45309" weight="fill"/>
            </div>
            <div className="text-[13px] text-[#78350F]">
              <div className="font-display font-bold">₹{pendingTotal.toFixed(2)} under UPI verification</div>
              <div className="text-[11px] mt-0.5 text-[#92400E]">You submitted a UPI transaction ID; our team usually verifies within 4 working hours.</div>
            </div>
          </div>
        </MeSection>
      )}

      {loading && <div className="px-5 mt-4 text-xs text-[#9CA3AF]">Loading…</div>}
      {!loading && items.length === 0 && (
        <MeSection className="mt-4">
          <MeEmpty icon={Receipt} title="No invoices yet"
                    subtitle="Your invoices will appear here once your first pickup happens."/>
        </MeSection>
      )}

      <MeSection className="mt-4">
      <MeStagger className="space-y-2" stagger={40} testid="me-inv-list">
        {items.map((inv) => (
          <div key={inv.id} className="bg-white border border-green-900/5 rounded-2xl shadow-[0_8px_24px_rgba(15,31,12,0.04)] p-4" data-testid={`me-inv-${inv.id}`}>
            <div className="flex items-start gap-3">
              <div className={`w-11 h-11 rounded-xl flex items-center justify-center shrink-0 ${inv.payment_status === "paid" ? "bg-[#FEE2E2]" : "bg-[#FEE7D5]"}`}>
                {inv.payment_status === "paid"
                  ? <CheckCircle size={18} color="#DC2626" weight="fill" />
                  : <Warning size={16} color="#C25D38" weight="fill" />}
              </div>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono font-medium text-sm">{inv.invoice_no}</span>
                  <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded ${STATUS_STYLE[inv.payment_status] || STATUS_STYLE.unpaid}`}>
                    {STATUS_LABEL[inv.payment_status] || inv.payment_status}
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
                    onClick={() => setChooserOpen(inv)}
                    className="mt-3 inline-flex items-center gap-2 h-9 px-4 rounded-md bg-[#DC2626] hover:bg-[#B91C1C] text-white text-xs font-medium disabled:opacity-60"
                  >
                    <CreditCard size={14} weight="bold" />
                    {payingId === inv.id ? "Opening…" : `Pay ₹${(inv.total || 0).toFixed(2)}`}
                  </button>
                )}
                {inv.payment_status === "pending_verification" && (
                  <div className="mt-2 text-[10px] text-[#7A5A18] flex items-center gap-1">
                    <ShieldCheck size={11}/> UPI txn under verification — you'll be notified once approved.
                  </div>
                )}
                {inv.payment_status === "paid" && (inv.razorpay_payment_id || inv.upi_txn_id) && (
                  <div className="mt-2 text-[10px] text-[#DC2626] font-mono break-all">
                    Paid · {inv.razorpay_payment_id || inv.upi_txn_id}
                  </div>
                )}
              </div>
              <button
                data-testid={`me-inv-pdf-${inv.id}`}
                onClick={() => downloadPdf(inv)}
                className="self-start p-2 rounded-md hover:bg-[#F7F6F2] text-[#DC2626]"
                title="Download PDF"
              ><Download size={16} /></button>
            </div>
          </div>
        ))}
      </MeStagger>
      </MeSection>

      {myManual.length > 0 && (
        <MeSection className="mt-6">
          <div className="text-[10px] uppercase tracking-[0.22em] text-[#9CA3AF] font-bold mb-2">My UPI submissions</div>
          <div className="space-y-1.5">
            {myManual.slice(0, 5).map((m) => (
              <div key={m.id} className="bg-white border border-[#E5E2D9] rounded p-3 text-xs flex items-center justify-between">
                <div>
                  <div className="font-mono">{m.upi_txn_id}</div>
                  <div className="text-[10px] text-[#8A8780]">
                    ₹{Number(m.amount).toFixed(2)} · {new Date(m.submitted_at).toLocaleDateString()}
                  </div>
                </div>
                <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.18em] rounded ${
                  m.status === "verified" ? STATUS_STYLE.paid :
                  m.status === "rejected" ? STATUS_STYLE.unpaid :
                  STATUS_STYLE.pending_verification
                }`}>{m.status.replace("_", " ")}</span>
              </div>
            ))}
          </div>
        </MeSection>
      )}

      <div className="text-[11px] text-center text-[#8A8780] pt-2 space-y-1">
        <div>Powered by Razorpay · UPI · Cards · Netbanking · Wallets</div>
        {rzpMode === "live" && (
          <div className="inline-block px-2 py-0.5 rounded bg-[#FBE7DD] text-[#7A2E18] text-[10px] uppercase tracking-[0.2em]" data-testid="rzp-live-badge">
            Live mode · real charges apply
          </div>
        )}
      </div>

      {/* Payment-method chooser modal */}
      {chooserOpen && (
        <PaymentMethodChooser
          target={chooserOpen}
          totalDue={totalDue}
          unpaidItems={unpaidItems}
          upiCfg={upiCfg}
          onClose={() => setChooserOpen(null)}
          onRazorpay={() => chooserOpen === "all" ? payAllRzp() : payInvoiceRzp(chooserOpen)}
          onUpi={openUpiApp}
          copy={copy}
        />
      )}

      {/* Manual UPI transaction-ID form */}
      {manualUpi && (
        <ManualUpiForm
          data={manualUpi}
          upiCfg={upiCfg}
          onClose={() => setManualUpi(null)}
          onSubmitted={() => { setManualUpi(null); load(); }}
        />
      )}
    </div>
  );
}


// ═════════════════════════════════════════════════════════════
function PaymentMethodChooser({ target, totalDue, unpaidItems, upiCfg, onClose, onRazorpay, onUpi, copy }) {
  const isBundle = target === "all";
  const amount = isBundle ? totalDue : (target.total || 0);
  const invoiceLabel = isBundle
    ? `${unpaidItems.length} invoices`
    : target.invoice_no;
  const invoiceIds = isBundle ? unpaidItems.map(i => i.id) : [target.id];

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-end sm:items-center justify-center p-3"
         onClick={onClose}
         data-testid="pay-method-chooser">
      <div onClick={e => e.stopPropagation()}
           className="bg-white rounded-t-2xl sm:rounded-2xl w-full max-w-md p-6 pb-8 relative">
        <button onClick={onClose} className="absolute top-3 right-3 p-1.5 rounded-full hover:bg-slate-100">
          <X size={16}/>
        </button>
        <div className="text-[10px] uppercase tracking-[0.25em] text-[#8A8780]">Pay</div>
        <div className="font-heading text-2xl mt-1">₹{amount.toFixed(2)}</div>
        <div className="text-xs text-[#5C5A55]">{invoiceLabel}</div>

        <div className="mt-6 space-y-2">
          <MethodBtn
            testid="pm-razorpay"
            onClick={onRazorpay}
            icon={<CreditCard size={18} weight="fill" color="#0B2B66"/>}
            title="Cards, UPI, Netbanking, Wallets"
            subtitle="Instant · auto-verified"
            highlight/>
          <MethodBtn
            testid="pm-upi-app"
            onClick={() => onUpi({ amount, invoiceIds, invoiceLabel })}
            icon={<WhatsappLogo size={18} weight="fill" color="#25D366"/>}
            title="Open UPI app · GPay / PhonePe / Paytm"
            subtitle="Pay directly then enter transaction ID"/>
        </div>

        {upiCfg.vpa && (
          <div className="mt-4 p-3 rounded-md border border-dashed border-[#E5E2D9] bg-[#F7F6F2] text-xs">
            <div className="flex items-center gap-1 text-[#5C5A55] uppercase tracking-[0.2em] text-[9px] mb-1">
              <Info size={10}/> Or pay to this UPI ID manually
            </div>
            <div className="flex items-center justify-between font-mono text-sm">
              <span data-testid="vpa-display">{upiCfg.vpa}</span>
              <button data-testid="copy-vpa" onClick={() => copy(upiCfg.vpa)}
                      className="inline-flex items-center gap-1 text-[#DC2626] text-xs">
                <Copy size={12}/> Copy
              </button>
            </div>
            <div className="text-[10px] text-[#8A8780] mt-1">
              After paying, click "Open UPI app" above and submit the transaction ID for verification.
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function MethodBtn({ onClick, icon, title, subtitle, highlight, testid }) {
  return (
    <button onClick={onClick} data-testid={testid}
            className={`w-full flex items-center gap-3 text-left p-4 rounded-lg border transition ${
              highlight
                ? "border-[#DC2626] bg-[#EFF3EE] hover:bg-[#DCEDD3]"
                : "border-[#E5E2D9] bg-white hover:bg-slate-50"
            }`}>
      <div className="w-10 h-10 rounded-md bg-white ring-1 ring-[#E5E2D9] flex items-center justify-center">
        {icon}
      </div>
      <div className="flex-1 min-w-0">
        <div className="text-sm font-medium text-slate-900">{title}</div>
        <div className="text-[11px] text-[#5C5A55] mt-0.5">{subtitle}</div>
      </div>
      <ArrowRight size={14} className="text-[#8A8780]"/>
    </button>
  );
}


// ═════════════════════════════════════════════════════════════
function ManualUpiForm({ data, upiCfg, onClose, onSubmitted }) {
  const [txn, setTxn] = useState("");
  const [app, setApp] = useState("gpay");
  const [payerUpi, setPayerUpi] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    if (!txn.trim() || txn.trim().length < 6) {
      toast.error("Please enter the UPI transaction ID (at least 6 chars)");
      return;
    }
    setBusy(true);
    try {
      await custApi.post("/payments/razorpay/manual-upi", {
        invoice_ids: data.invoiceIds,
        amount: data.amount,
        upi_txn_id: txn.trim(),
        upi_app: app,
        payer_upi_id: payerUpi.trim() || null,
        note: note.trim() || null,
      });
      toast.success("Submitted — we'll verify within 4 hours");
      onSubmitted();
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-end sm:items-center justify-center p-3"
         onClick={onClose}
         data-testid="manual-upi-form">
      <div onClick={e => e.stopPropagation()}
           className="bg-white rounded-t-2xl sm:rounded-2xl w-full max-w-md p-6 relative">
        <button onClick={onClose} className="absolute top-3 right-3 p-1.5 rounded-full hover:bg-slate-100"><X size={16}/></button>
        <div className="text-[10px] uppercase tracking-[0.25em] text-[#8A8780]">Verify UPI payment</div>
        <div className="font-heading text-xl mt-1">Enter transaction ID</div>
        <div className="text-xs text-[#5C5A55] mt-1">
          Paid ₹{data.amount.toFixed(2)} for <span className="font-medium">{data.invoiceLabel}</span>?
          Enter the transaction ID from your UPI app so our team can verify.
        </div>

        <form onSubmit={submit} className="mt-5 space-y-3.5">
          <FormField label="UPI transaction / reference ID" required
                      value={txn} onChange={setTxn}
                      placeholder="e.g. 305412345678"
                      testid="upi-txn-id"/>
          <div>
            <span className="block text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-1.5">Which app did you use?</span>
            <div className="grid grid-cols-4 gap-1.5">
              {[
                { k: "gpay", l: "GPay" },
                { k: "phonepe", l: "PhonePe" },
                { k: "paytm", l: "Paytm" },
                { k: "other", l: "Other" },
              ].map(o => (
                <button type="button" key={o.k}
                        onClick={() => setApp(o.k)}
                        data-testid={`upi-app-${o.k}`}
                        className={`h-9 px-2 rounded-md text-xs border ${
                          app === o.k
                            ? "border-[#DC2626] bg-[#EFF3EE] text-[#DC2626] font-medium"
                            : "border-[#E5E2D9] bg-white text-[#5C5A55]"
                        }`}>{o.l}</button>
              ))}
            </div>
          </div>
          <FormField label="Your UPI ID (optional)" value={payerUpi} onChange={setPayerUpi}
                      placeholder="you@upi"
                      testid="upi-payer-id"/>
          <FormField label="Note (optional)" value={note} onChange={setNote}
                      placeholder="Anything we should know?"
                      testid="upi-note"/>

          <div className="rounded-md bg-[#EFF3EE] border border-[#FEE2E2] p-3 flex items-start gap-2 text-xs text-[#7F1D1D]">
            <ShieldCheck size={14} color="#DC2626" weight="fill"/>
            <div>
              We'll verify your payment against our bank UPI logs and update
              your invoice to Paid. If we can't find the transaction, the
              invoice returns to unpaid so you can retry.
            </div>
          </div>

          <button type="submit" disabled={busy}
                  data-testid="upi-submit"
                  className="w-full h-11 rounded-md bg-[#DC2626] hover:bg-[#B91C1C] text-white text-sm font-semibold disabled:opacity-60">
            {busy ? "Submitting…" : "Submit for verification"}
          </button>
        </form>
      </div>
    </div>
  );
}

function FormField({ label, value, onChange, placeholder, required, testid }) {
  return (
    <label className="block">
      <span className="block text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-1.5">
        {label}{required && " *"}
      </span>
      <input value={value} onChange={e => onChange(e.target.value)}
             placeholder={placeholder} required={required}
             data-testid={testid}
             className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm focus:border-[#DC2626] focus:ring-1 focus:ring-[#DC2626] outline-none"/>
    </label>
  );
}
