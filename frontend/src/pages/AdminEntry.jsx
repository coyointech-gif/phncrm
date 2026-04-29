import React, { useEffect, useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import axios from "axios";
import { motion } from "framer-motion";
import {
  ShieldCheck, ArrowRight, EyeSlash, Eye, LockKey, EnvelopeSimple,
  Sparkle, ArrowLeft, Globe, Pulse,
} from "@phosphor-icons/react";
import { useAuth } from "../lib/auth";
import { formatApiError } from "../lib/api";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

export default function AdminEntry() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPwd, setShowPwd] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [branding, setBranding] = useState(null);
  const [ip, setIp] = useState("");

  useEffect(() => {
    axios.get(`${API}/public/branding`).then((r) => setBranding(r.data)).catch(() => {});
    // Lightweight client-side fingerprint indicator (real IP captured server-side)
    setIp(`${navigator.platform || "unknown"} · ${(navigator.language || "")}`.slice(0, 40));
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      const u = await login(email, password);
      const target = u?.role === "govt" ? "/gov" : u?.role === "service_coordinator" ? "/coordinator" : "/dashboard";
      nav(target);
    } catch (ex) {
      setErr(formatApiError(ex));
    }
    setBusy(false);
  };

  return (
    <div className="min-h-screen flex bg-[#050C07] text-white" data-testid="admin-entry">
      {/* Left animated ecosystem visual */}
      <div className="hidden lg:flex lg:w-1/2 relative overflow-hidden border-r border-white/5">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_30%_30%,rgba(45,90,39,0.5),transparent_60%),radial-gradient(circle_at_70%_70%,rgba(230,57,70,0.25),transparent_55%)]" />
        <div className="absolute inset-0 opacity-30"
             style={{ backgroundImage: "radial-gradient(circle at 1px 1px, rgba(255,255,255,0.15) 1px, transparent 0)", backgroundSize: "32px 32px" }} />
        <NetworkVisual />
        <div className="relative z-10 flex flex-col justify-between p-12 lg:p-16 w-full">
          <div className="flex items-center gap-3">
            <img src={branding?.logo_white_url || "/brand/rescigo-logo-white.png"} alt="Rescigo Health" className="h-10 w-auto opacity-95" data-testid="ae-logo" />
          </div>
          <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.8 }}>
            <div className="inline-flex items-center gap-2 text-xs uppercase tracking-[0.24em] text-[#5C9F4F] font-medium mb-4">
              <Pulse size={12} weight="fill" /> Operations Control Plane
            </div>
            <h1 className="font-heading text-4xl sm:text-5xl tracking-tight leading-tight font-medium">
              The <span className="text-[#E63946]">command</span> layer<br />
              for India's smart waste<br />
              infrastructure.
            </h1>
            <p className="text-slate-300 mt-5 max-w-md text-sm leading-relaxed">
              Live ops · multi-tenant rails · CPCB compliance · 24/7 audit trail.
              Authorized personnel only.
            </p>
          </motion.div>
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <ShieldCheck size={12} weight="fill" color="#5C9F4F" />
            ISO 27001 · GDPR-aware · TLS 1.3 · session-bound
          </div>
        </div>
      </div>

      {/* Right form */}
      <div className="flex-1 flex flex-col">
        <div className="px-6 lg:px-12 pt-6 pb-2 flex items-center justify-between">
          <Link to="/" data-testid="ae-back-home" className="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white transition">
            <ArrowLeft size={12} weight="bold" /> Back to website
          </Link>
          <span className="hidden sm:inline-flex items-center gap-1.5 text-[10px] uppercase tracking-[0.22em] text-slate-500">
            <Globe size={11} /> {ip}
          </span>
        </div>
        <div className="flex-1 flex items-center justify-center px-6 lg:px-12 py-10">
          <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7 }}
                      className="w-full max-w-md">
            <div className="lg:hidden mb-6">
              <img src={branding?.logo_white_url || "/brand/rescigo-logo-white.png"} alt="Rescigo Health" className="h-9 w-auto opacity-95" />
            </div>
            <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-[#E63946]/10 border border-[#E63946]/20 text-[10px] uppercase tracking-[0.22em] text-[#FF8A95] font-medium" data-testid="ae-restricted">
              <LockKey size={11} weight="fill" /> Restricted access
            </div>
            <h2 className="font-heading text-3xl sm:text-4xl tracking-tight font-medium mt-5 leading-tight">
              Authorized<br />
              <span className="italic font-light text-[#E8F0E7]">operations personnel</span> only
            </h2>
            <p className="text-sm text-slate-400 mt-3">
              Sign in with your assigned admin credentials. All sessions are IP-bound and audit-logged.
            </p>

            <form onSubmit={submit} className="mt-8 space-y-4" data-testid="ae-form">
              <Field
                label="Work email"
                Icon={EnvelopeSimple}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="firstname.lastname@rescigo.health"
                testid="ae-email"
                type="email"
                autoFocus
              />
              <Field
                label="Password"
                Icon={LockKey}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                testid="ae-password"
                type={showPwd ? "text" : "password"}
                trailing={
                  <button type="button" onClick={() => setShowPwd((v) => !v)}
                          className="p-1.5 text-slate-500 hover:text-slate-200" tabIndex={-1}>
                    {showPwd ? <EyeSlash size={14} /> : <Eye size={14} />}
                  </button>
                }
              />
              <div className="flex items-center justify-between">
                <label className="flex items-center gap-2 text-xs text-slate-400">
                  <input type="checkbox" className="accent-[#5C9F4F] w-3.5 h-3.5" /> Trusted device · 8h session
                </label>
                <a href="mailto:support@rescigo.health" className="text-xs text-slate-400 hover:text-white">Need access?</a>
              </div>
              {err && <div className="text-xs text-[#FF8A95] bg-[#E63946]/10 border border-[#E63946]/20 rounded-lg px-3 py-2" data-testid="ae-error">{err}</div>}
              <button type="submit" disabled={busy} data-testid="admin-login-submit-btn"
                      className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-xl font-medium inline-flex items-center justify-center gap-2 shadow-lg shadow-green-900/30 transition">
                {busy ? "Authenticating…" : "Enter operations panel"}
                <ArrowRight size={14} weight="bold" />
              </button>
              <div className="grid grid-cols-3 gap-2 mt-4 pt-4 border-t border-white/5">
                <Sec label="MFA" status="ready" />
                <Sec label="Audit" status="on" />
                <Sec label="IP-bound" status="active" />
              </div>
              <div className="text-[10px] text-slate-500 text-center pt-2">
                <Sparkle size={10} className="inline mr-1" />
                Unauthorized access is monitored and prosecuted under the IT Act, 2000.
              </div>
            </form>
          </motion.div>
        </div>
      </div>
    </div>
  );
}

const Field = ({ label, Icon, trailing, testid, ...props }) => (
  <div>
    <label className="text-[10px] uppercase tracking-[0.22em] text-slate-500 font-medium block mb-1.5">{label}</label>
    <div className="relative">
      <Icon size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
      <input
        {...props}
        data-testid={testid}
        className="w-full h-12 pl-10 pr-10 bg-white/5 border border-white/10 rounded-xl text-sm placeholder-slate-600 focus:outline-none focus:border-[#5C9F4F]/50 focus:ring-2 focus:ring-[#5C9F4F]/10 transition"
      />
      {trailing && <div className="absolute right-2 top-1/2 -translate-y-1/2">{trailing}</div>}
    </div>
  </div>
);

const Sec = ({ label, status }) => (
  <div className="text-center">
    <div className="text-[9px] uppercase tracking-[0.18em] text-slate-500">{label}</div>
    <div className="text-[10px] text-[#5C9F4F] font-mono mt-0.5">● {status}</div>
  </div>
);

// Animated network nodes/edges visual for the left pane
const NetworkVisual = () => {
  const nodes = Array.from({ length: 14 }).map((_, i) => ({
    id: i,
    x: 10 + (i * 47) % 80,
    y: 15 + (i * 31) % 70,
  }));
  return (
    <svg className="absolute inset-0 w-full h-full opacity-40" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
      {nodes.map((n, i) => (
        <g key={i}>
          {nodes.slice(i + 1).map((m, j) => {
            const dx = n.x - m.x;
            const dy = n.y - m.y;
            const d = Math.sqrt(dx * dx + dy * dy);
            if (d > 30) return null;
            return (
              <line key={j}
                    x1={n.x} y1={n.y} x2={m.x} y2={m.y}
                    stroke="#5C9F4F" strokeWidth={0.1} strokeOpacity={Math.max(0.05, 0.5 - d / 60)} />
            );
          })}
          <circle cx={n.x} cy={n.y} r={0.6} fill="#5C9F4F">
            <animate attributeName="r" values="0.5;1.2;0.5" dur={`${2 + (i % 4)}s`} repeatCount="indefinite" begin={`${i * 0.2}s`} />
          </circle>
        </g>
      ))}
    </svg>
  );
};
