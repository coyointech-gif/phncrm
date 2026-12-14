/* eslint-disable react-hooks/exhaustive-deps */
import React, { useEffect, useState } from "react";
import QRCode from "qrcode";
import { toast } from "sonner";
import { IdentificationCard, GraduationCap, Certificate, ShareNetwork, Plus, Trash, Globe, Copy, WhatsappLogo, QrCode, UploadSimple } from "@phosphor-icons/react";
import { partnerApi, fmtPartnerErr } from "../../lib/partnerApi";
import { PartnerShell, Panel } from "../../components/partner/PartnerShell";
import { doctorNav } from "../../components/partner/partnerNavs";

const ST = { draft: ["Draft", "#6B7280"], submitted: ["Documents submitted", "#2563EB"], under_review: ["Under review", "#2563EB"], info_required: ["More information needed", "#B45309"],
  verified: ["Rescigo Verified", "#16A34A"], rejected: ["Rejected", "#B91C1C"], suspended: ["Suspended", "#B91C1C"], expired: ["Renewal required", "#B45309"] };
const SOCIALS = ["website", "linkedin", "facebook", "instagram", "youtube", "blog", "clinic_website"];
const inp = "w-full h-10 px-3 rounded-xl border text-sm";

const copy = async (t, m) => { try { await navigator.clipboard.writeText(t); toast.success(m); } catch { toast.error("Couldn't copy"); } };

function Upload({ value, onDone, testid }) {
  const up = async (e) => {
    const f = e.target.files?.[0]; if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    try { const { data } = await partnerApi.post("/service-partners/me/care/profile/document", fd); onDone(data.path); toast.success("Uploaded"); } catch (er) { toast.error(fmtPartnerErr(er)); }
  };
  return <label className="inline-flex items-center gap-1.5 px-3 h-9 rounded-lg border text-xs cursor-pointer" data-testid={testid}><UploadSimple size={14} /> {value ? "Replace file ✓" : "Upload certificate"}<input type="file" accept=".pdf,image/*" className="hidden" onChange={up} /></label>;
}

/** /service-partner/care/profile — doctor professional profile, credentials, verification and sharing. */
export default function DoctorProfileEditor() {
  const [d, setD] = useState(null);
  const [qr, setQr] = useState(null);
  const load = () => partnerApi.get("/service-partners/me/care/profile").then((r) => setD({ public: true, ...r.data, qualifications: r.data.qualifications || [], licence: r.data.licence || {}, socials: r.data.socials || {}, socials_visible: r.data.socials_visible || {}, languages: r.data.languages || [], secondary_specialties: r.data.secondary_specialties || [] })).catch((e) => toast.error(fmtPartnerErr(e)));
  useEffect(() => { load(); }, []);
  const url = d && `${window.location.origin}/doctor/${d.slug}`;
  useEffect(() => { if (url) QRCode.toDataURL(url, { margin: 1, width: 360 }).then(setQr); }, [url]);
  if (!d) return <PartnerShell sub="Doctor Workspace" nav={doctorNav(null)} title="My Practice"><div className="text-sm">Loading…</div></PartnerShell>;
  const set = (k, v) => setD({ ...d, [k]: v });
  const save = async () => {
    try {
      const body = { ...d, experience_years: d.experience_years === "" || d.experience_years == null ? null : +d.experience_years, fast_track_fee: d.fast_track_fee === "" || d.fast_track_fee == null ? null : +d.fast_track_fee,
        qualifications: d.qualifications.filter((q) => q.degree).map((q) => ({ ...q, year: q.year ? +q.year : null })) };
      ["features", "verification_history", "partner_id", "tenant_id", "id", "_id", "created_at", "updated_at"].forEach((k) => delete body[k]);
      const { data } = await partnerApi.put("/service-partners/me/care/profile", body);
      setD({ ...d, ...data }); toast.success("Profile saved");
    } catch (e) { toast.error(fmtPartnerErr(e)); }
  };
  const submit = async () => { try { await save(); await partnerApi.post("/service-partners/me/care/profile/submit"); toast.success("Sent for verification"); load(); } catch (e) { toast.error(fmtPartnerErr(e)); } };
  const [lbl, col] = ST[d.verification_status] || ST.draft;
  const lic = d.licence || {};
  return (
    <PartnerShell sub="Doctor Workspace" nav={doctorNav(null)} title="My Practice & Public Profile" subtitle="Your professional identity, credentials and shareable profile" testid="doctor-profile-editor"
                  right={<span className="px-3 py-1.5 rounded-full text-sm font-semibold" style={{ background: `${col}1A`, color: col }} data-testid="verification-status">{lbl}</span>}>
      {d.verification_note && <div className="mb-4 rounded-xl bg-[#FFFBEB] border border-[#FDE68A] p-3 text-sm" data-testid="verification-note">{d.verification_note}</div>}
      <div className="grid xl:grid-cols-[1fr_380px] gap-4">
        <div className="space-y-4">
          <Panel title="Professional identity" icon={IdentificationCard}>
            <div className="grid md:grid-cols-2 gap-2">
              {[["display_name", "Display name (Dr. …)"], ["specialty", "Primary speciality"], ["department", "Department"], ["designation", "Designation"], ["experience_years", "Years of experience"], ["gender", "Gender"]].map(([k, l]) => (
                <label key={k} className="text-xs text-[#6B7280]">{l}<input value={d[k] ?? ""} onChange={(e) => set(k, e.target.value)} placeholder={l} className={`${inp} text-[#111827]`} data-testid={`prof-${k}`} /></label>
              ))}
              <input value={(d.secondary_specialties || []).join(", ")} onChange={(e) => set("secondary_specialties", e.target.value.split(",").map((x) => x.trim()).filter(Boolean))} placeholder="Secondary specialities (comma separated)" className={inp} data-testid="prof-secondary" aria-label="Secondary specialities" />
              <input value={(d.languages || []).join(", ")} onChange={(e) => set("languages", e.target.value.split(",").map((x) => x.trim()).filter(Boolean))} placeholder="Languages (comma separated)" className={inp} data-testid="prof-languages" aria-label="Languages" />
            </div>
            <textarea value={d.bio || ""} onChange={(e) => set("bio", e.target.value)} rows={3} placeholder="Professional biography" className="w-full mt-2 p-3 rounded-xl border text-sm" data-testid="prof-bio" />
            <input value={d.previous_institutions || ""} onChange={(e) => set("previous_institutions", e.target.value)} placeholder="Previous institutions" className={`${inp} mt-2`} data-testid="prof-prev" aria-label="Previous institutions" />
          </Panel>
          <Panel title="Qualifications" icon={GraduationCap} extra={<button onClick={() => set("qualifications", [...d.qualifications, { degree: "", institution: "", year: "" }])} className="text-sm text-[#E11D2A] inline-flex items-center gap-1" data-testid="qual-add"><Plus size={14} /> Add</button>}>
            {d.qualifications.map((q, i) => (
              <div key={i} className="grid grid-cols-12 gap-2 items-center mb-2" data-testid={`qual-${i}`}>
                <input value={q.degree} onChange={(e) => set("qualifications", d.qualifications.map((x, j) => (j === i ? { ...x, degree: e.target.value } : x)))} placeholder="Degree (MBBS, MD…)" className={`${inp} col-span-3`} data-testid={`qual-degree-${i}`} />
                <input value={q.institution || ""} onChange={(e) => set("qualifications", d.qualifications.map((x, j) => (j === i ? { ...x, institution: e.target.value } : x)))} placeholder="University / institution" className={`${inp} col-span-4`} data-testid={`qual-inst-${i}`} />
                <input value={q.year || ""} onChange={(e) => set("qualifications", d.qualifications.map((x, j) => (j === i ? { ...x, year: e.target.value } : x)))} placeholder="Year" className={`${inp} col-span-2`} data-testid={`qual-year-${i}`} />
                <div className="col-span-2"><Upload value={q.cert_path} onDone={(pth) => set("qualifications", d.qualifications.map((x, j) => (j === i ? { ...x, cert_path: pth } : x)))} testid={`qual-cert-${i}`} /></div>
                <button onClick={() => set("qualifications", d.qualifications.filter((_, j) => j !== i))} className="col-span-1 text-[#9CA3AF]" data-testid={`qual-del-${i}`}><Trash size={16} /></button>
              </div>
            ))}
            {!d.qualifications.length && <div className="text-sm text-[#9CA3AF]">Add each degree separately (MBBS, MD, DNB, fellowships…).</div>}
          </Panel>
          <Panel title="Medical registration (legal verification)" icon={Certificate}>
            <div className="grid md:grid-cols-2 gap-2">
              {[["council", "Issuing medical council"], ["reg_no", "Registration number"], ["reg_date", "Registration date (YYYY-MM-DD)"], ["valid_till", "Valid till (YYYY-MM-DD)"]].map(([k, l]) => (
                <label key={k} className="text-xs text-[#6B7280]">{l.replace(" (YYYY-MM-DD)", "")}
                  <input type={k.includes("date") || k === "valid_till" ? "date" : "text"} value={lic[k] || ""} onChange={(e) => set("licence", { ...lic, [k]: e.target.value })} placeholder={l} className={`${inp} text-[#111827]`} data-testid={`lic-${k}`} /></label>
              ))}
            </div>
            <div className="flex items-center gap-3 mt-3"><Upload value={lic.cert_path} onDone={(pth) => set("licence", { ...lic, cert_path: pth })} testid="lic-cert" />
              <span className="text-xs text-[#6B7280]">Rescigo checks your registration with the issuing council — an uploaded certificate alone isn't proof of an active licence.</span></div>
          </Panel>
          <Panel title="Social & professional presence" icon={Globe}>
            {SOCIALS.map((k) => (
              <div key={k} className="flex items-center gap-2 mb-2">
                <input value={d.socials?.[k] || ""} onChange={(e) => set("socials", { ...d.socials, [k]: e.target.value })} placeholder={k.replace("_", " ").replace(/\b\w/g, (c) => c.toUpperCase()) + " URL"} className={`${inp} flex-1`} data-testid={`social-${k}`} />
                <label className="text-xs flex items-center gap-1"><input type="checkbox" checked={d.socials_visible?.[k] !== false} onChange={(e) => set("socials_visible", { ...d.socials_visible, [k]: e.target.checked })} data-testid={`social-visible-${k}`} /> Public</label>
              </div>
            ))}
          </Panel>
        </div>
        <div className="space-y-4">
          <Panel title="Public profile & sharing" icon={ShareNetwork} testid="share-panel">
            <div className="text-xs text-[#6B7280]">Profile link</div>
            <div className="flex items-center gap-1 text-sm"><span className="text-[#9CA3AF]">/doctor/</span><input value={d.slug || ""} onChange={(e) => set("slug", e.target.value)} className="flex-1 h-9 px-2 rounded-lg border" data-testid="prof-slug" /></div>
            <label className="flex items-center gap-2 text-sm mt-2"><input type="checkbox" checked={d.public !== false} onChange={(e) => set("public", e.target.checked)} data-testid="prof-public" /> Show my profile publicly</label>
            <input value={d.seo_title || ""} onChange={(e) => set("seo_title", e.target.value)} placeholder="SEO title" className={`${inp} mt-2`} data-testid="prof-seo-title" aria-label="SEO title" />
            <input value={d.seo_description || ""} onChange={(e) => set("seo_description", e.target.value)} placeholder="SEO description" className={`${inp} mt-2`} data-testid="prof-seo-desc" aria-label="SEO description" />
            {qr && <img src={qr} alt="Profile QR" className="w-40 h-40 mx-auto mt-3" data-testid="prof-qr" />}
            <div className="grid grid-cols-2 gap-2 mt-2">
              <button onClick={() => copy(url, "Profile link copied")} className="h-9 rounded-lg border text-xs inline-flex items-center justify-center gap-1" data-testid="share-copy"><Copy size={14} /> Copy link</button>
              <a href={`https://wa.me/?text=${encodeURIComponent(`Book a consultation with ${d.display_name || "me"} on Rescigo Health: ${url}`)}`} target="_blank" rel="noreferrer" className="h-9 rounded-lg bg-[#16A34A] text-white text-xs inline-flex items-center justify-center gap-1" data-testid="share-whatsapp"><WhatsappLogo size={14} /> WhatsApp</a>
              {qr && <a href={qr} download={`${d.slug}-qr.png`} className="h-9 rounded-lg border text-xs inline-flex items-center justify-center gap-1" data-testid="share-qr-download"><QrCode size={14} /> Download QR</a>}
              <button onClick={() => copy(`<iframe src="${url}" width="100%" height="640" style="border:0"></iframe>`, "Embed code copied")} className="h-9 rounded-lg border text-xs" data-testid="share-embed">Copy embed code</button>
              <a href={url} target="_blank" rel="noreferrer" className="col-span-2 h-9 rounded-lg border border-[#E11D2A] text-[#E11D2A] text-xs inline-flex items-center justify-center" data-testid="share-open">Open public profile</a>
            </div>
          </Panel>
          <Panel title="Fast-track fee (optional)" icon={Certificate}>
            <input value={d.fast_track_fee ?? ""} onChange={(e) => set("fast_track_fee", e.target.value)} placeholder="₹ amount" type="number" className={inp} data-testid="prof-fasttrack" aria-label="Fast-track fee (₹)" />
            {d.pending_fast_track_fee != null && <div className="text-xs text-[#B45309] mt-1" data-testid="fasttrack-pending">Pending approval: ₹{d.pending_fast_track_fee}</div>}
            <div className="text-xs text-[#6B7280] mt-1">Changes need Rescigo approval. Fast-track never moves anyone ahead of clinical emergencies.</div>
          </Panel>
          <div className="grid grid-cols-2 gap-2">
            <button onClick={save} className="h-12 rounded-xl border border-[#E11D2A] text-[#E11D2A] font-semibold" data-testid="prof-save">Save</button>
            <button onClick={submit} disabled={["submitted", "under_review", "verified"].includes(d.verification_status)} className="h-12 rounded-xl bg-[#E11D2A] text-white font-semibold disabled:opacity-50" data-testid="prof-submit">Submit for verification</button>
          </div>
        </div>
      </div>
    </PartnerShell>
  );
}
