/**
 * Global date-format helpers + monkey-patches.
 *
 * Rescigo standardises every user-facing date on **DD-MM-YYYY** (with hyphens),
 * and every user-facing timestamp on **DD-MM-YYYY HH:mm**.
 *
 * We expose:
 *   • `fmtDate(d)`            — DD-MM-YYYY
 *   • `fmtDateTime(d)`        — DD-MM-YYYY HH:mm
 *   • `fmtTime(d)`            — HH:mm
 *
 * We also monkey-patch `Date.prototype.toLocaleDateString` and
 * `.toLocaleString` at import time so every existing call-site in the
 * codebase (30+ files) automatically switches to DD-MM-YYYY without a
 * repo-wide refactor. Callers that pass locale/options explicitly are
 * respected unchanged. Passing a falsy value or "en-IN" forces DD-MM-YYYY.
 *
 * SAFETY: ISO strings shipped to APIs are unaffected (we only patch
 * DISPLAY methods; `toISOString`, JSON serialisers etc. stay untouched).
 */

const _pad = (n) => String(n).padStart(2, "0");

const _toDate = (d) => {
  if (d instanceof Date) return isNaN(d) ? null : d;
  if (d === null || d === undefined || d === "") return null;
  const dt = new Date(d);
  return isNaN(dt) ? null : dt;
};

export function fmtDate(d) {
  const dt = _toDate(d);
  if (!dt) return "—";
  return `${_pad(dt.getDate())}-${_pad(dt.getMonth() + 1)}-${dt.getFullYear()}`;
}

export function fmtDateTime(d) {
  const dt = _toDate(d);
  if (!dt) return "—";
  return `${fmtDate(dt)} ${_pad(dt.getHours())}:${_pad(dt.getMinutes())}`;
}

export function fmtTime(d) {
  const dt = _toDate(d);
  if (!dt) return "—";
  return `${_pad(dt.getHours())}:${_pad(dt.getMinutes())}`;
}

// ─── Monkey-patch Date display methods ────────────────────────────────
// Preserve the originals in case a caller genuinely needs them.
const _origDateStr = Date.prototype.toLocaleDateString;
const _origFullStr = Date.prototype.toLocaleString;

const _parts = (dt, tz, withTime) => {
  const o = { day: "2-digit", month: "2-digit", year: "numeric", ...(tz ? { timeZone: tz } : {}),
    ...(withTime ? { hour: "2-digit", minute: "2-digit", hourCycle: "h23" } : {}) };
  const p = {};
  new Intl.DateTimeFormat("en-GB", o).formatToParts(dt).forEach((x) => { p[x.type] = x.value; });
  const d = `${p.day}-${p.month}-${p.year}`;
  return withTime ? `${d} ${p.hour === "24" ? "00" : p.hour}:${p.minute}` : d;
};
const _hasDay = (o) => !o || !Object.keys(o).length || "day" in o || "dateStyle" in o;
const _hasTime = (o) => !o || !Object.keys(o).length || "hour" in o || "timeStyle" in o;

// Any display that includes the day is forced to DD-MM-YYYY (time appended when asked for).
// Month-only ("Dec 2026") or time-only formats keep the caller's options.
Date.prototype.toLocaleDateString = function patchedToLocaleDateString(locale, opts) {
  if (isNaN(this)) return _origDateStr.call(this, locale, opts);
  if (!_hasDay(opts)) return _origDateStr.call(this, locale, opts);
  return _parts(this, opts?.timeZone, false);
};

Date.prototype.toLocaleString = function patchedToLocaleString(locale, opts) {
  if (isNaN(this)) return _origFullStr.call(this, locale, opts);
  if (opts && Object.keys(opts).length && !("day" in opts) && !("dateStyle" in opts)) return _origFullStr.call(this, locale, opts);
  return _parts(this, opts?.timeZone, _hasTime(opts));
};

// Raw API dates rendered straight into the page ("2026-12-24", ISO timestamps) → DD-MM-YYYY.
const _ISO = /\b(\d{4})-(\d{2})-(\d{2})(T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b/g;
const _SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "CODE", "PRE", "OPTION"]);
const _fixText = (node) => {
  const v = node.nodeValue;
  if (!v || v.length > 400 || !/\d{4}-\d{2}-\d{2}/.test(v)) return;
  const el = node.parentElement;
  if (!el || _SKIP.has(el.tagName) || el.closest("[contenteditable='true'],[data-raw-date],code,pre")) return;
  const nv = v.replace(_ISO, (m, y, mo, d, t) => {
    if (+mo < 1 || +mo > 12 || +d < 1 || +d > 31) return m;
    if (t && /Z|[+-]\d{2}:?\d{2}$/.test(t)) { const dt = new Date(m); return isNaN(dt) ? m : fmtDateTime(dt); }
    return t ? `${d}-${mo}-${y} ${t.slice(1, 6)}` : `${d}-${mo}-${y}`;
  });
  if (nv !== v) node.nodeValue = nv;
};
const _walk = (root) => {
  if (root.nodeType === 3) return _fixText(root);
  if (root.nodeType !== 1 || _SKIP.has(root.tagName)) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) _fixText(n);
};
if (typeof window !== "undefined" && typeof MutationObserver !== "undefined") {
  const start = () => {
    _walk(document.body);
    new MutationObserver((muts) => {
      for (const m of muts) {
        if (m.type === "characterData") _fixText(m.target);
        else m.addedNodes.forEach(_walk);
      }
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
}

// String-safe DD-MM-YYYY for API date strings ("2026-11-11" or ISO timestamps).
export function dmy(s) {
  if (!s) return "—";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s).slice(0, 10));
  if (m && String(s).length <= 10) return `${m[3]}-${m[2]}-${m[1]}`;
  return m ? fmtDate(s) : String(s);
}

export function dmyhm(s) {
  if (!s) return "—";
  return String(s).length > 10 ? fmtDateTime(s) : dmy(s);
}
