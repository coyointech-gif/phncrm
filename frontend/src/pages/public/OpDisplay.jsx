import React, { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

/** /op/:slug — public waiting-room TV display (token numbers only). */
export default function OpDisplay() {
  const { slug } = useParams();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(false);
  const last = useRef(null);
  useEffect(() => {
    const tick = () => axios.get(`${API}/public/op/${slug}`).then((r) => {
      setD(r.data); setErr(false);
      if (last.current && r.data.called_at && r.data.called_at !== last.current) {
        try {
          const a = new (window.AudioContext || window.webkitAudioContext)();
          [0, 0.4].forEach((t, i) => { const o = a.createOscillator(); o.frequency.value = i ? 660 : 880; o.connect(a.destination); o.start(a.currentTime + t); o.stop(a.currentTime + t + 0.35); });
        } catch { /* autoplay blocked */ }
      }
      last.current = r.data.called_at || last.current || "init";
    }).catch(() => setErr(true));
    tick();
    const id = setInterval(tick, 4000);
    return () => clearInterval(id);
  }, [slug]);
  if (err && !d) return <div className="min-h-screen bg-[#0B0B0F] text-white flex items-center justify-center" data-testid="op-display-off">This display is not available.</div>;
  if (!d) return <div className="min-h-screen bg-[#0B0B0F]" />;
  const st = { in_session: "In session", break: "On a short break", ended: "Session ended", not_started: "Session not started" }[d.status || "not_started"];
  return (
    <div className="min-h-screen bg-[#0B0B0F] text-white p-8 flex flex-col font-body" data-testid="op-display">
      <div className="flex items-center gap-4">
        <div className="w-16 h-16 rounded-full bg-white/10 overflow-hidden flex items-center justify-center text-2xl">{d.photo_url ? <img src={d.photo_url} alt="" className="w-full h-full object-cover" /> : d.doctor.replace(/^Dr\.?\s*/, "")[0]}</div>
        <div><div className="text-2xl font-semibold" data-testid="op-display-doctor">{d.doctor}</div><div className="text-white/60">{d.specialty} · <span data-testid="op-display-status">{st}</span></div></div>
      </div>
      <div className="flex-1 flex flex-col items-center justify-center">
        <div className="tracking-[0.4em] text-white/60 text-xl">NOW SERVING</div>
        <div className="text-[10rem] sm:text-[14rem] leading-none font-bold text-[#EF4444]" data-testid="op-display-now">{d.now_serving || "—"}</div>
      </div>
      <div>
        <div className="text-white/50 tracking-widest text-sm mb-2">NEXT</div>
        <div className="flex gap-3" data-testid="op-display-next">
          {d.next.length ? d.next.map((n) => <div key={n} className="text-4xl font-semibold px-6 py-3 rounded-2xl bg-white/10">{n}</div>) : <div className="text-white/40">—</div>}
        </div>
      </div>
    </div>
  );
}
