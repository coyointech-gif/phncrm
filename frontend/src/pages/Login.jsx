import React, { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { formatApiError } from "../lib/api";
import { Leaf, SignIn } from "@phosphor-icons/react";

export default function Login() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("admin@rescigo.health");
  const [password, setPassword] = useState("Admin@123");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setErr("");
    try {
      const u = await login(email, password);
      nav(u?.role === "govt" ? "/gov" : u?.role === "service_coordinator" ? "/coordinator" : "/dashboard");
    } catch (e) {
      setErr(formatApiError(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex bg-[#F7F6F2]" data-testid="login-page">
      {/* Left: brand panel */}
      <div
        className="hidden lg:flex lg:w-1/2 relative overflow-hidden"
        style={{
          backgroundImage:
            "linear-gradient(135deg, rgba(26,51,23,0.86), rgba(45,90,39,0.72)), url('https://images.pexels.com/photos/6005194/pexels-photo-6005194.jpeg?auto=compress&cs=tinysrgb&dpr=2&h=650&w=940')",
          backgroundSize: "cover",
          backgroundPosition: "center",
        }}
      >
        <div className="relative z-10 p-12 flex flex-col justify-between text-white">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-md bg-white/15 backdrop-blur border border-white/30 flex items-center justify-center">
              <Leaf size={22} color="#ffffff" weight="fill" />
            </div>
            <div>
              <div className="font-heading font-semibold text-lg">Rescigo Health</div>
              <div className="text-[11px] uppercase tracking-[0.22em] text-white/70">Admin Control Panel</div>
            </div>
          </div>
          <div>
            <div className="text-xs uppercase tracking-[0.22em] text-white/75 mb-3">Waste Management SaaS</div>
            <h2 className="font-heading text-4xl lg:text-5xl leading-tight tracking-tight">
              Operations control,<br/>not just a dashboard.
            </h2>
            <p className="mt-5 text-white/85 max-w-md">
              Multi-tenant real-time platform for waste collection, disposal, and
              certification — with strict workflow enforcement and audit trails.
            </p>
            <div className="mt-8 grid grid-cols-3 gap-3 max-w-md">
              {["Master", "Pricing", "Customers", "Fleet", "QR", "Disposal"].map(k => (
                <div key={k} className="text-[11px] uppercase tracking-[0.18em] text-white/70 border border-white/20 rounded py-2 px-3 text-center">
                  {k}
                </div>
              ))}
            </div>
          </div>
          <div className="text-[11px] uppercase tracking-[0.2em] text-white/60">
            v1.0 · Build 2026.04
          </div>
        </div>
      </div>

      {/* Right: form */}
      <div className="flex-1 flex items-center justify-center p-6 sm:p-12">
        <div className="w-full max-w-md">
          <div className="lg:hidden flex items-center gap-2 mb-10">
            <div className="w-10 h-10 rounded-md bg-[#2D5A27] flex items-center justify-center">
              <Leaf size={20} color="#FFFFFF" weight="fill" />
            </div>
            <div className="font-heading font-semibold text-lg">Rescigo Health</div>
          </div>
          <div className="text-[11px] uppercase tracking-[0.22em] text-[#8A8780] mb-2">
            Sign in to continue
          </div>
          <h1 className="font-heading text-4xl text-[#1A1A1A] tracking-tight leading-none">
            Welcome back.
          </h1>
          <p className="text-[#5C5A55] mt-3">
            Admin, manager and office staff access only.
          </p>

          <form onSubmit={submit} className="mt-10 space-y-5" data-testid="login-form">
            <div>
              <label className="block text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">
                Email
              </label>
              <input
                data-testid="login-email"
                type="email"
                className="w-full h-11 px-4 border border-[#E5E2D9] rounded-md bg-white focus:outline-none focus:border-[#2D5A27] focus:ring-2 focus:ring-[#2D5A27]/15 transition"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div>
              <label className="block text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">
                Password
              </label>
              <input
                data-testid="login-password"
                type="password"
                className="w-full h-11 px-4 border border-[#E5E2D9] rounded-md bg-white focus:outline-none focus:border-[#2D5A27] focus:ring-2 focus:ring-[#2D5A27]/15 transition"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            {err && (
              <div data-testid="login-error" className="text-sm text-[#C25D38] bg-[#C25D38]/10 border border-[#C25D38]/20 rounded-md px-4 py-2.5">
                {err}
              </div>
            )}
            <button
              data-testid="login-submit"
              disabled={loading}
              className="w-full h-11 bg-[#2D5A27] hover:bg-[#3A7033] transition-colors duration-200 text-white rounded-md font-medium flex items-center justify-center gap-2 disabled:opacity-50"
              type="submit"
            >
              <SignIn size={16} weight="bold" />
              {loading ? "Signing in…" : "Sign In"}
            </button>
          </form>

          <div className="mt-10 pt-6 border-t border-[#E5E2D9]">
            <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780] mb-3">
              Demo credentials
            </div>
            <div className="grid grid-cols-1 gap-1.5 text-xs font-mono text-[#5C5A55]">
              <div>admin@rescigo.health · Admin@123</div>
              <div>manager@rescigo.health · Manager@123</div>
              <div>office@rescigo.health · Office@123</div>
            </div>
            <div className="mt-6 text-sm text-[#5C5A55]">
              Are you a resident?{" "}
              <Link to="/register" className="text-[#2D5A27] font-medium hover:underline" data-testid="link-register">
                Register as a customer
              </Link>
              <span className="mx-2 text-[#E5E2D9]">·</span>
              <Link to="/me/login" className="text-[#2D5A27] font-medium hover:underline" data-testid="link-me-login">
                Customer sign in
              </Link>
              <span className="mx-2 text-[#E5E2D9]">·</span>
              <Link to="/staff-app/login" className="text-[#2D5A27] font-medium hover:underline" data-testid="link-staff-login">
                Staff sign in
              </Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
