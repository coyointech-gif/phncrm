import React from "react";

const P = {
  phone: "M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.4 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z",
  in: "M16 2v6h6M22 2l-6 6",
  out: "M22 8V2h-6M16 8l6-6",
  x: "M18 6 6 18M6 6l12 12",
  clock: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2",
  users: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3",
  note: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M16 13H8M16 17H8",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  home: "M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
  user: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  bell: "M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0",
  mic: "M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3zM19 10v2a7 7 0 0 1-14 0v-2M12 19v3",
  micoff: "M2 2l20 20M9 9v3a3 3 0 0 0 5.1 2.1M15 9.3V5a3 3 0 0 0-5.9-.6M17 16.9A7 7 0 0 1 5 12v-2M19 10v2c0 .8-.1 1.5-.4 2.2M12 19v3",
  pause: "M6 4h4v16H6zM14 4h4v16h-4z",
  play: "M6 3l14 9-14 9z",
  speaker: "M11 5 6 9H2v6h4l5 4zM15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14",
  end: "M10.7 13.3a16 16 0 0 0 3.4 2.6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2v3a2 2 0 0 1-2.2 2A19.8 19.8 0 0 1 3.1 4.2 2 2 0 0 1 5.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.4 2.1L9.1 9.9M22 2 2 22",
  check: "M20 6 9 17l-5-5",
  cal: "M8 2v4M16 2v4M3 10h18M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z",
  ticket: "M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2zM13 5v2M13 17v2M13 11v2",
  plus: "M12 5v14M5 12h14",
  crown: "M2 18h20l-2-11-5 4-3-7-3 7-5-4z",
  pin: "M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0zM12 13a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  wa: "M21 11.5a8.4 8.4 0 0 1-12.3 7.4L3 21l2.1-5.6A8.5 8.5 0 1 1 21 11.5z",
  chat: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
  truck: "M10 17h4V5H2v12h3M14 9h4l4 4v4h-2M7.5 19.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM17.5 19.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  ext: "M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6",
  back: "M19 12H5M12 19l-7-7 7-7",
  sync: "M21 12a9 9 0 0 1-15 6.7L3 16M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M3 21v-5h5",
  keypad: "M5 4h2v2H5zM11 4h2v2h-2zM17 4h2v2h-2zM5 10h2v2H5zM11 10h2v2h-2zM17 10h2v2h-2zM5 16h2v2H5zM11 16h2v2h-2zM17 16h2v2h-2zM11 20h2v2h-2z",
  shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z",
};

export const Ic = ({ n, s = 20, w = 2, c = "currentColor", style }) => {
  const d = P[n] || P.phone;
  const parts = d.split("M").filter(Boolean).map((x) => "M" + x);
  const arrow = n === "in" || n === "out";
  return (
    <svg width={s} height={s} viewBox="0 0 24 24" fill="none" stroke={c} strokeWidth={w} strokeLinecap="round" strokeLinejoin="round" style={style} aria-hidden>
      {arrow && <path d={P.phone} />}
      {parts.map((p, i) => <path key={i} d={p} />)}
    </svg>
  );
};

export const CALL_TYPES = [["general", "General Inquiry"], ["hygiene", "Hygiene"], ["health", "Health"], ["happiness", "Happiness"], ["payment", "Payment"],
  ["complaint", "Complaint"], ["support", "Support"], ["other", "Other"]];
export const OUTCOMES = [["resolved", "Resolved"], ["spoke", "Spoke to Customer"], ["no_answer", "No Answer"], ["callback", "Callback Required"],
  ["escalated", "Escalated"], ["wrong_number", "Wrong Number"]];
export const label = (list, k) => (list.find((x) => x[0] === k) || [k, k || "—"])[1];
export const OUT_PILL = { resolved: "g", spoke: "g", no_answer: "a", callback: "a", escalated: "r", wrong_number: "n" };

export const dur = (s) => {
  s = Math.max(0, Math.round(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return (h ? String(h).padStart(2, "0") + ":" : "") + String(m).padStart(2, "0") + ":" + String(x).padStart(2, "0");
};
const _p = (n) => String(n).padStart(2, "0");
export const day = (iso) => { const d = iso ? new Date(String(iso).length <= 10 ? `${iso}T00:00:00` : iso) : null; return d && !isNaN(d) ? `${_p(d.getDate())}-${_p(d.getMonth() + 1)}-${d.getFullYear()}` : "—"; };
export const dt = (iso) => { const d = iso ? new Date(iso) : null; return d && !isNaN(d) ? `${day(iso)} ${_p(d.getHours())}:${_p(d.getMinutes())}` : "—"; };
export const initials = (n) => (n || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
export const fmtPhone = (p) => {
  const d = String(p || "").replace(/\D/g, "").slice(-10);
  return d.length === 10 ? `+91 ${d.slice(0, 5)} ${d.slice(5)}` : p || "—";
};
export const inr = (v) => `₹${Number(v || 0).toLocaleString("en-IN")}`;
export const TYPE_META = { incoming: ["in", "var(--g)", "Incoming"], outgoing: ["out", "#2563EB", "Outgoing"], missed: ["x", "var(--red)", "Missed"], rejected: ["x", "var(--red)", "Declined"] };

export const Avatar = ({ name, lg }) => <span className={`avatar ${lg ? "lg" : ""}`}>{initials(name)}</span>;
export const Member = ({ m }) => (m ? <span className="pill gold"><Ic n="crown" s={11} /> {m.plan || m.plan_snapshot?.name}</span> : <span className="pill n">No Membership</span>);
