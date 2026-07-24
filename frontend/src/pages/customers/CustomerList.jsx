import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Link } from "react-router-dom";
import {
  Plus, MagnifyingGlass, MapPin, CheckCircle, XCircle, Clock, Users,
  UploadSimple, Download, File, Warning, Trash, ArrowsClockwise,
} from "@phosphor-icons/react";
import CustomerForm from "./CustomerForm";
import DuplicateReviewModal from "./DuplicateReviewModal";
import { useAuth } from "../../lib/auth";

const API_BASE = `${process.env.REACT_APP_BACKEND_URL}/api`;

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
  const [csvOpen, setCsvOpen] = useState(false);
  const [selected, setSelected] = useState(new Set());
  const [deleteOpen, setDeleteOpen] = useState(false);  // { mode: 'selected' | 'all' }
  const { user } = useAuth();
  const isSuper = user?.role === "superadmin";
  // Iter 102 — sort + type filter state (server-side)
  const [sortBy, setSortBy] = useState("updated_at");        // updated_at | created_at | name
  const [typeFilter, setTypeFilter] = useState("");          // "" | residential | commercial | ...
  const [loading, setLoading] = useState(false);
  const [loadMs, setLoadMs] = useState(null);

  const load = async () => {
    const params = new URLSearchParams();
    if (filterStatus) params.set("status", filterStatus);
    if (q) params.set("q", q);
    if (sortBy) params.set("sort_by", sortBy);
    if (typeFilter) params.set("customer_type", typeFilter);
    setLoading(true);
    const t0 = performance.now();
    try {
      const r = await api.get(`/customers?${params}`);
      setItems(r.data);
      setLoadMs(Math.round(performance.now() - t0));
    } catch (e) { toast.error(formatApiError(e)); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ },
    [filterStatus, sortBy, typeFilter]);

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
          <div className="flex gap-2">
            {isSuper && (
              <>
                <button data-testid="btn-delete-selected"
                        disabled={selected.size === 0}
                        onClick={() => setDeleteOpen({ mode: "selected" })}
                        className="inline-flex items-center gap-2 h-10 px-3 border border-[#C25D38] text-[#C25D38] rounded-md text-xs hover:bg-[#F9EDE7] disabled:opacity-40 disabled:cursor-not-allowed">
                  <Trash size={12} weight="bold"/>Delete Selected ({selected.size})
                </button>
                <button data-testid="btn-delete-all"
                        onClick={() => setDeleteOpen({ mode: "all" })}
                        className="inline-flex items-center gap-2 h-10 px-3 border border-[#C25D38] bg-[#C25D38] text-white rounded-md text-xs hover:bg-[#A74A29]">
                  <Trash size={12} weight="bold"/>Delete All
                </button>
              </>
            )}
            <button data-testid="btn-import-customers" onClick={() => setCsvOpen(true)}
                    className="inline-flex items-center gap-2 h-10 px-3 border border-[#E5E2D9] rounded-md text-xs hover:bg-[#F7F6F2]">
              <UploadSimple size={12} weight="bold"/>CSV Import
            </button>
            <button data-testid="btn-backfill-zones"
                    onClick={async () => {
                      if (!window.confirm("Sweep all customers and auto-assign Health Zone from ward → zone master mapping?")) return;
                      try {
                        const r = await api.post("/customers/backfill-zones");
                        const d = r.data;
                        let msg = `Fixed ${d.fixed}, cleared ${d.cleared}, no-ward ${d.no_ward}.`;
                        if (d.unmapped_wards_count > 0) {
                          msg += ` ${d.unmapped_wards_count} wards still need mapping (top: ${(d.unmapped_wards_top || []).slice(0,3).map(w => `${w.ward_name} ×${w.customer_count}`).join(", ")}).`;
                        }
                        toast.success(msg, { duration: 8000 });
                        load();
                      } catch (e) { toast.error(formatApiError(e)); }
                    }}
                    className="inline-flex items-center gap-2 h-10 px-3 border border-[#E5E2D9] rounded-md text-xs hover:bg-[#F7F6F2]">
              <ArrowsClockwise size={12} weight="bold"/>Auto-fix zones
            </button>
            <button data-testid="btn-new-customer" onClick={() => setOpenForm(true)}
                    className="inline-flex items-center gap-2 h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
              <Plus size={14} weight="bold" /> Add customer
            </button>
          </div>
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
          {/* Iter 102 — sort + type filter */}
          <select value={sortBy} onChange={(e) => setSortBy(e.target.value)}
                  data-testid="cust-sort"
                  className="h-10 px-2 border border-[#E5E2D9] rounded-md text-sm bg-white">
            <option value="updated_at">Sort · Latest edited</option>
            <option value="created_at">Sort · Latest added</option>
            <option value="name">Sort · Name (A–Z)</option>
          </select>
          <select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}
                  data-testid="cust-type-filter"
                  className="h-10 px-2 border border-[#E5E2D9] rounded-md text-sm bg-white">
            <option value="">All types</option>
            <option value="residential">Residential</option>
            <option value="commercial">Commercial</option>
            <option value="institution">Institution</option>
            <option value="hospital">Hospital</option>
            <option value="hospitality">Hospitality</option>
            <option value="government">Government</option>
          </select>
          <div className="flex-1" />
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]"
               data-testid="cust-list-meta">
            {loading ? "Loading…" : `${items.length} results`}
            {loadMs != null && !loading && (
              <span className="ml-2 text-[10px] normal-case tracking-normal text-[#8A8780]">
                ({loadMs}ms)
              </span>
            )}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="customers-table">
            <thead>
              <tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
                {isSuper && (
                  <th className="pl-6 pr-2 py-3 w-10">
                    <input type="checkbox" data-testid="cust-select-all"
                           checked={items.length > 0 && items.every(c => selected.has(c.id))}
                           onChange={e => setSelected(e.target.checked ? new Set(items.map(c => c.id)) : new Set())}/>
                  </th>
                )}
                <th className="px-6 py-3">Name</th>
                <th className="px-6 py-3">Phone</th>
                <th className="px-6 py-3">GPS</th>
                <th className="px-6 py-3">Type</th>
                <th className="px-6 py-3">Cert / Compliance</th>
                <th className="px-6 py-3">Status</th>
                <th className="px-6 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 && <tr><td colSpan={isSuper ? 8 : 7} className="px-6 py-16 text-center text-[#8A8780]">
                <Users size={28} className="inline-block mb-3 opacity-50" /><br/>No customers yet.
              </td></tr>}
              {items.map((c, i) => {
                const Icon = STATUS_ICON[c.status] || Clock;
                return (
                  <tr key={c.id} className={i % 2 === 0 ? "bg-white" : "bg-[#FAFAF7]"}>
                    {isSuper && (
                      <td className="pl-6 pr-2 py-3">
                        <input type="checkbox" data-testid={`cust-select-${c.id}`}
                               checked={selected.has(c.id)}
                               onChange={e => {
                                 const s = new Set(selected);
                                 e.target.checked ? s.add(c.id) : s.delete(c.id);
                                 setSelected(s);
                               }}/>
                      </td>
                    )}
                    <td className="px-6 py-3 font-medium">
                      <Link to={`/customers/${c.id}`} data-testid={`cust-name-${c.id}`}
                            className="text-[#2D5A27] hover:underline">{c.name}</Link>
                      {c.customer_code && (
                        <div className="text-[10px] font-mono text-[#8A8780] tracking-wider mt-0.5" data-testid={`cust-code-${c.id}`}>
                          {c.customer_code}
                        </div>
                      )}
                      {/* Iter 77 — waste-type + pickup-schedule chips.
                          Ops can eyeball van planning from the list.  */}
                      {((c.primary_waste_names || []).length > 0
                         || c.auto_schedule_frequency !== "on_demand") && (
                        <div className="mt-1 flex flex-wrap gap-1" data-testid={`cust-chips-${c.id}`}>
                          {(c.primary_waste_names || []).slice(0, 2).map((n) => (
                            <span key={n}
                                  className="text-[9px] px-1.5 py-0.5 rounded-full bg-[#F9F0D6] border border-[#F5C518]/50 text-[#7A5A11] font-semibold">
                              {n}
                            </span>
                          ))}
                          {(c.primary_waste_names || []).length > 2 && (
                            <span className="text-[9px] text-[#8A8780]">+{c.primary_waste_names.length - 2}</span>
                          )}
                          {c.auto_schedule_frequency && c.auto_schedule_frequency !== "on_demand" && (
                            <span className="text-[9px] px-1.5 py-0.5 rounded-full bg-[#DDE9F6] border border-[#BBDEFB] text-[#0D47A1] font-semibold"
                                  data-testid={`cust-schedule-${c.id}`}>
                              {({
                                weekly: "Weekly pickup",
                                alt_weekly: "Alt-week pickup",
                                monthly: "Monthly pickup",
                              })[c.auto_schedule_frequency] || c.auto_schedule_frequency}
                            </span>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="px-6 py-3 font-mono text-xs text-[#5C5A55]">{c.phone}</td>
                    <td className="px-6 py-3 font-mono text-xs text-[#5C5A55]">
                      <MapPin size={10} className="inline mr-1 text-[#2D5A27]" />
                      {c.latitude?.toFixed(4)}, {c.longitude?.toFixed(4)}
                    </td>
                    <td className="px-6 py-3 text-xs">{c.customer_type}</td>
                    <td className="px-6 py-3 text-xs">
                      {(() => {
                        const missing = !(c.haritha_mithram_id || "").trim()
                          || !c.property_ownership
                          || c.registration_cert_required === undefined
                          || c.registration_cert_required === null;
                        if (missing) {
                          return (
                            <span data-testid={`cust-cert-${c.id}`}
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] uppercase tracking-[0.18em] bg-[#F4C7B9] text-[#7A2E18]"
                                  title="Existing customer — please open & fill Haritha Mithram ID, property ownership, and registration certificate status">
                              Need to fill
                            </span>
                          );
                        }
                        if (c.registration_cert_required === true) {
                          return (
                            <span data-testid={`cust-cert-${c.id}`}
                                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] uppercase tracking-[0.18em] bg-[#D4E0D1] text-[#1A3317]">
                              Cert required
                            </span>
                          );
                        }
                        return <span className="text-[10px] text-[#8A8780]">—</span>;
                      })()}
                    </td>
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
      {csvOpen && <CsvImportModal onClose={() => setCsvOpen(false)} onDone={load} />}
      {deleteOpen && (
        <BulkDeleteModal
          mode={deleteOpen.mode}
          count={deleteOpen.mode === "all" ? items.length : selected.size}
          onClose={() => setDeleteOpen(false)}
          onConfirm={async () => {
            const body = { confirm: "DELETE" };
            if (deleteOpen.mode === "all") body.all = true;
            else body.ids = Array.from(selected);
            const r = await api.post("/customers/bulk-delete", body);
            toast.success(`${r.data.deleted} customer(s) deleted`);
            setSelected(new Set()); setDeleteOpen(false); load();
          }}
        />
      )}
    </AppShell>
  );
}

const BulkDeleteModal = ({ mode, count, onClose, onConfirm }) => {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const ok = typed === "DELETE";
  const go = async () => {
    if (!ok) return;
    setBusy(true);
    try { await onConfirm(); } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-md max-w-md w-full p-6" onClick={e => e.stopPropagation()} data-testid="bulk-delete-modal">
        <div className="w-12 h-12 rounded-full bg-[#F9EDE7] flex items-center justify-center mb-4">
          <Warning size={22} weight="fill" color="#C25D38"/>
        </div>
        <div className="font-heading text-lg mb-2">
          {mode === "all" ? "Delete ALL customers?" : `Delete ${count} selected customer(s)?`}
        </div>
        <div className="text-sm text-[#5C5A55] mb-4">
          This action is <b>permanent</b> and cannot be undone.
          {mode === "all" && " Every customer in this tenant will be wiped."}
          <br/>Type <code className="font-mono bg-[#F5F2EC] px-1.5 py-0.5 rounded text-[#C25D38]">DELETE</code> to confirm.
        </div>
        <input value={typed} onChange={e => setTyped(e.target.value)} autoFocus
               data-testid="bulk-delete-confirm"
               placeholder="Type DELETE"
               className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm mb-4 font-mono"/>
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
          <button onClick={go} disabled={!ok || busy} data-testid="bulk-delete-submit"
                  className="h-10 px-4 bg-[#C25D38] hover:bg-[#A74A29] disabled:opacity-40 text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
            <Trash size={14}/>{busy ? "Deleting…" : "Delete"}
          </button>
        </div>
      </div>
    </div>
  );
};

const CsvImportModal = ({ onClose, onDone }) => {
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);

  const download = async () => {
    const token = localStorage.getItem("rescigo_token");
    const r = await fetch(`${API_BASE}/customers/template`,
      { headers: { Authorization: `Bearer ${token}` } });
    if (!r.ok) { toast.error("Template download failed"); return; }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = "customers_template.csv"; a.click();
    URL.revokeObjectURL(url);
  };

  const upload = async () => {
    if (!file) { toast.error("Pick a CSV file"); return; }
    setBusy(true); setResult(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const r = await api.post("/customers/import", fd,
        { headers: { "Content-Type": "multipart/form-data" } });
      setResult(r.data);
      toast.success(`${r.data.created} imported · ${r.data.skipped} skipped · ${r.data.errors?.length || 0} errors`);
      onDone?.();
    } catch (e) { toast.error(formatApiError(e)); }
    setBusy(false);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white rounded-md max-w-lg w-full p-6" onClick={e => e.stopPropagation()} data-testid="csv-import-modal">
        <div className="font-heading text-lg mb-1">Import Customers from CSV</div>
        <div className="text-xs text-[#5C5A55] mb-4">
          Mandatory columns: <code className="font-mono">name</code>,{" "}
          <code className="font-mono">phone</code>.{" "}
          <code className="font-mono">lsgd_name</code>, <code className="font-mono">ward</code>{" "}
          and everything else are optional — leave them blank if you&apos;re
          uploading a name/phone-only list and the office team will fill
          the rest during verification. Imported rows land in the verification queue.
        </div>

        <button onClick={download} data-testid="csv-download-template"
                className="w-full h-10 mb-3 border border-[#2D5A27] text-[#2D5A27] hover:bg-[#EFF3EE] rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
          <Download size={14}/>Download sample template
        </button>

        <label className="block">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">CSV file</div>
          <div className="border-2 border-dashed border-[#E5E2D9] rounded-md p-5 text-center hover:border-[#2D5A27] transition-colors cursor-pointer">
            <input type="file" accept=".csv,text/csv" data-testid="csv-file-input"
                   onChange={e => setFile(e.target.files?.[0] || null)}
                   className="hidden" id="csv-file"/>
            <label htmlFor="csv-file" className="cursor-pointer block">
              <File size={24} className="mx-auto mb-2 text-[#8A8780]"/>
              <div className="text-sm text-[#2D2B26]">{file ? file.name : "Click to pick a .csv file"}</div>
              {file && <div className="text-[11px] text-[#8A8780] mt-1">{(file.size / 1024).toFixed(1)} KB</div>}
            </label>
          </div>
        </label>

        {result && (
          <div className="mt-4 p-3 bg-[#F5F2EC] border border-[#E5E2D9] rounded-md text-xs space-y-1" data-testid="csv-result">
            <div className="flex gap-4">
              <span><CheckCircle size={11} className="inline mr-1 text-[#2D5A27]"/><b>{result.created}</b> created</span>
              <span><Clock size={11} className="inline mr-1 text-[#7A5A11]"/><b>{result.skipped}</b> duplicate/skipped</span>
              <span><Warning size={11} className="inline mr-1 text-[#C25D38]"/><b>{result.errors?.length || 0}</b> errors</span>
            </div>
            {result.errors?.length > 0 && (
              <ul className="mt-2 max-h-32 overflow-y-auto text-[#7A2E18] text-[11px] space-y-0.5">
                {result.errors.slice(0, 20).map((er, i) => (
                  <li key={i}>Row {er.row}: {er.error}</li>
                ))}
                {result.errors.length > 20 && <li>… and {result.errors.length - 20} more</li>}
              </ul>
            )}
          </div>
        )}

        <div className="flex justify-end gap-2 mt-5">
          <button onClick={onClose} className="h-10 px-4 border border-[#E5E2D9] rounded-md text-sm">Close</button>
          <button onClick={upload} disabled={!file || busy} data-testid="csv-upload-submit"
                  className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
            <UploadSimple size={14}/>{busy ? "Uploading…" : "Upload & Import"}
          </button>
        </div>
      </div>
    </div>
  );
};
