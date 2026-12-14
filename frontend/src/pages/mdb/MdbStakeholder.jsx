import React, { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, FileText, CheckCircle, Circle, LockSimple } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { Btn, StatusBadge, Countdown, label, openFile, useOptions } from "../../components/mdb/MdbKit";
import { HistoryList } from "../../components/mdb/RecordPanel";

const fetcher = (cat) => api.get(`/mdb/c/${cat}/options`);
const Names = ({ cat, ids }) => {
  const opts = useOptions(cat, fetcher);
  const m = useMemo(() => Object.fromEntries(opts.map((o) => [o.id, o.name])), [opts]);
  return <>{(ids || []).map((i) => m[i] || "…").join(", ") || "—"}</>;
};

export default function MdbStakeholder() {
  const { id } = useParams();
  const [d, setD] = useState(null);
  const [locs, setLocs] = useState({});
  const load = () => api.get(`/mdb/stakeholders/${id}`).then((r) => setD(r.data)).catch((e) => toast.error(formatApiError(e)));
  useEffect(() => { load(); api.get("/locations").then((r) => setLocs(Object.fromEntries(r.data.map((l) => [l.id, l.name])))).catch(() => {}); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <AppShell title="Stakeholder"><div className="text-sm">Loading…</div></AppShell>;
  const s = d.stakeholder;
  const decideDoc = async (doc, status) => {
    const txt = window.prompt(status === "verified" ? "Where did you check this document? (e.g. council website, original seen)" : "Reason for rejecting this document");
    if (!txt) return;
    try { await api.post(`/mdb/docs/${doc.id}/decide`, status === "verified" ? { status, source_checked: txt } : { status, reason: txt }); toast.success(`Document ${status}`); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const decide = async (decision) => {
    const note = decision === "verified" ? window.prompt("Note (optional) — where you checked") ?? null : window.prompt(decision === "more_info" ? "What else is needed?" : "Reason for rejecting");
    if (note === null || (decision !== "verified" && !note)) return;
    try { await api.post(`/mdb/stakeholders/${id}/decide`, { decision, note: note || null, source_checked: decision === "verified" ? note : null }); toast.success("Decision saved and partner notified"); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const verifyContact = async (k) => { try { await api.put(`/mdb/stakeholders/${id}`, { [k]: !s[k] }); load(); } catch (e) { toast.error(formatApiError(e)); } };
  const F = ({ l, v, t }) => <div className="py-1.5 border-b border-[#F3F4F6] text-[13px] flex gap-3" data-testid={t}><span className="w-40 shrink-0 text-[#6B7280]">{l}</span><span className="text-[#111827] break-all">{v || "—"}</span></div>;
  return (
    <AppShell title={s.legal_name || "Stakeholder"} subtitle={`${label(s.stakeholder_category)} · Compliance`}
      actions={<Link to="/master-db/compliance"><Btn tone="ghost" data-testid="stakeholder-back"><ArrowLeft size={14} />Verification queue</Btn></Link>}>
      <div className="grid lg:grid-cols-3 gap-4" data-testid="stakeholder-detail">
        <section className="bg-white border border-[#E5E7EB] rounded-xl p-4 lg:col-span-2">
          <div className="flex items-center gap-2 mb-2"><h3 className="font-bold text-[#14213D] text-[15px] flex-1">Registration details</h3><StatusBadge s={s.compliance_status || "incomplete"} testid="stakeholder-status" /></div>
          {s.sensitive_masked && <div className="text-[11.5px] text-[#6B7280] flex items-center gap-1 mb-2"><LockSimple size={12} />PAN and bank details are masked for your role.</div>}
          <F l="Legal name" v={s.legal_name} t="sh-legal" /><F l="Brand name" v={s.brand_name} /><F l="Contact person" v={s.contact_person} />
          <div className="py-1.5 border-b border-[#F3F4F6] text-[13px] flex gap-3 items-center"><span className="w-40 text-[#6B7280]">Mobile</span><span className="flex-1">{s.mobile || "—"}</span>
            {d.can_decide ? <Btn tone={s.mobile_verified ? "green" : "ghost"} className="h-7" onClick={() => verifyContact("mobile_verified")} data-testid="sh-mobile-verify">{s.mobile_verified ? "Verified" : "Mark verified"}</Btn> : <StatusBadge s={s.mobile_verified ? "verified" : "incomplete"} />}</div>
          <div className="py-1.5 border-b border-[#F3F4F6] text-[13px] flex gap-3 items-center"><span className="w-40 text-[#6B7280]">Email</span><span className="flex-1">{s.email || "—"}</span>
            {d.can_decide ? <Btn tone={s.email_verified ? "green" : "ghost"} className="h-7" onClick={() => verifyContact("email_verified")} data-testid="sh-email-verify">{s.email_verified ? "Verified" : "Mark verified"}</Btn> : <StatusBadge s={s.email_verified ? "verified" : "incomplete"} />}</div>
          <F l="PAN" v={s.pan} t="sh-pan" /><F l="GST" v={s.gst_applicable ? s.gstin || "Applies — GSTIN missing" : "Not applicable"} />
          <F l="Location" v={[s.ward_id, s.lsgd_id, s.district_id, s.state_id].filter(Boolean).map((x) => locs[x] || "…").join(", ")} /><F l="Address" v={s.address} />
          <F l="GPS pin" v={s.gps ? `${s.gps.lat}, ${s.gps.lng}` : null} /><F l="Website" v={s.website} />
          <F l="Bank" v={s.bank ? `${s.bank.holder || ""} · ${s.bank.account_no || ""} · ${s.bank.ifsc || ""} ${s.bank.bank_name || ""}` : null} t="sh-bank" />
          <F l="Departments" v={<Names cat="departments" ids={s.department_ids} />} /><F l="Specialities" v={<Names cat="specialities" ids={s.speciality_ids} />} />
          <F l="Qualifications" v={<Names cat="qualifications" ids={s.qualification_ids} />} />
          <F l="Licences" v={(s.licences || []).map((l, i) => <div key={i}><Names cat="licence_types" ids={[l.licence_type_id]} /> · {l.number} {l.valid_to && `(valid to ${l.valid_to})`}</div>)} />
          {s.decision_note && <div className="mt-2 text-[12px] bg-[#F8FAFC] rounded-lg p-2">Last decision by {s.decided_by}: {s.decision_note}</div>}
          {d.can_decide && <div className="flex flex-wrap gap-2 mt-4">
            <Btn tone="green" onClick={() => decide("verified")} data-testid="sh-decide-verified">Approve stakeholder</Btn>
            <Btn tone="ghost" onClick={() => decide("more_info")} data-testid="sh-decide-more">Ask for more documents</Btn>
            <Btn tone="danger" onClick={() => decide("rejected")} data-testid="sh-decide-rejected">Reject</Btn>
          </div>}
        </section>
        <section className="bg-white border border-[#E5E7EB] rounded-xl p-4" data-testid="sh-checklist">
          <h3 className="font-bold text-[#14213D] text-[15px] mb-2">Checklist · {d.checklist.done}/{d.checklist.total}</h3>
          {d.checklist.items.map((i) => (
            <div key={i.key} className="flex items-center gap-2 py-1 text-[13px]">{i.done ? <CheckCircle size={16} weight="fill" className="text-[#16A34A]" /> : <Circle size={16} className="text-[#D1D5DB]" />}
              <span className="flex-1">{i.label}{i.optional && <span className="text-[#9CA3AF]"> (optional)</span>}</span>{i.status && <StatusBadge s={i.status} />}</div>
          ))}
        </section>
        <section className="bg-white border border-[#E5E7EB] rounded-xl p-4 lg:col-span-2" data-testid="sh-documents">
          <h3 className="font-bold text-[#14213D] text-[15px] mb-2">Documents</h3>
          {d.documents.length === 0 && <div className="text-[13px] text-[#6B7280]">No documents uploaded.</div>}
          {d.documents.map((doc) => (
            <div key={doc.id} className={`flex flex-wrap items-center gap-2 py-2 border-t border-[#F1F5F9] text-[13px] ${doc.superseded ? "opacity-50" : ""}`} data-testid={`sh-doc-${doc.id}`}>
              <FileText size={18} className="text-[#14213D]" />
              <div className="flex-1 min-w-[220px]">
                <div className="font-semibold">{doc.doc_type_name} <span className="text-[#6B7280] font-normal">v{doc.version}{doc.superseded ? " · superseded" : ""}</span>{doc.sensitive && <LockSimple size={12} className="inline ml-1 text-[#B91C1C]" />}</div>
                <div className="text-[11.5px] text-[#6B7280]">{[doc.licence_no, doc.issuing_authority, doc.issue_date && `issued ${doc.issue_date}`, doc.expiry_date && `expires ${doc.expiry_date}`].filter(Boolean).join(" · ")}</div>
                {doc.verified_by && <div className="text-[11.5px] text-[#6B7280]">{label(doc.status)} by {doc.verified_by} {doc.source_checked && `· checked at ${doc.source_checked}`}{doc.rejection_reason && ` · ${doc.rejection_reason}`}</div>}
              </div>
              <Countdown date={doc.expiry_date} /><StatusBadge s={doc.status} testid={`sh-doc-status-${doc.id}`} />
              {!doc.file_missing && <Btn tone="ghost" className="h-7" onClick={() => openFile(api, `/mdb/docs/${doc.id}/file`).catch((e) => toast.error(e?.response?.status === 403 ? "Only Super Admin and Compliance Officers can open this document" : "Couldn't open the file"))} data-testid={`sh-doc-view-${doc.id}`}>View</Btn>}
              {d.can_decide && !doc.superseded && doc.status === "under_review" && <>
                <Btn tone="green" className="h-7" onClick={() => decideDoc(doc, "verified")} data-testid={`sh-doc-verify-${doc.id}`}>Verify</Btn>
                <Btn tone="danger" className="h-7" onClick={() => decideDoc(doc, "rejected")} data-testid={`sh-doc-reject-${doc.id}`}>Reject</Btn>
              </>}
            </div>
          ))}
        </section>
        <section className="bg-white border border-[#E5E7EB] rounded-xl p-4"><h3 className="font-bold text-[#14213D] text-[15px] mb-2">History</h3><HistoryList rows={d.history} /></section>
      </div>
    </AppShell>
  );
}
