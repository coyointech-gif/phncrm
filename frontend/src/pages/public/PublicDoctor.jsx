import React, { useEffect, useState } from "react";
import { TemplateHero } from "../../components/site/SiteTemplates";
import { Link, useNavigate, useParams } from "react-router-dom";
import { DoctorSite } from "../../components/doctor/DoctorSite";
import axios from "axios";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/public`;
const useGet = (url) => {
  const [d, setD] = useState(null); const [err, setErr] = useState(null);
  useEffect(() => { axios.get(url).then((r) => { setD(r.data); if (r.data.seo_title || r.data.name) document.title = r.data.seo_title || `${r.data.name} · Rescigo Health`; }).catch((e) => setErr(e?.response?.data?.detail || "Not found")); }, [url]);
  return [d, err];
};

/** /doctor/:slug — public doctor website (theme + sections set in the doctor's website builder). */
export function PublicDoctor() {
  const { slug } = useParams();
  const nav = useNavigate();
  const [d, err] = useGet(`${API}/doctors/${slug}`);
  const [site, setSite] = useState(null);
  useEffect(() => { axios.get(`${API}/doctors/${slug}/site`).then((r) => setSite(r.data)).catch(() => setSite({})); }, [slug]);
  if (err) return <div className="min-h-screen flex items-center justify-center font-body" data-testid="doctor-404">{err}</div>;
  if (!d || !site) return <div className="p-6 font-body">Loading…</div>;
  return <DoctorSite d={{ ...d, ...site }} onBook={(m) => nav(`/me/health/doctors/${d.partner_id}?mode=${m === "video" ? "teleconsult" : "clinic"}`)} />;
}

/** /p/:slug — Rescigo-hosted partner page. */
export function PublicPartnerSite() {
  const { slug } = useParams();
  const [s, err] = useGet(`${API}/partner-site/${slug}`);
  if (err) return <div className="min-h-screen flex items-center justify-center font-body" data-testid="site-404">{err}</div>;
  if (!s) return <div className="p-6 font-body">Loading…</div>;
  const c = s.brand_color;
  const want = window.location.pathname.split("/")[1];
  if ((want === "pharmacy" || want === "lab") && s.kind !== want) return <div className="min-h-screen flex items-center justify-center font-body" data-testid="site-404">Page not found</div>;
  const clinic = s.kind !== "pharmacy" && s.kind !== "lab";
  const act = (i) => {
    if (i === 0 && s.kind === "pharmacy") return (window.location.href = `/me/services/partner/${s.partner_id}`);
    if (i === 0 && s.kind === "lab") return (window.location.href = `/me/health/labs/${s.partner_id}`);
    if (i === 0 && clinic) return (window.location.href = "/me/health/doctors?mode=clinic");
    if (s.phone) window.location.href = `tel:${s.phone}`;
  };
  return (
    <div className="min-h-screen bg-white font-body" data-testid="public-partner-site">
      <header className="border-b px-5 h-16 flex items-center justify-between">
        <div className="flex items-center gap-2">{s.logo_url && <img src={s.logo_url} alt="" className="h-9" />}<span className="font-bold text-lg">{s.name}</span></div>
        {s.branding !== "white_label" && <img src="/brand/rescigo-logo.png" alt="Rescigo Health" className="h-7 opacity-80" />}
      </header>
      <div className="max-w-6xl mx-auto px-4 pt-6"><TemplateHero t={s.template || 1} kind={s.kind === "lab" ? "lab" : s.kind === "pharmacy" ? "pharmacy" : "doctor"} wide={typeof window !== "undefined" && window.innerWidth >= 900}
        data={{ title: s.banner_text || s.name, verified: true, tagline: s.tagline || [s.address, s.city].filter(Boolean).join(", "), image: s.hero_image_url, services: s.services, lines: [s.phone ? `Call ${s.phone}` : ""] }}
        onAction={act} /></div>
      <div className="max-w-4xl mx-auto px-5 py-8 space-y-6">
        {s.about && <p className="text-[#374151] whitespace-pre-line" data-testid="site-about-text">{s.about}</p>}
        {s.doctors.length > 0 && <div><h2 className="text-xl font-bold mb-3">Our doctors</h2><div className="grid sm:grid-cols-2 gap-3">
          {s.doctors.map((d) => <Link key={d.slug} to={`/doctor/${d.slug}`} className="rounded-2xl border p-4 hover:shadow" data-testid={`site-doctor-${d.slug}`}><div className="font-semibold">{d.name}</div><div className="text-sm text-[#6B7280]">{d.specialty}{d.verified ? " · Verified" : ""}</div></Link>)}
        </div></div>}
        {clinic && <div className="flex gap-2"><Link to="/me/health/doctors?mode=clinic" className="px-5 h-11 rounded-xl text-white font-semibold flex items-center" style={{ background: c }} data-testid="site-book-op">Book OP</Link>
          <Link to="/me/health/lab" className="px-5 h-11 rounded-xl border font-semibold flex items-center" data-testid="site-lab">Lab tests</Link></div>}
        {Object.keys(s.socials).filter((k) => s.socials[k]).length > 0 && <div className="flex flex-wrap gap-2">{Object.entries(s.socials).filter(([, v]) => v).map(([k, v]) => <a key={k} href={v} target="_blank" rel="noreferrer" className="px-3 py-1 rounded-full border text-xs capitalize">{k.replace("_", " ")}</a>)}</div>}
        {s.branding !== "rescigo" && <div className="text-center text-xs text-[#9CA3AF] pt-6">Powered by Rescigo Health</div>}
      </div>
    </div>
  );
}
