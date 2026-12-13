import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import axios from "axios";
import { SealCheck, Star, VideoCamera, Buildings, House, Translate, Globe } from "@phosphor-icons/react";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/public`;
const Logo = () => <Link to="/"><img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-9 w-auto" data-testid="brand-logo" /></Link>;
const useGet = (url) => {
  const [d, setD] = useState(null); const [err, setErr] = useState(null);
  useEffect(() => { axios.get(url).then((r) => { setD(r.data); if (r.data.seo_title || r.data.name) document.title = r.data.seo_title || `${r.data.name} · Rescigo Health`; }).catch((e) => setErr(e?.response?.data?.detail || "Not found")); }, [url]);
  return [d, err];
};

/** /doctor/:slug — public doctor profile. */
export function PublicDoctor() {
  const { slug } = useParams();
  const [d, err] = useGet(`${API}/doctors/${slug}`);
  if (err) return <div className="min-h-screen flex items-center justify-center font-body" data-testid="doctor-404">{err}</div>;
  if (!d) return <div className="p-6 font-body">Loading…</div>;
  const modes = [["clinic", "Clinic OP", Buildings, d.fees.clinic], ["video", "Video consultation", VideoCamera, d.fees.video], ["home", "Home consultation", House, d.fees.home]];
  return (
    <div className="min-h-screen bg-[#F7F7F9] font-body" data-testid="public-doctor">
      <header className="bg-white border-b px-5 h-16 flex items-center"><Logo /></header>
      <div className="max-w-4xl mx-auto px-4 py-8 space-y-4">
        <div className="bg-white rounded-3xl border p-6 flex flex-col sm:flex-row gap-5">
          <div className="w-28 h-28 rounded-2xl bg-[#FFF1F2] text-[#E11D2A] text-4xl font-bold flex items-center justify-center overflow-hidden">{d.photo_url ? <img src={d.photo_url} alt="" className="w-full h-full object-cover" /> : d.name.replace(/^Dr\.?\s*/, "")[0]}</div>
          <div className="flex-1">
            {d.verified && <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#F0FDF4] text-[#16A34A] text-xs font-semibold" data-testid="doctor-verified"><SealCheck size={14} weight="fill" /> Rescigo Verified</span>}
            <h1 className="text-3xl font-bold mt-1" data-testid="doctor-name">{d.name}</h1>
            <div className="text-[#374151]">{d.qualifications.map((q) => q.degree).join(", ")}</div>
            <div className="text-sm text-[#6B7280]">{[d.specialty, d.experience_years && `${d.experience_years} years experience`].filter(Boolean).join(" · ")}</div>
            {d.verified && d.reg_no && <div className="text-xs text-[#6B7280] mt-1">Registration: {d.reg_no}{d.council ? ` · ${d.council}` : ""}</div>}
            <div className="text-sm mt-1">{[d.clinic.name, d.clinic.city].filter(Boolean).join(", ")}</div>
          </div>
          <div className="grid grid-cols-3 sm:grid-cols-1 gap-2 text-center">
            <div className="rounded-xl bg-[#F9FAFB] p-2"><div className="font-bold flex items-center justify-center gap-1"><Star size={14} weight="fill" className="text-amber-500" />{d.rating ?? "—"}</div><div className="text-[11px] text-[#6B7280]">{d.ratings} ratings</div></div>
            <div className="rounded-xl bg-[#F9FAFB] p-2"><div className="font-bold">{d.consultations}</div><div className="text-[11px] text-[#6B7280]">Consultations</div></div>
            <div className="rounded-xl bg-[#F9FAFB] p-2"><div className="font-bold">{d.experience_years ?? "—"}</div><div className="text-[11px] text-[#6B7280]">Years</div></div>
          </div>
        </div>
        <div className="grid sm:grid-cols-3 gap-3">
          {modes.map(([k, l, I, fee]) => (
            <div key={k} className="bg-white rounded-2xl border p-4" data-testid={`mode-${k}`}><I size={26} className="text-[#E11D2A]" /><div className="font-semibold mt-1">{l}</div>
              <div className="text-sm text-[#6B7280]">{d.modes[k] ? `₹${fee} · Available` : "Not offered"}</div></div>
          ))}
        </div>
        <div className="flex gap-2">
          <Link to="/me/health/doctors?mode=clinic" className="flex-1 h-12 rounded-xl bg-[#E11D2A] text-white font-semibold flex items-center justify-center" data-testid="book-op">Book OP Appointment</Link>
          <Link to="/me/health/doctors?mode=teleconsult" className="flex-1 h-12 rounded-xl border border-[#E11D2A] text-[#E11D2A] font-semibold flex items-center justify-center" data-testid="book-online">Consult Online</Link>
        </div>
        {d.bio && <div className="bg-white rounded-2xl border p-5"><h2 className="font-bold mb-1">About</h2><p className="text-sm text-[#374151] whitespace-pre-line">{d.bio}</p></div>}
        <div className="bg-white rounded-2xl border p-5 grid sm:grid-cols-2 gap-4 text-sm">
          <div><h2 className="font-bold mb-1">Qualifications</h2>{d.qualifications.map((q, i) => <div key={i}>{q.degree}{q.institution ? ` — ${q.institution}` : ""}{q.year ? ` (${q.year})` : ""}</div>)}</div>
          <div><h2 className="font-bold mb-1 flex items-center gap-1"><Translate size={16} /> Languages</h2>{(d.languages || []).join(", ") || "—"}
            {Object.keys(d.socials).length > 0 && <div className="mt-3 flex flex-wrap gap-2">{Object.entries(d.socials).map(([k, v]) => <a key={k} href={v} target="_blank" rel="noreferrer" className="px-2.5 py-1 rounded-full border text-xs capitalize inline-flex items-center gap-1" data-testid={`doctor-social-${k}`}><Globe size={12} />{k.replace("_", " ")}</a>)}</div>}</div>
        </div>
        <div className="text-center text-xs text-[#9CA3AF]">Powered by Rescigo Health</div>
      </div>
    </div>
  );
}

/** /p/:slug — Rescigo-hosted partner page. */
export function PublicPartnerSite() {
  const { slug } = useParams();
  const [s, err] = useGet(`${API}/partner-site/${slug}`);
  if (err) return <div className="min-h-screen flex items-center justify-center font-body" data-testid="site-404">{err}</div>;
  if (!s) return <div className="p-6 font-body">Loading…</div>;
  const c = s.brand_color;
  return (
    <div className="min-h-screen bg-white font-body" data-testid="public-partner-site">
      <header className="border-b px-5 h-16 flex items-center justify-between">
        <div className="flex items-center gap-2">{s.logo_url && <img src={s.logo_url} alt="" className="h-9" />}<span className="font-bold text-lg">{s.name}</span></div>
        {s.branding !== "white_label" && <img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-7 opacity-80" />}
      </header>
      <section className="px-5 py-14 text-white" style={{ background: c }}><div className="max-w-4xl mx-auto"><h1 className="text-4xl font-bold">{s.banner_text || s.name}</h1><p className="mt-2 opacity-90">{[s.address, s.city].filter(Boolean).join(", ")}</p>{s.phone && <p className="opacity-90">{s.phone}</p>}</div></section>
      <div className="max-w-4xl mx-auto px-5 py-8 space-y-6">
        {s.about && <p className="text-[#374151] whitespace-pre-line" data-testid="site-about-text">{s.about}</p>}
        {s.doctors.length > 0 && <div><h2 className="text-xl font-bold mb-3">Our doctors</h2><div className="grid sm:grid-cols-2 gap-3">
          {s.doctors.map((d) => <Link key={d.slug} to={`/doctor/${d.slug}`} className="rounded-2xl border p-4 hover:shadow" data-testid={`site-doctor-${d.slug}`}><div className="font-semibold">{d.name}</div><div className="text-sm text-[#6B7280]">{d.specialty}{d.verified ? " · Verified" : ""}</div></Link>)}
        </div></div>}
        <div className="flex gap-2"><Link to="/me/health/doctors?mode=clinic" className="px-5 h-11 rounded-xl text-white font-semibold flex items-center" style={{ background: c }} data-testid="site-book-op">Book OP</Link>
          <Link to="/me/health/lab" className="px-5 h-11 rounded-xl border font-semibold flex items-center" data-testid="site-lab">Lab tests</Link></div>
        {Object.keys(s.socials).filter((k) => s.socials[k]).length > 0 && <div className="flex flex-wrap gap-2">{Object.entries(s.socials).filter(([, v]) => v).map(([k, v]) => <a key={k} href={v} target="_blank" rel="noreferrer" className="px-3 py-1 rounded-full border text-xs capitalize">{k.replace("_", " ")}</a>)}</div>}
        {s.branding !== "rescigo" && <div className="text-center text-xs text-[#9CA3AF] pt-6">Powered by Rescigo Health</div>}
      </div>
    </div>
  );
}
