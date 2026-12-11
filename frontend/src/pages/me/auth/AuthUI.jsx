import React, { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Eye, EyeSlash, CheckCircle } from "@phosphor-icons/react";

export const MASCOT_LOGIN = "https://static.prod-images.emergentagent.com/jobs/de359dc7-b870-46d7-8cc8-eee50ec58aa9/images/d88bf7a690326a90d2f34a7f834ac5bdf6760df75a91b3eb82632013e508e0f9.jpeg";
export const MASCOT_SIGNUP = "https://static.prod-images.emergentagent.com/jobs/de359dc7-b870-46d7-8cc8-eee50ec58aa9/images/275dd92dab83f2c9391144bcc2b56ba28f773bea61f252dd9d1c8ffd3001984f.jpeg";

/** Shared shell for customer login / quick sign-up: logo, big two-tone title, small mascot, soft pink blobs. */
export function AuthShell({ title1, title2, subtitle, mascot, backTo, children, testid }) {
  return (
    <div className="min-h-[100dvh] bg-white font-body text-[#0B1340]" data-testid={testid}>
      <div className="mx-auto w-full max-w-[460px] min-h-[100dvh] relative overflow-hidden bg-gradient-to-b from-white via-white to-[#FFF1F1]">
        <div className="absolute -bottom-24 -left-24 w-64 h-64 rounded-full bg-[#FDE2E2]/60"/>
        <div className="absolute -bottom-16 -right-20 w-48 h-48 rounded-full bg-[#FDE2E2]/50"/>
        <div className="relative px-5 pt-6 pb-8">
          <div className="flex items-center gap-3">
            {backTo && (
              <Link to={backTo} className="-ml-1 p-1 text-[#E11D2E] active:scale-95 transition-transform" data-testid="auth-back">
                <ArrowLeft size={22} weight="bold"/>
              </Link>
            )}
            <Link to="/" className="flex items-center gap-2.5">
              <img src="/brand/rescigo-mark-128.png" alt="Rescigo" className="w-10 h-10 object-contain"/>
              <div>
                <div className="font-display font-black text-[20px] leading-none tracking-tight">
                  rescigo<span className="text-[#E11D2E]">health</span>
                </div>
                <div className="text-[11px] text-[#0B1340]/80 mt-0.5 font-medium">Health &amp; Waste, Handled Right</div>
              </div>
            </Link>
          </div>

          <div className="mt-6 flex items-center">
            <div className="flex-1 min-w-0 animate-[fadeIn_.4s_ease-out]">
              <h1 className="font-display font-black text-[34px] leading-[1.02] tracking-tight">
                <span className="text-[#0B1340]">{title1}</span><br/>
                <span className="text-[#E11D2E]">{title2}</span>
              </h1>
              {subtitle && <p className="mt-2 text-[14px] text-[#4B5563] leading-snug">{subtitle}</p>}
            </div>
            {mascot && (
              <div className="relative w-[132px] h-[132px] shrink-0">
                <div className="absolute inset-2 rounded-full bg-[#FDE2E2]/70 blur-[2px]"/>
                <img src={mascot} alt="" className="relative w-full h-full object-contain mix-blend-multiply" data-testid="auth-mascot"/>
              </div>
            )}
          </div>
          <div className="mt-5">{children}</div>
        </div>
      </div>
    </div>
  );
}

export const AuthCard = ({ children, className = "" }) => (
  <div className={`bg-white rounded-[26px] p-5 shadow-[0_18px_50px_rgba(225,29,46,0.08)] border border-[#F3E8E8] ${className}`}>{children}</div>
);

/** Rounded input with a leading icon and optional +91 prefix / show-hide toggle. */
export function AuthField({ icon: Icon, label, prefix, secret, testid, className = "", ...props }) {
  const [show, setShow] = useState(false);
  return (
    <label className={`block ${className}`}>
      {label && <span className="block text-[14px] font-bold text-[#0B1340] mb-1.5">{label}</span>}
      <span className="flex items-center h-[52px] rounded-2xl border border-[#E5E7EB] bg-white px-4 gap-3 focus-within:border-[#E11D2E] focus-within:ring-4 focus-within:ring-[#E11D2E]/10 transition-[border-color,box-shadow]">
        {Icon && <Icon size={20} className="text-[#0B1340] shrink-0"/>}
        {prefix && <span className="font-bold text-[15px] pr-3 border-r border-[#E5E7EB]">{prefix}</span>}
        <input {...props} data-testid={testid} type={secret && !show ? "password" : props.type || "text"}
               className="flex-1 min-w-0 bg-transparent outline-none text-[15px] placeholder:text-[#9CA3AF]"/>
        {secret && (
          <button type="button" onClick={() => setShow((s) => !s)} className="text-[#0B1340] p-1" aria-label={show ? "Hide" : "Show"}
                  data-testid={`${testid}-toggle`}>
            {show ? <Eye size={20}/> : <EyeSlash size={20}/>}
          </button>
        )}
      </span>
    </label>
  );
}

export const PrimaryBtn = ({ children, className = "", ...props }) => (
  <button {...props}
          className={`w-full h-[54px] rounded-full bg-[#E11D2E] hover:bg-[#C8102E] active:scale-[0.99] text-white font-bold text-[17px] inline-flex items-center justify-center gap-2 shadow-[0_10px_24px_rgba(225,29,46,0.28)] disabled:opacity-50 disabled:shadow-none transition-[background-color,transform,opacity] ${className}`}>
    {children}
  </button>
);

export const OutlineBtn = ({ children, className = "", ...props }) => (
  <button type="button" {...props}
          className={`w-full h-[52px] rounded-full border-[1.5px] border-[#F4A9AE] bg-white hover:bg-[#FFF5F5] text-[#E11D2E] font-bold text-[16px] inline-flex items-center justify-center gap-2 disabled:opacity-50 transition-colors ${className}`}>
    {children}
  </button>
);

export const OrDivider = () => (
  <div className="flex items-center gap-3 my-4 text-[13px] text-[#6B7280]">
    <span className="flex-1 h-px bg-[#E5E7EB]"/>or<span className="flex-1 h-px bg-[#E5E7EB]"/>
  </div>
);

/** Six separate boxes for a one-time code. */
export function CodeBoxes({ value, onChange, testid, autoFocus = true }) {
  return (
    <div className="relative" data-testid={`${testid}-boxes`}>
      <input value={value} onChange={(e) => onChange(e.target.value.replace(/\D/g, "").slice(0, 6))} inputMode="numeric"
             autoComplete="one-time-code" maxLength={6} autoFocus={autoFocus} data-testid={testid}
             className="absolute inset-0 w-full h-full opacity-0 cursor-text"/>
      <div className="grid grid-cols-6 gap-2 pointer-events-none">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className={`h-14 rounded-2xl border-2 flex items-center justify-center font-display font-black text-2xl transition-colors ${
            value.length === i ? "border-[#E11D2E] bg-[#FFF5F5]" : value[i] ? "border-[#0B1340]/20" : "border-[#E5E7EB]"}`}>
            {value[i] || ""}
          </div>
        ))}
      </div>
    </div>
  );
}

export const DevCode = ({ code, label = "Your code" }) => code ? (
  <div className="p-3 rounded-2xl bg-[#FEF3C7] border border-[#FCD34D] text-center" data-testid="auth-dev-code">
    <div className="text-[10px] uppercase tracking-[0.2em] text-[#92400E] font-bold">Test mode · {label}</div>
    <div className="mt-1 font-mono text-2xl tracking-[0.4em] text-[#92400E] font-bold">{code}</div>
  </div>
) : null;

export function Stepper({ steps, step }) {
  return (
    <div className="flex items-start justify-between px-1 mb-5" data-testid="signup-stepper">
      {steps.map((s, i) => (
        <React.Fragment key={s}>
          <div className="flex flex-col items-center gap-1.5 w-[86px]">
            <div className={`w-9 h-9 rounded-full flex items-center justify-center font-bold text-[15px] transition-colors ${
              i < step ? "bg-[#16A34A] text-white" : i === step ? "bg-[#E11D2E] text-white shadow-[0_6px_14px_rgba(225,29,46,.35)]" : "border-2 border-[#D1D5DB] text-[#4B5563] bg-white"}`}>
              {i < step ? <CheckCircle size={18} weight="bold"/> : i + 1}
            </div>
            <div className={`text-[11px] text-center leading-tight ${i === step ? "font-bold text-[#0B1340]" : "text-[#4B5563]"}`}>{s}</div>
          </div>
          {i < steps.length - 1 && <div className={`flex-1 h-[2px] mt-[18px] ${i < step ? "bg-[#E11D2E]" : "bg-[#E5E7EB]"}`}/>}
        </React.Fragment>
      ))}
    </div>
  );
}

/** Two or more big tap targets for a single choice. */
export function ChoiceRow({ options, value, onChange, testidPrefix }) {
  return (
    <div className="flex gap-2">
      {options.map((o) => (
        <button type="button" key={String(o.v)} onClick={() => onChange(o.v)} data-testid={`${testidPrefix}-${o.id ?? o.v}`}
                className={`flex-1 min-h-[44px] px-2 rounded-xl text-[13px] font-semibold border transition-colors ${
                  value === o.v ? "border-[#E11D2E] bg-[#FFF1F2] text-[#E11D2E]" : "border-[#E5E7EB] bg-white text-[#374151]"}`}>
          {o.l}
        </button>
      ))}
    </div>
  );
}

export const SectionTitle = ({ title, sub }) => (
  <div>
    <h2 className="font-display font-black text-[22px] text-[#0B1340] leading-tight">{title}</h2>
    {sub && <p className="text-[13px] text-[#4B5563] mt-0.5">{sub}</p>}
  </div>
);
