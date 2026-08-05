import React, { useEffect, useState, useCallback } from "react";
import { createRoot } from "react-dom/client";
import { Preferences } from "@capacitor/preferences";

/**
 * Rescigo Phone — companion app entry.
 *
 * Auth flow (matches web staff app `/staff/login`, option "password"):
 *   1. First launch  → Phone + Password  → POST /mobile-auth/password-login
 *   2. Post-login    → prompt to set a 4-digit PIN for quick unlock
 *                      → POST /mobile-auth/pin/set  (Bearer JWT)
 *   3. Next launches → phone remembered, only PIN required
 *                      → POST /mobile-auth/pin/unlock
 *
 * Screens:
 *   login    → phone + password
 *   set-pin  → choose 4-digit PIN after first sign-in
 *   pin      → returning user quick-unlock
 *   home     → sync progress, last-sync timestamp, "Sync now"
 */

const SERVER_URL   = "https://rescigo.in";
const SYNC_MS      = 2 * 60 * 1000;

// ── Preferences helpers ─────────────────────────────────────────────
async function getPref(k, def = "") {
  const v = await Preferences.get({ key: k });
  return v.value ?? def;
}
async function setPref(k, v) {
  await Preferences.set({ key: k, value: String(v) });
}
async function delPref(k) {
  await Preferences.remove({ key: k });
}

// ── Stable per-device id ─────────────────────────────────────────────
async function getDeviceId() {
  let id = await getPref("device_id", "");
  if (!id) {
    id = "dev_" + Math.random().toString(36).slice(2, 10) +
                    Date.now().toString(36);
    await setPref("device_id", id);
  }
  return id;
}

// ── API helpers ─────────────────────────────────────────────────────
async function api(path, body, token) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${SERVER_URL}${path}`, {
    method: "POST",
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });
  const raw = await res.text();
  let data = null;
  try { data = raw ? JSON.parse(raw) : null; } catch { data = { raw }; }
  if (!res.ok) {
    const msg = (data && (data.detail?.message || data.detail || data.message)) ||
                 `Request failed (${res.status})`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

async function passwordLogin({ phone, password, deviceId }) {
  return api("/api/mobile-auth/password-login", {
    user_type: "staff",
    identifier: phone,
    password,
    device_id: deviceId,
  });
}

async function pinSet({ pin, deviceId, token }) {
  return api("/api/mobile-auth/pin/set", { pin, device_id: deviceId }, token);
}

async function pinUnlock({ phone, pin, deviceId }) {
  return api("/api/mobile-auth/pin/unlock", {
    user_type: "staff",
    identifier: phone,
    device_id: deviceId,
    pin,
  });
}

// ── Call-log read (native fallback) ──────────────────────────────────
async function readNewCalls(sinceMs) {
  // If a native bridge exposes window.CallLog, use it (see plugin-notes.md).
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

// ═══════════════════════════════════════════════════════════════════
// UI
// ═══════════════════════════════════════════════════════════════════
function App() {
  const [screen, setScreen] = useState("loading");
  const [ctx, setCtx]       = useState({});   // { deviceId, phone, token, name }
  const [err, setErr]       = useState(null);
  const [busy, setBusy]     = useState(false);
  const [status, setStatus] = useState(null);

  // Boot: decide initial screen.
  useEffect(() => {
    (async () => {
      const deviceId  = await getDeviceId();
      const token     = await getPref("token");
      const phone     = await getPref("phone");
      const name      = await getPref("name");
      const hasPin    = (await getPref("has_pin")) === "true";
      const base = { deviceId, phone, token, name };
      setCtx(base);
      if (token) { setScreen("home"); return; }
      if (phone && hasPin) { setScreen("pin"); return; }
      setScreen("login");
    })();
  }, []);

  // ── actions ──────────────────────────────────────────────────────
  const doLogin = async (phone, password) => {
    setErr(null); setBusy(true);
    try {
      const r = await passwordLogin({ phone, password, deviceId: ctx.deviceId });
      await setPref("token", r.token);
      await setPref("phone", phone);
      await setPref("name",  r.user?.name || "");
      await setPref("has_pin", String(!!r.device?.has_pin));
      setCtx((c) => ({ ...c, token: r.token, phone, name: r.user?.name || "" }));
      if (r.device?.has_pin) setScreen("home");
      else setScreen("set-pin");
    } catch (e) { setErr(String(e.message || e)); }
    setBusy(false);
  };

  const doSetPin = async (pin) => {
    setErr(null); setBusy(true);
    try {
      await pinSet({ pin, deviceId: ctx.deviceId, token: ctx.token });
      await setPref("has_pin", "true");
      setScreen("home");
    } catch (e) { setErr(String(e.message || e)); }
    setBusy(false);
  };

  const doPinUnlock = async (pin) => {
    setErr(null); setBusy(true);
    try {
      const r = await pinUnlock({ phone: ctx.phone, pin, deviceId: ctx.deviceId });
      await setPref("token", r.token);
      setCtx((c) => ({ ...c, token: r.token, name: r.user?.name || c.name }));
      setScreen("home");
    } catch (e) { setErr(String(e.message || e)); }
    setBusy(false);
  };

  const doSync = useCallback(async () => {
    if (!ctx.token) return;
    setStatus({ running: true });
    try {
      const r = await syncNow({ token: ctx.token, deviceId: ctx.deviceId });
      setStatus({ running: false, ok: true, result: r });
    } catch (e) {
      setStatus({ running: false, ok: false, error: String(e.message || e) });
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
    // Preserve phone + has_pin so quick-unlock still works next time.
    setScreen((await getPref("has_pin")) === "true" ? "pin" : "login");
  };

  const forgetDevice = async () => {
    await delPref("token"); await delPref("phone");
    await delPref("name");  await delPref("has_pin");
    setCtx({ deviceId: ctx.deviceId });
    setScreen("login");
  };

  // ── render ───────────────────────────────────────────────────────
  if (screen === "loading") return <Shell><p className="muted">Loading…</p></Shell>;

  if (screen === "login")
    return (
      <Shell subtitle="Sign in with your staff phone and password.">
        <LoginForm busy={busy} onSubmit={doLogin} />
        {err && <p className="err">{err}</p>}
      </Shell>
    );

  if (screen === "set-pin")
    return (
      <Shell subtitle={`Hi ${ctx.name || "there"} — set a 4-digit PIN for quick sign-in.`}>
        <PinForm label="New 4-digit PIN" submitLabel="Save PIN"
                  busy={busy} onSubmit={doSetPin} />
        {err && <p className="err">{err}</p>}
      </Shell>
    );

  if (screen === "pin")
    return (
      <Shell subtitle={`Welcome back${ctx.name ? ", " + ctx.name : ""}. Enter your PIN.`}>
        <div className="muted small">Signed in as <b>{ctx.phone}</b></div>
        <PinForm label="4-digit PIN" submitLabel="Unlock"
                  busy={busy} onSubmit={doPinUnlock} />
        {err && <p className="err">{err}</p>}
        <button className="link" onClick={forgetDevice} data-testid="forget-device">
          Not you? Use a different account
        </button>
      </Shell>
    );

  // home
  return (
    <Shell title="Rescigo Phone · Sync"
            subtitle={ctx.name ? `Signed in as ${ctx.name}` : null}>
      <button className="primary" onClick={doSync} disabled={status?.running}
               data-testid="sync-now">
        {status?.running ? "Syncing…" : "Sync now"}
      </button>
      {status?.skipped && <p className="muted small">No new calls to sync.</p>}
      {status?.result && !status.result.skipped && (
        <div className="card">
          <b>Last sync</b>
          <div>inserted: {status.result.inserted ?? 0}</div>
          <div>updated:  {status.result.updated  ?? 0}</div>
          <div>matched:  {status.result.matched  ?? 0}</div>
        </div>
      )}
      {status?.error && <p className="err">{status.error}</p>}
      <div className="row">
        <button className="link" onClick={signOut} data-testid="sign-out">Sign out</button>
        <button className="link" onClick={forgetDevice} data-testid="forget-device">Forget device</button>
      </div>
    </Shell>
  );
}

// ── shared components ──────────────────────────────────────────────
function Shell({ title = "Rescigo Phone", subtitle, children }) {
  return (
    <div className="p" data-testid="shell">
      <h1>{title}</h1>
      {subtitle && <p className="sub">{subtitle}</p>}
      {children}
    </div>
  );
}

function LoginForm({ busy, onSubmit }) {
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit(phone.trim(), password); }}
           data-testid="login-form">
      <label>Phone</label>
      <input value={phone} inputMode="tel" autoFocus required
              data-testid="input-phone"
              onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))} />
      <label>Password</label>
      <input type="password" value={password} required
              data-testid="input-password"
              onChange={(e) => setPassword(e.target.value)} />
      <button type="submit" className="primary" disabled={busy}
               data-testid="btn-login">
        {busy ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}

function PinForm({ label, submitLabel, busy, onSubmit }) {
  const [pin, setPin] = useState("");
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit(pin); }}
           data-testid="pin-form">
      <label>{label}</label>
      <input type="password" inputMode="numeric" value={pin} autoFocus required
              maxLength={4}
              data-testid="input-pin"
              onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 4))} />
      <button type="submit" className="primary" disabled={busy || pin.length !== 4}
               data-testid="btn-pin">
        {busy ? "…" : submitLabel}
      </button>
    </form>
  );
}

createRoot(document.getElementById("root")).render(<App/>);
