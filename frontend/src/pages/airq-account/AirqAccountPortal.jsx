/**
 * Iter 232 · AirQ account portal (pad_operator + aeromed_admin).
 * Standalone auth flow — separate from admin JWT + partner JWT + staff JWT.
 * Token stored in localStorage under "airq_account_token".
 */
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import axios from "axios";
import { toast } from "sonner";
import { AirplaneTilt, SignOut } from "@phosphor-icons/react";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;
const TOKEN_KEY = "airq_account_token";

const airqApi = axios.create({ baseURL: API });
airqApi.interceptors.request.use(cfg => {
  const t = localStorage.getItem(TOKEN_KEY);
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});


// =====================================================
// Login
// =====================================================
export function AirqAccountLogin() {
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [otpStage, setOtpStage] = useState(null);   // {challenge_id, ttl_seconds, email_masked}
  const [otp, setOtp] = useState("");
  useEffect(() => {
    if (localStorage.getItem(TOKEN_KEY)) nav("/airq/dashboard", { replace: true });
  }, [nav]);
  const submit = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const r = await axios.post(`${API}/airq-auth/login`,
                                    { email, password });
      if (r.data.requires_otp) {
        setOtpStage(r.data);
        toast.success(`OTP sent to ${r.data.email_masked}`);
      } else {
        localStorage.setItem(TOKEN_KEY, r.data.access_token);
        toast.success(`Welcome ${r.data.account.name}`);
        nav("/airq/dashboard", { replace: true });
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Login failed");
    }
    setLoading(false);
  };
  const verify = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const r = await axios.post(`${API}/airq-auth/login/verify-otp`,
        { challenge_id: otpStage.challenge_id, otp });
      localStorage.setItem(TOKEN_KEY, r.data.access_token);
      toast.success(`Welcome ${r.data.account.name}`);
      nav("/airq/dashboard", { replace: true });
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Wrong OTP");
    }
    setLoading(false);
  };
  const resend = async () => {
    try {
      const r = await axios.post(`${API}/airq-auth/login/resend-otp`,
        { challenge_id: otpStage.challenge_id });
      setOtpStage(r.data);
      setOtp("");
      toast.success("New code sent");
    } catch (err) { toast.error(err?.response?.data?.detail || "Resend failed"); }
  };
  return (
    <div className="min-h-screen bg-[#F5F3EE] flex items-center justify-center p-4">
      <form onSubmit={otpStage ? verify : submit} data-testid="airq-login-form"
              className="bg-white rounded-lg border shadow-sm p-6 w-full max-w-md">
        <div className="flex items-center gap-2 mb-6">
          <AirplaneTilt size={28} className="text-[#0F766E]"/>
          <div>
            <div className="font-heading text-xl">AirQ portal</div>
            <div className="text-xs text-[#5C5A55]">
              Pad operator · Aeromed admin · Regulator
            </div>
          </div>
        </div>
        {!otpStage ? (
          <>
            <label className="block text-[11px] uppercase tracking-wider text-[#8A8780] mb-1">Email</label>
            <input type="email" required value={email} onChange={e => setEmail(e.target.value)}
                     data-testid="airq-login-email"
                     className="w-full border rounded px-3 py-2 mb-3 text-sm"/>
            <label className="block text-[11px] uppercase tracking-wider text-[#8A8780] mb-1">Password</label>
            <input type="password" required value={password} onChange={e => setPassword(e.target.value)}
                     data-testid="airq-login-password"
                     className="w-full border rounded px-3 py-2 mb-4 text-sm"/>
            <button type="submit" disabled={loading} data-testid="airq-login-submit"
                      className="w-full py-2 rounded bg-[#0F766E] text-white disabled:opacity-50">
              {loading ? "Signing in…" : "Sign in"}
            </button>
          </>
        ) : (
          <>
            <div className="p-3 bg-[#F0F9FF] border border-[#7DD3FC] rounded text-xs mb-4 text-[#0C4A6E]">
              We sent a 6-digit code to <b>{otpStage.email_masked}</b>. Enter it to complete sign-in.
            </div>
            <label className="block text-[11px] uppercase tracking-wider text-[#8A8780] mb-1">OTP</label>
            <input required value={otp} onChange={e => setOtp(e.target.value.replace(/\D/g,"").slice(0,6))}
                     inputMode="numeric" maxLength={6}
                     data-testid="airq-login-otp"
                     className="w-full border rounded px-3 py-2 mb-4 text-lg tracking-[.5em] text-center font-mono"/>
            <button type="submit" disabled={loading || otp.length !== 6}
                      data-testid="airq-login-verify"
                      className="w-full py-2 rounded bg-[#0F766E] text-white disabled:opacity-50">
              {loading ? "Verifying…" : "Verify & sign in"}
            </button>
            <div className="flex justify-between mt-3 text-xs">
              <button type="button" onClick={resend} data-testid="airq-login-resend"
                        className="text-[#0369A1]">Resend code</button>
              <button type="button" onClick={() => { setOtpStage(null); setOtp(""); }}
                        className="text-[#8A8780]">Cancel</button>
            </div>
          </>
        )}
        <p className="text-[11px] text-[#8A8780] mt-4 text-center">
          Ask your Rescigo admin for account credentials.
        </p>
      </form>
    </div>
  );
}


// =====================================================
// Dashboard
// =====================================================
export function AirqAccountDashboard() {
  const nav = useNavigate();
  const [me, setMe] = useState(null);
  const [summary, setSummary] = useState(null);

  useEffect(() => {
    if (!localStorage.getItem(TOKEN_KEY)) {
      nav("/airq/login", { replace: true }); return;
    }
    Promise.all([
      airqApi.get("/airq-auth/me").then(r => setMe(r.data)),
      airqApi.get("/airq-auth/summary").then(r => setSummary(r.data)),
    ]).catch(err => {
      if (err?.response?.status === 401) {
        localStorage.removeItem(TOKEN_KEY);
        nav("/airq/login", { replace: true });
      } else {
        toast.error(err?.response?.data?.detail || "Failed to load");
      }
    });
  }, [nav]);

  const logout = () => {
    localStorage.removeItem(TOKEN_KEY);
    nav("/airq/login", { replace: true });
  };

  if (!me) return <div className="p-8 text-sm text-[#8A8780]">Loading…</div>;
  return (
    <div className="min-h-screen bg-[#F5F3EE]" data-testid="airq-dashboard-root">
      <header className="bg-white border-b p-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <AirplaneTilt size={22} className="text-[#0F766E]"/>
          <div>
            <div className="font-heading text-lg">AirQ portal</div>
            <div className="text-[11px] text-[#5C5A55]">
              {me.name} · {me.subtype} · {me.email}
            </div>
          </div>
        </div>
        <button onClick={logout} data-testid="airq-logout"
                  className="flex items-center gap-1 text-sm text-[#5C5A55] hover:text-[#B91C1C]">
          <SignOut size={14}/> Sign out
        </button>
      </header>
      <main className="p-4 max-w-5xl mx-auto space-y-4">
        {!summary ? <div className="text-sm text-[#8A8780]">Loading…</div>
          : summary.subtype === "pad_operator" ? <PadOperator s={summary}/>
          : summary.subtype === "aeromed_admin" ? <AeromedAdmin s={summary}/>
          : (summary.subtype === "dgca" || summary.subtype === "state_aviation")
              ? <RegulatorPanel s={summary}/>
          : <div className="text-sm">Unknown subtype: {summary.subtype}</div>}
      </main>
    </div>
  );
}

function PadOperator({ s }) {
  const p = s.pad || {};
  return (
    <div className="space-y-4" data-testid="pad-operator-panel">
      <div className="bg-white rounded-lg border p-5">
        <div className="text-xs uppercase tracking-wider text-[#8A8780]">Your helipad</div>
        <div className="font-heading text-2xl mt-1">{p.name || "Not assigned"}</div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-4 text-sm">
          <Kv k="Helipad ID" v={p.helipad_id}/>
          <Kv k="Govt ID"    v={p.govt_id}/>
          <Kv k="Kind"       v={p.kind}/>
          <Kv k="Ownership"  v={p.ownership}/>
          <Kv k="District"   v={p.district}/>
          <Kv k="LSGD"       v={p.lsgd}/>
          <Kv k="Ward"       v={p.ward}/>
          <Kv k="Licence"    v={p.licence_no}/>
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="bg-white rounded-lg border p-4">
          <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">
            Active missions · {(s.active_missions || []).length}
          </div>
          {(s.active_missions || []).length === 0
            ? <div className="text-sm text-[#8A8780]">No active flights touching your pad</div>
            : s.active_missions.map(m => (
              <div key={m.id} className="py-1.5 border-b last:border-0 text-sm">
                <div className="font-medium">{m.mission_no}</div>
                <div className="text-[11px] text-[#8A8780]">
                  {m.aircraft_call_sign} · {m.mission_kind}
                </div>
              </div>
            ))}
        </div>
        <div className="bg-white rounded-lg border p-4">
          <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">
            Approvals for this pad
          </div>
          {(s.approvals || []).length === 0
            ? <div className="text-sm text-[#8A8780]">No approvals in flight</div>
            : s.approvals.map(a => (
              <div key={a.id} className="py-1.5 border-b last:border-0 text-sm">
                <div className="font-medium">{a.approval_no}</div>
                <div className="text-[11px] text-[#8A8780]">{a.status}</div>
              </div>
            ))}
        </div>
      </div>
    </div>
  );
}
function AeromedAdmin({ s }) {
  return (
    <div className="space-y-4" data-testid="aeromed-admin-panel">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Stat label="Aircraft" v={s.aircraft_count} c="#0F766E"/>
        <Stat label="Missions" v={s.missions_count} c="#4338CA"/>
        <Stat label="In flight" v={s.aircraft.filter(a => a.status==="in_flight").length} c="#B91C1C"/>
        <Stat label="Available" v={s.aircraft.filter(a => a.status==="available").length} c="#166534"/>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="bg-white rounded-lg border p-4">
          <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">Aircraft</div>
          {s.aircraft.length === 0 ? <div className="text-sm text-[#8A8780]">No aircraft</div>
            : s.aircraft.map(a => (
              <div key={a.id} className="py-1.5 border-b last:border-0 text-sm flex justify-between">
                <div>
                  <div className="font-mono font-medium">{a.call_sign}</div>
                  <div className="text-[11px] text-[#8A8780]">{a.kind} · {a.ambulance_type || "n/a"}</div>
                </div>
                <span className="text-[10px] uppercase tracking-wider self-center"
                        style={{ color: a.status==="available" ? "#166534"
                                          : a.status==="in_flight" ? "#B45309"
                                          : "#7F1D1D" }}>
                  {a.status}
                </span>
              </div>
            ))}
        </div>
        <div className="bg-white rounded-lg border p-4">
          <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">Recent missions</div>
          {s.missions.slice(0, 20).map(m => (
            <div key={m.id} className="py-1.5 border-b last:border-0 text-sm">
              <div className="font-medium">{m.mission_no}</div>
              <div className="text-[11px] text-[#8A8780]">
                {m.mission_kind} · P{m.priority?.replace("P","")} · {m.status}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function RegulatorPanel({ s }) {
  const scope = s.all_states ? "All states (national)" :
                    (s.state_names || []).join(" · ") || "no states";
  const label = s.subtype === "dgca" ? "DGCA" : "State Aviation";
  return (
    <div className="space-y-4" data-testid="regulator-panel">
      <div className="bg-white rounded-lg border p-5">
        <div className="text-xs uppercase tracking-wider text-[#8A8780]">{label}</div>
        <div className="font-heading text-2xl mt-1">Regulator scope</div>
        <div className="text-sm text-[#5C5A55] mt-1">{scope}</div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Stat label="Pads in scope" v={s.pads_count} c="#0369A1"/>
        <Stat label="Clearances" v={(s.clearances || []).length} c="#0F766E"/>
        <Stat label="Open incidents" v={(s.incidents || []).length} c="#B91C1C"/>
        <Stat label="Pending approvals" v={(s.pending_approvals || []).length} c="#B45309"/>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="bg-white rounded-lg border p-4">
          <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">
            Recent clearance queue
          </div>
          {(s.clearances || []).length === 0 ? <div className="text-sm text-[#8A8780]">No missions in scope</div>
            : s.clearances.slice(0,20).map(m => (
              <div key={m.id} className="flex items-center justify-between py-1.5 border-b last:border-0 text-sm">
                <div>
                  <div className="font-medium">{m.mission_no}</div>
                  <div className="text-[11px] text-[#8A8780]">
                    {m.mission_kind} · {m.aircraft_call_sign || "unassigned"}
                  </div>
                </div>
                <span className="text-[10px] uppercase tracking-wider"
                        style={{ color: m.clearance_status === "cleared" ? "#166534"
                                           : m.clearance_status === "denied" ? "#7F1D1D"
                                           : "#4338CA" }}>
                  {m.clearance_status || "pending"}
                </span>
              </div>
            ))}
        </div>
        <div className="bg-white rounded-lg border p-4">
          <div className="text-xs uppercase tracking-wider text-[#8A8780] mb-2">
            Open incidents
          </div>
          {(s.incidents || []).length === 0 ? <div className="text-sm text-[#8A8780]">All clear</div>
            : s.incidents.map(i => (
              <div key={i.id} className="py-1.5 border-b last:border-0 text-sm">
                <div className="font-medium">{i.incident_no} · {i.severity}</div>
                <div className="text-[11px] text-[#8A8780]">{i.summary}</div>
              </div>
            ))}
        </div>
      </div>
    </div>
  );
}

function Kv({ k, v }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-wider text-[#8A8780]">{k}</div>
      <div className="text-sm font-medium">{v || "—"}</div>
    </div>
  );
}
function Stat({ label, v, c }) {
  return (
    <div className="p-4 bg-white rounded-lg border">
      <div className="text-[22px] font-heading font-semibold" style={{ color: c }}>{v}</div>
      <div className="text-[11px] uppercase tracking-[0.15em] text-[#8A8780] mt-1">{label}</div>
    </div>
  );
}
