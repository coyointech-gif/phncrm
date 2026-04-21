import React, { useState } from "react";
import { useNavigate, Navigate, Link } from "react-router-dom";
import { toast } from "sonner";
import { Truck, Phone, ShieldCheck, ArrowRight } from "@phosphor-icons/react";
import { staffApi, formatStaffErr } from "../../lib/staffApi";
import { useStaffAuth } from "../../lib/staffAuth";

export default function StaffLogin() {
  const { staff, login } = useStaffAuth();
  const nav = useNavigate();
  const [step, setStep] = useState(1);
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [devOtp, setDevOtp] = useState("");
  const [loading, setLoading] = useState(false);

  if (staff) return <Navigate to="/staff-app" replace />;

  const sendOtp = async (e) => {
    e.preventDefault();
    if (!/^\d{6,15}$/.test(phone.trim())) { toast.error("Enter a valid phone"); return; }
    setLoading(true);
    try {
      const r = await staffApi.post("/public/staff/login/otp", { phone: phone.trim() });
      setDevOtp(r.data.dev_otp || "");
      setStep(2);
      toast.success("OTP sent");
    } catch (e) { toast.error(formatStaffErr(e)); }
    setLoading(false);
  };

  const verify = async (e) => {
    e.preventDefault();
    if (otp.length !== 6) { toast.error("Enter 6-digit OTP"); return; }
    setLoading(true);
    try {
      await login(phone.trim(), otp.trim());
      toast.success("Signed in");
      nav("/staff-app");
    } catch (e) { toast.error(formatStaffErr(e)); }
    setLoading(false);
  };

  return (
    <div className="min-h-screen bg-[#0F1F0C] text-white flex flex-col" data-testid="staff-login">
      <div className="flex-1 flex items-center justify-center px-5 py-10">
        <div className="w-full max-w-sm">
          <div className="flex items-center gap-3 mb-8">
            <div className="w-12 h-12 rounded-md bg-[#2D5A27] flex items-center justify-center">
              <Truck size={22} color="#FFFFFF" weight="fill" />
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-[0.24em] text-white/60">Rescigo · Field app</div>
              <div className="font-heading text-xl leading-tight">Staff sign-in</div>
            </div>
          </div>

          <div className="bg-white/5 backdrop-blur rounded-lg border border-white/10 p-6">
            <div className="text-[11px] uppercase tracking-[0.2em] text-white/50 mb-2">
              {step === 1 ? "Step 1 · Your phone" : "Step 2 · OTP"}
            </div>
            {step === 1 ? (
              <form onSubmit={sendOtp} className="space-y-4" data-testid="staff-login-phone-form">
                <div className="relative">
                  <Phone size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-white/50" />
                  <input
                    data-testid="staff-phone"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))}
                    placeholder="9000000003"
                    autoFocus
                    inputMode="numeric"
                    className="w-full h-12 pl-10 pr-3 bg-white/10 border border-white/15 rounded-md text-[15px] font-mono text-white placeholder-white/40 focus:outline-none focus:border-[#D4E0D1]/60"
                  />
                </div>
                <button
                  data-testid="staff-send-otp"
                  disabled={loading}
                  type="submit"
                  className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2"
                >
                  {loading ? "Sending…" : "Send OTP"} <ArrowRight size={14} weight="bold" />
                </button>
                <div className="text-xs text-white/50 text-center">
                  Your device will be bound on first login.
                </div>
              </form>
            ) : (
              <form onSubmit={verify} className="space-y-4" data-testid="staff-login-otp-form">
                <div className="text-sm text-white/70">
                  Code sent to <span className="font-mono font-medium text-white">{phone}</span>
                  <button type="button" onClick={() => setStep(1)} className="ml-2 text-[#D4E0D1] text-xs underline">change</button>
                </div>
                {devOtp && (
                  <div className="text-[11px] bg-[#F9E4B7]/15 border border-[#F9E4B7]/30 rounded p-2 text-[#F9E4B7]">
                    DEV OTP: <span className="font-mono font-semibold">{devOtp}</span>
                  </div>
                )}
                <div className="relative">
                  <ShieldCheck size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-white/50" />
                  <input
                    data-testid="staff-otp"
                    value={otp}
                    onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                    placeholder="6-digit code"
                    autoFocus
                    inputMode="numeric"
                    maxLength={6}
                    className="w-full h-12 pl-10 pr-3 bg-white/10 border border-white/15 rounded-md text-center text-[18px] font-mono tracking-[0.4em] text-white"
                  />
                </div>
                <button
                  data-testid="staff-verify-otp"
                  disabled={loading || otp.length !== 6}
                  type="submit"
                  className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium"
                >
                  {loading ? "Verifying…" : "Sign in"}
                </button>
              </form>
            )}
          </div>

          <div className="mt-6 text-center text-xs text-white/50">
            Not staff? <Link to="/me/login" className="text-[#D4E0D1] underline">Customer app</Link> ·{" "}
            <Link to="/login" className="text-[#D4E0D1] underline">Admin</Link>
          </div>
        </div>
      </div>
    </div>
  );
}
