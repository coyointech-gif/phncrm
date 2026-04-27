import React, { useEffect, useMemo, useState } from "react";
import { custApi, formatErr } from "../../lib/customerApi";
import { toast } from "sonner";
import {
  Plus, PaperPlaneTilt, CheckCircle, XCircle, Clock, CurrencyInr,
  House, Truck, Package as PackageI, Recycle, ArrowRight, ArrowLeft,
  WarningCircle, Calendar,
} from "@phosphor-icons/react";

const STATE_STYLE = {
  NEW: "bg-[#F9E4B7] text-[#7A5A11]",
  QUOTED: "bg-[#D4E0D1] text-[#1A3317]",
  APPROVED: "bg-[#C8E6C9] text-[#1B5E20]",
  REJECTED: "bg-[#F4C7B9] text-[#7A2E18]",
  SCHEDULED: "bg-[#BBDEFB] text-[#0D47A1]",
  IN_PROGRESS: "bg-[#F9E4B7] text-[#7A5A11]",
  COMPLETED: "bg-[#2D5A27] text-white",
  CANCELLED: "bg-[#E5E2D9] text-[#5C5A55]",
};
const PRIORITY_STYLE = {
  NORMAL: "bg-[#D4E0D1] text-[#2D5A27]",
  HIGH: "bg-[#F9E4B7] text-[#7A5A11]",
  URGENT: "bg-[#F4C7B9] text-[#7A2E18]",
  LOW: "bg-[#F7F6F2] text-[#8A8780] border border-[#E5E2D9]",
};

export default function MeRequests() {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);

  const load = async () => {
    try { setItems((await custApi.get("/me/service-requests")).data); }
    catch (e) { toast.error(formatErr(e)); }
  };
  useEffect(() => { load(); }, []);

  return (
    <div className="space-y-4" data-testid="me-requests">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Service Requests</div>
          <div className="font-heading text-2xl">My requests</div>
        </div>
        <button onClick={() => setOpen(true)} data-testid="mr-new"
                className="h-10 px-3 inline-flex items-center gap-2 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium">
          <Plus size={14}/>New Request
        </button>
      </div>

      {items.length === 0 ? (
        <div className="bg-white border border-[#E5E2D9] rounded-md p-10 text-center text-sm text-[#8A8780]">
          <PaperPlaneTilt size={28} className="inline-block mb-2 opacity-40"/><br/>
          No service requests yet. Create your first one above.
        </div>
      ) : (
        <div className="space-y-2">
          {items.map(r => (
            <div key={r.id} className="bg-white border border-[#E5E2D9] rounded-md p-4 flex items-start gap-3" data-testid={`mr-row-${r.id}`}>
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono text-[11px] text-[#2D5A27]">{r.request_no}</span>
                  <span className={`text-[9px] px-2 py-0.5 rounded uppercase tracking-wider ${STATE_STYLE[r.status] || "bg-[#E5E2D9]"}`}>{r.status}</span>
                  <span className={`text-[9px] px-2 py-0.5 rounded uppercase tracking-wider ${PRIORITY_STYLE[r.priority] || "bg-[#E5E2D9]"}`}>{r.priority}</span>
                  {r.requires_admin_confirmation && <span className="text-[9px] px-2 py-0.5 rounded uppercase tracking-wider bg-[#F4C7B9] text-[#7A2E18]"><WarningCircle size={9} className="inline mr-1"/>Awaiting admin confirmation</span>}
                </div>
                <div className="text-sm mt-1 truncate">{r.package_name || "—"}</div>
                <div className="text-[11px] text-[#8A8780]">
                  {r.preferred_date ? <>📅 {r.preferred_date}{r.preferred_slot ? ` · ${r.preferred_slot}` : ""}</> : "Date pending admin"}
                  {r.scheduled_date && r.scheduled_date !== r.preferred_date && <> · scheduled <strong>{r.scheduled_date}</strong></>}
                </div>
                {r.quote_amount && <div className="text-xs text-[#2D5A27] mt-0.5"><CurrencyInr size={11} className="inline"/>{r.quote_amount}</div>}
              </div>
            </div>
          ))}
        </div>
      )}

      {open && <CreateRequestWizard onClose={() => setOpen(false)} onCreated={() => { setOpen(false); load(); }}/>}
    </div>
  );
}

// =================================================================
// CREATE REQUEST WIZARD — 4 steps
// 1. Service Type (Home / Drop)
// 2. Priority (Normal / High / Urgent)
// 3. Waste Category → Package
// 4. Date (Normal only) + Address + Notes
// =================================================================
function CreateRequestWizard({ onClose, onCreated }) {
  const [step, setStep] = useState(1);
  const [busy, setBusy] = useState(false);
  const [me, setMe] = useState(null);
  const [charges, setCharges] = useState({});
  const [categories, setCategories] = useState([]);
  const [dateOptions, setDateOptions] = useState([]);
  const [packages, setPackages] = useState([]);
  const [pkgLoading, setPkgLoading] = useState(false);

  const [f, setF] = useState({
    service_category_type: "home_service",
    priority: "NORMAL",
    waste_category: null,
    package_id: "",
    preferred_date: "",
    address: "",
    description: "",
  });

  useEffect(() => {
    (async () => {
      try {
        const [meR, ch, cats, dates] = await Promise.all([
          custApi.get("/me"),
          custApi.get("/me/extra-charges"),
          custApi.get("/me/waste-categories"),
          custApi.get("/me/next-collection-dates"),
        ]);
        setMe(meR.data);
        setF(s => ({ ...s, address: meR.data?.address || "" }));
        setCharges(ch.data || {});
        setCategories(cats.data || []);
        setDateOptions(dates.data?.dates || []);
        if ((dates.data?.dates || []).length === 0) {
          // Pre-emptive nudge for users without zone schedule
          // (They can still pick HIGH/URGENT to bypass the date.)
        }
      } catch (e) { toast.error(formatErr(e)); }
    })();
  }, []);

  // Load packages whenever waste_category changes
  useEffect(() => {
    if (!f.waste_category) { setPackages([]); return; }
    setPkgLoading(true);
    custApi.get(`/me/packages?waste_category=${encodeURIComponent(f.waste_category)}`)
      .then(r => setPackages(r.data || []))
      .catch(e => toast.error(formatErr(e)))
      .finally(() => setPkgLoading(false));
  }, [f.waste_category]);

  const isUrgent = f.priority === "HIGH" || f.priority === "URGENT";
  const auto_charge = charges[f.priority];

  const submit = async () => {
    if (!f.package_id) { toast.error("Pick a package"); return; }
    if (!f.address.trim()) { toast.error("Address is required"); return; }
    if (!isUrgent && !f.preferred_date) { toast.error("Pick a service date"); return; }
    setBusy(true);
    try {
      await custApi.post("/me/service-requests", {
        ...f,
        service_category: f.waste_category || "general",
        // For HIGH/URGENT — preferred_date is null
        preferred_date: isUrgent ? null : f.preferred_date,
      });
      toast.success(isUrgent
        ? "Request submitted — admin will confirm date"
        : "Request created");
      onCreated?.();
    } catch (e) { toast.error(formatErr(e)); }
    setBusy(false);
  };

  const canNext = (
    (step === 1 && !!f.service_category_type) ||
    (step === 2 && !!f.priority) ||
    (step === 3 && !!f.package_id) ||
    (step === 4)
  );

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-end sm:items-center justify-center sm:p-4" onClick={onClose}>
      <div className="bg-white sm:rounded-md w-full sm:max-w-md max-h-[95vh] overflow-y-auto" onClick={e => e.stopPropagation()} data-testid="mr-wizard">
        <div className="sticky top-0 bg-white p-5 border-b border-[#E5E2D9] flex items-center gap-2">
          {step > 1 && <button onClick={() => setStep(s => s - 1)} data-testid="mr-back" className="p-1.5 hover:bg-[#F7F6F2] rounded"><ArrowLeft size={14}/></button>}
          <div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55]">Step {step} / 4</div>
            <div className="font-heading text-lg">
              {step === 1 ? "Service type" : step === 2 ? "Priority" : step === 3 ? "Pick a package" : "Confirm details"}
            </div>
          </div>
          <button onClick={onClose} className="ml-auto text-[#8A8780] hover:text-[#1A1A1A]"><XCircle size={20}/></button>
        </div>

        <div className="p-5 space-y-4">
          {/* ---------- Step 1 — Service Type ---------- */}
          {step === 1 && (
            <div className="space-y-2" data-testid="mr-step-type">
              {[
                { v: "home_service", l: "Home / On-Premises Service", d: "Our team comes to your address", I: House },
                { v: "drop", l: "Drop Service", d: "Drop your waste at our nearest center", I: Truck },
              ].map(opt => (
                <button key={opt.v} onClick={() => setF(s => ({ ...s, service_category_type: opt.v }))}
                        data-testid={`mr-type-${opt.v}`}
                        className={`w-full text-left p-4 rounded-md border transition flex items-center gap-3 ${f.service_category_type === opt.v ? "border-[#2D5A27] bg-[#EFF3EE]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                  <opt.I size={22} weight={f.service_category_type === opt.v ? "fill" : "regular"} className={f.service_category_type === opt.v ? "text-[#2D5A27]" : "text-[#5C5A55]"}/>
                  <div className="flex-1">
                    <div className="text-sm font-medium">{opt.l}</div>
                    <div className="text-[11px] text-[#5C5A55]">{opt.d}</div>
                  </div>
                </button>
              ))}
            </div>
          )}

          {/* ---------- Step 2 — Priority ---------- */}
          {step === 2 && (
            <div className="space-y-2" data-testid="mr-step-priority">
              {[
                { v: "NORMAL", l: "Normal", d: "Routine pickup on next available date", k: "NORMAL" },
                { v: "HIGH", l: "High", d: "Same/next day · admin will confirm", k: "HIGH" },
                { v: "URGENT", l: "Urgent", d: "Instant attention · admin will confirm", k: "URGENT" },
              ].map(opt => {
                const charge = charges[opt.k];
                return (
                  <button key={opt.v} onClick={() => setF(s => ({ ...s, priority: opt.v }))}
                          data-testid={`mr-prio-${opt.v}`}
                          className={`w-full text-left p-4 rounded-md border transition ${f.priority === opt.v ? "border-[#2D5A27] bg-[#EFF3EE]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                    <div className="flex items-center gap-2">
                      <span className={`text-[9px] px-2 py-0.5 rounded uppercase tracking-wider ${PRIORITY_STYLE[opt.v]}`}>{opt.l}</span>
                      {charge && <span className="ml-auto text-[11px] font-mono text-[#7A2E18]">+₹{Number(charge.amount).toFixed(0)}</span>}
                    </div>
                    <div className="text-[11px] text-[#5C5A55] mt-1">{opt.d}</div>
                    {charge?.description && <div className="text-[10px] text-[#8A8780] mt-0.5">{charge.description}</div>}
                  </button>
                );
              })}
              {(f.priority === "HIGH" || f.priority === "URGENT") && (
                <div className="mt-2 p-3 bg-[#F9E4B7] border border-[#E5DAB7] rounded-md text-[11px] text-[#7A5A11] flex gap-2 items-start">
                  <WarningCircle size={14} weight="fill" className="shrink-0 mt-0.5"/>
                  <span>Date will be set by our admin team after they review the request. You'll be notified once confirmed.</span>
                </div>
              )}
            </div>
          )}

          {/* ---------- Step 3 — Waste Category → Package ---------- */}
          {step === 3 && (
            <div className="space-y-3" data-testid="mr-step-package">
              <div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Waste category</div>
                <div className="flex flex-wrap gap-2">
                  {categories.map(c => (
                    <button key={c.category}
                            onClick={() => setF(s => ({ ...s, waste_category: c.category, package_id: "" }))}
                            data-testid={`mr-cat-${c.category}`}
                            className={`px-3 py-1.5 rounded-md text-xs border transition inline-flex items-center gap-1.5 ${f.waste_category === c.category ? "bg-[#2D5A27] text-white border-[#2D5A27]" : "bg-white text-[#5C5A55] border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                      <Recycle size={11}/>{c.category}<span className="opacity-60">· {c.types.length}</span>
                    </button>
                  ))}
                </div>
              </div>
              {f.waste_category && (
                <div>
                  <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Available packages</div>
                  {pkgLoading ? <div className="text-xs text-[#8A8780]">Loading…</div>
                    : packages.length === 0 ? (
                      <div className="p-4 text-center text-xs text-[#8A8780] bg-[#F7F6F2] rounded-md">
                        No packages currently include {f.waste_category}.<br/>
                        Try another category — or contact admin.
                      </div>
                    ) : (
                      <div className="space-y-2">
                        {packages.map(p => (
                          <button key={p.id} onClick={() => setF(s => ({ ...s, package_id: p.id }))}
                                  data-testid={`mr-pkg-${p.id}`}
                                  className={`w-full text-left p-3 border rounded-md transition ${f.package_id === p.id ? "border-[#2D5A27] bg-[#EFF3EE]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                            <div className="flex items-center gap-2">
                              <PackageI size={14} className="text-[#2D5A27]" weight={f.package_id === p.id ? "fill" : "regular"}/>
                              <span className="text-sm font-medium flex-1 truncate">{p.name}</span>
                              <span className="font-mono text-sm text-[#1A1A1A]">₹{Number(p.price).toFixed(0)}</span>
                            </div>
                            {p.description && <div className="text-[11px] text-[#8A8780] mt-1">{p.description}</div>}
                            {(p.items || []).length > 0 && (
                              <div className="text-[10px] text-[#5C5A55] mt-1.5">
                                Includes: {(p.items || []).slice(0, 3).map(i => i.name || i.category || i.kind).join(" · ")}
                                {(p.items || []).length > 3 && ` +${p.items.length - 3} more`}
                              </div>
                            )}
                          </button>
                        ))}
                      </div>
                    )
                  }
                </div>
              )}
            </div>
          )}

          {/* ---------- Step 4 — Confirm ---------- */}
          {step === 4 && (
            <div className="space-y-3" data-testid="mr-step-confirm">
              {!isUrgent ? (
                <div>
                  <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Service date</div>
                  {dateOptions.length === 0 ? (
                    <div className="p-3 bg-[#F4C7B9] text-[#7A2E18] text-xs rounded-md">
                      Your zone has no schedule mapped. Please contact admin or try HIGH/URGENT priority.
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 gap-2">
                      {dateOptions.map(d => (
                        <button key={d} onClick={() => setF(s => ({ ...s, preferred_date: d }))}
                                data-testid={`mr-date-${d}`}
                                className={`p-2.5 border rounded-md text-sm flex items-center gap-2 ${f.preferred_date === d ? "border-[#2D5A27] bg-[#EFF3EE] text-[#2D5A27]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
                          <Calendar size={12}/>{new Date(d).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <div className="p-3 bg-[#F9E4B7] border border-[#E5DAB7] rounded-md text-[11px] text-[#7A5A11] flex gap-2">
                  <Clock size={14} weight="fill"/>
                  <span>Admin will confirm the date for {f.priority} priority requests.</span>
                </div>
              )}
              <div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Address</div>
                <textarea value={f.address} onChange={e => setF(s => ({ ...s, address: e.target.value }))}
                          rows={2} data-testid="mr-address"
                          className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] mb-2">Notes (optional)</div>
                <textarea value={f.description} onChange={e => setF(s => ({ ...s, description: e.target.value }))}
                          rows={2} data-testid="mr-notes" placeholder="Any special instructions…"
                          className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
              </div>

              {/* Summary */}
              <div className="bg-[#F7F6F2] rounded-md p-3 text-xs space-y-1" data-testid="mr-summary">
                <div className="flex justify-between"><span className="text-[#5C5A55]">Service</span><span>{f.service_category_type === "drop" ? "Drop service" : "Home service"}</span></div>
                <div className="flex justify-between"><span className="text-[#5C5A55]">Priority</span><span className={`${PRIORITY_STYLE[f.priority]} px-1.5 rounded text-[9px] uppercase tracking-wider py-0.5`}>{f.priority}</span></div>
                <div className="flex justify-between"><span className="text-[#5C5A55]">Category</span><span>{f.waste_category || "—"}</span></div>
                <div className="flex justify-between"><span className="text-[#5C5A55]">Package</span><span className="truncate max-w-[60%]">{packages.find(p => p.id === f.package_id)?.name || "—"}</span></div>
                {auto_charge && <div className="flex justify-between text-[#7A2E18]"><span>+ {auto_charge.type} surcharge</span><span>₹{Number(auto_charge.amount).toFixed(0)}</span></div>}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="sticky bottom-0 bg-white p-4 border-t border-[#E5E2D9] flex justify-between gap-3">
          <div className="text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] self-center">Step {step} / 4</div>
          {step < 4 ? (
            <button onClick={() => setStep(s => s + 1)} disabled={!canNext} data-testid="mr-next"
                    className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-40 text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
              Continue<ArrowRight size={14}/>
            </button>
          ) : (
            <button onClick={submit} disabled={busy} data-testid="mr-submit"
                    className="h-10 px-4 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-40 text-white rounded-md text-sm font-medium inline-flex items-center gap-2">
              <CheckCircle size={14} weight="bold"/>{busy ? "Submitting…" : "Create Request"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
