import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { SealCheck, IdentificationCard, GraduationCap, FileText, CurrencyInr, LinkSimple, Copy, PencilSimple, ShieldCheck, Hospital, Eye } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";

const ST = { verified: ["Verified & Approved", "#166534", "#F0FDF4"], under_review: ["Under Review", "#92400E", "#FFFBEB"], submitted: ["Under Review", "#92400E", "#FFFBEB"],
  rejected: ["Rejected", "#B91C1C", "#FEF2F2"], more_info: ["More Documents Needed", "#1E40AF", "#EFF6FF"], expired: ["Expired", "#B91C1C", "#FEF2F2"] };
const badge = (s) => { const [l, c, b] = ST[s] || ["Not submitted", "#4B5563", "#F3F4F6"]; return <span className="px-2 py-0.5 rounded-md text-xs font-semibold" style={{ color: c, background: b }}>{s === "verified" ? "Verified" : l}</span>; };
const Row = ({ l, v, t }) => <div className="flex gap-4 py-2 border-b border-[#F3F4F6] text-sm" data-testid={t}><span className="w-44 text-[#6B7280] shrink-0">{l}</span><span className="font-medium text-[#111827]">{v || "—"}</span></div>;

export default function DoctorVerification() {
  const [p, setP] = useState(null);
  const [r, setR] = useState(null);
  useEffect(() => {
    partnerApi.get("/service-partners/me/care/profile").then((x) => setP(x.data)).catch((e) => toast.error(fmtPartnerErr(e)));
    partnerApi.get("/service-partners/me/mdb/registry").then((x) => setR(x.data)).catch(() => setR({}));
  }, []);
  if (!p || !r) return <AutoShell title="Doctor Profile & Verification" testid="doctor-verification"><div className="text-sm text-[#6B7280]">Loading…</div></AutoShell>;
  const comp = r.stakeholder?.compliance_status;
  const overall = p.verification_status === "verified" && comp === "verified" ? "verified" : comp === "under_review" || p.verification_status === "submitted" ? "under_review" : comp || p.verification_status;
  const [ol, oc, ob] = ST[overall] || ["Not verified yet", "#4B5563", "#F3F4F6"];
  const link = `${window.location.origin}/doctor/${p.slug}`;
  const lic = p.licence || {};
  const view = async (d) => { try { const { data } = await partnerApi.get(`/service-partners/me/mdb/documents/${d.id}/file`, { responseType: "blob" }); window.open(URL.createObjectURL(data), "_blank"); } catch { toast.error("Couldn't open the file"); } };
  const fees = [["Clinic OP Consultation", p.fee_clinic], ["Video Consultation", p.fee_teleconsult], ["Home Visit", p.fee_home], ["Emergency / Fast-track", p.fast_track_fee]].filter(([, v]) => v != null);
  return (
    <AutoShell title="Doctor Profile & Verification" subtitle="Manage your professional profile, credentials, documents and platform verification." testid="doctor-verification"
      right={<span className="h-10 px-3 rounded-xl text-sm font-semibold inline-flex items-center gap-1.5" style={{ color: oc, background: ob }} data-testid="dv-overall"><SealCheck size={18} weight="fill" />Profile Status: {ol}</span>}>
      <div className="grid xl:grid-cols-3 gap-4">
        <div className="space-y-4">
          <Panel testid="dv-card">
            <div className="p-5">
              {overall === "verified" && <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#DCFCE7] text-[#166534] text-xs font-semibold mb-2"><SealCheck size={14} weight="fill" />Verified Doctor</span>}
              <div className="text-2xl font-extrabold text-[#111827]" data-testid="dv-name">{p.display_name || "Doctor"}</div>
              <div className="text-sm text-[#4B5563]">{(p.qualifications || []).map((q) => q.degree).filter(Boolean).join(", ")}</div>
              <div className="text-sm text-[#4B5563]">{p.specialty}</div>
              {p.experience_years != null && <div className="text-sm mt-1">{p.experience_years} years experience</div>}
              {p.registration_no && <div className="text-sm">Reg. No: <b>{p.registration_no}</b></div>}
            </div>
          </Panel>
          <Panel title="Verification Status" icon={ShieldCheck} testid="dv-status">
            <div className="px-5 pb-4 space-y-2 text-sm">
              <div className="rounded-xl p-3" style={{ background: ob, color: oc }}><b>{ol}</b><div className="text-xs mt-0.5">{overall === "verified" ? "Your profile and documents are verified. You can offer regulated consultation services." : "Complete your profile and documents, then submit for verification."}</div></div>
              <Row l="Profile review" v={badge(p.verification_status)} t="dv-profile-status" />
              <Row l="Documents & compliance" v={badge(comp)} t="dv-compliance-status" />
              {r.stakeholder?.decided_at && <Row l="Last decision" v={new Date(r.stakeholder.decided_at).toLocaleDateString("en-IN")} />}
              {(p.verification_note || r.stakeholder?.decision_note) && <div className="text-xs text-[#B91C1C]" data-testid="dv-note">{p.verification_note || r.stakeholder.decision_note}</div>}
              <Link to="/service-partner/compliance" className="block text-center h-10 leading-10 rounded-xl border font-semibold" data-testid="dv-open-compliance">Open documents & checklist ({r.checklist?.done || 0}/{r.checklist?.total || 0})</Link>
            </div>
          </Panel>
          <Panel title="Profile Link" icon={LinkSimple} testid="dv-link">
            <div className="px-5 pb-4 space-y-2">
              <div className="flex items-center gap-2 rounded-xl border px-3 h-10 text-sm"><span className="flex-1 truncate" data-testid="dv-link-url">{link}</span>
                <button type="button" onClick={() => navigator.clipboard?.writeText(link).then(() => toast.success("Link copied"))} aria-label="Copy link" data-testid="dv-link-copy"><Copy size={16} /></button></div>
              <Link to="/service-partner/care/profile" className="block text-center h-10 leading-10 rounded-xl border border-[#E11D2A] text-[#E11D2A] font-semibold text-sm" data-testid="dv-customize">Customize link & public profile</Link>
            </div>
          </Panel>
        </div>
        <div className="space-y-4">
          <Panel title="Professional Information" icon={IdentificationCard} testid="dv-info" extra={<Link to="/service-partner/care/profile" className="text-[#E11D2A] text-sm font-semibold inline-flex items-center gap-1" data-testid="dv-edit-info"><PencilSimple size={15} />Edit</Link>}>
            <div className="px-5 pb-4">
              <Row l="Full name" v={p.display_name} /><Row l="Specialty" v={p.specialty} /><Row l="Registration number" v={p.registration_no || lic.number} />
              <Row l="Medical council" v={lic.council} /><Row l="Licence valid till" v={lic.valid_to} /><Row l="Years of experience" v={p.experience_years} />
              <Row l="Languages" v={(p.languages || []).join(", ")} />
              {p.bio && <div className="mt-3 rounded-xl bg-[#F9FAFB] p-3 text-sm text-[#374151]" data-testid="dv-bio">{p.bio}</div>}
            </div>
          </Panel>
          <Panel title="Consultation Fees & Services" icon={CurrencyInr} testid="dv-fees" extra={<Link to="/service-partner/health" className="text-[#E11D2A] text-sm font-semibold" data-testid="dv-edit-fees">Edit</Link>}>
            <div className="px-5 pb-4">{fees.length ? fees.map(([l, v]) => <div key={l} className="flex justify-between py-2 border-b text-sm"><span>{l}</span><b>₹{v}</b></div>) : <div className="text-sm text-[#6B7280]">No fees set yet.</div>}
              {p.pending_fast_track_fee && <div className="text-xs text-[#92400E] mt-2">Fast-track fee ₹{p.pending_fast_track_fee} waiting for approval</div>}</div>
          </Panel>
        </div>
        <div className="space-y-4">
          <Panel title={`Qualifications (${(p.qualifications || []).length})`} icon={GraduationCap} testid="dv-quals" extra={<Link to="/service-partner/care/profile" className="text-[#E11D2A] text-sm font-semibold" data-testid="dv-add-qual">+ Add</Link>}>
            <div className="px-5 pb-4">{(p.qualifications || []).map((q, i) => <div key={i} className="flex items-center gap-2 py-2 border-b text-sm"><GraduationCap size={18} className="text-[#2563EB]" />
              <span className="flex-1"><b>{q.degree}</b><br /><span className="text-xs text-[#6B7280]">{[q.institution, q.year].filter(Boolean).join(" · ")}</span></span>{badge(p.verification_status === "verified" ? "verified" : "under_review")}</div>)}
              {!(p.qualifications || []).length && <div className="text-sm text-[#6B7280]">No qualifications added.</div>}</div>
          </Panel>
          <Panel title="Documents & Certificates" icon={FileText} testid="dv-docs" extra={<Link to="/service-partner/compliance" className="text-[#E11D2A] text-sm font-semibold" data-testid="dv-upload">+ Upload</Link>}>
            <div className="px-5 pb-4">{(r.documents || []).map((d) => <div key={d.id} className="flex items-center gap-2 py-2 border-b text-sm" data-testid={`dv-doc-${d.id}`}><FileText size={18} />
              <span className="flex-1">{d.doc_type_name}{d.expiry_date && <span className="block text-xs text-[#6B7280]">Valid till {d.expiry_date}</span>}</span>{badge(d.status)}
              <button type="button" onClick={() => view(d)} aria-label="View document" data-testid={`dv-doc-view-${d.id}`}><Eye size={17} /></button></div>)}
              {!(r.documents || []).length && <div className="text-sm text-[#6B7280]">No documents uploaded yet.</div>}</div>
          </Panel>
          <Panel title="Clinic & Practice" icon={Hospital} testid="dv-clinic">
            <div className="px-5 pb-4 text-sm"><b>{r.stakeholder?.brand_name || r.stakeholder?.legal_name}</b><div className="text-[#6B7280]">{r.stakeholder?.address}</div><div>{r.stakeholder?.mobile}</div></div>
          </Panel>
        </div>
      </div>
    </AutoShell>
  );
}
