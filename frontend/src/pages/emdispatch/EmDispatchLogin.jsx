/**
 * EmDispatchLogin — hospital-user sign-in for the Emergency Dispatch Console.
 *  Route: /emdispatch/login
 */
import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { emdApi, formatEmdError, EMD_TOKEN_KEY } from "../../lib/emdispatchApi";
import { SirenIcon, Hospital, ShieldCheck, Lock, EnvelopeSimple } from "@phosphor-icons/react";

export default function EmDispatchLogin() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const nav = useNavigate();

  const submit = async (e) => {
    e.preventDefault();
    if (!email || !password) return;
    setBusy(true);
    try {
      const r = await emdApi.post("/public/emdispatch/login", { email, password });
      localStorage.setItem(EMD_TOKEN_KEY, r.data.token);
      localStorage.setItem("rescigo_emdispatch_user", JSON.stringify(r.data.user));
      toast.success(`Signed in — ${r.data.user.hospital_name || "welcome"}`);
      nav("/emdispatch/console", { replace: true });
    } catch (err) {
      toast.error(formatEmdError(err));
    } finally { setBusy(false); }
  };

  return (
    <div className="min-h-screen grid place-items-center relative overflow-hidden"
         style={{ background: "radial-gradient(circle at 20% 10%, #1E1B4B 0%, #0F172A 55%, #020617 100%)" }}
         data-testid="emd-login">
      <div className="absolute inset-0 opacity-30 pointer-events-none"
           style={{ backgroundImage: "radial-gradient(circle at 90% 30%, rgba(220,38,38,0.35) 0%, transparent 40%)" }}/>
      <div className="relative w-full max-w-md mx-4">
        <div className="text-center mb-6">
          <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-[#DC2626] shadow-[0_10px_40px_rgba(220,38,38,0.55)] mb-3">
            <SirenIcon size={26} weight="fill" className="text-white"/>
          </div>
          <div className="font-heading text-white text-3xl leading-tight tracking-tight">
            EmDispatch
          </div>
          <div className="text-[11px] uppercase tracking-[0.28em] text-white/60 mt-1">
            AI Emergency Dispatch Intelligence
          </div>
        </div>

        <form onSubmit={submit}
              className="bg-white/95 backdrop-blur-md rounded-2xl p-6 shadow-2xl border border-white/10">
          <div className="text-[10px] uppercase tracking-[0.22em] text-slate-500 mb-4 flex items-center gap-1.5">
            <Hospital size={13} weight="duotone" className="text-[#DC2626]"/>
            Hospital dispatcher sign-in
          </div>

          <label className="block mb-3">
            <div className="text-[11px] font-semibold text-slate-500 mb-1">Email</div>
            <div className="relative">
              <EnvelopeSimple size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"/>
              <input type="email" required autoComplete="username"
                      value={email} onChange={(e) => setEmail(e.target.value)}
                      data-testid="emd-login-email"
                      placeholder="dispatcher@hospital.com"
                      className="w-full h-11 pl-9 pr-3 border border-slate-300 rounded-md text-sm focus:border-[#DC2626] outline-none"/>
            </div>
          </label>

          <label className="block mb-5">
            <div className="text-[11px] font-semibold text-slate-500 mb-1">Password</div>
            <div className="relative">
              <Lock size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"/>
              <input type="password" required autoComplete="current-password"
                      value={password} onChange={(e) => setPassword(e.target.value)}
                      data-testid="emd-login-password"
                      placeholder="••••••••"
                      className="w-full h-11 pl-9 pr-3 border border-slate-300 rounded-md text-sm focus:border-[#DC2626] outline-none"/>
            </div>
          </label>

          <button type="submit" disabled={busy}
                   data-testid="emd-login-submit"
                   className="w-full h-11 rounded-md bg-[#DC2626] hover:bg-[#B91C1C] disabled:opacity-50 text-white font-bold text-sm inline-flex items-center justify-center gap-2 shadow-[0_6px_20px_rgba(220,38,38,0.4)]">
            {busy ? "Signing in…" : (<><ShieldCheck size={13} weight="bold"/> Sign in</>)}
          </button>

          <div className="mt-4 text-[11px] text-slate-500 leading-relaxed text-center">
            Credentials are issued by the super-admin. If you can&apos;t sign in,
            reach your hospital administrator.
          </div>
        </form>
      </div>
    </div>
  );
}
