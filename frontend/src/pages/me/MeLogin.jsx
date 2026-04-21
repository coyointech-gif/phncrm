import React, { useState } from "react";
import { useNavigate, Navigate, Link } from "react-router-dom";
import { toast } from "sonner";
import { Leaf, Phone, ShieldCheck, ArrowRight } from "@phosphor-icons/react";
import { custApi, formatErr } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";

export default function MeLogin() {
  const { customer, login } = useCustAuth();
  const nav = useNavigate();
  const [step, setStep] = useState(1);
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [devOtp, setDevOtp] = useState("");
  const [loading, setLoading] = useState(false);

  if (customer) return <Navigate to="/me" replace />;

  const sendOtp = async (e) => {
    e.preventDefault();
    if (!/^\d{6,15}$/.test(phone.trim())) { toast.error("Enter a valid phone"); return; }
    setLoading(true);
    try {
      const r = await custApi.post("/public/customer/login/otp", { phone: phone.trim() });
      setDevOtp(r.data.dev_otp || "");
      setStep(2);
      toast.success("OTP sent");
    } catch (e) { toast.error(formatErr(e)); }
    setLoading(false);
  };

  const verify = async (e) => {
    e.preventDefault();
    if (otp.length !== 6) { toast.error("Enter 6-digit OTP"); return; }
    setLoading(true);
    try {
      await login(phone.trim(), otp.trim());
      toast.success("Welcome back");
      nav("/me");
    } catch (e) { toast.error(formatErr(e)); }
    setLoading(false);
  };

  return (
    <div className="min-h-screen bg-[#F7F6F2] flex flex-col" data-testid="me-login">
      <div className="flex-1 flex items-center justify-center px-5 py-10">
        <div className="w-full max-w-sm">
          <div className="flex items-center gap-3 mb-8">
            <div className="w-11 h-11 rounded-md bg-[#2D5A27] flex items-center justify-center">
              <Leaf size={22} color="#FFFFFF" weight="fill" />
            </div>
            <div>
              <div className="text-[10px] uppercase tracking-[0.24em] text-[#8A8780]">Rescigo Health</div>
              <div className="font-heading text-xl leading-tight text-[#1A1A1A]">My account</div>
            </div>
          </div>

          <div className="bg-white rounded-lg border border-[#E5E2D9] p-6 shadow-sm">
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780] mb-2">
              {step === 1 ? "Step 1 · Your phone" : "Step 2 · Verify"}
            </div>

            {step === 1 ? (
              <form onSubmit={sendOtp} className="space-y-4" data-testid="me-login-phone-form">
                <div className="relative">
                  <Phone size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]" />
                  <input
                    data-testid="me-phone"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))}
                    placeholder="e.g. 9123456789"
                    autoFocus
                    inputMode="numeric"
                    className="w-full h-12 pl-10 pr-3 border border-[#E5E2D9] rounded-md text-[15px] font-mono"
                  />
                </div>
                <button
                  data-testid="me-send-otp"
                  disabled={loading}
                  type="submit"
                  className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2"
                >
                  {loading ? "Sending…" : "Send OTP"} <ArrowRight size={14} weight="bold" />
                </button>
                <div className="text-xs text-[#8A8780] text-center">
                  We'll send a 6-digit code to your registered number.
                </div>
              </form>
            ) : (
              <form onSubmit={verify} className="space-y-4" data-testid="me-login-otp-form">
                <div className="text-sm text-[#5C5A55]">
                  Code sent to <span className="font-mono font-medium text-[#1A1A1A]">{phone}</span>
                  <button type="button" onClick={() => setStep(1)} className="ml-2 text-[#2D5A27] text-xs underline">change</button>
                </div>
                {devOtp && (
                  <div className="text-[11px] bg-[#F9E4B7] border border-[#E5E2D9] rounded p-2 text-[#7A5A11]">
                    DEV mode OTP: <span className="font-mono font-semibold">{devOtp}</span>
                  </div>
                )}
                <div className="relative">
                  <ShieldCheck size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]" />
                  <input
                    data-testid="me-otp"
                    value={otp}
                    onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                    placeholder="6-digit code"
                    autoFocus
                    inputMode="numeric"
                    maxLength={6}
                    className="w-full h-12 pl-10 pr-3 border border-[#E5E2D9] rounded-md text-center text-[18px] font-mono tracking-[0.4em]"
                  />
                </div>
                <button
                  data-testid="me-verify-otp"
                  disabled={loading || otp.length !== 6}
                  type="submit"
                  className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium"
                >
                  {loading ? "Verifying…" : "Verify & continue"}
                </button>
              </form>
            )}
          </div>

          <div className="mt-6 text-center text-xs text-[#5C5A55]">
            Don't have an account yet?{" "}
            <Link to="/register" className="text-[#2D5A27] font-medium underline">Sign up</Link>
          </div>
          <div className="mt-2 text-center text-xs text-[#8A8780]">
            Staff?{" "}
            <Link to="/login" className="underline">Admin login</Link>
          </div>
        </div>
      </div>
    </div>
  );
}
