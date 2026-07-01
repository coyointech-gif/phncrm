/**
 * Admin — Registration Certificate Generator.
 *
 * Wizard-style workflow (Phase 1):
 *   1. Customer (searchable dropdown)
 *   2. Waste types (multi-select chips)
 *   3. Collection & Disposal agencies (filtered by customer's district)
 *   4. Template picker
 *   5. Dates (registration + issue + valid-until)
 *   6. Generate → PDF · WhatsApp · Email · Print
 *
 * Also shows a table of previously issued certificates.
 */
import React, { useEffect, useMemo, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import {
  Certificate, DownloadSimple, WhatsappLogo, EnvelopeSimple, Printer,
  Trash, X, MagnifyingGlass, CheckSquare, Square, ArrowRight,
} from "@phosphor-icons/react";

const TEMPLATE_ACCENTS = {
  standard: "#0B2B66",
  municipality: "#7A2E18",
  cbwtf: "#1B5E20",
  corporate_esg: "#0D47A1",
};

const todayIso = () => new Date().toISOString().slice(0, 10);
const plusOneYear = (iso) => {
  const d = new Date(iso); d.setFullYear(d.getFullYear() + 1);
  return d.toISOString().slice(0, 10);
};

export default function AdminRegCerts() {
  const [customers, setCustomers] = useState([]);
  const [master, setMaster] = useState({ waste_types: [], templates: [] });
  const [collectionAgencies, setCollectionAgencies] = useState([]);
  const [disposalAgencies, setDisposalAgencies] = useState([]);
  const [certs, setCerts] = useState([]);
  const [showWizard, setShowWizard] = useState(false);

  const load = () => Promise.all([
    api.get("/reg-certs").then(r => setCerts(r.data)),
    api.get("/reg-certs/master-data").then(r => setMaster(r.data)),
    api.get("/agencies?kind=collection&active_only=true").then(r => setCollectionAgencies(r.data)),
    api.get("/agencies?kind=disposal&active_only=true").then(r => setDisposalAgencies(r.data)),
    api.get("/customers?limit=1000").then(r => setCustomers(r.data)).catch(() => {}),
  ]).catch(e => toast.error(formatApiError(e)));
  useEffect(() => { load(); }, []);

  const templateMap = useMemo(() => {
    const m = {}; for (const t of master.templates) m[t.id] = t; return m;
  }, [master.templates]);

  const downloadPdf = async (cert) => {
    try {
      const r = await api.get(`/reg-certs/${cert.id}/pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(new Blob([r.data], { type: "application/pdf" }));
      const a = document.createElement("a"); a.href = url; a.download = `${cert.cert_no}.pdf`; a.click();
      URL.revokeObjectURL(url);
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const printPdf = async (cert) => {
    try {
      const r = await api.get(`/reg-certs/${cert.id}/pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(new Blob([r.data], { type: "application/pdf" }));
      const w = window.open(url, "_blank"); w?.focus();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const shareOnWhatsApp = async (cert) => {
    const phone = (cert.customer_snapshot?.phone || "").replace(/[^0-9]/g, "");
    if (!phone) { toast.error("Customer has no phone on file"); return; }
    const base = (window.location.origin || "").replace(/\/$/, "");
    const verify = `${base}/verify/registration-cert/${cert.cert_no}`;
    const msg = [
      `Namaste ${cert.customer_snapshot?.name || ""},`,
      "",
      `Your Waste Disposal Registration Certificate ${cert.cert_no} is ready.`,
      `Valid until ${cert.valid_until}.`,
      "",
      `Verify online: ${verify}`,
      "",
      "— Rescigo Health",
    ].join("\n");
    const waNumber = phone.length === 10 ? `91${phone}` : phone;
    window.open(`https://wa.me/${waNumber}?text=${encodeURIComponent(msg)}`, "_blank", "noopener");
    try {
      await api.post(`/reg-certs/${cert.id}/log-whatsapp`, {});
      load();
    } catch { /* ignore */ }
  };

  const markEmailed = async (cert) => {
    const email = cert.customer_snapshot?.email;
    if (!email) { toast.error("Customer has no email on file"); return; }
    if (!window.confirm(`Mark cert ${cert.cert_no} as emailed to ${email}?\n(Actual send is Phase 2 — record it here for audit.)`)) return;
    try {
      await api.post(`/reg-certs/${cert.id}/mark-emailed`, {});
      toast.success("Marked as emailed"); load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  const remove = async (cert) => {
    if (!window.confirm(`Delete certificate ${cert.cert_no}? Only super-admin can do this.`)) return;
    try {
      await api.delete(`/reg-certs/${cert.id}`);
      toast.success("Deleted"); load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <AppShell title="Registration Certificates"
              subtitle="Waste Disposal Registration Certificate Generator"
              actions={
                <button onClick={() => setShowWizard(true)}
                        data-testid="btn-new-reg-cert"
                        className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
                  <Certificate size={14} weight="fill"/>New certificate
                </button>
              }>
      <div className="bg-white border border-[#E5E2D9] rounded-md overflow-x-auto">
        <table className="w-full text-sm" data-testid="reg-cert-table">
          <thead>
            <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
              <th className="px-6 py-3">Cert no.</th>
              <th className="px-6 py-3">Customer</th>
              <th className="px-6 py-3">Waste streams</th>
              <th className="px-6 py-3">Template</th>
              <th className="px-6 py-3">Valid until</th>
              <th className="px-6 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody>
            {certs.length === 0 && (
              <tr><td colSpan={6} className="px-6 py-16 text-center text-[#8A8780]">
                <Certificate size={30} weight="duotone" color="#8A8780" className="mx-auto mb-2"/>
                No certificates issued yet. Click "New certificate" to generate one.
              </td></tr>
            )}
            {certs.map((c, i) => (
              <tr key={c.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"} data-testid={`reg-cert-row-${c.id}`}>
                <td className="px-6 py-3 font-mono text-xs" style={{ color: TEMPLATE_ACCENTS[c.template_id] || "#0B2B66" }}>
                  {c.cert_no}
                </td>
                <td className="px-6 py-3">
                  <div className="font-medium">{c.customer_snapshot?.name}</div>
                  <div className="text-[10px] text-[#8A8780]">{c.customer_snapshot?.district}, {c.customer_snapshot?.state}</div>
                </td>
                <td className="px-6 py-3 text-xs max-w-[240px]">
                  <div className="line-clamp-2">{(c.waste_types || []).join(", ")}</div>
                </td>
                <td className="px-6 py-3 text-xs capitalize">{c.template_id.replace(/_/g, " ")}</td>
                <td className="px-6 py-3 text-xs">{c.valid_until}</td>
                <td className="px-6 py-3 text-right">
                  <div className="inline-flex items-center gap-3">
                    <button title="Download PDF" onClick={() => downloadPdf(c)} data-testid={`rc-dl-${c.id}`}
                            className="text-[#2D5A27] text-xs inline-flex items-center gap-1">
                      <DownloadSimple size={12}/>PDF
                    </button>
                    <button title="Print" onClick={() => printPdf(c)} data-testid={`rc-print-${c.id}`}
                            className="text-[#5C5A55] text-xs inline-flex items-center gap-1">
                      <Printer size={12}/>Print
                    </button>
                    <button title="Share on WhatsApp" onClick={() => shareOnWhatsApp(c)} data-testid={`rc-wa-${c.id}`}
                            className="text-[#25D366] text-xs inline-flex items-center gap-1">
                      <WhatsappLogo size={12} weight="fill"/>WhatsApp
                    </button>
                    <button title="Mark as emailed" onClick={() => markEmailed(c)} data-testid={`rc-email-${c.id}`}
                            className="text-[#0B2B66] text-xs inline-flex items-center gap-1">
                      <EnvelopeSimple size={12}/>Email
                    </button>
                    <button title="Delete" onClick={() => remove(c)} data-testid={`rc-del-${c.id}`}
                            className="text-[#C25D38] text-xs inline-flex items-center gap-1">
                      <Trash size={12}/>
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showWizard && (
        <Wizard
          onClose={() => setShowWizard(false)}
          customers={customers}
          master={master}
          collectionAgencies={collectionAgencies}
          disposalAgencies={disposalAgencies}
          onCreated={(c) => {
            toast.success(`Certificate ${c.cert_no} generated`);
            setShowWizard(false); load();
            // Auto-download
            downloadPdf(c);
          }}
        />
      )}
    </AppShell>
  );
}


// ─────────────────────────────────────────────────────────────
function Wizard({ onClose, customers, master, collectionAgencies, disposalAgencies, onCreated }) {
  const [q, setQ] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [wasteTypes, setWasteTypes] = useState([]);
  const [collectionAgencyId, setCollectionAgencyId] = useState("");
  const [disposalAgencyId, setDisposalAgencyId] = useState("");
  const [templateId, setTemplateId] = useState("standard");
  const [regDate, setRegDate] = useState(todayIso());
  const [issueDate, setIssueDate] = useState(todayIso());
  const [validUntil, setValidUntil] = useState(plusOneYear(todayIso()));
  const [validEdited, setValidEdited] = useState(false);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);

  const customer = useMemo(
    () => customers.find(c => c.id === customerId),
    [customerId, customers],
  );

  // Auto-update valid_until when registration date changes (unless user overrode)
  const onRegDate = (v) => {
    setRegDate(v);
    if (!validEdited) setValidUntil(plusOneYear(v));
  };

  const filteredCustomers = useMemo(() => {
    if (!q.trim()) return customers.slice(0, 40);
    const needle = q.toLowerCase();
    return customers.filter(c => (
      (c.name || "").toLowerCase().includes(needle) ||
      (c.phone || "").includes(needle) ||
      (c.id || "").toLowerCase().includes(needle) ||
      (c.registration_no || "").toLowerCase().includes(needle)
    )).slice(0, 40);
  }, [q, customers]);

  const filteredAgencies = (list) => {
    if (!customer) return list;
    // Prefer same-district first, then same-state, then all
    const d = (customer.district || "").toLowerCase();
    const s = (customer.state || "").toLowerCase();
    const rank = (a) => {
      if (d && (a.district || "").toLowerCase() === d) return 0;
      if (s && (a.state || "").toLowerCase() === s) return 1;
      return 2;
    };
    return [...list].sort((a, b) => rank(a) - rank(b));
  };

  const toggleWaste = (w) => {
    setWasteTypes(cur => cur.includes(w) ? cur.filter(x => x !== w) : [...cur, w]);
  };

  const submit = async () => {
    if (!customerId) { toast.error("Select a customer"); return; }
    if (wasteTypes.length === 0) { toast.error("Select at least one waste type"); return; }
    if (!collectionAgencyId) { toast.error("Pick a collection agency"); return; }
    if (!disposalAgencyId) { toast.error("Pick a disposal agency"); return; }
    setBusy(true);
    try {
      const r = await api.post("/reg-certs", {
        customer_id: customerId,
        waste_types: wasteTypes,
        collection_agency_id: collectionAgencyId,
        disposal_agency_id: disposalAgencyId,
        template_id: templateId,
        registration_date: regDate,
        issue_date: issueDate,
        valid_until: validUntil,
        notes: notes,
      });
      onCreated(r.data);
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-start justify-center p-4 overflow-y-auto"
         onClick={onClose}>
      <div onClick={e => e.stopPropagation()}
            data-testid="reg-cert-wizard"
            className="bg-white rounded-md w-full max-w-4xl my-8 max-h-[95vh] overflow-y-auto">
        <div className="p-6 border-b border-[#E5E2D9] flex justify-between sticky top-0 bg-white z-10">
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Certificate wizard</div>
            <div className="font-heading text-lg mt-1">New Waste Disposal Registration Certificate</div>
          </div>
          <button onClick={onClose} className="p-1 hover:bg-[#F7F6F2] rounded"><X size={16}/></button>
        </div>

        <div className="p-6 space-y-7">
          {/* Step 1 — customer */}
          <Section step={1} title="Select customer" desc="Search by name, phone, ID or registration number.">
            <div className="relative">
              <MagnifyingGlass size={14} className="absolute left-3 top-3.5 text-[#8A8780]"/>
              <input value={q} onChange={e => setQ(e.target.value)}
                      placeholder="Type to search…"
                      data-testid="wiz-customer-search"
                      className="w-full h-11 pl-9 pr-3 border border-[#E5E2D9] rounded-md text-sm outline-none focus:border-[#2D5A27]"/>
            </div>
            <div className="max-h-56 overflow-y-auto mt-2 border border-[#E5E2D9] rounded-md" data-testid="wiz-customer-list">
              {filteredCustomers.length === 0 && (
                <div className="p-4 text-sm text-[#8A8780] text-center">No customers matched</div>
              )}
              {filteredCustomers.map(c => (
                <button key={c.id} type="button"
                        onClick={() => setCustomerId(c.id)}
                        data-testid={`wiz-customer-${c.id}`}
                        className={`w-full text-left flex items-center gap-3 px-3 py-2.5 border-b border-[#F0EEE7] hover:bg-[#F7F6F2] transition ${
                          customerId === c.id ? "bg-[#EFF3EE]" : ""
                        }`}>
                  <div className="flex-1 min-w-0">
                    <div className="text-sm font-medium">{c.name || "—"}</div>
                    <div className="text-[11px] text-[#8A8780]">
                      {c.phone} · {c.district || "—"}, {c.state || "—"}
                    </div>
                  </div>
                  {customerId === c.id && <CheckSquare size={16} weight="fill" color="#2D5A27"/>}
                </button>
              ))}
            </div>
          </Section>

          {/* Step 2 — waste types */}
          <Section step={2} title="Waste categories" desc="Pick one or more streams. All 32 CPCB categories supported.">
            <div className="grid grid-cols-2 md:grid-cols-3 gap-1.5" data-testid="wiz-waste-grid">
              {master.waste_types.map(w => {
                const on = wasteTypes.includes(w);
                return (
                  <button key={w} type="button" onClick={() => toggleWaste(w)}
                          data-testid={`wiz-waste-${w.replace(/\s+/g, "-").toLowerCase()}`}
                          className={`text-left px-3 py-2 rounded-md text-xs border transition ${
                            on
                              ? "border-[#2D5A27] bg-[#EFF3EE] text-[#1A3317] font-medium"
                              : "border-[#E5E2D9] bg-white text-[#5C5A55] hover:bg-[#F7F6F2]"
                          }`}>
                    <span className="inline-flex items-center gap-1.5">
                      {on ? <CheckSquare size={12} weight="fill"/> : <Square size={12}/>}
                      {w}
                    </span>
                  </button>
                );
              })}
            </div>
          </Section>

          {/* Step 3 — agencies */}
          <Section step={3} title="Collection & Disposal agencies"
                    desc={customer ? `Sorted by proximity to ${customer.district || "the customer's region"}.` : "Pick the collector and the CBWTF."}>
            <div className="grid md:grid-cols-2 gap-4">
              <AgencySelect label="Collection agency"
                             list={filteredAgencies(collectionAgencies)}
                             value={collectionAgencyId} onChange={setCollectionAgencyId}
                             testid="wiz-ca"/>
              <AgencySelect label="Disposal facility (CBWTF)"
                             list={filteredAgencies(disposalAgencies)}
                             value={disposalAgencyId} onChange={setDisposalAgencyId}
                             testid="wiz-da"/>
            </div>
            <div className="text-[11px] text-[#8A8780] mt-2">
              Missing an agency? Add it in <a href="/admin/agencies" target="_blank" rel="noreferrer" className="underline text-[#2D5A27]">Agency Directory</a>.
            </div>
          </Section>

          {/* Step 4 — template */}
          <Section step={4} title="Template" desc="Pick the visual template. Phase 2 will let you upload custom templates.">
            <div className="grid md:grid-cols-2 gap-2" data-testid="wiz-templates">
              {master.templates.map(t => (
                <button key={t.id} type="button" onClick={() => setTemplateId(t.id)}
                        data-testid={`wiz-tpl-${t.id}`}
                        className={`text-left p-4 rounded-md border transition ${
                          templateId === t.id ? "border-2 border-[#2D5A27] bg-[#EFF3EE]"
                                              : "border-[#E5E2D9] bg-white hover:bg-slate-50"
                        }`}>
                  <div className="text-[10px] uppercase tracking-[0.2em]" style={{ color: TEMPLATE_ACCENTS[t.id] }}>
                    {t.id.replace(/_/g, " ")}
                  </div>
                  <div className="font-heading text-sm mt-1">{t.title}</div>
                  <div className="text-[11px] text-[#8A8780] mt-1">{t.subtitle}</div>
                </button>
              ))}
            </div>
          </Section>

          {/* Step 5 — dates */}
          <Section step={5} title="Registration validity" desc="Valid Until auto-fills as Registration Date + 1 year.">
            <div className="grid md:grid-cols-3 gap-4">
              <Field label="Registration date" type="date" value={regDate}
                      onChange={onRegDate} testid="wiz-reg-date"/>
              <Field label="Issue date" type="date" value={issueDate}
                      onChange={setIssueDate} testid="wiz-issue-date"/>
              <Field label="Valid until" type="date" value={validUntil}
                      onChange={(v) => { setValidUntil(v); setValidEdited(true); }}
                      testid="wiz-valid-until"/>
            </div>
            <label className="block mt-4">
              <span className="block text-xs text-[#5C5A55] mb-1">Notes (optional, internal)</span>
              <textarea rows={2} value={notes}
                         onChange={e => setNotes(e.target.value)}
                         data-testid="wiz-notes"
                         className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md bg-white text-sm outline-none focus:border-[#2D5A27]"/>
            </label>
          </Section>

          <div className="rounded-md bg-[#EFF3EE] border border-[#D4E0D1] p-4 text-xs text-[#1A3317] flex items-start gap-2">
            <Certificate size={14} weight="fill" color="#2D5A27"/>
            <div>
              PDF is generated with an auto-numbered <b>RH-WRC-YYYY-XXXXXX</b> reference and a QR that verifies against
              <span className="font-mono"> /verify/registration-cert/&lt;cert_no&gt;</span>.
              You'll get a WhatsApp / Email / Download button on the next screen.
            </div>
          </div>
        </div>

        <div className="p-6 border-t border-[#E5E2D9] flex justify-end gap-2 sticky bottom-0 bg-white">
          <button type="button" onClick={onClose}
                  className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
          <button type="button" onClick={submit} disabled={busy}
                  data-testid="wiz-submit"
                  className="inline-flex items-center gap-2 h-10 px-5 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium disabled:opacity-50">
            {busy ? "Generating…" : "Generate certificate"}
            <ArrowRight size={13} weight="bold"/>
          </button>
        </div>
      </div>
    </div>
  );
}


function Section({ step, title, desc, children }) {
  return (
    <div>
      <div className="flex items-center gap-3 mb-3">
        <div className="w-7 h-7 rounded-full bg-[#EFF3EE] text-[#2D5A27] flex items-center justify-center text-xs font-semibold">
          {step}
        </div>
        <div>
          <div className="text-sm font-medium text-slate-900">{title}</div>
          <div className="text-[11px] text-[#8A8780]">{desc}</div>
        </div>
      </div>
      {children}
    </div>
  );
}

function AgencySelect({ label, list, value, onChange, testid }) {
  return (
    <label className="block">
      <span className="block text-xs text-[#5C5A55] mb-1">{label}</span>
      <select value={value} onChange={e => onChange(e.target.value)}
               data-testid={testid}
               className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm outline-none focus:border-[#2D5A27]">
        <option value="">— select —</option>
        {list.map(a => (
          <option key={a.id} value={a.id}>
            {a.name} — {a.district}, {a.state}
          </option>
        ))}
      </select>
    </label>
  );
}

function Field({ label, value, onChange, type = "text", testid }) {
  return (
    <label className="block">
      <span className="block text-xs text-[#5C5A55] mb-1">{label}</span>
      <input type={type} value={value} onChange={e => onChange(e.target.value)}
              data-testid={testid}
              className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white text-sm outline-none focus:border-[#2D5A27]"/>
    </label>
  );
}
