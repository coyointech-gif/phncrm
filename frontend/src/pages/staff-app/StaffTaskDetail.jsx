import React, { useEffect, useState, useCallback, useMemo } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  QrCode, Package, Scales, Play, CheckCircle, MapPin, Phone, User,
  Keyboard, Plus, Warning, WhatsappLogo, ArrowRight, Lock, X,
  Truck, House, Receipt, Tag, Lightning, Clock, ListChecks, Camera,
} from "@phosphor-icons/react";
import { staffApi, getGps, formatStaffErr } from "../../lib/staffApi";

const PRIORITY_STYLE = {
  NORMAL: "bg-[#D4E0D1] text-[#1A3317]",
  HIGH: "bg-[#F9E4B7] text-[#7A5A11]",
  URGENT: "bg-[#F4C7B9] text-[#7A2E18]",
  EMERGENCY: "bg-[#F4C7B9] text-[#7A2E18]",
};

export default function StaffTaskDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [lookups, setLookups] = useState(null);

  // Wizard state
  const [bagType, setBagType] = useState("qr"); // qr | non_qr
  const [primary, setPrimary] = useState(null); // {package_id, waste_category, waste_lines:[]}
  const [crossSells, setCrossSells] = useState([]); // additional package blocks
  const [extras, setExtras] = useState([]); // selected extra_charge_ids
  const [notes, setNotes] = useState("");
  const [scanOpen, setScanOpen] = useState(false);
  const [scanCtx, setScanCtx] = useState({ blockIdx: 0, lineIdx: 0 });
  const [scanCode, setScanCode] = useState("");
  const [scanWeight, setScanWeight] = useState("");
  const [scanWasteTypeId, setScanWasteTypeId] = useState("");
  const [scanManual, setScanManual] = useState(false);
  const [csModalOpen, setCsModalOpen] = useState(false);
  const [csCategory, setCsCategory] = useState("");
  const [csPackage, setCsPackage] = useState("");
  const [previewOpen, setPreviewOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      const [r, l] = await Promise.all([
        staffApi.get(`/staff-app/tasks/${id}`),
        staffApi.get("/staff-app/lookups"),
      ]);
      setData(r.data);
      setLookups(l.data);
      // Initialize primary block from the task's SR package (functional setState
      // so we don't need `primary` in deps and avoid re-fetch loops).
      const sr = r.data.task || {};
      setPrimary((prev) => prev ?? {
        package_id: sr.sr_package_id || "",
        waste_category: sr.sr_waste_category || "",
        waste_lines: [],
      });
      setExtras((prev) => (prev && prev.length ? prev : (sr.sr_extra_charge_ids || [])));
    } catch (e) {
      setErr(e?.response?.data?.detail || "Unable to load");
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const pkgById = useMemo(() => {
    const m = {};
    (lookups?.packages || []).forEach((p) => (m[p.id] = p));
    return m;
  }, [lookups]);
  const pkg = primary && pkgById[primary.package_id];

  // Live preview total (very simple: package price + lines × rate + extras)
  const previewTotal = useMemo(() => {
    if (!pkg) return 0;
    let t = parseFloat(pkg.price || 0);
    const allowMap = {};
    (pkg.items || []).forEach((it) => {
      if (it.kind === "waste" && it.category) {
        allowMap[it.category] = {
          allowed: parseFloat(it.allowed_quantity || 0),
          excess: parseFloat(it.excess_rate || 0),
        };
      }
    });
    const collectedByCat = {};
    (primary?.waste_lines || []).forEach((l) => {
      if (l.waste_category && allowMap[l.waste_category]) {
        collectedByCat[l.waste_category] =
          (collectedByCat[l.waste_category] || 0) + parseFloat(l.quantity_kg || 0);
      } else {
        // Out-of-package — bill at customer rate
        const rate = (lookups?.waste_categories || [])
          .flatMap((g) => g.types)
          .find((tt) => tt.id === l.waste_type_id)?.rate_per_kg || 0;
        t += rate * parseFloat(l.quantity_kg || 0);
      }
    });
    Object.entries(collectedByCat).forEach(([cat, kg]) => {
      const a = allowMap[cat];
      if (kg > a.allowed && a.excess > 0) {
        t += (kg - a.allowed) * a.excess;
      }
    });
    crossSells.forEach((blk) => {
      const cspkg = pkgById[blk.package_id];
      if (cspkg) t += parseFloat(cspkg.price || 0);
    });
    extras.forEach((eid) => {
      const ec = (lookups?.extra_charges || []).find((x) => x.id === eid);
      if (ec) t += parseFloat(ec.amount || 0);
    });
    return t;
  }, [pkg, primary, crossSells, extras, lookups, pkgById]);

  if (err) return <div className="text-sm text-[#C25D38]" data-testid="task-error">{err}</div>;
  if (!data) return <div className="text-sm text-[#8A8780]">Loading…</div>;

  const { task, customer } = data;
  const isPending = task.status === "pending";
  const isInProgress = task.status === "in_progress";
  const isDone = task.status === "completed" || task.status === "missed";

  // ---------- Actions ----------
  const startTask = async () => {
    setBusy(true);
    try {
      await staffApi.post(`/staff-app/tasks/${id}/start`);
      toast.success("Job started · GPS captured");
      load();
    } catch (e) {
      toast.error(formatStaffErr(e));
    }
    setBusy(false);
  };

  const sendWa = async () => {
    try {
      const r = await staffApi.post(`/staff-app/tasks/${id}/notify-whatsapp`);
      window.open(r.data.url, "_blank", "noopener");
      toast.success("Opening WhatsApp…");
    } catch (e) {
      toast.error(formatStaffErr(e));
    }
  };

  const openScan = (blockIdx, lineIdx = -1) => {
    setScanCtx({ blockIdx, lineIdx });
    setScanCode("");
    setScanWeight("");
    setScanWasteTypeId("");
    setScanManual(bagType === "non_qr");
    setScanOpen(true);
  };

  const block = (blockIdx) => (blockIdx === 0 ? primary : crossSells[blockIdx - 1]);
  const setBlock = (blockIdx, next) => {
    if (blockIdx === 0) setPrimary(next);
    else setCrossSells((cs) => cs.map((b, i) => (i === blockIdx - 1 ? next : b)));
  };

  const addLine = async () => {
    const qty = parseFloat(scanWeight);
    if (isNaN(qty) || qty <= 0) {
      toast.error("Enter weight in kg");
      return;
    }
    let waste_type_id = scanWasteTypeId;
    let waste_category = "";
    let waste_name = "";
    let qr_code = "";
    if (bagType === "qr" || (bagType === "mixed" && scanCode.trim())) {
      const code = scanCode.trim().toUpperCase();
      if (!code) {
        toast.error("Scan or type the QR code");
        return;
      }
      try {
        const r = await staffApi.get(`/staff-app/qr/${encodeURIComponent(code)}`, {
          params: { task_id: id },
        });
        qr_code = r.data.qr_code;
        if (r.data.waste_type_id) waste_type_id = r.data.waste_type_id;
        waste_category = r.data.waste_category || "";
        waste_name = r.data.waste_name || "";
      } catch (e) {
        toast.error(formatStaffErr(e));
        return;
      }
    }
    if (!waste_type_id) {
      toast.error("Select a waste type for this bag");
      return;
    }
    // Resolve waste name from lookups if missing
    if (!waste_name && lookups) {
      for (const grp of lookups.waste_categories) {
        const m = grp.types.find((tt) => tt.id === waste_type_id);
        if (m) {
          waste_name = m.name;
          waste_category = grp.category;
          break;
        }
      }
    }
    const newLine = {
      _key: (typeof crypto !== "undefined" && crypto.randomUUID)
        ? crypto.randomUUID() : `l_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
      waste_type_id,
      waste_name,
      waste_category,
      quantity_kg: qty,
      qr_code,
      manual: scanManual || !qr_code,
    };
    const cur = block(scanCtx.blockIdx);
    const next = {
      ...cur,
      waste_lines: [...(cur.waste_lines || []), newLine],
    };
    setBlock(scanCtx.blockIdx, next);
    setScanOpen(false);
    toast.success(qr_code ? `Bag ${qr_code} recorded` : "Manual entry recorded");
  };

  const removeLine = (blockIdx, lineIdx) => {
    const cur = block(blockIdx);
    const next = {
      ...cur,
      waste_lines: cur.waste_lines.filter((_, i) => i !== lineIdx),
    };
    setBlock(blockIdx, next);
  };

  const addCrossSell = () => {
    if (!csCategory || !csPackage) {
      toast.error("Pick category + package");
      return;
    }
    setCrossSells((cs) => [
      ...cs,
      {
        _key: (typeof crypto !== "undefined" && crypto.randomUUID)
          ? crypto.randomUUID() : `cs_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
        package_id: csPackage, waste_category: csCategory, waste_lines: [],
      },
    ]);
    setCsModalOpen(false);
    setCsCategory("");
    setCsPackage("");
  };

  const removeCrossSell = (idx) => {
    setCrossSells((cs) => cs.filter((_, i) => i !== idx));
  };

  // ---------- Render ----------
  const generateInvoice = async () => {
    if (!primary?.package_id) {
      toast.error("Pick the primary package first");
      return;
    }
    if (!(primary.waste_lines || []).length) {
      if (!window.confirm("No waste recorded yet. Generate invoice anyway?")) return;
    }
    setBusy(true);
    try {
      const gps = await getGps().catch(() => null);
      const r = await staffApi.post(`/staff-app/tasks/${id}/draft-invoice`, {
        bag_type: bagType,
        primary,
        cross_sells: crossSells,
        extra_charge_ids: extras,
        notes,
        latitude: gps?.latitude ?? null,
        longitude: gps?.longitude ?? null,
      });
      toast.success(`Draft ${r.data.invoice_no} pushed to admin · ₹${Number(r.data.total).toFixed(2)}`);
      nav("/staff-app/tasks");
    } catch (e) {
      toast.error(formatStaffErr(e));
    }
    setBusy(false);
  };

  // ---------- Render ----------
  return (
    <div className="space-y-5 pb-20" data-testid="staff-task-detail">
      {/* Header */}
      <div className="bg-white border border-[#E5E2D9] rounded-lg p-5">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-mono text-[10px] text-[#8A8780]">#{task.sequence ?? "—"}</span>
          {task.sr_priority && (
            <span className={`px-2 py-0.5 text-[9px] uppercase tracking-[0.2em] rounded font-semibold ${PRIORITY_STYLE[task.sr_priority] || "bg-[#E5E2D9]"}`}>
              <Lightning size={9} className="inline mr-0.5" weight="fill" />{task.sr_priority}
            </span>
          )}
          {task.sr_service_category_type === "drop" ? (
            <span className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55] inline-flex items-center gap-1">
              <Truck size={11} />Drop
            </span>
          ) : (
            <span className="text-[10px] uppercase tracking-[0.18em] text-[#5C5A55] inline-flex items-center gap-1">
              <House size={11} />Home
            </span>
          )}
          {isInProgress && (
            <span className="ml-auto text-[10px] uppercase tracking-[0.2em] text-[#2D5A27] font-semibold inline-flex items-center gap-1">
              <Clock size={10} />In progress
            </span>
          )}
          {isDone && (
            <span className="ml-auto text-[10px] uppercase tracking-[0.2em] text-[#5C5A55] font-semibold inline-flex items-center gap-1">
              <CheckCircle size={10} weight="fill" />{task.status}
            </span>
          )}
        </div>

        <div className="mt-3 flex items-start gap-3">
          <div className="w-11 h-11 rounded-full bg-[#F7F6F2] border border-[#E5E2D9] flex items-center justify-center shrink-0">
            <User size={18} color="#2D5A27" weight="duotone" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="font-heading text-xl leading-tight" data-testid="task-customer-name">
              {customer?.name}
            </div>
            {customer?.phone && (
              <a href={`tel:${customer.phone}`} className="mt-1 inline-flex items-center gap-1.5 text-sm text-[#2D5A27] font-mono">
                <Phone size={12} weight="fill" />{customer.phone}
              </a>
            )}
          </div>
        </div>
        {customer?.address && (
          <div className="mt-3 flex items-start gap-2 text-sm text-[#5C5A55]">
            <MapPin size={14} className="mt-0.5 shrink-0 text-[#8A8780]" />
            <div>
              {customer.landmark && <span className="text-[#1A1A1A]">{customer.landmark} · </span>}
              {customer.address}
            </div>
          </div>
        )}

        {task.sr_package_name && (
          <div className="mt-3 grid grid-cols-2 gap-2">
            <div className="text-[11px]">
              <div className="uppercase tracking-[0.18em] text-[#8A8780] mb-0.5">Requested package</div>
              <div className="font-medium text-[#1A1A1A] inline-flex items-center gap-1"><Package size={11} />{task.sr_package_name}</div>
            </div>
            {task.sr_waste_category && (
              <div className="text-[11px]">
                <div className="uppercase tracking-[0.18em] text-[#8A8780] mb-0.5">Waste category</div>
                <div className="font-medium text-[#1A1A1A] inline-flex items-center gap-1"><Tag size={11} />{task.sr_waste_category}</div>
              </div>
            )}
          </div>
        )}

        {/* Action bar — Maps + WhatsApp */}
        <div className="mt-4 grid grid-cols-2 gap-2">
          {customer?.latitude && customer?.longitude ? (
            <a
              href={`https://www.google.com/maps/dir/?api=1&destination=${customer.latitude},${customer.longitude}`}
              target="_blank" rel="noreferrer"
              data-testid="task-directions"
              className="h-10 inline-flex items-center justify-center gap-1.5 border border-[#E5E2D9] rounded-md text-xs text-[#2D5A27] font-medium hover:bg-[#F7F6F2]"
            >
              <MapPin size={13} weight="fill" />Navigate
            </a>
          ) : (
            <div className="h-10 inline-flex items-center justify-center border border-[#E5E2D9] rounded-md text-xs text-[#8A8780]">
              No GPS
            </div>
          )}
          <button
            onClick={sendWa}
            disabled={!customer?.phone}
            data-testid="task-whatsapp"
            className="h-10 inline-flex items-center justify-center gap-1.5 bg-[#25D366] hover:bg-[#1ea854] disabled:opacity-40 text-white rounded-md text-xs font-medium"
          >
            <WhatsappLogo size={14} weight="fill" />WhatsApp customer
          </button>
        </div>
      </div>

      {/* PENDING → Start Job */}
      {isPending && (
        <button
          onClick={startTask}
          disabled={busy}
          data-testid="btn-start-task"
          className="w-full h-14 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-base font-medium inline-flex items-center justify-center gap-2 shadow-sm"
        >
          <Play size={18} weight="fill" />{busy ? "Starting…" : "Start job (GPS + time)"}
        </button>
      )}

      {/* IN PROGRESS → Wizard */}
      {isInProgress && primary && (
        <>
          {/* Step: Bag type */}
          <Section
            num={1}
            title="Bag type"
            desc="Pick how you're collecting today"
          >
            <div className="grid grid-cols-2 gap-2">
              <ChoiceCard
                active={bagType === "qr"}
                onClick={() => setBagType("qr")}
                icon={QrCode}
                label="QR Bag"
                desc="Scan or type code"
                testid="bag-type-qr"
              />
              <ChoiceCard
                active={bagType === "non_qr"}
                onClick={() => setBagType("non_qr")}
                icon={Keyboard}
                label="Non-QR Bag"
                desc="Manual category"
                testid="bag-type-non-qr"
              />
            </div>
          </Section>

          {/* Step: Primary package — waste lines */}
          <Section
            num={2}
            title="Package details"
            desc={pkg ? pkg.name : "Loading…"}
          >
            {pkg && (
              <PackageBlock
                pkg={pkg}
                block={primary}
                blockIdx={0}
                onAdd={() => openScan(0)}
                onRemove={(li) => removeLine(0, li)}
                bagType={bagType}
              />
            )}
            {!pkg && (
              <div className="bg-[#F9E4B7]/40 border border-[#F9E4B7] rounded-lg p-3 text-xs text-[#7A5A11]">
                No package selected on this request. Pick one below to enable billing.
                <select
                  value={primary.package_id}
                  onChange={(e) => setPrimary({ ...primary, package_id: e.target.value })}
                  className="mt-2 w-full h-10 px-3 border border-[#E5E2D9] rounded-md text-sm bg-white"
                  data-testid="primary-pkg-select"
                >
                  <option value="">— Select package —</option>
                  {(lookups?.packages || []).map((p) => (
                    <option key={p.id} value={p.id}>{p.name} · ₹{p.price}</option>
                  ))}
                </select>
              </div>
            )}
          </Section>

          {/* Cross-sell blocks */}
          {crossSells.map((blk, idx) => {
            const cspkg = pkgById[blk.package_id];
            if (!cspkg) return null;
            return (
              <Section
                key={blk._key || `${blk.package_id}-${blk.waste_category}-${idx}`}
                num={`2.${idx + 1}`}
                title={`Add-on: ${blk.waste_category || cspkg.name}`}
                desc={cspkg.name}
                onRemove={() => removeCrossSell(idx)}
              >
                <PackageBlock
                  pkg={cspkg}
                  block={blk}
                  blockIdx={idx + 1}
                  onAdd={() => openScan(idx + 1)}
                  onRemove={(li) => removeLine(idx + 1, li)}
                  bagType={bagType}
                />
              </Section>
            );
          })}

          <button
            onClick={() => setCsModalOpen(true)}
            data-testid="btn-add-crosssell"
            className="w-full h-11 border border-dashed border-[#2D5A27] text-[#2D5A27] rounded-md text-sm font-medium inline-flex items-center justify-center gap-2 hover:bg-[#EFF3EE]"
          >
            <Plus size={14} weight="bold" />Add more waste category
          </button>

          {/* Extra charges */}
          <Section num={3} title="Extra charges" desc="Optional add-ons">
            <div className="space-y-1.5">
              {(lookups?.extra_charges || []).length === 0 && (
                <div className="text-xs text-[#8A8780]">No extras configured.</div>
              )}
              {(lookups?.extra_charges || []).map((ec) => {
                const checked = extras.includes(ec.id);
                return (
                  <label
                    key={ec.id}
                    data-testid={`extra-${ec.id}`}
                    className={`flex items-center gap-2 px-3 py-2.5 rounded-md cursor-pointer border ${checked ? "bg-[#EFF3EE] border-[#2D5A27]" : "bg-white border-[#E5E2D9]"}`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => {
                        if (e.target.checked) setExtras([...extras, ec.id]);
                        else setExtras(extras.filter((x) => x !== ec.id));
                      }}
                      className="accent-[#2D5A27]"
                    />
                    <span className="text-sm flex-1">{ec.label || ec.type}</span>
                    <span className="font-mono text-sm">₹{ec.amount}</span>
                  </label>
                );
              })}
            </div>
          </Section>

          {/* Notes */}
          <Section num={4} title="Notes" desc="Optional remarks for admin">
            <textarea
              data-testid="task-notes"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="e.g., gate locked, came back later, customer requested call…"
              rows={2}
              className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm bg-white"
            />
          </Section>

          {/* Sticky bottom — Preview + Generate */}
          <div className="fixed bottom-16 left-0 right-0 z-30 bg-white border-t border-[#E5E2D9] px-4 py-3 shadow-lg" style={{ paddingBottom: "max(0.75rem, env(safe-area-inset-bottom))" }}>
            <div className="max-w-lg mx-auto flex items-center gap-3">
              <div className="flex-1">
                <div className="text-[9px] uppercase tracking-[0.2em] text-[#8A8780]">Estimated total</div>
                <div className="font-heading text-xl text-[#1A1A1A]" data-testid="preview-total">
                  ₹{previewTotal.toFixed(2)}
                </div>
              </div>
              <button
                onClick={() => setPreviewOpen(true)}
                data-testid="btn-preview"
                className="h-11 px-3 border border-[#E5E2D9] rounded-md text-xs font-medium inline-flex items-center gap-1.5 hover:bg-[#F7F6F2]"
              >
                <Receipt size={13} />Preview
              </button>
              <button
                onClick={generateInvoice}
                disabled={busy}
                data-testid="btn-generate-invoice"
                className="h-11 px-4 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-semibold inline-flex items-center gap-1.5"
              >
                <CheckCircle size={14} weight="bold" />{busy ? "Pushing…" : "Generate"}
                <ArrowRight size={12} weight="bold" />
              </button>
            </div>
          </div>
        </>
      )}

      {/* DONE */}
      {isDone && (
        <div className="bg-[#D4E0D1]/40 border border-[#D4E0D1] rounded-lg p-5 text-center">
          <CheckCircle size={28} className="inline-block mb-2" color="#2D5A27" weight="fill" />
          <div className="font-heading text-lg text-[#1A3317]">Task complete</div>
          {task.draft_invoice_no && (
            <div className="text-xs text-[#5C5A55] mt-1 font-mono">
              Draft invoice {task.draft_invoice_no} sent to admin
            </div>
          )}
          <button
            onClick={() => nav("/staff-app/tasks")}
            className="mt-4 h-10 px-4 bg-[#2D5A27] text-white rounded-md text-sm font-medium inline-flex items-center gap-1.5"
          >
            <ListChecks size={13} />Back to my route
          </button>
        </div>
      )}

      {/* Scan / Manual entry modal */}
      {scanOpen && (
        <ScanModal
          bagType={bagType}
          lookups={lookups}
          code={scanCode}
          setCode={setScanCode}
          weight={scanWeight}
          setWeight={setScanWeight}
          wasteTypeId={scanWasteTypeId}
          setWasteTypeId={setScanWasteTypeId}
          manual={scanManual}
          setManual={setScanManual}
          onClose={() => setScanOpen(false)}
          onSave={addLine}
        />
      )}

      {/* Cross-sell modal */}
      {csModalOpen && (
        <CrossSellModal
          lookups={lookups}
          category={csCategory}
          setCategory={setCsCategory}
          pkgId={csPackage}
          setPkgId={setCsPackage}
          onClose={() => setCsModalOpen(false)}
          onAdd={addCrossSell}
        />
      )}

      {/* Preview modal */}
      {previewOpen && pkg && (
        <PreviewModal
          pkg={pkg}
          primary={primary}
          crossSells={crossSells}
          extras={extras}
          lookups={lookups}
          pkgById={pkgById}
          total={previewTotal}
          onClose={() => setPreviewOpen(false)}
        />
      )}
    </div>
  );
}

// =============== Components ===============
const Section = ({ num, title, desc, children, onRemove }) => (
  <section className="bg-white border border-[#E5E2D9] rounded-lg p-4">
    <div className="flex items-center gap-2 mb-3">
      <span className="w-6 h-6 rounded-full bg-[#D4E0D1] text-[#2D5A27] inline-flex items-center justify-center text-[11px] font-mono font-bold">
        {num}
      </span>
      <div className="flex-1">
        <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">{title}</div>
        {desc && <div className="text-xs text-[#8A8780]">{desc}</div>}
      </div>
      {onRemove && (
        <button onClick={onRemove} className="p-1 text-[#C25D38] hover:bg-[#F7F6F2] rounded">
          <X size={14} weight="bold" />
        </button>
      )}
    </div>
    {children}
  </section>
);

const ChoiceCard = ({ active, onClick, icon: Icon, label, desc, testid }) => (
  <button
    onClick={onClick}
    data-testid={testid}
    className={`p-3 rounded-md border-2 text-left transition ${active ? "border-[#2D5A27] bg-[#EFF3EE]" : "border-[#E5E2D9] bg-white hover:border-[#2D5A27]"}`}
  >
    <Icon size={20} color={active ? "#2D5A27" : "#5C5A55"} weight={active ? "fill" : "duotone"} />
    <div className="font-heading text-sm mt-1.5 leading-tight">{label}</div>
    <div className="text-[10px] text-[#8A8780] mt-0.5">{desc}</div>
  </button>
);

const PackageBlock = ({ pkg, block, blockIdx, onAdd, onRemove, bagType }) => {
  const wasteItems = (pkg.items || []).filter((it) => it.kind === "waste");
  // group lines by category
  const linesByCat = {};
  (block.waste_lines || []).forEach((l, i) => {
    const k = l.waste_category || "Other";
    linesByCat[k] = linesByCat[k] || [];
    linesByCat[k].push({ ...l, _idx: i });
  });
  const totalKg = (block.waste_lines || []).reduce(
    (s, l) => s + parseFloat(l.quantity_kg || 0), 0,
  );
  return (
    <div data-testid={`pkg-block-${blockIdx}`}>
      {/* Allowance preview rows */}
      <div className="space-y-1.5 mb-3">
        {wasteItems.map((it, i) => {
          const cat = it.category || "Other";
          const collected = (linesByCat[cat] || []).reduce(
            (s, l) => s + parseFloat(l.quantity_kg || 0), 0,
          );
          const allow = parseFloat(it.allowed_quantity || 0);
          const over = collected > allow;
          return (
            <div key={i} className="text-[11px] flex items-center gap-2 px-2.5 py-1.5 rounded bg-[#F7F6F2]">
              <Tag size={10} className="text-[#5C5A55]" />
              <span className="text-[#1A1A1A]">{cat}</span>
              <span className="ml-auto font-mono">
                <span className={over ? "text-[#C25D38] font-bold" : "text-[#2D5A27]"}>
                  {collected.toFixed(2)}
                </span>
                <span className="text-[#8A8780]"> / {allow}kg</span>
                {it.excess_rate ? <span className="text-[#8A8780] ml-1">· ₹{it.excess_rate}/kg over</span> : null}
              </span>
            </div>
          );
        })}
        {wasteItems.length === 0 && (
          <div className="text-[11px] text-[#8A8780]">Package has no waste allowances configured.</div>
        )}
      </div>

      {/* Recorded lines */}
      {(block.waste_lines || []).length > 0 && (
        <div className="space-y-1.5 mb-3">
          {(block.waste_lines || []).map((l, li) => (
            <div key={l._key || l.qr_code || `${l.waste_type_id}-${li}`} className="bg-white border border-[#E5E2D9] rounded p-2 flex items-center gap-2">
              <Package size={12} className="text-[#2D5A27]" weight="fill" />
              <div className="flex-1 min-w-0">
                <div className="text-[12px] truncate">
                  {l.waste_name || "?"}
                  {l.waste_category && (
                    <span className="text-[10px] text-[#8A8780]"> · {l.waste_category}</span>
                  )}
                </div>
                <div className="text-[10px] text-[#8A8780] font-mono">
                  {l.qr_code ? l.qr_code : "Manual"} · {l.quantity_kg} kg
                  {l.manual && (
                    <span className="ml-1 text-[#7A5A11] bg-[#F9E4B7] px-1 rounded">MANUAL</span>
                  )}
                </div>
              </div>
              <button
                onClick={() => onRemove(li)}
                className="p-1 text-[#C25D38] hover:bg-[#F7F6F2] rounded"
              >
                <X size={11} weight="bold" />
              </button>
            </div>
          ))}
          <div className="text-[10px] text-right font-mono text-[#5C5A55]">
            Total: {totalKg.toFixed(2)} kg · {(block.waste_lines || []).length} entries
          </div>
        </div>
      )}

      <button
        onClick={onAdd}
        data-testid={`pkg-add-line-${blockIdx}`}
        className="w-full h-11 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2"
      >
        {bagType === "qr" ? <QrCode size={14} weight="fill" /> : <Keyboard size={14} />}
        {bagType === "qr" ? "Scan / Add QR bag" : "Add waste entry"}
      </button>
    </div>
  );
};

const ScanModal = ({
  bagType, lookups, code, setCode, weight, setWeight,
  wasteTypeId, setWasteTypeId, manual, setManual, onClose, onSave,
}) => {
  const allTypes = (lookups?.waste_categories || []).flatMap((g) =>
    g.types.map((t) => ({ ...t, category: g.category })),
  );
  return (
    <div className="fixed inset-0 z-40 bg-black/60 flex items-end sm:items-center justify-center" onClick={onClose}>
      <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-4">
          <div>
            <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Add bag</div>
            <div className="font-heading text-lg">
              {bagType === "qr" ? "Scan QR / Manual" : "Manual waste entry"}
            </div>
          </div>
          <button onClick={onClose} className="p-1.5 hover:bg-[#F7F6F2] rounded">
            <X size={18} weight="bold" />
          </button>
        </div>

        {bagType === "qr" && (
          <div className="bg-[#F7F6F2] border border-dashed border-[#E5E2D9] rounded-lg p-5 text-center mb-4" data-testid="scan-area">
            <Camera size={32} color="#2D5A27" weight="duotone" className="inline-block mb-1" />
            <div className="text-xs text-[#8A8780]">
              Camera scan coming soon · type the code below
            </div>
          </div>
        )}

        {bagType === "non_qr" && (
          <div className="bg-[#F9E4B7]/40 border border-[#F9E4B7] rounded-lg p-3 mb-4 flex items-start gap-2 text-xs text-[#7A5A11]">
            <Warning size={14} className="mt-0.5 shrink-0" />
            <div>Non-QR / damaged bags will be flagged in fraud dashboard.</div>
          </div>
        )}

        <div className="space-y-3">
          {bagType === "qr" && (
            <div>
              <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">QR code</label>
              <input
                data-testid="scan-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="e.g. RB000001"
                autoFocus
                className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono uppercase"
              />
            </div>
          )}
          {bagType === "non_qr" && (
            <div>
              <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">Waste type</label>
              <select
                data-testid="scan-waste-type"
                value={wasteTypeId}
                onChange={(e) => setWasteTypeId(e.target.value)}
                className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md text-sm bg-white"
              >
                <option value="">— Select —</option>
                {(lookups?.waste_categories || []).map((g) => (
                  <optgroup key={g.category} label={g.category}>
                    {g.types.map((tt) => (
                      <option key={tt.id} value={tt.id}>{tt.name}</option>
                    ))}
                  </optgroup>
                ))}
              </select>
              <div className="text-[10px] text-[#8A8780] mt-1">
                {allTypes.length} types available
              </div>
            </div>
          )}
          <div>
            <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">Weight (kg)</label>
            <div className="relative">
              <Scales size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]" />
              <input
                data-testid="scan-weight"
                type="number"
                step="0.01"
                min="0"
                value={weight}
                onChange={(e) => setWeight(e.target.value)}
                placeholder="0.00"
                inputMode="decimal"
                className="w-full h-11 pl-9 pr-3 border border-[#E5E2D9] rounded-md text-sm font-mono"
              />
            </div>
          </div>
          {bagType === "qr" && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={manual}
                onChange={(e) => setManual(e.target.checked)}
                className="accent-[#2D5A27]"
                data-testid="scan-manual"
              />
              <Keyboard size={14} weight="duotone" />
              Damaged QR — flag manual entry
            </label>
          )}
          <button
            onClick={onSave}
            data-testid="btn-save-line"
            className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2"
          >
            <Plus size={14} weight="bold" />Add entry
          </button>
        </div>
      </div>
    </div>
  );
};

const CrossSellModal = ({
  lookups, category, setCategory, pkgId, setPkgId, onClose, onAdd,
}) => {
  const cats = (lookups?.waste_categories || []).map((g) => g.category);
  const matchingPkgs = (lookups?.packages || []).filter((p) => {
    if (!category) return false;
    return (p.items || []).some(
      (it) => it.kind === "waste"
        && (it.category || "").toLowerCase() === category.toLowerCase(),
    );
  });
  return (
    <div className="fixed inset-0 z-40 bg-black/60 flex items-end sm:items-center justify-center" onClick={onClose}>
      <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-3">
          <div className="font-heading text-lg">Add waste category</div>
          <button onClick={onClose} className="p-1.5 hover:bg-[#F7F6F2] rounded">
            <X size={18} weight="bold" />
          </button>
        </div>
        <div className="text-xs text-[#8A8780] mb-4">
          Charge customer for additional waste types beyond the requested package.
        </div>
        <div className="space-y-3">
          <div>
            <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">Category</label>
            <select
              value={category}
              onChange={(e) => { setCategory(e.target.value); setPkgId(""); }}
              data-testid="cs-category"
              className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md text-sm bg-white"
            >
              <option value="">— Select —</option>
              {cats.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-1.5">Package</label>
            <select
              value={pkgId}
              onChange={(e) => setPkgId(e.target.value)}
              data-testid="cs-package"
              disabled={!category}
              className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md text-sm bg-white disabled:opacity-50"
            >
              <option value="">— Select —</option>
              {matchingPkgs.map((p) => (
                <option key={p.id} value={p.id}>{p.name} · ₹{p.price}</option>
              ))}
            </select>
            {category && matchingPkgs.length === 0 && (
              <div className="text-[10px] text-[#C25D38] mt-1">
                No packages configured for this category
              </div>
            )}
          </div>
          <button
            onClick={onAdd}
            data-testid="btn-add-crosssell-confirm"
            disabled={!category || !pkgId}
            className="w-full h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-50 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2"
          >
            <Plus size={13} weight="bold" />Add to invoice
          </button>
        </div>
      </div>
    </div>
  );
};

const PreviewModal = ({ pkg, primary, crossSells, extras, lookups, pkgById, total, onClose }) => (
  <div className="fixed inset-0 z-40 bg-black/60 flex items-end sm:items-center justify-center" onClick={onClose}>
    <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5 max-h-[85vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-center justify-between mb-3">
        <div className="font-heading text-lg">Bill preview</div>
        <button onClick={onClose} className="p-1.5 hover:bg-[#F7F6F2] rounded">
          <X size={18} weight="bold" />
        </button>
      </div>
      <div className="space-y-2 text-sm">
        <Row label={`Package: ${pkg.name}`} amount={pkg.price} />
        {(primary?.waste_lines || []).map((l, i) => (
          <Row key={l._key || l.qr_code || `pw-${i}`} label={`  ↳ ${l.waste_name || "?"} · ${l.quantity_kg}kg`} amount={0} muted />
        ))}
        {crossSells.map((blk, idx) => {
          const cspkg = pkgById[blk.package_id];
          if (!cspkg) return null;
          return (
            <React.Fragment key={blk._key || `${blk.package_id}-${blk.waste_category}-${idx}`}>
              <Row label={`Add-on: ${cspkg.name}`} amount={cspkg.price} />
              {(blk.waste_lines || []).map((l, i) => (
                <Row key={l._key || l.qr_code || `cs-${idx}-${i}`} label={`  ↳ ${l.waste_name || "?"} · ${l.quantity_kg}kg`} amount={0} muted />
              ))}
            </React.Fragment>
          );
        })}
        {extras.map((eid) => {
          const ec = (lookups?.extra_charges || []).find((x) => x.id === eid);
          if (!ec) return null;
          return <Row key={eid} label={`Extra: ${ec.label || ec.type}`} amount={ec.amount} />;
        })}
        <div className="border-t border-[#E5E2D9] mt-3 pt-3 flex items-center">
          <div className="font-heading text-base flex-1">Estimated total</div>
          <div className="font-heading text-xl">₹{total.toFixed(2)}</div>
        </div>
        <div className="text-[10px] text-[#8A8780]">
          GST + excess charges will be applied server-side. Admin will finalize before sending.
        </div>
      </div>
    </div>
  </div>
);

const Row = ({ label, amount, muted }) => (
  <div className={`flex items-center text-${muted ? "[11px]" : "sm"}`}>
    <div className={`flex-1 ${muted ? "text-[#8A8780]" : "text-[#1A1A1A]"}`}>{label}</div>
    <div className={`font-mono ${muted ? "text-[#8A8780]" : "text-[#1A1A1A]"}`}>
      {amount > 0 ? `₹${parseFloat(amount).toFixed(2)}` : "—"}
    </div>
  </div>
);
