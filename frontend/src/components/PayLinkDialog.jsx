import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import QRCode from "qrcode";
import { toast } from "sonner";
import { X, Copy, WhatsappLogo, CircleNotch, CheckCircle } from "@phosphor-icons/react";

// Razorpay payment QR + WhatsApp / copy share for one invoice.
export const PayLinkDialog = ({ client, path, onClose }) => {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [img, setImg] = useState("");
  const [phone, setPhone] = useState("");
  const [sending, setSending] = useState(false);
  const notify = async () => {
    setSending(true);
    try {
      const r = await client.post(`${path}/notify`);
      toast.success(`Razorpay sent: ${r.data.sent.join(" + ").toUpperCase()}`);
    } catch (e) { toast.error(e?.response?.data?.detail || "Razorpay could not send"); }
    finally { setSending(false); }
  };

  useEffect(() => {
    client.post(path).then((r) => { setData(r.data); setPhone(r.data.wa_phone || ""); })
      .catch((e) => setErr(e?.response?.data?.detail || "Could not create payment link"));
  }, [client, path]);
  useEffect(() => {
    if (data?.qr_url) QRCode.toDataURL(data.qr_url, { width: 260, margin: 1 }).then(setImg).catch(() => {});
  }, [data]);

  const copy = async () => {
    try { await navigator.clipboard.writeText(data.payment_link_url || data.ebill_url); toast.success("Link copied"); }
    catch { toast.error("Copy blocked — long-press the link to copy"); }
  };
  const wa = data && `https://wa.me/${phone.replace(/\D/g, "")}?text=${encodeURIComponent(data.whatsapp_text)}`;

  return createPortal(
    <div className="fixed inset-0 z-[9999] bg-black/50 flex items-center justify-center p-4"
         style={{ pointerEvents: "auto" }} onClick={(e) => e.stopPropagation()} data-testid="paylink-dialog">
      <div className="bg-white rounded-2xl w-full max-w-sm p-5 relative space-y-3 text-center shadow-xl">
        <button onClick={onClose} className="absolute right-3 top-3 h-8 w-8 rounded-full hover:bg-[#F3F1EC] inline-flex items-center justify-center"
                data-testid="paylink-close" aria-label="Close"><X size={16}/></button>
        {!data && !err && <div className="py-10 text-sm text-[#5C5A55]"><CircleNotch className="animate-spin inline mr-2"/>Creating payment link…</div>}
        {err && <div className="py-8 text-sm text-[#B42318]" data-testid="paylink-error">{err}</div>}
        {data && (
          <>
            <div className="text-[11px] uppercase tracking-[0.16em] text-[#5C5A55]">{data.invoice_no}</div>
            <div className="text-3xl font-extrabold text-[#2D3033]" data-testid="paylink-amount">₹{Number(data.amount).toFixed(2)}</div>
            <div className="text-xs text-[#5C5A55]">
              {data.customer_name} · Service {data.service_date || "—"} · By {data.served_by}
            </div>
            {data.paid ? (
              <div className="py-6 text-[#2D5A27] font-semibold" data-testid="paylink-paid"><CheckCircle size={28} weight="fill" className="inline mr-1"/>Already paid</div>
            ) : (
              <>
                {img && <img src={img} alt="Payment QR" className="mx-auto rounded-lg border w-56 h-56" data-testid="paylink-qr"/>}
                <div className="text-[11px] text-[#5C5A55]">
                  {data.link_mode === "razorpay" ? "Scan to pay with Razorpay (UPI / card)" : "Scan to open the e-bill and pay online"}
                </div>
              </>
            )}
            {data.payment_link_url && (
              <a href={data.payment_link_url} target="_blank" rel="noreferrer" data-testid="paylink-url"
                 className="block text-xs font-mono text-[#0B2B66] underline break-all">{data.payment_link_url}</a>
            )}
            {data.link_error && (
              <div className="text-[11px] text-[#B42318] bg-[#FEF3F2] rounded-lg p-2" data-testid="paylink-link-error">
                Razorpay link not created: {data.link_error}
              </div>
            )}
            {data.payment_link_url && (
              <button onClick={notify} disabled={sending} data-testid="paylink-rzp-notify"
                      className="w-full h-10 rounded-lg border border-[#0B2B66] text-[#0B2B66] text-sm font-semibold disabled:opacity-50">
                {sending ? "Sending…" : "Send SMS / Email via Razorpay"}
              </button>
            )}
            <input value={phone} onChange={(e) => setPhone(e.target.value)} inputMode="tel"
                   className="w-full h-10 px-3 border border-[#E5E2D9] rounded-lg text-sm font-mono"
                   placeholder="Customer WhatsApp number" data-testid="paylink-phone"/>
            <div className="grid grid-cols-2 gap-2">
              <a href={wa} target="_blank" rel="noreferrer" data-testid="paylink-whatsapp"
                 className="h-11 rounded-lg bg-[#25D366] text-white text-sm font-semibold inline-flex items-center justify-center gap-1.5">
                <WhatsappLogo size={16} weight="fill"/>WhatsApp
              </a>
              <button onClick={copy} data-testid="paylink-copy"
                      className="h-11 rounded-lg border border-[#E5E2D9] text-sm inline-flex items-center justify-center gap-1.5">
                <Copy size={15}/>Copy link
              </button>
            </div>
          </>
        )}
        <button onClick={onClose} className="w-full h-10 rounded-lg bg-[#2D3033] text-white text-sm" data-testid="paylink-done">Close</button>
      </div>
    </div>,
    document.body,
  );
};
