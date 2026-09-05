import React, { useEffect, useState, useCallback, useRef } from "react";
import { createRoot } from "react-dom/client";
import { Preferences } from "@capacitor/preferences";
import { registerPlugin } from "@capacitor/core";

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
// UI
// ═══════════════════════════════════════════════════════════════════
function App() {
  const [screen, setScreen] = useState("loading");
  const [tab, setTab]       = useState("home");
  const [ctx, setCtx]       = useState({});
  const [err, setErr]       = useState(null);
  const [busy, setBusy]     = useState(false);
  const [status, setStatus] = useState(null);
  const [overlayGranted, setOverlayGranted] = useState(null);
  const [update, setUpdate] = useState(null);       // {version_name, apk_url, notes}
  const [updateBusy, setUpdateBusy] = useState(false);
  // Iter 211 — Home tab visibility state
  const [sims, setSims]                 = useState([]);
  const [recentCalls, setRecentCalls]   = useState([]);
  const [recentLoading, setRecentLoading] = useState(false);
  // Iter 212 — role state + inbound tel-intent handling
  const [screeningRole, setScreeningRole] = useState({ supported: false, granted: false });
  const [telIntent, setTelIntent]         = useState(null);
  const bootRef = useRef(false);

  // Auto-updater — checks GitHub Releases on boot + every 30 min.
  useEffect(() => {
    let cancelled = false;
    const check = async () => {
      try {
        const [remote, local] = await Promise.all([
          fetchLatestRelease(),
          currentNativeVersion(),
        ]);
        if (cancelled || !remote?.version_name || !remote?.apk_url) return;
        if (semverGt(remote.version_name, local.versionName || "0.0.0")) {
          setUpdate({ ...remote, current: local.versionName });
        }
      } catch (e) {
        // Silent — updater is best-effort.
        console.warn("[updater]", e?.message || e);
      }
    };
    check();
    const iv = setInterval(check, UPDATE_CHECK_MS);
    return () => { cancelled = true; clearInterval(iv); };
  }, []);

  const installUpdate = async () => {
    if (!update?.apk_url) return;
    setUpdateBusy(true);
    try {
      await nativeCall("installApk", { url: update.apk_url });
      // Native handoff succeeded — the OS installer takes over.
    } catch (e) {
      setErr(`Update failed: ${e?.message || e}`);
    } finally { setUpdateBusy(false); }
  };

  // Boot
  useEffect(() => {
    if (bootRef.current) return;
    bootRef.current = true;
    (async () => {
      const deviceId  = await getDeviceId();
      const token     = await P.get("token");
      const identifier = await P.get("identifier");
      const name      = await P.get("name");
      const role      = await P.get("role");
      setCtx({ deviceId, token, identifier, name, role });
      if (token) {
        await saveAuthNative(token);
        const ov = await nativeCall("hasOverlayPermission");
        setOverlayGranted(ov?.granted ?? null);
      }
      setScreen(token ? "app" : "login");
    })();
  }, []);

  const doLogin = async (identifier, passcode) => {
    setErr(null); setBusy(true);
    try {
      const r = await passcodeLogin(identifier, passcode, ctx.deviceId);
      await P.set("token", r.token);
      await P.set("identifier", identifier);
      await P.set("name", r.user?.name || "");
      await P.set("role", r.user?.role || "");
      await saveAuthNative(r.token);
      setCtx((c) => ({
        ...c,
        token: r.token,
        identifier,
        name: r.user?.name || "",
        role: r.user?.role || "",
      }));
      const ov = await nativeCall("hasOverlayPermission");
      setOverlayGranted(ov?.granted ?? null);
      setScreen("app");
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
      if (e.status === 401) {
        await P.del("token");
        setCtx((c) => ({ ...c, token: null }));
        setErr("Signed out — please sign in again.");
        setScreen("login");
        return;
      }
      setStatus({ running: false, ok: false, error: String(e.message || e) });
    }
    // Iter 211 — refresh the visible call history right after any sync
    // attempt so the user immediately sees the "synced" badges flip
    // regardless of whether new rows were pushed.
    try { setRecentCalls(await loadRecentCalls()); } catch { /* noop */ }
  }, [ctx]);

  // Iter 211 — Load SIMs + recent calls on entering the Home tab.
  // Both degrade to empty arrays when the plugin methods aren't
  // present (dev preview / older APK), so the UI never white-screens.
  const loadHomeData = useCallback(async () => {
    setRecentLoading(true);
    try {
      const [sList, calls, role] = await Promise.all([
        listNativeSims(),
        loadRecentCalls(),
        nativeCall("hasCallScreeningRole").catch(() => ({ supported: false, granted: false })),
      ]);
      setSims(sList);
      setRecentCalls(calls);
      setScreeningRole(role || { supported: false, granted: false });
    } catch (e) {
      console.warn("[home] load failed", e);
    } finally { setRecentLoading(false); }
  }, []);

  // Iter 212 — request the ROLE_CALL_SCREENING system prompt.
  const requestScreeningRole = useCallback(async () => {
    try {
      const r = await nativeCall("requestCallScreeningRole");
      // After the user picks Yes/No the OS returns us here; re-probe
      // in ~1.5 s so the button label updates.
      setTimeout(async () => {
        const now = await nativeCall("hasCallScreeningRole").catch(() => null);
        if (now) setScreeningRole(now);
      }, 1500);
      return r;
    } catch (e) {
      setErr(String(e.message || e));
    }
  }, []);

  // Iter 212 — open Android's default-apps screen so the operator can
  // pick Rescigo Phone as the default handler for tel: links.
  const openTelHandlerSettings = useCallback(async () => {
    try { await nativeCall("requestTelHandlerDefault"); }
    catch (e) { setErr(String(e.message || e)); }
  }, []);

  // Iter 212 — listen for tel: intents pushed by MainActivity when the
  // user picks Rescigo Phone from Android's "Open with" chooser.
  useEffect(() => {
    const initial = typeof window !== "undefined" && window.__RESCIGO_TEL_INTENT__;
    if (initial) setTelIntent({ number: initial, ts: Date.now() });
    const onTel = (ev) => {
      const num = ev?.detail?.number || window.__RESCIGO_TEL_INTENT__ || "";
      if (num) setTelIntent({ number: num, ts: Date.now() });
    };
    window.addEventListener("rescigo:tel-intent", onTel);
    return () => window.removeEventListener("rescigo:tel-intent", onTel);
  }, []);

  useEffect(() => {
    if (screen !== "app" || tab !== "home") return;
    loadHomeData();
    doSync();
    const iv = setInterval(doSync, SYNC_MS);
    return () => clearInterval(iv);
  }, [screen, tab, doSync, loadHomeData]);

  const enableOverlay = async () => {
    const r = await nativeCall("requestOverlay");
    if (r?.granted) {
      setOverlayGranted(true);
      await nativeCall("startOverlay");
    } else {
      // The system Settings screen will now be open — user grants and returns.
      setOverlayGranted(false);
    }
  };
  const startOverlay = async () => {
    const r = await nativeCall("startOverlay");
    if (r?.started) setOverlayGranted(true);
    else if (r?.reason === "overlay_permission_missing") enableOverlay();
  };

  const signOut = async () => {
    await P.del("token"); await saveAuthNative("");
    setCtx((c) => ({ ...c, token: null }));
    setScreen("login");
  };

  const forgetDevice = async () => {
    await P.del("token"); await P.del("identifier");
    await P.del("name");  await P.del("role");
    await saveAuthNative("");
    setCtx({ deviceId: ctx.deviceId });
    setScreen("login");
  };

  // ── render ───────────────────────────────────────────────────
  if (screen === "loading") return <Splash/>;

  if (screen === "login") return (
    <Screen>
      <Header/>
      <div className="card">
        <div className="card-title">Sign in</div>
        <div className="muted small mb-3">
          Enter your <b>phone or email</b> and the <b>6-digit passcode</b> your admin gave you.
        </div>
        <LoginForm busy={busy} initial={ctx.identifier} onSubmit={doLogin}/>
        {err && <div className="err">{err}</div>}
      </div>
      <div className="footer"><a href="https://rescigo.in" className="footer-link">rescigo.in</a></div>
    </Screen>
  );

  return (
    <Screen>
      <Header user={ctx.name} role={ctx.role}/>

      {update && (
        <UpdateBanner
          update={update}
          busy={updateBusy}
          onInstall={installUpdate}
          onDismiss={() => setUpdate(null)}
        />
      )}

      {tab === "home" && (
        <HomeTab
          status={status}
          onSync={doSync}
          overlayGranted={overlayGranted}
          onEnableOverlay={enableOverlay}
          onStartOverlay={startOverlay}
          sims={sims}
          recentCalls={recentCalls}
          recentLoading={recentLoading}
          onReload={loadHomeData}
          screeningRole={screeningRole}
          onRequestScreening={requestScreeningRole}
          onOpenTelSettings={openTelHandlerSettings}
          telIntent={telIntent}
          onDismissTelIntent={() => setTelIntent(null)}
          onDial={(num) => nativeCall("openDialer", { number: num })}
          err={err}
        />
      )}
      {tab === "dial"  && <DialTab token={ctx.token}/>}
      {tab === "me"    && <MeTab ctx={ctx} onSignOut={signOut} onForget={forgetDevice}/>}

      <TabBar tab={tab} setTab={setTab}/>
    </Screen>
  );
}

// ── Home tab ─────────────────────────────────────────────────────
// Iter 211 — surfaces device SIMs, last-24h call history, and the
// sync control together so the operator can see exactly what will be
// pushed to Rescigo before hitting "Sync now".
function HomeTab({ status, onSync, overlayGranted: ov,
                    onEnableOverlay, onStartOverlay,
                    sims = [], recentCalls = [],
                    recentLoading, onReload,
                    screeningRole = { supported: false, granted: false },
                    onRequestScreening,
                    onOpenTelSettings,
                    telIntent, onDismissTelIntent, onDial,
                    err }) {
  return (
    <>
      {/* Iter 212 — tel: intent banner (fires when the user tapped a
          phone number anywhere in Android and chose Rescigo Phone). */}
      {telIntent && (
        <div className="card tel-banner" data-testid="home-tel-banner">
          <div className="tel-icon">📞</div>
          <div className="tel-body">
            <div className="tel-title">Dial {telIntent.number}?</div>
            <div className="muted small">
              Tap the button to hand the number to Android&apos;s dialer.
              Your CRM will log the call on the next sync.
            </div>
          </div>
          <div className="tel-actions">
            <button className="primary" data-testid="tel-dial"
                    onClick={() => { onDial?.(telIntent.number); onDismissTelIntent?.(); }}>
              Dial
            </button>
            <button className="link small" data-testid="tel-dismiss"
                    onClick={onDismissTelIntent}>Dismiss</button>
          </div>
        </div>
      )}

      {/* Device / SIM card */}
      <div className="card" data-testid="home-sims-card">
        <div className="card-title">This device</div>
        {sims.length === 0 && (
          <div className="muted small">
            SIM information not available on this build. Calls are still
            synced using the phone&apos;s call log.
          </div>
        )}
        {sims.length > 0 && (
          <div className="sim-list" data-testid="home-sim-list">
            {sims.map(s => (
              <div key={s.subscription_id || s.slot}
                    className="sim-chip"
                    data-testid={`sim-${s.slot ?? s.subscription_id}`}>
                <div className="sim-slot">SIM {(s.slot ?? 0) + 1}</div>
                <div className="sim-body">
                  <div className="sim-num">
                    {s.phone_number || s.display_name || s.carrier_name || "Unknown"}
                  </div>
                  <div className="sim-carrier small muted">
                    {s.carrier_name || "—"}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Sync card */}
      <div className="card" data-testid="home-sync-card">
        <div className="card-title-row">
          <div className="card-title">Call log sync</div>
          <button className="link small" onClick={onReload}
                   data-testid="home-reload"
                   disabled={recentLoading || status?.running}>
            {recentLoading ? "…" : "Refresh"}
          </button>
        </div>
        <div className="muted small mb-3">
          Incoming, outgoing and missed calls sync to your Rescigo CRM
          every 2 minutes. Tap Sync now to push immediately.
        </div>
        <button className="primary" onClick={onSync} disabled={status?.running}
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
        {err && <div className="err">{err}</div>}
      </div>

      {/* Recent calls */}
      <div className="card" data-testid="home-recent-card">
        <div className="card-title-row">
          <div className="card-title">Recent calls · last 24 h</div>
          <div className="muted small">
            {recentLoading ? "Loading…" : `${recentCalls.length} rows`}
          </div>
        </div>
        {!recentLoading && recentCalls.length === 0 && (
          <div className="muted small">
            No calls in the last 24 hours. Once your phone rings, calls
            will appear here.
          </div>
        )}
        <div className="call-list" data-testid="home-call-list">
          {recentCalls.slice(0, 30).map(c => (
            <CallRow key={c.external_id} c={c}/>
          ))}
        </div>
      </div>

      {/* Iter 212 — Call-screening role (Android 10+) */}
      <div className="card" data-testid="home-screening-card">
        <div className="card-title">Set as Caller-ID app</div>
        <div className="muted small mb-3">
          Rescigo Phone sees every incoming call the moment it arrives — before
          your dialer even rings — so the CRM overlay and call log stay
          rock-solid. Your stock Phone app stays intact; we never block
          or silence calls.
        </div>
        {!screeningRole.supported && (
          <div className="muted small">
            Not supported on this Android version. Available on Android 10 and later.
          </div>
        )}
        {screeningRole.supported && screeningRole.granted && (
          <div className="ok small" data-testid="screening-granted">
            ✓ Rescigo Phone is your Caller-ID &amp; spam app.
          </div>
        )}
        {screeningRole.supported && !screeningRole.granted && (
          <button className="primary" onClick={onRequestScreening}
                   data-testid="request-screening-role">
            Set Rescigo as Caller-ID app
          </button>
        )}
      </div>

      {/* Iter 212 — Default handler for tel: links */}
      <div className="card" data-testid="home-tel-handler-card">
        <div className="card-title">Handle phone-number links</div>
        <div className="muted small mb-3">
          Pick Rescigo Phone whenever you tap a phone number in Android
          — WhatsApp, email, browser, contacts — so calls launch straight
          from CRM instead of the generic dialer chooser.
        </div>
        <button className="primary secondary" onClick={onOpenTelSettings}
                 data-testid="request-tel-handler">
          Open default-apps settings
        </button>
      </div>

      {/* Caller-ID overlay */}
      <div className="card">
        <div className="card-title">Caller ID overlay</div>
        <div className="muted small mb-3">
          Shows the caller&apos;s Rescigo profile floating on top of the dialer
          when the phone rings.
        </div>
        {ov === true && (
          <button className="primary secondary" onClick={onStartOverlay}
                   data-testid="start-overlay">
            Start caller-ID service
          </button>
        )}
        {ov === false && (
          <>
            <div className="warn small">
              Permission needed — tap below and enable
              &ldquo;Draw over other apps&rdquo; for Rescigo Phone.
            </div>
            <button className="primary" onClick={onEnableOverlay}
                     data-testid="enable-overlay">
              Enable overlay permission
            </button>
          </>
        )}
        {ov === null && (
          <div className="muted small">
            Caller-ID overlay is available on the full-native build.
            You&apos;re on the lightweight build for now — everything
            else works.
          </div>
        )}
      </div>
    </>
  );
}

// ── Call row atom ────────────────────────────────────────────────
function CallRow({ c }) {
  const meta = CALL_TYPE_META[c.type] || CALL_TYPE_META.default;
  const t = new Date(c.date_ms || c.started_at);
  const timeLabel = t.toLocaleString(undefined, {
    hour: "2-digit", minute: "2-digit",
    day: "2-digit", month: "short",
  });
  return (
    <div className="call-row" data-testid={`call-row-${c.external_id}`}>
      <div className={`call-dot ${meta.tone}`} title={meta.label}>{meta.icon}</div>
      <div className="call-body">
        <div className="call-name">{c.display_name || c.number || "Unknown"}</div>
        <div className="call-sub">
          <span>{meta.label}</span>
          {c.number && <span className="dot">·</span>}
          <span>{c.number}</span>
          {c.duration_sec > 0 && <>
            <span className="dot">·</span>
            <span>{formatDuration(c.duration_sec)}</span>
          </>}
        </div>
      </div>
      <div className="call-right">
        <div className="call-time muted small">{timeLabel}</div>
        <div className={`call-badge ${c.synced ? "ok" : "pending"}`}
              data-testid={`call-badge-${c.external_id}`}>
          {c.synced ? "synced" : "pending"}
        </div>
      </div>
    </div>
  );
}

const CALL_TYPE_META = {
  "1":       { label: "Incoming", icon: "↙", tone: "ok"     },
  "incoming":{ label: "Incoming", icon: "↙", tone: "ok"     },
  "2":       { label: "Outgoing", icon: "↗", tone: "accent" },
  "outgoing":{ label: "Outgoing", icon: "↗", tone: "accent" },
  "3":       { label: "Missed",   icon: "✕", tone: "warn"   },
  "missed":  { label: "Missed",   icon: "✕", tone: "warn"   },
  "5":       { label: "Rejected", icon: "⤫", tone: "warn"   },
  "rejected":{ label: "Rejected", icon: "⤫", tone: "warn"   },
  "default": { label: "Call",     icon: "•", tone: ""       },
};

function formatDuration(sec) {
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return s ? `${m}m ${s}s` : `${m}m`;
}

// ── Dial tab (customer search + tap-to-dial) ─────────────────────
function DialTab({ token }) {
  const [q, setQ]           = useState("");
  const [results, setRes]   = useState([]);
  const [busy, setBusy]     = useState(false);
  const [dialing, setDial]  = useState("");
  const tRef = useRef(null);

  useEffect(() => {
    if (tRef.current) clearTimeout(tRef.current);
    if (q.trim().length < 2) { setRes([]); return; }
    setBusy(true);
    tRef.current = setTimeout(async () => {
      try {
        const r = await doSearch(q.trim(), token);
        setRes(r.results || []);
      } catch (e) { console.warn(e); setRes([]); }
      finally { setBusy(false); }
    }, 300);
    return () => tRef.current && clearTimeout(tRef.current);
  }, [q, token]);

  const dial = async (num) => {
    setDial(num);
    // Try native plugin first (works in a full-native APK); otherwise
    // fall back to the `tel:` URL which Android will hand off to the
    // system dialer even from a plain thin-shell WebView.
    const r = await nativeCall("openDialer", { number: num });
    if (!r) {
      try { window.location.href = `tel:${num}`; } catch { /* ignore */ }
    }
    setTimeout(() => setDial(""), 800);
  };

  return (
    <div className="card">
      <div className="card-title">Find customer</div>
      <div className="muted small mb-3">
        Search by name, phone, or customer code. Tap to dial.
      </div>
      <input
        value={q} onChange={(e) => setQ(e.target.value)} autoFocus
        placeholder="e.g. 9447… or Anitha or TH26G…"
        data-testid="search-input"
        className="search-box"
      />
      {busy && <div className="muted small mt-2">Searching…</div>}
      {!busy && q.trim().length >= 2 && results.length === 0 && (
        <div className="muted small mt-2">No customers match.</div>
      )}
      <div className="results" data-testid="search-results">
        {results.map((r) => (
          <button key={r.id} className="result" data-testid={`result-${r.id}`}
                   onClick={() => r.phone && dial(r.phone)}
                   disabled={!r.phone}>
            <div className="result-body">
              <div className="result-title">{r.name || "—"}</div>
              <div className="result-sub">
                {r.phone || "no phone"}
                {r.customer_code && <span className="dot">·</span>}
                {r.customer_code}
              </div>
              {r.address && (
                <div className="result-addr">{r.address}</div>
              )}
            </div>
            <div className={`result-dial ${dialing === r.phone ? "on" : ""}`}>
              ☎
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

// ── Me tab ───────────────────────────────────────────────────────
function MeTab({ ctx, onSignOut, onForget }) {
  return (
    <>
      <div className="card">
        <div className="card-title">Signed in</div>
        <div className="prof">
          <div className="prof-avatar">
            {(ctx.name || ctx.identifier || "?").slice(0, 1).toUpperCase()}
          </div>
          <div className="prof-txt">
            <div className="prof-name">{ctx.name || ctx.identifier}</div>
            <div className="prof-role">{roleLabel(ctx.role)}</div>
            <div className="prof-id small muted">{ctx.identifier}</div>
          </div>
        </div>
      </div>
      <div className="card">
        <div className="card-title">Account</div>
        <button className="primary secondary mt-2" onClick={onSignOut}
                 data-testid="sign-out">Sign out</button>
        <button className="link mt-2" onClick={onForget}
                 data-testid="forget-device">Switch account</button>
      </div>
    </>
  );
}

// ── atoms ────────────────────────────────────────────────────────
function UpdateBanner({ update, busy, onInstall, onDismiss }) {
  return (
    <div className="update-banner" data-testid="update-banner">
      <div className="update-body">
        <div className="update-title">Update available</div>
        <div className="update-sub">
          Rescigo Phone <b>v{update.version_name}</b> — tap Install to
          get the latest sync fixes.
          {update.current && (
            <span className="update-current"> · you have v{update.current}</span>
          )}
        </div>
      </div>
      <div className="update-actions">
        <button className="update-btn primary" disabled={busy}
                 onClick={onInstall}
                 data-testid="update-install">
          {busy ? "Downloading…" : "Install"}
        </button>
        <button className="update-btn ghost" onClick={onDismiss}
                 disabled={busy}
                 data-testid="update-dismiss">
          Later
        </button>
      </div>
    </div>
  );
}

function Screen({ children }) { return <div className="screen">{children}</div>; }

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

function TabBar({ tab, setTab }) {
  const items = [
    { k: "home", l: "Home",   i: "◉" },
    { k: "dial", l: "Dial",   i: "☎" },
    { k: "me",   l: "Me",     i: "◔" },
  ];
  return (
    <div className="tabbar" data-testid="tabbar">
      {items.map((it) => (
        <button key={it.k}
                 className={`tab ${tab === it.k ? "active" : ""}`}
                 onClick={() => setTab(it.k)}
                 data-testid={`tab-${it.k}`}>
          <span className="tab-icon">{it.i}</span>
          <span>{it.l}</span>
        </button>
      ))}
    </div>
  );
}

function roleLabel(r) {
  const m = {
    superadmin: "Super Admin", admin: "Admin", manager: "Manager",
    office: "Office", office_staff: "Office Staff",
    service_coordinator: "Coordinator", coordinator: "Coordinator",
    hr: "HR",
  };
  return m[r] || r || "";
}

createRoot(document.getElementById("root")).render(<App/>);
