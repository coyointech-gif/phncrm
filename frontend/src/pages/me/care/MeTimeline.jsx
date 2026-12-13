import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import QRCode from "qrcode";
import { toast } from "sonner";
import { Stethoscope, Prescription, Flask, UploadSimple, ShareNetwork, Copy, X } from "@phosphor-icons/react";
import { custApi, formatErr } from "../../../lib/customerApi";
import { BackButton } from "../../../components/BackButton";

const ICON = { visit: Stethoscope, prescription: Prescription, lab: Flask, upload: UploadSimple };
const COLOR = { visit: "#2563EB", prescription: "#DC2626", lab: "#7C3AED", upload: "#F59E0B" };

export const TimelineList = ({ events, linkRx }) => (
  <div className="relative pl-6 space-y-3 before:absolute before:left-[11px] before:top-2 before:bottom-2 before:w-0.5 before:bg-[#F1E5E5]" data-testid="timeline-list">
    {events.map((e, i) => {
      const I = ICON[e.kind] || Stethoscope;
      return (
        <div key={i} className="relative rounded-2xl bg-white border p-3" data-testid={`timeline-item-${i}`}>
          <span className="absolute -left-[22px] top-3 w-6 h-6 rounded-full flex items-center justify-center text-white" style={{ background: COLOR[e.kind] || "#666" }}><I size={13} weight="bold" /></span>
          <div className="flex justify-between text-xs text-[#888]"><span className="uppercase tracking-wider">{e.kind}</span><span>{e.date}</span></div>
          <div className="font-medium text-sm mt-0.5">{e.title}</div>
          <div className="text-xs text-[#666]">{e.sub}{e.patient ? ` · ${e.patient}` : ""}</div>
          {e.medicines?.length > 0 && <div className="text-xs mt-1">Rx: {e.medicines.join(", ")}</div>}
          {e.tests?.length > 0 && <div className="text-xs">Tests: {e.tests.join(", ")}</div>}
          {e.vitals && <div className="text-xs mt-1 text-[#555]">Vitals: {["bp", "pulse", "temp", "spo2", "weight", "sugar"].filter((k) => e.vitals[k]).map((k) => `${k.toUpperCase()} ${e.vitals[k]}`).join(" · ")}</div>}
          {linkRx && e.erx_id && <Link to={`/me/care/rx/${e.erx_id}`} className="text-xs text-[#DC2626] font-medium" data-testid={`timeline-rx-${i}`}>Open prescription</Link>}
        </div>
      );
    })}
    {events.length === 0 && <div className="text-sm text-[#888]">No health records yet.</div>}
  </div>
);

function ShareSheet({ onClose }) {
  const [days, setDays] = useState(7);
  const [s, setS] = useState(null);
  const make = async () => {
    try {
      const { data } = await custApi.post("/me/care/timeline/share", { days });
      const url = `${window.location.origin}/h/${data.token}`;
      setS({ ...data, url, qr: await QRCode.toDataURL(url, { margin: 1, width: 240, color: { dark: "#111827" } }) });
    } catch (e) { toast.error(formatErr(e)); }
  };
  return (
    <div className="fixed inset-0 z-[10050] flex items-end sm:items-center justify-center" data-testid="share-sheet">
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="relative w-full sm:max-w-sm bg-white rounded-t-3xl sm:rounded-3xl p-5 font-body">
        <div className="flex justify-between items-center"><div className="font-semibold">Share with a doctor</div><button onClick={onClose} className="p-1.5 rounded-full bg-[#F3F4F6]" data-testid="share-close"><X size={16} /></button></div>
        {!s ? <>
          <p className="text-sm text-[#666] mt-2">Anyone with the link or QR can view your visits, prescriptions and reports until it expires.</p>
          <div className="flex gap-2 mt-3">{[1, 7, 30].map((d) => <button key={d} onClick={() => setDays(d)} className={`flex-1 py-2 rounded-full text-sm border ${days === d ? "bg-[#DC2626] text-white border-[#DC2626]" : ""}`} data-testid={`share-days-${d}`}>{d} day{d > 1 ? "s" : ""}</button>)}</div>
          <button onClick={make} className="mt-4 w-full py-3 rounded-full bg-[#DC2626] text-white font-medium" data-testid="share-create">Create link & QR</button>
        </> : <div className="text-center mt-3">
          <img src={s.qr} alt="Share QR" className="mx-auto w-56 h-56" data-testid="share-qr" />
          <div className="text-xs text-[#666] mt-1">Valid till {s.expires_at.slice(0, 10)}</div>
          <button onClick={async () => { try { await navigator.clipboard.writeText(s.url); toast.success("Link copied"); } catch { toast.error("Couldn't copy — long-press the QR or try again"); } }} className="mt-3 w-full py-3 rounded-full border flex items-center justify-center gap-2 text-sm" data-testid="share-copy"><Copy size={16} /> Copy link</button>
        </div>}
      </div>
    </div>
  );
}

/** /me/care/timeline — combined health timeline + share by link / QR. */
export default function MeTimeline() {
  const [d, setD] = useState(null);
  const [share, setShare] = useState(false);
  const load = () => custApi.get("/me/care/timeline").then((r) => setD(r.data)).catch(() => setD({ events: [], profile: {}, shares: [] }));
  useEffect(() => { load(); }, []);
  const revoke = async (t) => { await custApi.delete(`/me/care/timeline/share/${t}`); toast.success("Link turned off"); load(); };
  return (
    <div className="px-4 py-5 font-body pb-24" data-testid="timeline-page">
      <BackButton fallback="/me/health" />
      <div className="flex items-center justify-between mt-3">
        <h1 className="text-2xl font-semibold">Health record</h1>
        <button onClick={() => setShare(true)} className="flex items-center gap-1.5 px-4 py-2 rounded-full bg-[#DC2626] text-white text-sm" data-testid="timeline-share-btn"><ShareNetwork size={16} /> Share</button>
      </div>
      {d?.shares?.length > 0 && (
        <div className="mt-3 rounded-2xl bg-amber-50 border border-amber-200 p-3 text-xs" data-testid="active-shares">
          {d.shares.length} active share link{d.shares.length > 1 ? "s" : ""}.
          {d.shares.map((s) => <button key={s.token} onClick={() => revoke(s.token)} className="ml-2 underline" data-testid={`revoke-${s.token}`}>Turn off (till {s.expires_at.slice(0, 10)})</button>)}
        </div>
      )}
      <div className="mt-4">{d ? <TimelineList events={d.events} linkRx /> : <div className="text-sm">Loading…</div>}</div>
      {share && <ShareSheet onClose={() => { setShare(false); load(); }} />}
    </div>
  );
}
