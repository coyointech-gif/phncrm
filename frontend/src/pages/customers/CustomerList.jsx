import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Link } from "react-router-dom";
import {
  Plus, MagnifyingGlass, MapPin, CheckCircle, XCircle, Clock, Users,
} from "@phosphor-icons/react";
import CustomerForm from "./CustomerForm";
import DuplicateReviewModal from "./DuplicateReviewModal";

const STATUS_STYLE = {
  active: "bg-[#D4E0D1] text-[#1A3317]",
  approved: "bg-[#D4E0D1] text-[#1A3317]",
  pending_verification: "bg-[#F9E4B7] text-[#7A5A11]",
  pending: "bg-[#F9E4B7] text-[#7A5A11]",
  rejected: "bg-[#F4C7B9] text-[#7A2E18]",
};
const STATUS_ICON = {
  active: CheckCircle, approved: CheckCircle,
  pending_verification: Clock, pending: Clock,
  rejected: XCircle,
};

export default function CustomerList({ filterStatus }) {
  const [items, setItems] = useState([]);
  const [q, setQ] = useState("");
  const [openForm, setOpenForm] = useState(false);
  const [dupReview, setDupReview] = useState(null);  // customer object being reviewed

  const load = async () => {
    const params = new URLSearchParams();
    if (filterStatus) params.set("status", filterStatus);
    if (q) params.set("q", q);
    try { const r = await api.get(`/customers?${params}`); setItems(r.data); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [filterStatus]);

  const verify = async (id, decision) => {
    try {
      await api.post(`/customers/${id}/verify`, { decision });
      toast.success(`Customer ${decision}`);
      load();
    } catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <AppShell
      title={filterStatus === "pending_verification" ? "Verification Queue" : "Customers"}
      subtitle="Customer Management"
      actions={
        !filterStatus && (
          <button data-testid="btn-new-customer" onClick={() => setOpenForm(true)}
                  className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
            <Plus size={14} weight="bold" /> Add customer
          </button>
        )
      }
    >
      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-3">
          <div className="relative flex-1 max-w-sm">
            <MagnifyingGlass size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]" />
            <input data-testid="cust-search" value={q} onChange={(e) => setQ(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter") load(); }}
                   placeholder="Search name or phone"
                   className="w-full h-10 pl-9 pr-3 border border-[#E5E2D9] rounded-md text-sm" />
          </div>
          <button onClick={load}
                  className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm">Search</button>
          <div className="flex-1" />
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">
            {items.length} results
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="customers-table">
            <thead>
              <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
                <th className="px-6 py-3">Name</th>
                <th className="px-6 py-3">Phone</th>
                <th className="px-6 py-3">GPS</th>
                <th className="px-6 py-3">Type</th>
                <th className="px-6 py-3">Status</th>
                <th className="px-6 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 && <tr><td colSpan={6} className="px-6 py-16 text-center text-[#8A8780]">
                <Users size={28} className="inline-block mb-3 opacity-50" /><br/>No customers yet.
              </td></tr>}
              {items.map((c, i) => {
                const Icon = STATUS_ICON[c.status] || Clock;
                return (
                  <tr key={c.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                    <td className="px-6 py-3 font-medium">
                      <Link to={`/customers/${c.id}`} data-testid={`cust-name-${c.id}`}
                            className="text-[#2D5A27] hover:underline">{c.name}</Link>
                      {c.customer_code && (
                        <div className="text-[10px] font-mono text-[#8A8780] tracking-wider mt-0.5" data-testid={`cust-code-${c.id}`}>
                          {c.customer_code}
                        </div>
                      )}
                    </td>
                    <td className="px-6 py-3 font-mono text-xs text-[#5C5A55]">{c.phone}</td>
                    <td className="px-6 py-3 font-mono text-xs text-[#5C5A55]">
                      <MapPin size={10} className="inline mr-1 text-[#2D5A27]" />
                      {c.latitude?.toFixed(4)}, {c.longitude?.toFixed(4)}
                    </td>
                    <td className="px-6 py-3 text-xs">{c.customer_type}</td>
                    <td className="px-6 py-3">
                      <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] uppercase tracking-[0.18em] ${STATUS_STYLE[c.status] || "bg-[#E5E2D9] text-[#5C5A55]"}`}>
                        <Icon size={10} weight="fill" /> {c.status}
                      </span>
                    </td>
                    <td className="px-6 py-3 text-right">
                      {(c.status === "pending_verification" || c.status === "pending") && (
                        <>
                          <button data-testid={`approve-${c.id}`} onClick={() => verify(c.id, "active")}
                                  className="text-[#2D5A27] text-xs inline-flex items-center gap-1 mr-3">
                            <CheckCircle size={12} />Approve
                          </button>
                          <button data-testid={`reject-${c.id}`} onClick={() => verify(c.id, "rejected")}
                                  className="text-[#C25D38] text-xs inline-flex items-center gap-1 mr-3">
                            <XCircle size={12} />Reject
                          </button>
                        </>
                      )}
                      {c.duplicate_flag?.soft && (
                        <button data-testid={`dup-flag-${c.id}`}
                                onClick={() => setDupReview(c)}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] uppercase tracking-[0.18em] bg-[#F9E4B7] text-[#7A5A11] hover:bg-[#F4CF82] mr-3 cursor-pointer"
                                title="Click to review potential duplicates">
                          DUP · review
                        </button>
                      )}
                      <Link to={`/customers/${c.id}`} className="text-[#5C5A55] text-xs underline">View</Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {openForm && <CustomerForm onClose={() => setOpenForm(false)} onSaved={load} />}
      {dupReview && (
        <DuplicateReviewModal
          customer={dupReview}
          onClose={() => setDupReview(null)}
          onResolved={load}
        />
      )}
    </AppShell>
  );
}
