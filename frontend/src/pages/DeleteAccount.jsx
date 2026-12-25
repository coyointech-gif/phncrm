import React, { useState } from "react";
import { toast } from "sonner";
import { api, formatApiError } from "../lib/api";

export default function DeleteAccount() {
  const [f, setF] = useState({ phone: "", name: "", reason: "" });
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try { const r = await api.post("/public/account-deletion", f); setDone(r.data.message); }
    catch (err) { toast.error(formatApiError(err)); }
    setBusy(false);
  };
  const inp = "w-full h-11 rounded-lg border border-[#E5E2D9] px-3 text-sm focus:outline-none focus:border-[#DC2626]";
  return (
    <main className="max-w-xl mx-auto px-5 py-12 font-body" data-testid="delete-account-page">
      <a href="/" data-testid="delete-account-logo"><img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-10 mb-10"/></a>
      <h1 className="font-heading text-4xl sm:text-5xl text-[#0B1340]">Delete your Rescigo account</h1>
      <p className="mt-4 text-sm text-[#5C5A55]">This page is for customers of the Rescigo app (Rescigo Health). You can delete your account in two ways:</p>
      <ol className="mt-3 text-sm text-[#5C5A55] list-decimal pl-5 space-y-1">
        <li>In the app: open <b>Menu → Settings → Delete my account → Request deletion</b>.</li>
        <li>Or fill in the form below with the mobile number you use to log in.</li>
      </ol>
      <p className="mt-3 text-sm text-[#5C5A55]">We call you to confirm, then delete your profile, addresses, saved preferences, device alert tokens and app login within 7 days.
        Invoices and payment records are kept for up to 8 years as required by Indian tax law, then deleted.</p>
      {done ? (
        <div className="mt-8 rounded-xl bg-[#ECFDF3] border border-[#A7F3D0] p-4 text-sm text-[#065F46]" data-testid="delete-account-done">{done}</div>
      ) : (
        <form onSubmit={submit} className="mt-8 space-y-3" data-testid="delete-account-form">
          <input className={inp} placeholder="Mobile number *" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} inputMode="numeric" data-testid="delete-account-phone"/>
          <input className={inp} placeholder="Your name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="delete-account-name"/>
          <textarea className={`${inp} h-24 py-2`} placeholder="Reason (optional)" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} data-testid="delete-account-reason-web"/>
          <button type="submit" disabled={busy} className="h-11 px-6 rounded-full bg-[#DC2626] text-white font-bold text-sm disabled:opacity-60 transition-opacity" data-testid="delete-account-submit">
            {busy ? "Sending…" : "Request deletion"}</button>
        </form>
      )}
      <p className="mt-8 text-xs text-[#8A8780]">Questions? Email support@rescigo.in</p>
    </main>
  );
}
