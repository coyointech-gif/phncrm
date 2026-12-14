import React, { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { toast } from "sonner";
import { ShieldCheck, Bell, UploadSimple, CheckCircle, Circle, MapPin, Plus, Trash } from "@phosphor-icons/react";
import { AutoShell, Panel } from "../../components/partner/PartnerShell";
import { partnerApi } from "../../lib/partnerApi";
import { formatApiError, API_BASE } from "../../lib/api";
import { Btn, Field, RefPicker, StatusBadge, Countdown, inputCls, label, openFile } from "../../components/mdb/MdbKit";

const fetcher = (cat) => partnerApi.get(`/service-partners/me/mdb/c/${cat}`);
const MED = ["medical_professional", "home_healthcare"];
const EST = ["healthcare_establishment", "diagnostic_service"];

function LocationPick({ v, set }) {
  const [locs, setLocs] = useState([]);
  useEffect(() => { axios.get(`${API_BASE}/public/locations`).then((r) => setLocs(r.data)).catch(() => {}); }, []);
  const lv = [["state_id", "state", null], ["district_id", "district", "state_id"], ["lsgd_id", "lsgd", "district_id"], ["ward_id", "ward", "lsgd_id"]];
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
      {lv.map(([k, type, parent], i) => (
        <Field key={k} label={label(type === "lsgd" ? "Local body" : type)} required={k === "district_id"}>
          <select value={v[k] || ""} disabled={parent && !v[parent]} className={inputCls} data-testid={`reg-${k}`}
            onChange={(e) => set(Object.fromEntries([[k, e.target.value || null], ...lv.slice(i + 1).map(([kk]) => [kk, null])]))}>
            <option value="">— Select —</option>
            {locs.filter((l) => l.type === type && (!parent || l.parent_id === v[parent])).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
        </Field>
      ))}
    </div>
  );
}

function DocUpload({ t, current, onDone }) {
  const [f, setF] = useState({ licence_no: "", issuing_authority: t.issuing_authority || "", issue_date: "", expiry_date: "" });
  const [file, setFile] = useState(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const send = async () => {
    const fd = new FormData();
    Object.entries({ ...f, doc_type_id: t.id }).forEach(([k, v]) => v && fd.append(k, v));
    fd.append("file", file);
    setBusy(true);
    try { await partnerApi.post("/service-partners/me/mdb/documents", fd); toast.success("Uploaded — waiting for verification"); setOpen(false); onDone(); } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="border border-[#EEE] rounded-xl p-3" data-testid={`doc-type-${t.code}`}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex-1 min-w-[180px] text-[13.5px] font-semibold text-[#111827]">{t.name}{t.required && <span className="text-[#E11D2A]"> *</span>}</div>
        {current ? <><StatusBadge s={current.status} testid={`doc-status-${t.code}`} />{current.expiry_date && <Countdown date={current.expiry_date} />}
          <Btn tone="ghost" className="h-7" onClick={() => openFile(partnerApi, `/service-partners/me/mdb/documents/${current.id}/file`)} data-testid={`doc-view-${t.code}`}>View</Btn></> : <StatusBadge s="missing" />}
        <Btn tone={current ? "ghost" : "red"} className="h-7" onClick={() => setOpen(!open)} data-testid={`doc-upload-toggle-${t.code}`}><UploadSimple size={13} />{current ? "Replace" : "Upload"}</Btn>
      </div>
      {current?.rejection_reason && current.status === "rejected" && <div className="text-[12px] text-[#B91C1C] mt-1">Rejected: {current.rejection_reason}</div>}
      {open && (
        <div className="grid md:grid-cols-2 gap-2 mt-3">
          {t.has_number && <Field label="Licence / registration no."><input value={f.licence_no} onChange={(e) => setF({ ...f, licence_no: e.target.value })} className={inputCls} data-testid={`doc-no-${t.code}`} /></Field>}
          <Field label="Issuing authority"><input value={f.issuing_authority} onChange={(e) => setF({ ...f, issuing_authority: e.target.value })} className={inputCls} data-testid={`doc-auth-${t.code}`} /></Field>
          <Field label="Issue date"><input type="date" value={f.issue_date} onChange={(e) => setF({ ...f, issue_date: e.target.value })} className={inputCls} data-testid={`doc-issue-${t.code}`} /></Field>
          {t.has_expiry && <Field label="Expiry date" required><input type="date" value={f.expiry_date} onChange={(e) => setF({ ...f, expiry_date: e.target.value })} className={inputCls} data-testid={`doc-expiry-${t.code}`} /></Field>}
          <Field label="File (PDF/JPG/PNG, max 10 MB)" required><input type="file" accept=".pdf,image/*" onChange={(e) => setFile(e.target.files?.[0] || null)} className="text-[12px]" data-testid={`doc-file-${t.code}`} /></Field>
          <div className="self-end"><Btn onClick={send} disabled={!file || busy || (t.has_expiry && !f.expiry_date)} data-testid={`doc-send-${t.code}`}>{busy ? "Uploading…" : "Upload document"}</Btn></div>
        </div>
      )}
    </div>
  );
}

export default function PartnerCompliance() {
  const [d, setD] = useState(null);
  const [v, setV] = useState({});
  const [alerts, setAlerts] = useState([]);
  const [busy, setBusy] = useState(false);
  const load = () => partnerApi.get("/service-partners/me/mdb/registry").then((r) => { setD(r.data); setV({ ...r.data.stakeholder, bank: r.data.stakeholder.bank || {}, socials: r.data.stakeholder.socials || {} }); }).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); partnerApi.get("/service-partners/me/mdb/alerts").then((r) => setAlerts(r.data)); }, []);
  const docsByType = useMemo(() => Object.fromEntries((d?.documents || []).map((x) => [x.doc_type_id, x])), [d]);
  if (!d) return <AutoShell title="Complete your profile"><div className="text-sm">Loading…</div></AutoShell>;
  const set = (patch) => setV((s) => ({ ...s, ...patch }));
  const cat = v.stakeholder_category;
  const save = async () => {
    setBusy(true);
    try {
      const keys = ["stakeholder_category", "legal_name", "brand_name", "contact_person", "mobile", "email", "pan", "gst_applicable", "gstin", "state_id", "district_id", "lsgd_id", "ward_id", "address", "gps", "website", "socials", "bank",
        "speciality_ids", "subspeciality_ids", "department_ids", "qualification_ids", "licences"];
      const body = Object.fromEntries(keys.map((k) => [k, v[k] === "" ? null : v[k]]));
      if (body.gps && (!body.gps.lat || !body.gps.lng)) body.gps = null;
      const r = await partnerApi.put("/service-partners/me/mdb/registry", body);
      setD({ ...d, stakeholder: r.data.stakeholder, checklist: r.data.checklist }); toast.success("Saved");
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const submit = async () => { try { await partnerApi.post("/service-partners/me/mdb/submit"); toast.success("Submitted for verification"); load(); } catch (e) { toast.error(formatApiError(e)); } };
  const gps = () => navigator.geolocation?.getCurrentPosition((p) => set({ gps: { lat: +p.coords.latitude.toFixed(6), lng: +p.coords.longitude.toFixed(6) } }), () => toast.error("Location permission denied"));
  const ck = d.checklist;
  const inp = (k, l, req, extra = {}) => <Field label={l} required={req}><input value={v[k] || ""} onChange={(e) => set({ [k]: e.target.value })} className={inputCls} data-testid={`reg-${k}`} {...extra} /></Field>;
  const lic = v.licences || [];
  return (
    <AutoShell title="Complete your profile" subtitle="Pick from the Rescigo master, upload your documents and get verified" testid="partner-compliance">
      <div className="grid xl:grid-cols-3 gap-5">
        <div className="xl:col-span-2 space-y-5">
          <Panel title="Business & contact" icon={ShieldCheck} extra={<StatusBadge s={ck.status} testid="reg-status" />}>
            <div className="grid md:grid-cols-2 gap-3">
              <Field label="Category" required><select value={cat || ""} onChange={(e) => set({ stakeholder_category: e.target.value })} className={inputCls} data-testid="reg-category">
                {Object.entries(d.categories).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
              {inp("legal_name", "Legal name", true)}{inp("brand_name", "Brand / display name")}{inp("contact_person", "Contact person", true)}
              {inp("mobile", "Mobile", true)}{inp("email", "Email", true)}
              <Field label="PAN (restricted)" required hint="Stored privately; shown masked after saving"><input value={v.pan || ""} onChange={(e) => set({ pan: e.target.value.toUpperCase() })} className={inputCls} data-testid="reg-pan" /></Field>
              <Field label="GST applies to my business"><button type="button" onClick={() => set({ gst_applicable: !v.gst_applicable })} className={`h-9 px-3 rounded-lg border text-[13px] ${v.gst_applicable ? "border-[#16A34A] bg-[#F0FDF4]" : "border-[#E5E7EB]"}`} data-testid="reg-gst-toggle">{v.gst_applicable ? "Yes" : "No"}</button></Field>
              {v.gst_applicable && inp("gstin", "GSTIN", true)}
            </div>
          </Panel>
          <Panel title="Location" icon={MapPin}>
            <LocationPick v={v} set={set} />
            <div className="grid md:grid-cols-3 gap-3 mt-3">
              <div className="md:col-span-3">{inp("address", "Address", true)}</div>
              <Field label="GPS latitude"><input value={v.gps?.lat ?? ""} onChange={(e) => set({ gps: { ...(v.gps || {}), lat: e.target.value } })} className={inputCls} data-testid="reg-lat" /></Field>
              <Field label="GPS longitude"><input value={v.gps?.lng ?? ""} onChange={(e) => set({ gps: { ...(v.gps || {}), lng: e.target.value } })} className={inputCls} data-testid="reg-lng" /></Field>
              <div className="self-end"><Btn tone="ghost" onClick={gps} data-testid="reg-gps-detect">Use my location</Btn></div>
              {inp("website", "Website")}
              {["facebook", "instagram", "linkedin"].map((s) => <Field key={s} label={label(s)}><input value={v.socials?.[s] || ""} onChange={(e) => set({ socials: { ...v.socials, [s]: e.target.value } })} className={inputCls} data-testid={`reg-social-${s}`} /></Field>)}
            </div>
          </Panel>
          {(MED.includes(cat) || EST.includes(cat)) && (
            <Panel title="Medical details from the master" icon={ShieldCheck}>
              <div className="space-y-3">
                {EST.includes(cat) && <Field label="Departments" required={cat === "healthcare_establishment"}><RefPicker cat="departments" multi value={v.department_ids} onChange={(x) => set({ department_ids: x })} fetcher={fetcher} testid="reg-departments" /></Field>}
                <Field label="Specialities" required={cat === "medical_professional"}><RefPicker cat="specialities" multi value={v.speciality_ids} onChange={(x) => set({ speciality_ids: x })} fetcher={fetcher} testid="reg-specialities" /></Field>
                {MED.includes(cat) && <>
                  <Field label="Subspecialities"><RefPicker cat="subspecialities" multi value={v.subspeciality_ids} onChange={(x) => set({ subspeciality_ids: x })} fetcher={fetcher} testid="reg-subspecialities" /></Field>
                  <Field label="Qualifications" required hint="A qualification alone does not mean you may register or practise independently."><RefPicker cat="qualifications" multi value={v.qualification_ids} onChange={(x) => set({ qualification_ids: x })} fetcher={fetcher} testid="reg-qualifications" /></Field>
                  <div>
                    <div className="flex items-center mb-1"><span className="text-[11.5px] font-semibold text-[#374151] flex-1">Council registrations <span className="text-[#E11D2A]">*</span></span>
                      <Btn tone="ghost" className="h-7" onClick={() => set({ licences: [...lic, { licence_type_id: null, number: "", valid_to: "" }] })} data-testid="reg-licence-add"><Plus size={12} />Add</Btn></div>
                    {lic.map((l, i) => (
                      <div key={i} className="grid md:grid-cols-[1fr_160px_150px_36px] gap-2 mb-2 items-start" data-testid={`reg-licence-${i}`}>
                        <RefPicker cat="licence_types" value={l.licence_type_id} onChange={(x) => set({ licences: lic.map((y, j) => (j === i ? { ...y, licence_type_id: x } : y)) })} fetcher={fetcher} testid={`reg-licence-type-${i}`} />
                        <input value={l.number || ""} placeholder="Registration no." aria-label="Registration number" onChange={(e) => set({ licences: lic.map((y, j) => (j === i ? { ...y, number: e.target.value } : y)) })} className={inputCls} data-testid={`reg-licence-no-${i}`} />
                        <input type="date" value={l.valid_to || ""} aria-label="Valid to" onChange={(e) => set({ licences: lic.map((y, j) => (j === i ? { ...y, valid_to: e.target.value } : y)) })} className={inputCls} data-testid={`reg-licence-valid-${i}`} />
                        <button type="button" onClick={() => set({ licences: lic.filter((_, j) => j !== i) })} className="h-9 rounded-lg border border-[#E5E7EB] grid place-items-center text-[#B91C1C]" aria-label="Remove licence" data-testid={`reg-licence-remove-${i}`}><Trash size={14} /></button>
                      </div>
                    ))}
                  </div>
                </>}
              </div>
            </Panel>
          )}
          <Panel title="Bank account (restricted)" icon={ShieldCheck}>
            <div className="grid md:grid-cols-2 gap-3">
              {[["holder", "Account holder"], ["account_no", "Account number"], ["ifsc", "IFSC"], ["bank_name", "Bank name"]].map(([k, l]) => (
                <Field key={k} label={l} required={k === "account_no" || k === "ifsc"}><input value={v.bank?.[k] || ""} onChange={(e) => set({ bank: { ...v.bank, [k]: k === "ifsc" ? e.target.value.toUpperCase() : e.target.value } })} className={inputCls} data-testid={`reg-bank-${k}`} /></Field>
              ))}
            </div>
          </Panel>
          <div className="flex gap-2"><Btn onClick={save} disabled={busy} data-testid="reg-save">{busy ? "Saving…" : "Save details"}</Btn></div>
          <Panel title="Documents" icon={UploadSimple}>
            <div className="space-y-2">{d.doc_types.map((t) => <DocUpload key={t.id} t={t} current={docsByType[t.id]} onDone={load} />)}</div>
          </Panel>
        </div>
        <div className="space-y-5">
          <Panel title={`Checklist · ${ck.done}/${ck.total}`} icon={CheckCircle} testid="reg-checklist">
            <div className="h-2 rounded-full bg-[#F3F4F6] mb-3"><div className="h-2 rounded-full bg-[#E11D2A]" style={{ width: `${ck.total ? (ck.done / ck.total) * 100 : 0}%` }} /></div>
            {ck.items.map((i) => (
              <div key={i.key} className="flex items-center gap-2 py-1 text-[13px]" data-testid={`reg-check-${i.key}`}>{i.done ? <CheckCircle size={16} weight="fill" className="text-[#16A34A]" /> : <Circle size={16} className="text-[#D1D5DB]" />}
                <span className="flex-1">{i.label}{i.optional && <span className="text-[#9CA3AF]"> (optional)</span>}</span>{i.status && i.status !== "missing" && <StatusBadge s={i.status} />}</div>
            ))}
            <Btn className="w-full justify-center mt-3" onClick={submit} disabled={!ck.complete || ["under_review", "verified"].includes(ck.status)} data-testid="reg-submit">
              {ck.status === "verified" ? "Verified" : ck.status === "under_review" ? "Under review" : "Submit for verification"}</Btn>
            {d.stakeholder.decision_note && <div className="mt-2 text-[12px] bg-[#FEF2F2] text-[#991B1B] rounded-lg p-2" data-testid="reg-decision-note">{d.stakeholder.decision_note}</div>}
          </Panel>
          <Panel title="Alerts" icon={Bell} testid="reg-alerts">
            {alerts.length === 0 ? <div className="text-[13px] text-[#6B7280]">No alerts.</div> : alerts.slice(0, 12).map((a) => (
              <div key={a.id} className={`py-1.5 border-b border-[#F3F4F6] text-[12.5px] ${a.read ? "text-[#6B7280]" : "text-[#111827] font-medium"}`}>{a.text}<div className="text-[11px] text-[#9CA3AF]">{new Date(a.created_at).toLocaleString("en-IN")}</div></div>
            ))}
          </Panel>
        </div>
      </div>
    </AutoShell>
  );
}
