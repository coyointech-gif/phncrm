import React, { useEffect, useState } from "react";
import { useNavigate, Navigate, Link } from "react-router-dom";
import { toast } from "sonner";
import { Phone, LockKey, ArrowRight, ChatText, CheckCircle } from "@phosphor-icons/react";
import { custApi, formatErr, CUST_TOKEN_KEY, CUST_USER_KEY } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";
import { AuthShell, AuthCard, AuthField, PrimaryBtn, OutlineBtn, OrDivider, CodeBoxes, DevCode, MASCOT_LOGIN } from "./auth/AuthUI";

const REMEMBER_KEY = "rescigo_cust_remember_phone";
const weakPin = (p) => /^(\d)\1{5}$/.test(p) || p === "123456" || p === "654321";
const sentMsg = (d) => d.dev_otp ? "Code ready (test mode)" : d.sent_via?.includes("sms") ? `Code sent by SMS to ${d.masked_phone}`
  : d.sent_via?.includes("email") ? "Code sent to your email" : d.email_masked ? `Code sent to ${d.email_masked}` : "Code sent";

// Customer login: phone + passcode on one screen; OTP login, passcode reset and first-time passcode setup as sub-views.
export default function MeLogin() {
  const { customer, loginPin } = useCustAuth();
  const nav = useNavigate();
  const [view, setView] = useState("pin"); // pin | otp | forgot | setpin
  const [phone, setPhone] = useState(() => localStorage.getItem(REMEMBER_KEY) || "");
  const [remember, setRemember] = useState(() => !!localStorage.getItem(REMEMBER_KEY));
  const [pin, setPin] = useState("");
  const [otp, setOtp] = useState("");
  const [devOtp, setDevOtp] = useState("");
  const [newPin, setNewPin] = useState("");
  const [confirmPin, setConfirmPin] = useState("");
  const [loading, setLoading] = useState(false);
  const [pendingCustomer, setPendingCustomer] = useState(null);
  const [cooldown, setCooldown] = useState(0);
  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  if (customer) return <Navigate to="/me" replace />;

  const phoneOk = () => {
    if (!/^\d{10,15}$/.test(phone.trim())) { toast.error("Enter your 10-digit mobile number"); return false; }
    return true;
  };
  const rememberPhone = () => remember ? localStorage.setItem(REMEMBER_KEY, phone.trim()) : localStorage.removeItem(REMEMBER_KEY);
  const run = async (fn) => { setLoading(true); try { await fn(); } catch (e) { toast.error(formatErr(e)); } setLoading(false); };
  const reset = (v) => { setView(v); setOtp(""); setNewPin(""); setConfirmPin(""); setDevOtp(""); };

  const sendOtp = () => run(async () => {
    if (cooldown > 0) return;
    const r = await custApi.post("/public/customer/login/otp", { phone: phone.trim() });
    setCooldown(30);
    setDevOtp(r.data.dev_otp || "");
    toast.success(sentMsg(r.data));
  });

  const loginWithPin = (e) => {
    e.preventDefault();
    if (!phoneOk()) return;
    if (pin.length !== 6) { toast.error("Enter your 6-digit passcode"); return; }
    setLoading(true);
    loginPin(phone.trim(), pin).then(() => { rememberPhone(); toast.success("Welcome back"); nav("/me"); })
      .catch(async (e) => {
        const d = e?.response?.data?.detail;
        if (d && typeof d === "object" && d.code === "no_pin_set") {
          toast.info(d.message || "Please log in with OTP once and set your passcode");
          reset("otp"); setLoading(false); await sendOtp(); return;
        }
        toast.error(formatErr(e));
      })
      .finally(() => setLoading(false));
  };

  const openOtp = async () => {
    if (!phoneOk()) return;
    reset("otp");
    if (cooldown > 0) { toast.info(`Use the code already sent, or resend in ${cooldown}s`); return; }
    await sendOtp();
  };
  const openForgot = () => {
    if (!phoneOk()) return;
    reset("forgot");
    run(async () => {
      const r = await custApi.post("/public/customer/pin/forgot", { phone: phone.trim() });
      setDevOtp(r.data.dev_otp || "");
      toast.success(sentMsg(r.data));
    }).then(() => {});
  };

  const verifyOtp = (e) => {
    e.preventDefault();
    run(async () => {
      const r = await custApi.post("/public/customer/login/verify", { phone: phone.trim(), otp });
      rememberPhone();
      if (!r.data.has_pin) {
        // Keep the token for /me/pin/set but enter the app only after the passcode is saved.
        localStorage.setItem(CUST_TOKEN_KEY, r.data.token);
        setPendingCustomer(r.data.customer);
        toast.success("Verified — create your 6-digit passcode");
        setView("setpin");
        return;
      }
      localStorage.setItem(CUST_TOKEN_KEY, r.data.token);
      localStorage.setItem(CUST_USER_KEY, JSON.stringify(r.data.customer));
      toast.success("Welcome back");
      window.location.assign("/me");
    });
  };

  const pinsValid = () => {
    if (newPin.length !== 6) { toast.error("Passcode must be exactly 6 digits"); return false; }
    if (newPin !== confirmPin) { toast.error("Both passcodes must match"); return false; }
    if (weakPin(newPin)) { toast.error("Please pick a less predictable passcode"); return false; }
    return true;
  };
  const saveNewPin = (e) => {
    e.preventDefault();
    if (!pinsValid()) return;
    run(async () => {
      await custApi.post("/me/pin/set", { new_pin: newPin });
      localStorage.setItem(CUST_USER_KEY, JSON.stringify(pendingCustomer));
      toast.success("Passcode saved");
      window.location.assign("/me");
    });
  };
  const submitReset = (e) => {
    e.preventDefault();
    if (otp.length !== 6) { toast.error("Enter the 6-digit code"); return; }
    if (!pinsValid()) return;
    run(async () => {
      await custApi.post("/public/customer/login/pin/reset", { phone: phone.trim(), otp, new_pin: newPin });
      toast.success("Passcode reset — log in with your new passcode");
      reset("pin"); setPin("");
    });
  };

  const phoneLine = (
    <div className="text-[13px] text-[#4B5563] mb-4">
      For <b className="font-mono text-[#0B1340]">+91 {phone}</b>
      <button type="button" onClick={() => reset("pin")} className="ml-2 text-[#E11D2E] font-semibold" data-testid="me-change-phone">Change</button>
    </div>
  );
  const pinPair = (
    <>
      <AuthField icon={LockKey} secret testid="me-new-pin" placeholder="New passcode (6 digits)" inputMode="numeric" maxLength={6}
                 value={newPin} onChange={(e) => setNewPin(e.target.value.replace(/\D/g, "").slice(0, 6))}/>
      <AuthField icon={LockKey} secret testid="me-confirm-pin" placeholder="Confirm passcode" inputMode="numeric" maxLength={6}
                 value={confirmPin} onChange={(e) => setConfirmPin(e.target.value.replace(/\D/g, "").slice(0, 6))}/>
      {newPin && confirmPin && newPin !== confirmPin && <div className="text-[12px] text-[#E11D2E]">Passcodes don&apos;t match yet</div>}
    </>
  );

  return (
    <AuthShell testid="me-login" mascot={MASCOT_LOGIN}
               title1={view === "pin" ? "Welcome" : view === "setpin" ? "Create" : view === "forgot" ? "Reset" : "Login"}
               title2={view === "pin" ? "Back!" : view === "setpin" ? "Passcode" : view === "forgot" ? "Passcode" : "with OTP"}
               subtitle={view === "pin" ? "Your health, our priority." : view === "setpin" ? "Use it to log in quickly next time." : "Enter the 6-digit code we sent you."}>
      <AuthCard>
        {view === "pin" && (
          <form onSubmit={loginWithPin} className="space-y-4" data-testid="me-login-pin-form">
            <AuthField icon={Phone} prefix="+91" label="Phone Number" testid="me-phone" placeholder="Enter mobile number"
                       inputMode="numeric" autoFocus={!phone} value={phone}
                       onChange={(e) => setPhone(e.target.value.replace(/\D/g, "").slice(-10))}/>
            <AuthField icon={LockKey} label="Passcode" secret testid="me-pin" placeholder="Enter your passcode"
                       inputMode="numeric" maxLength={6} autoFocus={!!phone} value={pin}
                       onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}/>
            <div className="flex items-center justify-between text-[14px]">
              <label className="inline-flex items-center gap-2 cursor-pointer select-none">
                <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} data-testid="me-remember"
                       className="w-5 h-5 rounded-md accent-[#E11D2E]"/>
                Remember Me
              </label>
              <button type="button" onClick={openForgot} className="text-[#E11D2E] font-bold" data-testid="me-reset-pin">Forgot Passcode?</button>
            </div>
            <PrimaryBtn type="submit" disabled={loading} data-testid="me-login-pin">
              {loading ? "Logging in…" : <>Login <ArrowRight size={20} weight="bold"/></>}
            </PrimaryBtn>
            <OrDivider/>
            <OutlineBtn onClick={openOtp} disabled={loading} data-testid="me-forgot-pin">
              <ChatText size={22}/> Login with OTP
            </OutlineBtn>
          </form>
        )}

        {view === "otp" && (
          <form onSubmit={verifyOtp} className="space-y-4" data-testid="me-login-otp-form">
            {phoneLine}
            <DevCode code={devOtp} label="your OTP"/>
            <CodeBoxes value={otp} onChange={setOtp} testid="me-otp"/>
            <PrimaryBtn type="submit" disabled={loading || otp.length !== 6} data-testid="me-verify-otp">
              {loading ? "Verifying…" : <>Verify &amp; Login <ArrowRight size={20} weight="bold"/></>}
            </PrimaryBtn>
            <div className="flex justify-between text-[13px]">
              <button type="button" onClick={sendOtp} disabled={loading || cooldown > 0} className="text-[#E11D2E] font-semibold disabled:text-[#9CA3AF]" data-testid="me-resend-otp">
                {cooldown > 0 ? `Resend in ${cooldown}s` : "Resend code"}</button>
              <button type="button" onClick={() => reset("pin")} className="text-[#4B5563]" data-testid="me-back-to-pin">Use passcode instead</button>
            </div>
          </form>
        )}

        {view === "forgot" && (
          <form onSubmit={submitReset} className="space-y-4" data-testid="me-forgot-form">
            {phoneLine}
            <DevCode code={devOtp} label="your reset code"/>
            <CodeBoxes value={otp} onChange={setOtp} testid="me-forgot-otp"/>
            {pinPair}
            <PrimaryBtn type="submit" disabled={loading} data-testid="me-forgot-submit">
              {loading ? "Saving…" : "Save new passcode"}
            </PrimaryBtn>
          </form>
        )}

        {view === "setpin" && (
          <form onSubmit={saveNewPin} className="space-y-4" data-testid="me-set-pin-form">
            <div className="flex items-start gap-2 rounded-2xl bg-[#ECFDF5] p-3 text-[13px] text-[#065F46]">
              <CheckCircle size={18} weight="fill" className="shrink-0"/> Phone verified. Set a passcode to continue.
            </div>
            {pinPair}
            <PrimaryBtn type="submit" disabled={loading} data-testid="me-save-pin">
              {loading ? "Saving…" : <>Save &amp; Continue <ArrowRight size={20} weight="bold"/></>}
            </PrimaryBtn>
          </form>
        )}
      </AuthCard>

      {view !== "setpin" && (
        <div className="mt-7 text-center text-[15px] text-[#0B1340]">
          Don&apos;t have an account?{" "}
          <Link to="/me/signup" className="text-[#E11D2E] font-bold inline-flex items-center gap-1" data-testid="me-register-link">
            Register Now <ArrowRight size={16} weight="bold"/>
          </Link>
        </div>
      )}
    </AuthShell>
  );
}
