import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { Trash, Megaphone } from "@phosphor-icons/react";
import { custApi } from "../../lib/customerApi";
import { formatApiError } from "../../lib/api";
import { dmy } from "../../lib/dates";

export const PromoPushToggle = () => {
  const [on, setOn] = useState(null);
  useEffect(() => { custApi.get("/me/alerts/prefs").then((r) => setOn(r.data.promo_push)).catch(() => setOn(true)); }, []);
  const flip = async () => {
    const v = !on;
    setOn(v);
    try { await custApi.put("/me/alerts/prefs", { promo_push: v }); toast.success(v ? "Offers turned on" : "Offers turned off"); }
    catch (e) { setOn(!v); toast.error(formatApiError(e)); }
  };
  if (on === null) return null;
  return (
    <button type="button" onClick={flip} className="w-full flex items-center gap-3 px-3 py-3 text-left" data-testid="pref-promo-push">
      <div className="w-10 h-10 rounded-xl bg-[#FEE2E2] text-[#DC2626] flex items-center justify-center shrink-0"><Megaphone size={18} weight="fill"/></div>
      <div className="min-w-0 flex-1">
        <div className="text-[13px] font-bold text-[#111827] leading-tight">Offers &amp; promotions</div>
        <div className="text-[11px] text-gray-500 mt-0.5">Deals and news from Rescigo on your phone</div>
      </div>
      <span className={`relative w-10 h-6 rounded-full transition-colors ${on ? "bg-[#DC2626]" : "bg-gray-200"}`}>
        <span className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${on ? "translate-x-4" : ""}`}/>
      </span>
    </button>
  );
};

export const DeleteAccountCard = () => {
  const [req, setReq] = useState(undefined);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => custApi.get("/me/account/deletion").then((r) => setReq(r.data.request)).catch(() => setReq(null));
  useEffect(() => { load(); }, []);
  const submit = async () => {
    setBusy(true);
    try { await custApi.post("/me/account/deletion", { reason }); toast.success("Deletion request sent"); setOpen(false); load(); }
    catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  const withdraw = async () => {
    try { await custApi.delete("/me/account/deletion"); toast.success("Request withdrawn"); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  if (req === undefined) return null;
  return (
    <div className="mt-6 mb-24 rounded-2xl bg-white border border-gray-100 p-4" data-testid="delete-account-card">
      <div className="flex items-center gap-2 text-[13px] font-bold text-[#111827]"><Trash size={16} className="text-[#DC2626]"/>Delete my account</div>
      {req ? (
        <div className="mt-2 text-[12px] text-gray-600" data-testid="delete-account-pending">
          Requested on {dmy(req.created_at)}. Our team will call to confirm and delete your account within 7 days.
          <button type="button" onClick={withdraw} className="ml-2 font-bold text-[#DC2626] underline" data-testid="delete-account-withdraw">Withdraw</button>
        </div>
      ) : open ? (
        <div className="mt-2 space-y-2">
          <p className="text-[12px] text-gray-600">Your profile, addresses and app login will be removed. Invoices and payment records are kept as required by law.</p>
          <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (optional)"
            className="w-full rounded-xl border border-gray-200 p-2 text-[13px]" data-testid="delete-account-reason"/>
          <div className="flex gap-2">
            <button type="button" onClick={submit} disabled={busy} className="h-9 px-4 rounded-full bg-[#DC2626] text-white text-xs font-bold disabled:opacity-60" data-testid="delete-account-confirm">
              {busy ? "Sending…" : "Request deletion"}</button>
            <button type="button" onClick={() => setOpen(false)} className="h-9 px-4 rounded-full border border-gray-200 text-xs font-bold" data-testid="delete-account-cancel">Cancel</button>
          </div>
        </div>
      ) : (
        <button type="button" onClick={() => setOpen(true)} className="mt-2 text-[12px] font-bold text-[#DC2626]" data-testid="delete-account-open">Request account deletion</button>
      )}
    </div>
  );
};
