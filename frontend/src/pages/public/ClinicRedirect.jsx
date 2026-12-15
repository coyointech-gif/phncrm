import React, { useEffect, useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { PublicPartnerSite } from "./PublicDoctor";

/** Old /clinic/:slug links → /doctor/, /pharmacy/ or /lab/ by partner type. */
export function ClinicRedirect() {
  const { slug } = useParams();
  const [to, setTo] = useState(null);
  useEffect(() => {
    fetch(`${process.env.REACT_APP_BACKEND_URL}/api/public/partner-site/${slug}`).then(r => (r.ok ? r.json() : null)).then(s => {
      if (!s) return setTo("stay");
      if (s.kind === "doctor") return setTo(s.doctors?.[0]?.slug ? `/doctor/${s.doctors[0].slug}` : `/site/${slug}`);
      setTo(s.kind === "pharmacy" ? `/pharmacy/${slug}` : s.kind === "lab" ? `/lab/${slug}` : `/site/${slug}`);
    }).catch(() => setTo("stay"));
  }, [slug]);
  if (!to) return <div className="p-6 font-body" data-testid="clinic-redirecting">Loading…</div>;
  return to === "stay" ? <PublicPartnerSite/> : <Navigate to={to} replace/>;
}
