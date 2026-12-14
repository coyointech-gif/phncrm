import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft } from "@phosphor-icons/react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { Btn, StatusBadge, label } from "../../components/mdb/MdbKit";

const SUGGEST = ["medicines", "equipment", "generics"];
const val = (v) => (Array.isArray(v) ? v.join(", ") : typeof v === "boolean" ? (v ? "Yes" : "No") : String(v ?? "—"));

export default function MdbApprovals() {
  const [changes, setChanges] = useState([]);
  const [subs, setSubs] = useState([]);
  const load = async () => {
    try {
      setChanges((await api.get("/mdb/changes")).data);
      const lists = await Promise.all(SUGGEST.map((c) => api.get(`/mdb/c/${c}`, { params: { status: "pending", size: 200 } }).then((r) => r.data.items.map((x) => ({ ...x, _cat: c })))));
      setSubs(lists.flat());
    } catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); }, []);
  const decide = async (id, approve) => {
    const note = approve ? "" : window.prompt("Reason for rejecting?") || "";
    if (!approve && !note) return;
    try { await api.post(`/mdb/changes/${id}/decide`, { approve, note }); toast.success(approve ? "Change approved and applied" : "Change rejected"); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  const setStatus = async (r, status) => {
    try { await api.post(`/mdb/c/${r._cat}/${r.id}/status`, { status, verify: status === "active" }); toast.success(status === "active" ? "Approved — now in the master" : "Declined"); load(); } catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <AppShell title="Approvals" subtitle="Master Database" actions={<Link to="/master-db"><Btn tone="ghost" data-testid="approvals-back"><ArrowLeft size={14} />Control Centre</Btn></Link>}>
      <div className="space-y-6" data-testid="mdb-approvals">
        <section>
          <h2 className="text-[15px] font-bold text-[#14213D] mb-2">Regulatory changes waiting for a second approval</h2>
          <div className="space-y-2">
            {changes.length === 0 && <div className="text-[13px] text-[#6B7280]">Nothing pending.</div>}
            {changes.map((c) => (
              <div key={c.id} className="bg-white border border-[#E5E7EB] rounded-xl p-3 flex flex-wrap gap-3 items-center" data-testid={`change-${c.id}`}>
                <div className="flex-1 min-w-[240px] text-[13px]">
                  <div className="font-semibold text-[#14213D]">{c.record_name} <span className="text-[#6B7280] font-normal">· {label(c.catalog)}</span></div>
                  {Object.keys(c.after).map((k) => <div key={k}>{label(k)}: <s className="text-[#B91C1C]">{val(c.before[k])}</s> → <b className="text-[#166534]">{val(c.after[k])}</b></div>)}
                  <div className="text-[11.5px] text-[#6B7280]">Requested by {c.requested_by} · {new Date(c.requested_at).toLocaleString("en-IN")}</div>
                </div>
                <Btn tone="green" onClick={() => decide(c.id, true)} data-testid={`change-approve-${c.id}`}>Approve</Btn>
                <Btn tone="danger" onClick={() => decide(c.id, false)} data-testid={`change-reject-${c.id}`}>Reject</Btn>
              </div>
            ))}
          </div>
        </section>
        <section>
          <h2 className="text-[15px] font-bold text-[#14213D] mb-2">New entries waiting for approval</h2>
          <div className="space-y-2">
            {subs.length === 0 && <div className="text-[13px] text-[#6B7280]">Nothing pending.</div>}
            {subs.map((r) => (
              <div key={r.id} className="bg-white border border-[#E5E7EB] rounded-xl p-3 flex flex-wrap gap-3 items-center" data-testid={`submission-${r.code}`}>
                <div className="flex-1 min-w-[240px] text-[13px]">
                  <div className="font-semibold text-[#14213D]">{r.name} {r.strength || ""} <StatusBadge s="pending" /> <span className="text-[#6B7280] font-normal">· {label(r._cat)}</span></div>
                  <div className="text-[#374151]">{[r.manufacturer, r.form && label(r.form), r.schedule && `Schedule ${r.schedule}`, r.brand].filter(Boolean).join(" · ")}</div>
                  <div className="text-[11.5px] text-[#6B7280]">{r.submitted_by_partner ? "Submitted by a partner" : `Source: ${label(r.source)}`} · {r.created_by}</div>
                </div>
                <Link to={`/master-db/c/${r._cat}`}><Btn tone="ghost" data-testid={`submission-open-${r.code}`}>Review in catalog</Btn></Link>
                <Btn tone="green" onClick={() => setStatus(r, "active")} data-testid={`submission-approve-${r.code}`}>Approve</Btn>
                <Btn tone="danger" onClick={() => setStatus(r, "inactive")} data-testid={`submission-decline-${r.code}`}>Decline</Btn>
              </div>
            ))}
          </div>
        </section>
      </div>
    </AppShell>
  );
}
