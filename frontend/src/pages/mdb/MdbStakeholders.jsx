import React, { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, MagnifyingGlass } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { Btn, StatusBadge, Countdown, inputCls, label } from "../../components/mdb/MdbKit";

const CATS = ["medical_professional", "healthcare_establishment", "diagnostic_service", "medicine_business", "equipment_business", "home_healthcare", "other_service"];
const STAT = ["incomplete", "under_review", "verified", "rejected", "more_info", "expired"];

const Row = ({ s }) => (
  <Link to={`/master-db/stakeholders/${s.id}`} className="flex flex-wrap items-center gap-3 px-3 py-2.5 border-t border-[#F1F5F9] hover:bg-[#FEF2F2] text-[13px]" data-testid={`stakeholder-row-${s.id}`}>
    <div className="flex-1 min-w-[200px]"><div className="font-semibold text-[#14213D]">{s.legal_name || "—"}</div><div className="text-[11.5px] text-[#6B7280]">{label(s.stakeholder_category)} · {s.mobile || s.email || "no contact"} · {s.partner_id ? "Portal partner" : `Registry only (${label(s.source)})`}</div></div>
    <StatusBadge s={s.compliance_status || "incomplete"} />
  </Link>
);

export default function MdbStakeholders() {
  const queueMode = useLocation().pathname.endsWith("/compliance");
  const [rows, setRows] = useState([]);
  const [queue, setQueue] = useState(null);
  const [f, setF] = useState({ q: "", status: "", category: "" });
  useEffect(() => {
    if (queueMode) { api.get("/mdb/compliance/queue").then((r) => setQueue(r.data)).catch((e) => toast.error(formatApiError(e))); return; }
    const t = setTimeout(() => api.get("/mdb/stakeholders", { params: { q: f.q || undefined, status: f.status || undefined, category: f.category || undefined } }).then((r) => setRows(r.data)), 250);
    return () => clearTimeout(t);
  }, [f, queueMode]);
  return (
    <AppShell title={queueMode ? "Verification queue" : "Stakeholder registry"} subtitle="Master Database · Compliance"
      actions={<div className="flex gap-2">
        <Link to="/master-db"><Btn tone="ghost" data-testid="stakeholders-back"><ArrowLeft size={14} />Control Centre</Btn></Link>
        <Link to={queueMode ? "/master-db/stakeholders" : "/master-db/compliance"}><Btn tone="navy" data-testid="stakeholders-switch">{queueMode ? "All stakeholders" : "Verification queue"}</Btn></Link>
      </div>}>
      {queueMode ? (!queue ? <div className="text-sm">Loading…</div> : (
        <div className="grid lg:grid-cols-3 gap-4" data-testid="compliance-queue">
          <section className="bg-white border border-[#E5E7EB] rounded-xl overflow-hidden lg:col-span-1">
            <h3 className="px-3 py-2.5 font-bold text-[#14213D] text-[14px]">Submitted for review ({queue.stakeholders.length})</h3>
            {queue.stakeholders.map((s) => <Row key={s.id} s={s} />)}
            {!queue.stakeholders.length && <div className="px-3 pb-3 text-[13px] text-[#6B7280]">Nothing waiting.</div>}
          </section>
          <section className="bg-white border border-[#E5E7EB] rounded-xl overflow-hidden">
            <h3 className="px-3 py-2.5 font-bold text-[#14213D] text-[14px]">Documents to check ({queue.documents.length})</h3>
            {queue.documents.map((d) => (
              <Link key={d.id} to={`/master-db/stakeholders/${d.stakeholder_id}`} className="flex items-center gap-2 px-3 py-2 border-t border-[#F1F5F9] hover:bg-[#FEF2F2] text-[13px]" data-testid={`queue-doc-${d.id}`}>
                <span className="flex-1">{d.doc_type_name}{d.file_missing && <span className="text-[#C2410C] text-[11px]"> · file missing</span>}</span><Countdown date={d.expiry_date} />
              </Link>
            ))}
            {!queue.documents.length && <div className="px-3 pb-3 text-[13px] text-[#6B7280]">Nothing waiting.</div>}
          </section>
          <section className="bg-white border border-[#E5E7EB] rounded-xl overflow-hidden">
            <h3 className="px-3 py-2.5 font-bold text-[#14213D] text-[14px]">Expiring within 60 days ({queue.expiring.length})</h3>
            {queue.expiring.map((d) => (
              <Link key={d.id} to={`/master-db/stakeholders/${d.stakeholder_id}`} className="flex items-center gap-2 px-3 py-2 border-t border-[#F1F5F9] hover:bg-[#FEF2F2] text-[13px]" data-testid={`queue-exp-${d.id}`}>
                <span className="flex-1">{d.doc_type_name}</span><StatusBadge s={d.status} /><Countdown date={d.expiry_date} />
              </Link>
            ))}
          </section>
        </div>
      )) : (
        <div data-testid="stakeholder-registry">
          <div className="flex flex-wrap gap-2 mb-3">
            <div className="relative flex-1 min-w-[220px] max-w-md"><MagnifyingGlass size={14} className="absolute left-2.5 top-2.5 text-[#9CA3AF]" />
              <input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="Search name, mobile, email" className={`${inputCls} pl-8`} data-testid="stakeholder-search" /></div>
            <select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} className={`${inputCls} w-56`} data-testid="stakeholder-category-filter"><option value="">All categories</option>{CATS.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select>
            <select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} className={`${inputCls} w-44`} data-testid="stakeholder-status-filter"><option value="">All statuses</option>{STAT.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select>
          </div>
          <div className="bg-white border border-[#E5E7EB] rounded-xl overflow-hidden">
            <div className="px-3 py-2 text-[12px] text-[#6B7280]" data-testid="stakeholder-count">{rows.length} stakeholder(s)</div>
            {rows.map((s) => <Row key={s.id} s={s} />)}
          </div>
        </div>
      )}
    </AppShell>
  );
}
