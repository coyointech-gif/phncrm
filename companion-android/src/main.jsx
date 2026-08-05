import React, { useEffect, useState, useCallback } from "react";
import { createRoot } from "react-dom/client";
import { Preferences } from "@capacitor/preferences";

/**
 * Rescigo Phone — companion app entry (iter 145 · 6-digit passcode).
 *
 * Auth flow:
 *   • Admin sets a 6-digit passcode per operator from Web · Phone CRM → Passcodes
 *   • App prompts for `Phone or email` + `6-digit passcode`
 *   • POST /api/crm/phone/passcode/login → returns 30-day access JWT
 *
 * The JWT is stored in Capacitor Preferences and re-used across launches
 * until it expires or the user signs out. No per-device PIN dance —
 * the passcode itself is the credential.
 */

const SERVER_URL = "https://rescigo.in";
const SYNC_MS = 2 * 60 * 1000;

// ── Preferences helpers ──
async function getPref(k, def = "") {
  const v = await Preferences.get({ key: k });
  return v.value ?? def;
}
async function setPref(k, v) { await Preferences.set({ key: k, value: String(v) }); }
async function delPref(k) { await Preferences.remove({ key: k }); }

async function getDeviceId() {
  let id = await getPref("device_id", "");
  if (!id) {
    id = "phone-crm-" + Math.random().toString(36).slice(2, 10) +
                          Date.now().toString(36);
    await setPref("device_id", id);
  }
  return id;
}

// ── API ──
async function api(path, body, token) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${SERVER_URL}${path}`, {
    method: "POST", headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  const raw = await res.text();
  let data = null;
  try { data = raw ? JSON.parse(raw) : null; } catch { data = { raw }; }
  if (!res.ok) {
    const detail = data && data.detail;
    const msg =
      (detail && (detail.message || detail)) ||
      (data && data.message) ||
      `Request failed (${res.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

async function passcodeLogin({ identifier, passcode, deviceId }) {
  return api("/api/crm/phone/passcode/login",
    { identifier, passcode, device_id: deviceId });
}

// ── Call-log read (native bridge if present) ──
async function readNewCalls(sinceMs) {
  if (typeof window.CallLog !== "undefined") {
    const rows = await window.CallLog.list({ since: sinceMs || 0, limit: 200 });
    return rows.map((r) => ({
      external_id: `${r.date}_${r.number}_${r.type}`,
      number: r.number,
      type: String(r.type),
      started_at: new Date(r.date).toISOString(),
      duration_sec: r.duration || 0,
      display_name: r.name || null,
    }));
  }
  return [];
}

async function syncNow({ token, deviceId }) {
  const lastMs = Number(await getPref("last_synced_ms", "0")) || 0;
  const calls = await readNewCalls(lastMs);
  if (calls.length === 0) return { skipped: true };
  const res = await fetch(`${SERVER_URL}/api/crm/phone/sync`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ device_id: deviceId, calls }),
  });
  if (!res.ok) throw new Error(`Sync failed (${res.status})`);
  const data = await res.json();
  await setPref("last_synced_ms", String(Date.now()));
  return data;
}

// ═════════════════════════════════════════════════════════════════
// UI
// ═════════════════════════════════════════════════════════════════
function App() {
  const [screen, setScreen] = useState("loading");
  const [ctx, setCtx]       = useState({});
  const [err, setErr]       = useState(null);
  const [busy, setBusy]     = useState(false);
  const [status, setStatus] = useState(null);

  useEffect(() => {
    (async () => {
      const deviceId  = await getDeviceId();
      const token     = await getPref("token");
      const identifier = await getPref("identifier");
      const name      = await getPref("name");
      const role      = await getPref("role");
      setCtx({ deviceId, token, identifier, name, role });
      setScreen(token ? "home" : "login");
    })();
  }, []);

  const doLogin = async (identifier, passcode) => {
    setErr(null); setBusy(true);
    try {
      const r = await passcodeLogin({
        identifier, passcode, deviceId: ctx.deviceId,
      });
      await setPref("token", r.token);
      await setPref("identifier", identifier);
      await setPref("name", r.user?.name || "");
      await setPref("role", r.user?.role || "");
      setCtx((c) => ({
        ...c,
        token: r.token,
        identifier,
        name: r.user?.name || "",
        role: r.user?.role || "",
      }));
      setScreen("home");
    } catch (e) {
      setErr(String(e.message || e));
    }
    setBusy(false);
  };

  const doSync = useCallback(async () => {
    if (!ctx.token) return;
    setStatus({ running: true });
    try {
      const r = await syncNow({ token: ctx.token, deviceId: ctx.deviceId });
      setStatus({ running: false, ok: true, result: r });
    } catch (e) {
      const msg = String(e.message || e);
      // 401 → passcode revoked or token expired → drop to login screen
      if (/401|Not authenticated|Invalid token/i.test(msg)) {
        await delPref("token");
        setCtx((c) => ({ ...c, token: null }));
        setErr("Signed out — please sign in again.");
        setScreen("login");
        return;
      }
      setStatus({ running: false, ok: false, error: msg });
    }
  }, [ctx]);

  useEffect(() => {
    if (screen !== "home") return;
    doSync();
    const iv = setInterval(doSync, SYNC_MS);
    return () => clearInterval(iv);
  }, [screen, doSync]);

  const signOut = async () => {
    await delPref("token");
    setCtx((c) => ({ ...c, token: null }));
    setScreen("login");
  };

  const forgetDevice = async () => {
    await delPref("token"); await delPref("identifier");
    await delPref("name");  await delPref("role");
    setCtx({ deviceId: ctx.deviceId });
    setScreen("login");
  };

  if (screen === "loading") return <Splash/>;

  if (screen === "login")
    return (
      <Screen>
        <Header/>
        <div className="card">
          <div className="card-title">Sign in</div>
          <div className="muted small mb-3">
            Enter your <b>phone or email</b> and the <b>6-digit passcode</b> your admin gave you.
          </div>
          <LoginForm busy={busy} initial={ctx.identifier}
                       onSubmit={doLogin}/>
          {err && <div className="err">{err}</div>}
        </div>
        <div className="footer">
          <a className="footer-link"
             href="https://rescigo.in" target="_blank" rel="noreferrer">
            rescigo.in
          </a>
        </div>
      </Screen>
    );

  // Home
  return (
    <Screen>
      <Header user={ctx.name} role={ctx.role}/>
      <div className="card">
        <div className="card-title">Call log sync</div>
        <div className="muted small mb-3">
          Your phone&apos;s incoming, outgoing and missed calls are quietly synced
          to the Rescigo CRM every 2 minutes.
        </div>
        <button className="primary" onClick={doSync} disabled={status?.running}
                 data-testid="sync-now">
          {status?.running ? "Syncing…" : "Sync now"}
        </button>
        {status?.skipped && <div className="muted small mt-2">No new calls to sync.</div>}
        {status?.result && !status.result.skipped && (
          <div className="stats">
            <Stat label="Added"   value={status.result.inserted ?? 0} tone="ok"/>
            <Stat label="Updated" value={status.result.updated  ?? 0}/>
            <Stat label="Matched" value={status.result.matched  ?? 0} tone="accent"/>
          </div>
        )}
        {status?.error && <div className="err">{status.error}</div>}
      </div>

      <div className="row">
        <button className="link" onClick={signOut} data-testid="sign-out">
          Sign out
        </button>
        <button className="link" onClick={forgetDevice} data-testid="forget-device">
          Switch account
        </button>
      </div>
    </Screen>
  );
}

// ── UI atoms ─────────────────────────────────────────────────────
function Splash() {
  return (
    <div className="splash">
      <div className="logo-ring"/>
      <div className="brand">Rescigo Phone</div>
      <div className="muted small">Loading…</div>
    </div>
  );
}

function Header({ user, role }) {
  return (
    <div className="hdr">
      <div className="hdr-mark">R</div>
      <div className="hdr-txt">
        <div className="hdr-eyebrow">Rescigo · Phone CRM</div>
        <div className="hdr-title">
          {user ? `Hi, ${user.split(" ")[0]}` : "Companion app"}
        </div>
        {role && <div className="hdr-role">{roleLabel(role)}</div>}
      </div>
    </div>
  );
}

function LoginForm({ busy, initial, onSubmit }) {
  const [id, setId] = useState(initial || "");
  const [pc, setPc] = useState("");
  const ok = id.trim().length >= 3 && /^\d{6}$/.test(pc);
  return (
    <form onSubmit={(e) => { e.preventDefault(); if (ok) onSubmit(id.trim(), pc); }}
           data-testid="login-form">
      <label>Phone or email</label>
      <input value={id} required autoFocus autoComplete="username"
              data-testid="input-identifier"
              onChange={(e) => setId(e.target.value)}
              placeholder="9447700000 or you@rescigo.in"/>
      <label>6-digit passcode</label>
      <input value={pc} required type="password" inputMode="numeric"
              maxLength={6} autoComplete="one-time-code"
              data-testid="input-passcode"
              className="passcode-input"
              onChange={(e) => setPc(e.target.value.replace(/\D/g, "").slice(0, 6))}
              placeholder="••••••"/>
      <button type="submit" className="primary" disabled={!ok || busy}
               data-testid="btn-login">
        {busy ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}

function Stat({ label, value, tone }) {
  return (
    <div className={`stat ${tone || ""}`}>
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}

function Screen({ children }) {
  return <div className="screen">{children}</div>;
}

function roleLabel(r) {
  const m = {
    superadmin: "Super Admin", admin: "Admin", manager: "Manager",
    office: "Office", office_staff: "Office Staff",
    service_coordinator: "Coordinator", coordinator: "Coordinator",
    hr: "HR",
  };
  return m[r] || r;
}

createRoot(document.getElementById("root")).render(<App/>);
