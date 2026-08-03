import React, { useState } from "react";
import { useNavigate, Navigate, Link } from "react-router-dom";
import { toast } from "sonner";
import { Leaf, Phone, LockKey, ShieldCheck, ArrowRight, KeyReturn } from "@phosphor-icons/react";
import { custApi, formatErr } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";

// Iter 138 — MeLogin flow:
//   default   → phone → PIN (everyday login)
//   otp mode  → phone → OTP  (for accounts without a PIN yet OR PIN reset)
//
// The user can toggle to OTP mode via "Forgot passcode?" link. When
// PIN login fails with `no_pin_set` (older account), we auto-fall back
// to OTP.
export default function MeLogin() {
  const { customer, loginPin, loginOtp } = useCustAuth();
  const nav = useNavigate();
  const [mode, setMode] = useState("pin");   // "pin" | "otp"
  const [step, setStep] = useState(1);       // 1 = phone, 2 = code
  const [phone, setPhone] = useState("");
  const [pin, setPin] = useState("");
  const [otp, setOtp] = useState("");
  const [devOtp, setDevOtp] = useState("");
  const [loading, setLoading] = useState(false);

  if (customer) return <Navigate to="/me" replace />;

  const sendOtp = async () => {
    setLoading(true);
    try {
      const r = await custApi.post("/public/customer/login/otp", { phone: phone.trim() });
      setDevOtp(r.data.dev_otp || "");
      setStep(2);
      toast.success(r.data.dev_otp ? `Demo OTP: ${r.data.dev_otp}` : "OTP sent");
    } catch (e) { toast.error(formatErr(e)); }
    setLoading(false);
  };

  const submitPhone = async (e) => {
    e.preventDefault();
    if (!/^\d{6,15}$/.test(phone.trim())) { toast.error("Enter a valid phone"); return; }
    if (mode === "otp") {
      await sendOtp();
    } else {
      setStep(2);
    }
  };

  const submitCode = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      if (mode === "pin") {
        if (pin.length !== 6) throw new Error("Enter 6-digit passcode");
        await loginPin(phone.trim(), pin);
      } else {
        if (otp.length !== 6) throw new Error("Enter 6-digit OTP");
        await loginOtp(phone.trim(), otp.trim());
      }
      toast.success("Welcome back");
      nav("/me");
    } catch (e) {
      const detail = e?.response?.data?.detail;
      // Older account → auto-switch to OTP mode.
      if (detail && typeof detail === "object" && detail.code === "no_pin_set") {
        toast.info(detail.message || "Please login with OTP once and set your passcode");
        setMode("otp");
        setPin("");
        await sendOtp();
      } else {
        toast.error(formatErr(e));
      }
    }
    setLoading(false);
  };

  const switchToOtp = () => {
    setMode("otp");
    setPin("");
    setOtp("");
    setStep(1);
    setDevOtp("");
  };

  return (
    <div className="min-h-screen bg-[#F7F6F2] flex flex-col" data-testid="me-login">
      <div className="flex-1 flex items-center justify-center px-5 py-10">
        <div className="w-full max-w-sm">
          <div className="flex items-center gap-3 mb-8">
            <img src="/brand/rescigo-mark-128.png" alt="Rescigo"
                  className="w-11 h-11 rounded-md object-contain bg-white ring-1 ring-[#E5E2D9] p-1"/>
            <div>
              <div className="text-[10px] uppercase tracking-[0.24em] text-[#8A8780]">Rescigo Health</div>
              <div className="font-heading text-xl leading-tight text-[#1A1A1A]">My account</div>
            </div>
          </div>

          <div className="bg-white rounded-lg border border-[#E5E2D9] p-6 shadow-sm">
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780] mb-2">
              {step === 1 ? "Step 1 · Your phone"
                          : (mode === "pin" ? "Step 2 · Enter passcode"
                                             : "Step 2 · Verify OTP")}
            </div>

            {step === 1 ? (
              <form onSubmit={submitPhone} className="space-y-4" data-testid="me-login-phone-form">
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
                  data-testid="me-continue"
                  disabled={loading}
                  type="submit"
                  className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2"
                >
                  {loading ? "Please wait…" : "Continue"} <ArrowRight size={14} weight="bold" />
                </button>
                <div className="text-xs text-[#8A8780] text-center leading-relaxed">
                  {mode === "pin"
                    ? "We'll ask for your 6-digit passcode next."
                    : "We'll send a 6-digit OTP to your phone."}
                </div>
              </form>
            ) : mode === "pin" ? (
              <form onSubmit={submitCode} className="space-y-4" data-testid="me-login-pin-form">
                <div className="text-sm text-[#5C5A55]">
                  Logging in as <span className="font-mono font-medium text-[#1A1A1A]">{phone}</span>
                  <button type="button" onClick={() => setStep(1)} className="ml-2 text-[#2D5A27] text-xs underline">change</button>
                </div>
                <div>
                  <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">
                    Passcode
                  </label>
                  <div className="relative">
                    <LockKey size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]"/>
                    <input
                      data-testid="me-pin"
                      type="password"
                      value={pin}
                      onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
                      placeholder="••••••"
                      autoFocus
                      inputMode="numeric"
                      maxLength={6}
                      className="w-full h-16 pl-10 pr-3 border-2 border-[#2D5A27] rounded-md text-center text-3xl font-mono tracking-[0.5em] focus:outline-none focus:ring-2 focus:ring-[#2D5A27]/40"
                    />
                  </div>
                </div>
                <button
                  data-testid="me-login-pin"
                  disabled={loading || pin.length !== 6}
                  type="submit"
                  className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium"
                >
                  {loading ? "Verifying…" : "Log in"}
                </button>
                <button type="button" onClick={switchToOtp}
                        data-testid="me-forgot-pin"
                        className="w-full text-xs text-[#2D5A27] underline inline-flex items-center justify-center gap-1">
                  <KeyReturn size={12}/>Forgot passcode? Log in with OTP
                </button>
              </form>
            ) : (
              <form onSubmit={submitCode} className="space-y-4" data-testid="me-login-otp-form">
                <div className="text-sm text-[#5C5A55]">
                  Code sent to <span className="font-mono font-medium text-[#1A1A1A]">{phone}</span>
                  <button type="button" onClick={() => setStep(1)} className="ml-2 text-[#2D5A27] text-xs underline">change</button>
                </div>
                {devOtp && (
                  <div className="p-3 rounded-md bg-[#F9E4B7] border border-[#E5C978] text-center">
                    <div className="text-[10px] uppercase tracking-[0.2em] text-[#7A5A11] font-semibold">
                      Demo mode · your OTP is
                    </div>
                    <div className="mt-1 font-mono text-3xl tracking-[0.4em] text-[#7A5A11] font-bold">{devOtp}</div>
                  </div>
                )}
                <div>
                  <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">
                    Enter 6-digit OTP
                  </label>
                  <div className="relative">
                    <ShieldCheck size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]" />
                    <input
                      data-testid="me-otp"
                      value={otp}
                      onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))}
                      placeholder="••••••"
                      autoFocus
                      inputMode="numeric"
                      maxLength={6}
                      className="w-full h-16 pl-10 pr-3 border-2 border-[#2D5A27] rounded-md text-center text-3xl font-mono tracking-[0.5em] focus:outline-none focus:ring-2 focus:ring-[#2D5A27]/40"
                    />
                  </div>
                </div>
                <button
                  data-testid="me-verify-otp"
                  disabled={loading || otp.length !== 6}
                  type="submit"
                  className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium"
                >
                  {loading ? "Verifying…" : "Verify & continue"}
                </button>
                <button type="button" onClick={() => { setMode("pin"); setStep(2); }}
                        data-testid="me-back-to-pin"
                        className="w-full text-xs text-[#2D5A27] underline">
                  I remember my passcode — go back
                </button>
              </form>
            )}
          </div>

          <div className="mt-6 text-center text-xs text-[#5C5A55]">
            Don&apos;t have an account yet?{" "}
            <Link to="/register" className="text-[#2D5A27] font-medium underline">Sign up</Link>
          </div>
        </div>
      </div>
    </div>
  );
}
