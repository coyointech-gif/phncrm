import { api } from "./api";

const PREFIX = "rx_cache:";
const MAX_BYTES = 400000;
const scope = () => (localStorage.getItem("rescigo_token") || "").slice(-16);

/** Show the last saved copy instantly, then refresh from the server (stale-while-revalidate). */
export function cachedGet(url, onData, { params } = {}) {
  const key = `${PREFIX}${scope()}:${url}:${params ? JSON.stringify(params) : ""}`;
  try {
    const hit = localStorage.getItem(key);
    if (hit) onData(JSON.parse(hit), true);
  } catch { /* ignore broken cache */ }
  return api.get(url, { params }).then((r) => {
    onData(r.data, false);
    try {
      const txt = JSON.stringify(r.data);
      if (txt.length < MAX_BYTES) localStorage.setItem(key, txt);
    } catch { /* storage full */ }
    return r;
  });
}

export function clearCache() {
  Object.keys(localStorage).filter((k) => k.startsWith(PREFIX)).forEach((k) => localStorage.removeItem(k));
}
