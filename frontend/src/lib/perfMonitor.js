// Speed Monitor: aggregates staff API timings per page and sends them once a minute.
const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const FLUSH_MS = 60000;
const SLOW_MS = 3000;
const ID_RE = /\/(?:[0-9a-f]{8}-[0-9a-f-]{27,}|[0-9a-f]{24}|\d{3,}|[A-Z]{2,}[-\w]*\d{3,}[-\w]*)(?=\/|$)/gi;

const buf = new Map();
const norm = (p) => (p || "/").split("?")[0].replace(ID_RE, "/:id").slice(0, 150);

export function recordApiTiming(config, ms, { timedOut = false, error = false } = {}) {
  const url = config?.url || "";
  if (!url || url.includes("/perf/beacon")) return;
  const page = norm(window.location.pathname);
  const endpoint = `${(config.method || "get").toUpperCase()} ${norm(url.replace(/^https?:\/\/[^/]+/, "").replace(/^\/api/, ""))}`;
  const key = `${page}|${endpoint}`;
  const s = buf.get(key) || { page, endpoint, count: 0, total_ms: 0, max_ms: 0, slow: 0, timeouts: 0, errors: 0 };
  s.count += 1;
  s.total_ms += ms;
  s.max_ms = Math.max(s.max_ms, ms);
  if (ms >= SLOW_MS) s.slow += 1;
  if (timedOut) s.timeouts += 1;
  else if (error) s.errors += 1;
  buf.set(key, s);
}

function flush(keepalive = false) {
  const token = localStorage.getItem("rescigo_token");
  if (!buf.size || !token) return;
  const stats = [...buf.values()].slice(0, 60).map(s => ({ ...s, total_ms: Math.round(s.total_ms), max_ms: Math.round(s.max_ms) }));
  buf.clear();
  fetch(`${BACKEND_URL}/api/perf/beacon`, {
    method: "POST", keepalive,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ stats }),
  }).catch(() => {});
}

if (typeof window !== "undefined") {
  setInterval(() => flush(false), FLUSH_MS);
  document.addEventListener("visibilitychange", () => { if (document.hidden) flush(true); });
}
