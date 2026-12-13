import React, { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { TimelineList } from "../me/care/MeTimeline";

/** /h/:token — read-only health timeline shared by a patient. */
export default function PublicHealthShare() {
  const { token } = useParams();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    axios.get(`${process.env.REACT_APP_BACKEND_URL}/api/public/health-share/${token}`).then((r) => setD(r.data)).catch((e) => setErr(e?.response?.data?.detail || "Link not available"));
  }, [token]);
  if (err) return <div className="min-h-screen flex items-center justify-center p-6 text-center font-body" data-testid="share-error">{err}</div>;
  if (!d) return <div className="p-6 font-body">Loading…</div>;
  const p = d.profile || {};
  const L = (v) => [].concat(v || []).map((x) => (typeof x === "string" ? x : x?.name)).join(", ") || "—";
  return (
    <div className="min-h-screen bg-[#FFF7F7] font-body" data-testid="public-health-share">
      <div className="max-w-2xl mx-auto px-4 py-6">
        <img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-10 w-auto" data-testid="brand-logo" />
        <h1 className="text-2xl font-semibold mt-3">{d.name}'s health record</h1>
        <div className="text-xs text-[#888]">Shared by the patient · valid till {d.expires_at.slice(0, 10)}</div>
        <div className="grid grid-cols-2 gap-2 mt-4 text-sm">
          {[["Blood group", p.blood_group], ["Allergies", L(p.allergies)], ["Conditions", L(p.conditions)], ["Current medicines", L(p.medications)]].map(([l, v]) => (
            <div key={l} className="rounded-xl bg-white border p-3"><div className="text-xs text-[#888]">{l}</div><div className="font-medium">{v || "—"}</div></div>
          ))}
        </div>
        <div className="mt-5"><TimelineList events={d.events} /></div>
      </div>
    </div>
  );
}
