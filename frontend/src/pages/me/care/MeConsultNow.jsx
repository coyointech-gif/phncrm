import React, { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { custApi, formatErr } from "../../../lib/customerApi";
import { BackButton } from "../../../components/BackButton";
import { payHealthBooking, PayMethodPicker } from "../../../components/payments/HealthPay";

/** /me/care/now — pick specialty → symptoms → pay → ring online doctors → first to accept joins. */
export default function MeConsultNow() {
  const nav = useNavigate();
  const [sp] = useSearchParams();
  const [meta, setMeta] = useState(null);
  const [spec, setSpec] = useState("");
  const [sym, setSym] = useState("");
  const [pay, setPay] = useState("razorpay");
  const [busy, setBusy] = useState(false);
  const [bid, setBid] = useState(sp.get("b"));
  const [st, setSt] = useState(null);

  useEffect(() => { custApi.get("/me/care/instant/meta").then((r) => setMeta(r.data)).catch(() => {}); }, []);
  useEffect(() => {
    if (!bid) return undefined;
    const tick = () => custApi.get(`/me/care/instant/${bid}`).then((r) => {
      setSt(r.data);
      if (["confirmed", "in_progress"].includes(r.data.status) && r.data.partner_id) nav(`/me/care/call/${bid}`, { replace: true });
    }).catch(() => {});
    tick();
    const id = setInterval(tick, 3000);
    return () => clearInterval(id);
  }, [bid, nav]);

  const start = async () => {
    if (!spec || sym.trim().length < 3) return toast.error("Pick a specialty and describe the problem");
    setBusy(true);
    try {
      const { data: b } = await custApi.post("/me/care/instant", { specialty: spec, symptoms: sym });
      const ok = await payHealthBooking(b, pay === "later" ? "razorpay" : pay);
      setBid(b.id);
      nav(`/me/care/now?b=${b.id}`, { replace: true });
      if (!ok) toast("Complete the payment to ring doctors");
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };
  const cancel = async () => { await custApi.post(`/me/care/instant/${bid}/cancel`).catch((e) => toast.error(formatErr(e))); };

  if (bid && st) {
    const unpaid = st.payment_status !== "paid" && st.status === "searching";
    const refunded = st.payment_status === "refunded" || ["expired", "cancelled"].includes(st.status);
    const left = st.seconds_left ?? 0;
    return (
      <div className="px-4 py-5 font-body" data-testid="consult-now-waiting">
        <BackButton fallback="/me/health" />
        <div className="mt-6 rounded-3xl bg-white border p-6 text-center">
          {refunded ? (<>
            <div className="text-lg font-semibold" data-testid="consult-now-refunded">{/patient/i.test(st.details?.cancel_reason || "") ? "You cancelled this consult" : "No doctor was free right now"}</div>
            <p className="text-sm text-[#666] mt-1">{st.payment_status === "refunded" ? `₹${st.amount} has been refunded to your Rescigo wallet.` : "This request was closed."}</p>
            <button className="mt-4 w-full py-3 rounded-full bg-[#DC2626] text-white" onClick={() => nav("/me/health/doctors?mode=teleconsult")} data-testid="consult-now-book-slot">Book the next video slot</button>
          </>) : unpaid ? (<>
            <div className="text-lg font-semibold">Payment pending</div>
            <button className="mt-4 w-full py-3 rounded-full bg-[#DC2626] text-white" data-testid="consult-now-pay-btn"
                    onClick={async () => { if (await payHealthBooking(st, "razorpay")) setSt({ ...st, payment_status: "paid" }); }}>Pay ₹{st.amount}</button>
          </>) : (<>
            <div className="mx-auto w-28 h-28 rounded-full border-8 border-[#FDECEC] border-t-[#DC2626] animate-spin" />
            <div className="text-lg font-semibold mt-4" data-testid="consult-now-searching">Ringing {st.details?.specialty} doctors…</div>
            <p className="text-sm text-[#666] mt-1">The first doctor to accept joins you. Auto-refund if no one accepts in <b data-testid="consult-now-seconds-left">{Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</b>.</p>
            <button className="mt-4 text-sm text-[#DC2626] underline" onClick={cancel} data-testid="consult-now-cancel">Cancel and refund</button>
          </>)}
        </div>
      </div>
    );
  }

  return (
    <div className="px-4 py-5 font-body pb-24" data-testid="consult-now-page">
      <BackButton fallback="/me/health" />
      <h1 className="text-2xl font-semibold mt-3">Talk to a doctor now</h1>
      <p className="text-sm text-[#666]">{meta ? `${meta.online_total} doctors online · paid before the call` : "Loading…"}</p>
      {meta && !meta.enabled && <div className="mt-4 p-4 rounded-2xl bg-amber-50 text-sm" data-testid="consult-now-off">Consult now is not available right now.</div>}
      <div className="grid grid-cols-2 gap-2 mt-4">
        {meta?.specialties.map((s) => (
          <button key={s.name} type="button" onClick={() => setSpec(s.name)} data-testid={`specialty-${s.name.toLowerCase().replace(/\W+/g, "-")}`}
                  className={`p-3 rounded-2xl border text-left transition-colors ${spec === s.name ? "border-[#DC2626] bg-[#FDECEC]" : "bg-white"}`}>
            <div className="text-sm font-medium">{s.name}</div>
            <div className="text-xs text-[#666]">₹{s.fee} · {s.online} online</div>
          </button>
        ))}
      </div>
      <textarea value={sym} onChange={(e) => setSym(e.target.value)} rows={3} placeholder="Describe the problem (e.g. fever since 2 days)"
                className="w-full mt-4 p-3 rounded-2xl border text-sm" data-testid="consult-now-symptoms" />
      <PayMethodPicker value={pay} onChange={setPay} testPrefix="consult-now" />
      <button disabled={busy || !meta?.enabled} onClick={start} data-testid="consult-now-start"
              className="mt-5 w-full py-3.5 rounded-full bg-[#DC2626] text-white font-medium disabled:opacity-50">
        {busy ? "Please wait…" : `Pay & find a doctor${spec ? ` · ₹${meta.specialties.find((s) => s.name === spec)?.fee}` : ""}`}
      </button>
    </div>
  );
}
