import React, { useState } from "react";
import { useNavigate, Navigate } from "react-router-dom";
import { toast } from "sonner";
import { Lock, ShieldCheck } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr, isPartnerAuthed } from "../../lib/partnerApi";

const Field = ({ id, label, value, onChange }) => (
  <label className="block">
    <span className="text-xs font-semibold uppercase tracking-wider text-[#6B7280]">{label}</span>
    <div className="mt-1.5 flex items-center gap-2 rounded-xl border border-[#E5E7EB] px-3 focus-within:border-[#DC2626]">
      <Lock size={16} className="text-[#9CA3AF]" />
      <input data-testid={id} type="password" value={value} onChange={(e) => onChange(e.target.value)}
        className="w-full py-3 outline-none text-sm bg-transparent" />
    </div>
  </label>
);

export default function PartnerChangePassword() {
  const nav = useNavigate();
  const [cur, setCur] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  if (!isPartnerAuthed()) return <Navigate to="/service-partner/login" replace />;

  const submit = async (e) => {
    e.preventDefault();
    if (pw.length < 8) return toast.error("New password must be at least 8 characters");
    if (pw !== pw2) return toast.error("New passwords do not match");
    if (pw === cur) return toast.error("Choose a password different from the temporary one");
    setBusy(true);
    try {
      await partnerApi.post("/service-partners/me/change-password", { current_password: cur, new_password: pw });
      toast.success("Password updated");
      nav("/service-partner/dashboard", { replace: true });
    } catch (err) { toast.error(fmtPartnerErr(err)); }
    setBusy(false);
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex items-center justify-center p-6" data-testid="partner-change-password">
      <form onSubmit={submit} className="w-full max-w-md bg-white rounded-2xl border border-[#E5E7EB] p-8 space-y-5 shadow-sm">
        <img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-10" />
        <div>
          <h1 className="text-2xl font-bold text-[#0B2B66]">Set a new password</h1>
          <p className="text-sm text-[#6B7280] mt-1 flex items-center gap-1.5">
            <ShieldCheck size={16} className="text-[#16A34A]" /> Your password was reset. Choose a new one to continue.
          </p>
        </div>
        <Field id="cp-current" label="Temporary password" value={cur} onChange={setCur} />
        <Field id="cp-new" label="New password" value={pw} onChange={setPw} />
        <Field id="cp-confirm" label="Confirm new password" value={pw2} onChange={setPw2} />
        <button data-testid="cp-submit" disabled={busy || !cur || !pw}
          className="w-full rounded-full bg-[#DC2626] text-white font-semibold py-3 hover:bg-[#B91C1C] transition-colors disabled:opacity-50">
          {busy ? "Saving..." : "Save and continue"}
        </button>
      </form>
    </div>
  );
}
