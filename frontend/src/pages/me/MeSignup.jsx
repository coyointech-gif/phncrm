import React, { useEffect, useRef, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { toast } from "sonner";
import { User, Phone, EnvelopeSimple, LockKey, ArrowRight, CheckCircle } from "@phosphor-icons/react";
import { PlaceMapEditor } from "../../components/PlaceMapEditor";
import { custApi, formatErr, CUST_TOKEN_KEY, CUST_USER_KEY } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";
import { AuthShell, AuthCard, AuthField, PrimaryBtn, CodeBoxes, DevCode, MASCOT_SIGNUP } from "./auth/AuthUI";

const STEPS = ["Personal Details", "Verify & Secure", "Confirmation"];
const weakPin = (p) => /^(\d)\1{5}$/.test(p) || p === "123456" || p === "654321";
function Stepper({ step }) {
  return (
    <div className="flex items-start justify-between px-1 mb-5" data-testid="signup-stepper">
      {STEPS.map((s, i) => (
        <React.Fragment key={s}>
          <div className="flex flex-col items-center gap-1.5 w-[86px]">
            <div className={`w-9 h-9 rounded-full flex items-center justify-center font-bold text-[15px] transition-colors ${
              i < step ? "bg-[#16A34A] text-white" : i === step ? "bg-[#E11D2E] text-white shadow-[0_6px_14px_rgba(225,29,46,.35)]" : "border-2 border-[#D1D5DB] text-[#4B5563] bg-white"}`}>
              {i < step ? <CheckCircle size={18} weight="bold"/> : i + 1}
            </div>
            <div className={`text-[11px] text-center leading-tight ${i === step ? "font-bold text-[#0B1340]" : "text-[#4B5563]"}`}>{s}</div>
          </div>
          {i < STEPS.length - 1 && <div className={`flex-1 h-[2px] mt-[18px] ${i < step ? "bg-[#E11D2E]" : "bg-[#E5E7EB]"}`}/>}
        </React.Fragment>
      ))}
    </div>
  );
}

// Quick health sign-up: details → phone OTP → location. Waste-management services need the full profile later.
export default function MeSignup() {
  const { customer } = useCustAuth();
  const [step, setStep] = useState(0);
  const [f, setF] = useState({ name: "", phone: "", email: "", pin: "", pin2: "" });
  const [otp, setOtp] = useState("");
  const [devOtp, setDevOtp] = useState("");
  const [sentTo, setSentTo] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [loading, setLoading] = useState(false);
  const [dup, setDup] = useState(false);
  const created = useRef(null);
  const lastSent = useRef("");

  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  if (customer && !created.current) return <Navigate to="/me" replace/>;
  const set = (k) => (e) => setF({ ...f, [k]: k === "phone" || k.startsWith("pin") ? e.target.value.replace(/\D/g, "").slice(0, k === "phone" ? 10 : 6) : e.target.value });
  const body = () => ({ name: f.name.trim(), phone: f.phone, email: f.email.trim() || null, pin: f.pin });

  const sendCode = async () => {
    setLoading(true); setDup(false);
    try {
      const r = await custApi.post("/public/quick-signup/otp", body());
      setDevOtp(r.data.dev_otp || ""); setOtp(""); setCooldown(30);
      lastSent.current = `${f.phone}|${f.email.trim()}`;
      toast.dismiss();
      setSentTo(r.data.sent_via?.includes("sms") ? `by SMS to ${r.data.masked_phone}` : r.data.sent_via?.includes("email") ? "to your email" : `to ${r.data.masked_phone}`);
      setStep(1);
    } catch (e) {
      const d = e?.response?.data?.detail;
      if (d && typeof d === "object" && d.code === "phone_already_registered") setDup(true);
      else toast.error(formatErr(e));
    }
    setLoading(false);
  };

  const submitDetails = (e) => {
    e.preventDefault();
    if (f.name.trim().length < 2) return toast.error("Enter your full name");
    if (!/^[6-9]\d{9}$/.test(f.phone)) return toast.error("Enter a valid 10-digit mobile number");
    if (f.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email.trim())) return toast.error("Enter a valid email or leave it empty");
    if (f.pin.length !== 6) return toast.error("Passcode must be 6 digits");
    if (weakPin(f.pin)) return toast.error("Please pick a less predictable passcode");
    if (f.pin !== f.pin2) return toast.error("Both passcodes must match");
    // Same number and a code already on its way → go straight back to the code screen.
    if (cooldown > 0 && lastSent.current === `${f.phone}|${f.email.trim()}`) { toast.dismiss(); setStep(1); return; }
    sendCode();
  };

  const verify = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const r = await custApi.post("/public/quick-signup/verify", { ...body(), otp });
      localStorage.setItem(CUST_TOKEN_KEY, r.data.token);
      created.current = r.data.customer;
      toast.dismiss();
      toast.success("Phone verified");
      setStep(2);
    } catch (e2) { toast.error(formatErr(e2)); }
    setLoading(false);
  };

  const finish = (c) => {
    localStorage.setItem(CUST_USER_KEY, JSON.stringify(c || created.current));
    toast.success("Welcome to Rescigo Health");
    window.location.assign("/me/health");
  };

  return (
    <AuthShell testid="me-signup" mascot={MASCOT_SIGNUP} backTo={step === 0 ? "/me/login" : undefined}
               title1="Create Your" title2="Account" subtitle="Your journey to better healthcare starts here.">
      <Stepper step={step}/>
      <AuthCard>
        {step === 0 && (
          <form onSubmit={submitDetails} noValidate className="space-y-3" data-testid="signup-step-details">
            <h2 className="font-display font-black text-[24px] text-[#0B1340]">Personal Details</h2>
            <p className="text-[14px] text-[#4B5563] -mt-2 mb-1">Tell us a little about yourself.</p>
            <AuthField icon={User} testid="signup-name" placeholder="Full Name" value={f.name} onChange={set("name")} autoComplete="name"/>
            <AuthField icon={Phone} prefix="+91" testid="signup-phone" placeholder="Mobile Number" inputMode="numeric" value={f.phone} onChange={set("phone")}/>
            <AuthField icon={EnvelopeSimple} testid="signup-email" type="email" placeholder="Email Address (optional)" value={f.email} onChange={set("email")} autoComplete="email"/>
            <AuthField icon={LockKey} secret testid="signup-pin" placeholder="Create Passcode (6 digits)" inputMode="numeric" value={f.pin} onChange={set("pin")}/>
            <AuthField icon={LockKey} secret testid="signup-pin2" placeholder="Confirm Passcode (6 digits)" inputMode="numeric" value={f.pin2} onChange={set("pin2")}/>
            {f.pin && f.pin2 && f.pin !== f.pin2 && <div className="text-[12px] text-[#E11D2E]">Passcodes don&apos;t match yet</div>}
            {dup && (
              <div className="rounded-2xl bg-[#FFF1F2] border border-[#FECDD3] p-3 text-[13px] text-[#9F1239]" data-testid="signup-dup">
                This number already has an account. <Link to="/me/login" className="font-bold underline">Log in instead</Link>
              </div>
            )}
            <PrimaryBtn type="submit" disabled={loading} className="!mt-5" data-testid="signup-continue">
              {loading ? "Sending code…" : <>Continue <ArrowRight size={20} weight="bold"/></>}
            </PrimaryBtn>
          </form>
        )}
        {step === 1 && (
          <form onSubmit={verify} className="space-y-4" data-testid="signup-step-otp">
            <div>
              <h2 className="font-display font-black text-[24px] text-[#0B1340]">Verify your phone</h2>
              <p className="text-[14px] text-[#4B5563]">Enter the 6-digit code sent {sentTo}.
                <button type="button" onClick={() => setStep(0)} className="ml-1 text-[#E11D2E] font-semibold" data-testid="signup-edit-details">Edit</button></p>
            </div>
            <DevCode code={devOtp} label="your code"/>
            <CodeBoxes value={otp} onChange={setOtp} testid="signup-otp"/>
            <PrimaryBtn type="submit" disabled={loading || otp.length !== 6} data-testid="signup-verify">
              {loading ? "Verifying…" : <>Verify &amp; Continue <ArrowRight size={20} weight="bold"/></>}
            </PrimaryBtn>
            <button type="button" onClick={sendCode} disabled={cooldown > 0 || loading} data-testid="signup-resend"
                    className="w-full text-[14px] font-semibold text-[#E11D2E] disabled:text-[#9CA3AF]">
              {cooldown > 0 ? `Resend code in ${cooldown}s` : "Resend code"}
            </button>
          </form>
        )}
        {step === 2 && (
          <div className="space-y-3" data-testid="signup-step-location">
            <div>
              <h2 className="font-display font-black text-[24px] text-[#0B1340]">Confirm your location</h2>
              <p className="text-[14px] text-[#4B5563]">So doctors, labs and ambulances can reach you fast.</p>
            </div>
            <PlaceMapEditor testid="signup" saveText="Confirm & Start" onSave={async (body) => {
              try { const r = await custApi.post("/me/saved-places", { ...body, make_default: true }); finish(r.data.customer); }
              catch (e) { toast.error(formatErr(e)); }
            }}/>
          </div>
        )}
      </AuthCard>

      {step === 0 && (
        <>
          <div className="mt-6 text-center text-[15px] text-[#0B1340]">
            Already have an account?{" "}
            <Link to="/me/login" className="text-[#E11D2E] font-bold inline-flex items-center gap-1" data-testid="signup-login-link">
              Login Now <ArrowRight size={16} weight="bold"/></Link>
          </div>
          <div className="mt-3 text-center text-[12px] text-[#6B7280]">
            Need waste-management pickups? <Link to="/register" className="underline font-semibold text-[#0B1340]" data-testid="signup-full-register">Full registration</Link>
          </div>
        </>
      )}
    </AuthShell>
  );
}
