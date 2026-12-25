import React, { useEffect, useState, useCallback, useRef } from "react";
import { createRoot } from "react-dom/client";
import { Preferences } from "@capacitor/preferences";
import { registerPlugin } from "@capacitor/core";
import { Ic, Avatar, CALL_TYPES, OUTCOMES, label, dur, dt, fmtPhone } from "./ui.jsx";
import { Home, CallScreen, LogSheet, History, Callbacks, Customers, Profile } from "./screens.jsx";

// Native bridge — see companion-android/native/RescigoPhonePlugin.kt.
// On non-Android web (dev previews) this returns a stub whose calls
// throw, and the JS side degrades gracefully.
const RescigoPhone = registerPlugin("RescigoPhone");

/**
 * Rescigo Phone — companion app (iter 146).
 *
 *   • Login   : phone/email + 6-digit passcode  → 30-day JWT
 *   • Home    : sync call log, start caller-ID overlay, quick stats
 *   • Search  : find a customer by name/phone/code and tap-to-dial
 */

const SERVER_URL = "https://rescigo.in";
const SYNC_MS = 2 * 60 * 1000;
const UPDATE_CHECK_MS = 30 * 60 * 1000;
// Public GitHub releases feed — no auth needed. Owner/repo can be
// overridden at build time via VITE_GH_REPO if the repo is renamed.
const GH_LATEST_URL = (import.meta.env?.VITE_GH_REPO
  || "rescigo/rescigo-master-panel");
const UPDATE_MANIFEST_URL =
  `https://api.github.com/repos/${GH_LATEST_URL}/releases/latest`;

// ── Preferences (JS side — WebView localStorage-like) ──────────────
const P = {
  async get(k, def = "") { return (await Preferences.get({ key: k })).value ?? def; },
  async set(k, v)       { await Preferences.set({ key: k, value: String(v) }); },
  async del(k)          { await Preferences.remove({ key: k }); },
};

async function getDeviceId() {
  let id = await P.get("device_id", "");
  if (!id) {
    id = "phone-crm-" + Math.random().toString(36).slice(2, 10) +
                          Date.now().toString(36);
    await P.set("device_id", id);
  }
  return id;
}

// ── Native helpers with graceful fallback ─────────────────────────
async function nativeCall(fn, args, fallback = null) {
  try { return await RescigoPhone[fn](args || {}); }
  catch (e) {
    console.warn(`[RescigoPhone] ${fn} failed:`, e?.message || e);
    return fallback;
  }
}

/** Like nativeCall but reports why it failed ("missing" = this APK doesn't have the method). */
async function nativeTry(fn, args) {
  try {
    if (typeof RescigoPhone[fn] !== "function") return { ok: false, missing: true };
    return { ok: true, data: await RescigoPhone[fn](args || {}) };
  } catch (e) {
    const m = String(e?.message || e || "");
    return { ok: false, missing: /not implemented|is not a function|UNIMPLEMENTED/i.test(m), error: m };
  }
}

async function saveAuthNative(token) {
  return nativeCall("saveAuth", { base_url: SERVER_URL, token });
}

// ── In-app updater ────────────────────────────────────────────────
// Polls the public GitHub Releases API for `phone-crm-v*` tags and
// compares versionCode (encoded as YYMMDDHHMM in the CI workflow) to
// what the native plugin reports. On a newer release we surface a
// banner; the user taps it and we hand the signed APK to Android's
// package installer. Because the release is signed with the same
// keystore, the OS treats it as an update and preserves data.
function parseVersionCodeFromTag(tag) {
  // tag looks like `phone-crm-v1.4.0` — we don't derive versionCode
  // from the semver directly; instead we ship an asset naming rule
  // and pick the "phone-crm-v" release with the largest published_at.
  const m = /^phone-crm-v(.+)$/.exec(tag || "");
  return m ? m[1] : null;
}
function semverGt(a, b) {
  const pa = String(a || "0").split(".").map(n => parseInt(n, 10) || 0);
  const pb = String(b || "0").split(".").map(n => parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] || 0, y = pb[i] || 0;
    if (x > y) return true;
    if (x < y) return false;
  }
  return false;
}
async function fetchLatestRelease() {
  const res = await fetch(UPDATE_MANIFEST_URL, {
    headers: { Accept: "application/vnd.github+json" },
  });
  if (!res.ok) throw new Error(`GitHub API HTTP ${res.status}`);
  const data = await res.json();
  const version = parseVersionCodeFromTag(data.tag_name);
  const apk = (data.assets || []).find(a => a.name?.endsWith(".apk"));
  return {
    version_name: version,
    apk_url: apk?.browser_download_url || null,
    notes: data.body || "",
    published_at: data.published_at,
  };
}
async function currentNativeVersion() {
  const r = await nativeCall("checkVersion");
  return r || { versionName: "0.0.0", versionCode: 0 };
}

async function listNativeCalls(sinceMs) {
  const r = await nativeCall("list", { since: String(sinceMs || 0), limit: 200 });
  const rows = r?.rows || [];
  return rows.map((row) => ({
    external_id: `${row.date}_${row.number}_${row.type}`,
    number: row.number || "",
    type: String(row.type),
    started_at: new Date(row.date).toISOString(),
    duration_sec: row.duration || 0,
    display_name: row.name || null,
    // Iter 211 — expose SIM info from the native layer when available so
    // the Home tab can badge each row with SIM 1 / SIM 2. Older Android
    // versions return null; the UI degrades gracefully.
    subscription_id: row.subscription_id ?? null,
    phone_account_id: row.phone_account_id ?? null,
    date_ms: Number(row.date) || 0,
  }));
}

// Iter 211 — SIM list from the native SubscriptionManager. Falls back
// to `[]` when the plugin method or the READ_PHONE_STATE permission is
// unavailable so we never crash the JS shell.
async function listNativeSims() {
  const r = await nativeCall("listSims");
  return r?.sims || [];
}

// ── Backend API ───────────────────────────────────────────────────
async function backend(path, { method = "GET", body, token, params } = {}) {
  const url = new URL(`${SERVER_URL}${path}`);
  if (params) Object.entries(params).forEach(([k, v]) =>
    v != null && url.searchParams.set(k, v));
  const res = await fetch(url.toString(), {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const raw = await res.text();
  let data = null;
  try { data = raw ? JSON.parse(raw) : null; } catch { data = { raw }; }
  if (!res.ok) {
    const d = data && data.detail;
    const msg = (d && (d.message || d)) || (data && data.message) ||
                 `Request failed (${res.status})`;
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status;
    throw err;
  }
  return data;
}

const passcodeLogin = (identifier, passcode, deviceId) =>
  backend("/api/crm/phone/passcode/login", {
    method: "POST",
    body: { identifier, passcode, device_id: deviceId },
  });

const doSearch = (q, token) =>
  backend("/api/crm/phone/search", { params: { q, limit: 20 }, token });

async function syncNow({ token, deviceId }) {
  const lastMs = Number(await P.get("last_synced_ms", "0")) || 0;
  const calls = await listNativeCalls(lastMs);
  if (calls.length === 0) return { skipped: true };
  const data = await backend("/api/crm/phone/sync", {
    method: "POST",
    body: { device_id: deviceId, calls },
    token,
  });
  await P.set("last_synced_ms", String(Date.now()));
  return data;
}

// Iter 211 — always fetches the last 24 h of call history for the Home
// tab list. Independent of the sync cursor so the user can see recent
// activity even between sync runs. Marks each row `synced` if its
// `date_ms` predates the last successful sync.
async function loadRecentCalls() {
  const since = Date.now() - 24 * 60 * 60 * 1000;
  const rows  = await listNativeCalls(since);
  const lastSyncedMs = Number(await P.get("last_synced_ms", "0")) || 0;
  return rows.map(r => ({ ...r, synced: r.date_ms <= lastSyncedMs }));
}
// ═══════════════════════════════════════════════════════════════════
// UI — Rescigo Phone CRM (forest-green redesign)
// ═══════════════════════════════════════════════════════════════════
const api = (token) => (path, opts = {}) => backend(path, { ...opts, token });
const uid = () => (crypto?.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2, 12)}`);
const LOGO = `${SERVER_URL}/brand/pwa-192.png`;

async function queuePush(key, item) {
  const q = JSON.parse((await P.get(key, "[]")) || "[]");
  q.push(item);
  await P.set(key, JSON.stringify(q.slice(-200)));
  return q.length;
}

function App() {
  const [screen, setScreen] = useState("loading");
  const [tab, setTab] = useState("home");
  const [histTab, setHistTab] = useState("all");
  const [ctx, setCtx] = useState({});
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const [dash, setDash] = useState(null);
  const [call, setCall] = useState(null);        // native live call
  const [row, setRow] = useState(null);          // backend phone_calls row for it
  const [showCall, setShowCall] = useState(false);
  const [log, setLog] = useState(null);          // {row, customer, number}
  const [detail, setDetail] = useState(null);
  const [staff, setStaff] = useState([]);
  const [pending, setPending] = useState(0);
  const [perms, setPerms] = useState({});
  const [oldApk, setOldApk] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [update, setUpdate] = useState(null);
  const [toast, setToast] = useState("");
  const [version, setVersion] = useState("");
  const bootRef = useRef(false);
  const callRef = useRef(null);
  callRef.current = call;
  const A = useCallback((p, o) => api(ctx.token)(p, o), [ctx.token]);
  const flash = (m) => { setToast(m); setTimeout(() => setToast(""), 2600); };

  // updater (unchanged behaviour)
  useEffect(() => {
    (async () => {
      try {
        const [remote, local] = await Promise.all([fetchLatestRelease(), currentNativeVersion()]);
        setVersion(local.versionName || "");
        if (remote?.version_name && remote?.apk_url && semverGt(remote.version_name, local.versionName || "0.0.0")) setUpdate(remote);
      } catch { /* best effort */ }
    })();
  }, []);

  useEffect(() => {
    if (bootRef.current) return;
    bootRef.current = true;
    (async () => {
      const deviceId = await getDeviceId();
      const lc = await nativeTry("lastCrash");
      if (lc.ok && lc.data?.crash) {
        fetch(`${SERVER_URL}/api/public/companion/crash-report`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ device_id: deviceId, crash: lc.data.crash, at: lc.data.at, version: lc.data.version, android: lc.data.android, device: lc.data.device }) }).catch(() => {});
      }
      const c = { deviceId, token: await P.get("token"), identifier: await P.get("identifier"), name: await P.get("name"), role: await P.get("role") };
      setCtx(c);
      if (c.token) await saveAuthNative(c.token);
      setScreen(c.token ? "app" : "login");
    })();
  }, []);

  const signOut = async () => { await P.del("token"); await saveAuthNative(""); setCtx((c) => ({ ...c, token: null })); setScreen("login"); };
  const guard = async (fn) => {
    try { return await fn(); } catch (e) { if (e.status === 401) { await signOut(); setErr("Signed out — please sign in again."); } throw e; }
  };

  const doLogin = async (identifier, passcode) => {
    setErr(null); setBusy(true);
    try {
      const r = await passcodeLogin(identifier, passcode, ctx.deviceId);
      await P.set("token", r.token); await P.set("identifier", identifier); await P.set("name", r.user?.name || ""); await P.set("role", r.user?.role || "");
      await saveAuthNative(r.token);
      setCtx((c) => ({ ...c, token: r.token, identifier, name: r.user?.name || "", role: r.user?.role || "" }));
      setScreen("app");
    } catch (e) { setErr(String(e.message || e)); }
    setBusy(false);
  };

  const loadDash = useCallback(() => ctx.token && A("/api/crm/phone/dashboard", { params: { mine: true } }).then(setDash).catch(() => {}), [A, ctx.token]);
  const loadPerms = useCallback(async () => {
    const [d, ov, nt, cl] = await Promise.all([nativeTry("isDefaultDialer"), nativeTry("hasOverlayPermission"), nativeTry("notificationsEnabled"), nativeTry("callLogPermission")]);
    const old = cl.missing || d.missing;
    setOldApk(old);
    let callLog = !!cl.data?.granted;
    if (cl.missing) { const l = await nativeTry("list", { since: String(Date.now()), limit: 1 }); callLog = l.ok; }
    setPerms({ dialer: !!d.data?.granted, overlay: !!ov.data?.granted, notifications: nt.missing ? null : !!nt.data?.granted, callLog });
  }, []);
  useEffect(() => {
    const re = () => { if (document.visibilityState === "visible") loadPerms(); };
    document.addEventListener("visibilitychange", re);
    window.addEventListener("focus", re);
    return () => { document.removeEventListener("visibilitychange", re); window.removeEventListener("focus", re); };
  }, [loadPerms]);

  // ── offline queues: call events + call logs ────────────────────
  const flush = useCallback(async () => {
    if (!ctx.token) return;
    for (const key of ["pending_events", "pending_logs"]) {
      const q = JSON.parse((await P.get(key, "[]")) || "[]");
      const left = [];
      for (const item of q) {
        try { await A(key === "pending_events" ? "/api/crm/phone/events" : "/api/crm/phone/calls/save", { method: "POST", body: item }); }
        catch (e) { if (!e.status || e.status >= 500) left.push(item); }
      }
      await P.set(key, JSON.stringify(left));
    }
    setPending(JSON.parse((await P.get("pending_logs", "[]")) || "[]").length);
  }, [A, ctx.token]);

  const doSync = useCallback(async () => {
    if (!ctx.token) return;
    setStatus({ running: true });
    try { setStatus({ running: false, ok: true, result: await guard(() => syncNow({ token: ctx.token, deviceId: ctx.deviceId })) }); }
    catch (e) { setStatus({ running: false, ok: false, error: String(e.message || e) }); }
    loadDash();
  }, [ctx, loadDash]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (screen !== "app") return undefined;
    loadDash(); loadPerms(); flush(); doSync();
    A("/api/crm/phone/assignees").then(setStaff).catch(() => {});
    const t1 = setInterval(loadDash, 30000), t2 = setInterval(doSync, SYNC_MS), t3 = setInterval(flush, 30000);
    const on = () => flush();
    window.addEventListener("online", on);
    return () => { clearInterval(t1); clearInterval(t2); clearInterval(t3); window.removeEventListener("online", on); };
  }, [screen]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── live call bridge (native → JS → backend) ───────────────────
  const onEvent = useCallback(async (ev) => {
    setCall((c) => ({ ...(c && c.call_key === ev.call_key ? c : {}), ...ev, answeredAt: ev.state === "active" && !(c && c.answeredAt) ? Date.now() : c?.answeredAt,
      muted: ev.state === "muted" ? true : ev.state === "unmuted" ? false : c?.muted, state: ["muted", "unmuted"].includes(ev.state) ? (c?.state || "active") : ev.state }));
    if (["ringing", "dialing"].includes(ev.state)) { setShowCall(true); setRow(null); }
    try { const r = await A("/api/crm/phone/events", { method: "POST", body: { ...ev, device_id: ctx.deviceId } }); if (r?.call) setRow(r.call); }
    catch (e) { if (!e.status || e.status >= 500) await queuePush("pending_events", { ...ev, device_id: ctx.deviceId }); }
    if (["ended", "missed", "rejected"].includes(ev.state)) { loadDash(); setRefresh((x) => x + 1); }
  }, [A, ctx.deviceId, loadDash]);

  useEffect(() => {
    if (screen !== "app") return undefined;
    let h;
    (async () => {
      try { h = await RescigoPhone.addListener("callState", onEvent); } catch { /* old APK */ }
      const a = await nativeCall("activeCall");
      if (a?.call) { setCall({ ...a.call, state: a.call.state === 4 ? "active" : a.call.state === 2 ? "ringing" : a.call.state === 3 ? "holding" : "dialing" }); setShowCall(true); }
    })();
    const ui = () => setShowCall(true);
    window.addEventListener("rescigo:call-ui", ui);
    if (window.__RESCIGO_CALL__) setShowCall(true);
    return () => { h?.remove?.(); window.removeEventListener("rescigo:call-ui", ui); };
  }, [screen, onEvent]);

  // web CRM → phone commands while a call is live
  useEffect(() => {
    if (!call || ["ended", "missed", "rejected"].includes(call.state)) return undefined;
    const t = setInterval(async () => {
      try {
        const r = await A("/api/crm/phone/commands");
        for (const c of r.commands || []) {
          const res = await nativeCall("callControl", { action: c.action, call_key: callRef.current?.call_key });
          await A(`/api/crm/phone/commands/${c.id}/ack`, { method: "POST", body: { ok: !!res?.ok, error: res?.error } });
        }
      } catch { /* retry next tick */ }
    }, 2000);
    return () => clearInterval(t);
  }, [call?.call_key, call?.state, A]); // eslint-disable-line react-hooks/exhaustive-deps

  const control = async (action) => {
    const r = await nativeCall("callControl", { action, call_key: call?.call_key });
    if (!r?.ok) flash(r?.error || "Make Rescigo Phone your default phone app to control calls");
  };
  const dial = async (number) => {
    const n = String(number || "").replace(/[^\d+*#]/g, "");
    if (n.length < 3) return flash("Enter a phone number");
    const a = await nativeTry("placeCall", { number: n });
    if (a.ok) return;
    const b = await nativeTry("openDialer", { number: n });
    if (!b.ok) window.location.href = `tel:${n}`;
  };
  const saveLog = async (body) => {
    const item = { ...body, client_ref: uid() };
    try { await guard(() => A("/api/crm/phone/calls/save", { method: "POST", body: item })); flash("Call log saved"); }
    catch (e) {
      if (e.status && e.status < 500) throw e;
      setPending(await queuePush("pending_logs", item)); flash("Saved offline — will sync when you're back online");
    }
    setLog(null); setDetail(null); loadDash(); setRefresh((x) => x + 1);
    if (call && ["ended", "missed", "rejected"].includes(call.state)) { setCall(null); setRow(null); setShowCall(false); }
  };
  const grant = async (k) => {
    if (k === "dialer") {
      if (oldApk) {
        flash("This phone has the older Rescigo Phone app. Install the new version to use it as your phone app.");
        await nativeTry("requestTelHandlerDefault");
      } else {
        const r = await nativeTry("requestDialerRole");
        if (r.data?.supported === false) { flash("This phone doesn't allow changing the phone app — opening Default apps settings"); await nativeTry("openDefaultAppsSettings"); }
        else if (!r.ok) { flash(r.error || "Couldn't open the prompt — opening Default apps settings"); await nativeTry("openDefaultAppsSettings"); }
        else if (r.data && r.data.granted === false) { flash("Not changed. Pick 'Rescigo Phone' under Default apps → Phone app"); await nativeTry("openDefaultAppsSettings"); }
      }
    }
    if (k === "callLog") {
      const r = await nativeTry("list", { since: String(Date.now()), limit: 1 });
      if (!r.ok) {
        flash("Call log access is blocked. Turn on 'Call logs' in App info → Permissions.");
        const s2 = await nativeTry("openAppSettings");
        if (!s2.ok) await nativeTry("requestTelHandlerDefault");
      } else doSync();
    }
    if (k === "overlay") {
      const r = await nativeTry("requestOverlay");
      if (r.data?.granted) await nativeTry("startOverlay"); else if (!r.ok) flash(r.error || "Couldn't open overlay settings");
    }
    if (k === "notifications") {
      const r = await nativeTry("openNotificationSettings");
      if (!r.ok) flash("Open Android Settings → Apps → Rescigo Phone → Notifications and turn them on.");
    }
    setTimeout(loadPerms, 1500);
  };
  const onAction = (k) => {
    if (k === "active") { if (call) setShowCall(true); else flash("No active call right now"); }
    if (k === "search") setTab("customers");
    if (k === "log") setLog({ row: null, customer: null, number: "" });
    if (k === "missed" || k === "recent") { setHistTab(k === "missed" ? "missed" : "all"); setTab("calls"); }
    if (k === "callbacks") setTab("callbacks");
  };

  if (screen === "loading") return <div className="splash"><img src={LOGO} alt="" width="72" height="72" style={{ borderRadius: 18 }} /></div>;
  if (screen === "login") return (
    <div className="screen">
      <div className="top"><img src={LOGO} alt="" /><div><div className="t1">Rescigo Health</div><div className="t2">Phone CRM</div></div></div>
      <div className="card"><div className="b" style={{ fontSize: 20 }}>Sign in</div>
        <div className="small muted" style={{ margin: "6px 0 10px" }}>Use your phone or email and the 6-digit passcode your admin gave you.</div>
        <LoginForm busy={busy} initial={ctx.identifier} onSubmit={doLogin} />
        {err && <div className="err">{err}</div>}</div>
    </div>);
  const live = call && !["ended", "missed", "rejected"].includes(call.state) ? { ...call, customer_name: row?.customer_name } : null;
  const NAV = [["home", "Home", "home"], ["calls", "Calls", "phone"], ["customers", "Customers", "users"], ["callbacks", "Callbacks", "clock"], ["profile", "Profile", "user"]];
  return (
    <div className="screen">
      <div className="top">
        <img src={LOGO} alt="" /><div><div className="t1">Rescigo Health</div><div className="t2">Phone CRM · {ctx.name || "Staff"}</div></div><div className="sp" />
        <button className="iconbtn" onClick={() => setTab("callbacks")} data-testid="top-bell"><Ic n="bell" />{dash?.callback_due > 0 && <span className="dot">{dash.callback_due}</span>}</button>
        <button onClick={() => setTab("profile")} data-testid="top-profile"><Avatar name={ctx.name} /></button>
      </div>
      {update && <div className="banner info"><Ic n="sync" /><span className="grow small">Update {update.version_name} available</span>
        <button className="btn pri sm" onClick={() => nativeCall("installApk", { url: update.apk_url })} data-testid="update-install">Install</button></div>}
      {!perms.dialer && !oldApk && screen === "app" && tab === "home" && <button className="banner warn" style={{ width: "100%", textAlign: "left" }} onClick={() => grant("dialer")} data-testid="banner-dialer">
        <Ic n="phone" /><span className="grow small"><b>Make Rescigo Phone your phone app</b> to see incoming calls here and answer, mute, hold or end them.</span></button>}
      {tab === "home" && <Home dash={dash} live={live} pending={pending} onAction={onAction} />}
      {tab === "calls" && <History api={A} tab0={histTab} refresh={refresh} onOpen={setDetail} />}
      {tab === "customers" && <Customers api={A} onDial={dial} />}
      {tab === "callbacks" && <Callbacks api={A} refresh={refresh} onDial={dial} onDone={loadDash} />}
      {oldApk && (tab === "profile" || tab === "home") && <div className="banner warn" data-testid="banner-old-apk"><Ic n="sync" /><span className="grow small">
        <b>Update Rescigo Phone.</b> This phone has the older app, so "Default phone app", live call screen and call controls are not available yet. Install the latest APK{update ? " below" : " from your admin"}.</span>
        {update && <button className="btn pri sm" onClick={() => nativeCall("installApk", { url: update.apk_url })} data-testid="old-apk-install">Install</button>}</div>}
      {tab === "profile" && <Profile ctx={ctx} perms={perms} status={status} onSync={doSync} onGrant={grant} onSignOut={signOut} version={version} />}
      <nav className="nav">{NAV.map(([k, l, n]) => (
        <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)} data-testid={`nav-${k}`}><Ic n={n} s={22} />{l}
          {k === "callbacks" && dash?.callback_due > 0 && <span className="dot">{dash.callback_due}</span>}</button>))}</nav>
      {showCall && call && <CallScreen call={call} row={row} api={A} onControl={control} onClose={() => setShowCall(false)}
        onLog={(customer) => setLog({ row, customer, number: call.number })} />}
      {detail && <CallDetail c={detail} onClose={() => setDetail(null)} onLog={() => setLog({ row: detail, customer: detail.customer_id ? { id: detail.customer_id } : null })} onDial={dial} />}
      {log && <LogSheet row={log.row} number={log.number} customer={log.customer} staff={staff} onSave={saveLog} onClose={() => setLog(null)} />}
      {toast && <div style={{ position: "fixed", left: 16, right: 16, bottom: 90, zIndex: 90, background: "#13241B", color: "#fff", padding: "12px 14px", borderRadius: 14, textAlign: "center" }} data-testid="toast">{toast}</div>}
    </div>
  );
}

function CallDetail({ c, onClose, onLog, onDial }) {
  const rows = [["Call ID", c.call_no || "—"], ["Customer", c.customer_name || "Unknown Caller"], ["Mobile", fmtPhone(c.phone_raw)], ["Direction", c.type],
    ["Started", dt(c.started_at)], ["Answered", dt(c.answered_at)], ["Ended", dt(c.ended_at)], ["Duration", dur(c.duration_sec)],
    ["Call type", label(CALL_TYPES, c.call_type)], ["Outcome", label(OUTCOMES, c.outcome)], ["Staff", c.staff_name || "—"], ["Follow-up", c.callback_due_at ? dt(c.callback_due_at) : "—"]];
  return (
    <div className="sheet-bg" onClick={onClose}><div className="sheet" onClick={(e) => e.stopPropagation()} data-testid="call-detail">
      <div className="row"><div className="b grow" style={{ fontSize: 18 }}>Call details</div><button onClick={onClose} data-testid="detail-close"><Ic n="x" /></button></div>
      <div style={{ marginTop: 10 }}>{rows.map(([k, v]) => <div key={k} className="row small" style={{ padding: "6px 0", borderBottom: "1px solid #EEF1EF" }}><span className="muted" style={{ width: 100 }}>{k}</span><span className="b grow">{v}</span></div>)}</div>
      {c.notes && <div className="kpi small" style={{ marginTop: 10, whiteSpace: "pre-line" }}>{c.notes}</div>}
      <div className="grid2" style={{ marginTop: 14 }}>
        <button className="btn sec" onClick={() => onDial(c.phone_raw)} data-testid="detail-call"><Ic n="phone" />Call back</button>
        <button className="btn pri" onClick={onLog} data-testid="detail-log"><Ic n="note" />{c.logged_at ? "Update log" : "Log call"}</button>
      </div>
    </div></div>
  );
}

function LoginForm({ busy, initial, onSubmit }) {
  const [id, setId] = useState(initial || "");
  const [pc, setPc] = useState("");
  return (
    <form onSubmit={(e) => { e.preventDefault(); onSubmit(id.trim(), pc.trim()); }}>
      <label className="lbl">Phone or email</label>
      <input className="input" value={id} onChange={(e) => setId(e.target.value)} autoComplete="username" data-testid="login-id" />
      <label className="lbl">6-digit passcode</label>
      <input className="input" value={pc} onChange={(e) => setPc(e.target.value.replace(/\D/g, "").slice(0, 6))} inputMode="numeric" type="password" data-testid="login-passcode" />
      <button className="btn pri" style={{ marginTop: 16 }} disabled={busy || !id || pc.length < 4} data-testid="login-submit">{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  );
}

createRoot(document.getElementById("root")).render(<App />);
