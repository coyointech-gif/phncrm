import React, { useEffect, useState, useCallback } from "react";
import { createRoot } from "react-dom/client";
import { Preferences } from "@capacitor/preferences";
// Community plugin — see plugin-notes.md for install / native alt.
// import { CallLog } from "capacitor-plugin-call-log";

/**
 * Rescigo Phone — companion app entry.
 *
 * Screens:
 *  1. Login (base URL + email + PIN → JWT)
 *  2. Home (sync progress, last-sync timestamp, "Sync now")
 *
 * The sync loop fires every 120s while the app is foregrounded (Android
 * suspends JS in the background — the release build should register a
 * Foreground Service that runs the sync every 15 min. See
 * plugin-notes.md).
 */

const SYNC_INTERVAL_MS = 2 * 60 * 1000;

async function getPref(k, def = "") {
  const v = await Preferences.get({ key: k });
  return v.value ?? def;
}
async function setPref(k, v) { await Preferences.set({ key: k, value: String(v) }); }

async function login({ baseUrl, email, pin }) {
  const res = await fetch(`${baseUrl}/api/mobile-auth/pin-login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, pin }),
  });
  if (!res.ok) throw new Error(`Login failed (${res.status})`);
  const data = await res.json();
  return data.access_token || data.token;
}

async function readNewCalls(sinceMs) {
  // If capacitor-plugin-call-log is installed, replace the mock below.
  // The plugin returns rows like: { number, type, date (ms epoch), duration, name }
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
  // Dev fallback — no call log available (running in browser).
  return [];
}

async function syncNow({ baseUrl, token, deviceId }) {
  const lastMs = Number((await getPref("last_synced_ms", "0"))) || 0;
  const calls = await readNewCalls(lastMs);
  if (calls.length === 0) return { skipped: true };
  const res = await fetch(`${baseUrl}/api/crm/phone/sync`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Authorization": `Bearer ${token}`,
    },
    body: JSON.stringify({ device_id: deviceId, calls }),
  });
  if (!res.ok) throw new Error(`Sync failed (${res.status})`);
  const data = await res.json();
  await setPref("last_synced_ms", Date.now());
  return data;
}

function App() {
  const [screen, setScreen] = useState("loading");
  const [state, setState] = useState({});
  const [status, setStatus] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    (async () => {
      const token = await getPref("token");
      const baseUrl = await getPref("base_url", "https://rescigo.in");
      if (token) {
        setState((s) => ({ ...s, baseUrl, token }));
        setScreen("home");
      } else {
        setState({ baseUrl });
        setScreen("login");
      }
    })();
  }, []);

  const doLogin = async (email, pin, baseUrl) => {
    setErr(null);
    try {
      const token = await login({ baseUrl, email, pin });
      await setPref("token", token);
      await setPref("base_url", baseUrl);
      setState({ baseUrl, token });
      setScreen("home");
    } catch (e) { setErr(String(e.message || e)); }
  };

  const doSync = useCallback(async () => {
    if (!state.token) return;
    setStatus({ running: true });
    try {
      const r = await syncNow({ baseUrl: state.baseUrl, token: state.token,
                                  deviceId: "device-1" });
      setStatus({ running: false, ok: true, result: r });
    } catch (e) {
      setStatus({ running: false, ok: false, error: String(e.message || e) });
    }
  }, [state]);

  useEffect(() => {
    if (screen !== "home") return;
    doSync();
    const iv = setInterval(doSync, SYNC_INTERVAL_MS);
    return () => clearInterval(iv);
  }, [screen, doSync]);

  if (screen === "loading") return <div className="p">Loading…</div>;

  if (screen === "login") {
    return (
      <div className="p">
        <h1>Rescigo Phone</h1>
        <p className="sub">Sign in with your staff email + PIN.</p>
        <LoginForm defaultBaseUrl={state.baseUrl} onSubmit={doLogin}/>
        {err && <p className="err">{err}</p>}
      </div>
    );
  }

  return (
    <div className="p">
      <h1>Rescigo Phone · Sync</h1>
      <button className="primary" onClick={doSync} disabled={status?.running}>
        {status?.running ? "Syncing…" : "Sync now"}
      </button>
      {status?.result && (
        <div className="card">
          <b>Last sync</b>
          <div>inserted: {status.result.inserted ?? 0}</div>
          <div>updated: {status.result.updated ?? 0}</div>
          <div>matched: {status.result.matched ?? 0}</div>
        </div>
      )}
      {status?.error && <p className="err">{status.error}</p>}
      <button className="link" onClick={async () => {
        await Preferences.remove({ key: "token" });
        setScreen("login");
      }}>Sign out</button>
    </div>
  );
}

function LoginForm({ defaultBaseUrl, onSubmit }) {
  const [baseUrl, setBaseUrl] = useState(defaultBaseUrl || "https://rescigo.in");
  const [email, setEmail] = useState("");
  const [pin, setPin] = useState("");
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit(email, pin, baseUrl); }}>
      <label>Server URL</label>
      <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} required/>
      <label>Email</label>
      <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required/>
      <label>PIN</label>
      <input type="password" inputMode="numeric" value={pin}
              onChange={(e) => setPin(e.target.value)} required/>
      <button type="submit" className="primary">Sign in</button>
    </form>
  );
}

createRoot(document.getElementById("root")).render(<App/>);
