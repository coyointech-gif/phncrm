import React, { useState, useCallback, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  QrCode, Scales, Trash, Plus, CheckCircle, User,
  Keyboard, Receipt, Warning, X, ArrowRight, Camera,
  MagnifyingGlass,
} from "@phosphor-icons/react";
import { staffApi, getGps, formatStaffErr } from "../../lib/staffApi";
import { Html5Qrcode } from "html5-qrcode";
import ThermalPrintButton from "../../components/print/ThermalPrintButton";
import { buildPosReceipt } from "../../lib/receiptBuilder";
import LiveScaleModal from "../../components/pos/LiveScaleModal";

/**
 * POS · Multi-bag walk-up session.
 * Flow:
 *   1. Staff scans / types a QR code → POST /staff-app/pos/scan-bag
 *   2. If bag returns no customer → open customer picker to attach.
 *   3. Repeat until all bags queued. First bag locks the customer.
 *   4. Confirm → POST /staff-app/pos/create-invoice.
 */
export default function StaffPOS() {
  const nav = useNavigate();
  const [scanOpen, setScanOpen] = useState(false);
  const [scanCode, setScanCode] = useState("");
  const [scanWeight, setScanWeight] = useState("");
  const [scanManual, setScanManual] = useState(false);
  const [cameraMode, setCameraMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [customer, setCustomer] = useState(null);
  const [pkg, setPkg] = useState(null);
  const [bags, setBags] = useState([]);
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState(null);
  const [pickerOpen, setPickerOpen] = useState(false);

  const resetScan = () => {
    setScanCode(""); setScanWeight(""); setScanManual(false);
    setCameraMode(false); setScanOpen(false);
  };

  const doScan = async () => {
    const code = (scanCode || "").trim().toUpperCase();
    if (!code) { toast.error("Enter a QR code"); return; }
    const w = Number(scanWeight);
    if (!(w > 0)) { toast.error("Weight must be > 0"); return; }
    if (bags.some(b => b.qr_code === code)) {
      toast.error("Bag already scanned"); return;
    }
    setBusy(true);
    try {
      const r = await staffApi.post("/staff-app/pos/scan-bag", { qr_code: code });
      const b = r.data.bag;
      const c = r.data.customer;
      const p = r.data.package;
      const wm = r.data.waste || {};
      if (customer && c && c.id !== customer.id) {
        toast.error("Bag belongs to another customer"); setBusy(false); return;
      }
      // First bag locks the customer & package. If bag has none — keep any
      // manually-picked customer.
      if (!customer && c) setCustomer(c);
      if (!pkg && p) setPkg(p);
      setBags(bs => [...bs, {
        qr_code: b.qr_code,
        weight_kg: w,
        waste_type_id: wm.waste_type_id,
        category: wm.waste_category,
        name: wm.waste_name,
        manual: scanManual,
      }]);
      toast.success(`Bag ${b.qr_code} added`);
      if (!c && !customer) {
        toast.message("This bag has no assigned customer. Pick one below.");
        setPickerOpen(true);
      }
      resetScan();
    } catch (e) {
      const msg = e?.response?.data?.detail?.message || e?.response?.data?.detail || formatStaffErr(e);
      toast.error(String(msg));
    }
    setBusy(false);
  };

  const removeBag = (code) => {
    const next = bags.filter(b => b.qr_code !== code);
    setBags(next);
    if (next.length === 0) { setCustomer(null); setPkg(null); }
  };

  const submit = useCallback(async () => {
    if (bags.length === 0) { toast.error("Scan at least one bag"); return; }
    if (!customer) { toast.error("Pick a customer first"); setPickerOpen(true); return; }
    setSubmitting(true);
    try {
      const gps = await getGps().catch(() => ({ latitude: 0, longitude: 0, accuracy: null, address: null }));
      const r = await staffApi.post("/staff-app/pos/create-invoice", {
        customer_id: customer?.id || null,
        package_id: pkg?.id || null,
        bags: bags.map(b => ({
          qr_code: b.qr_code,
          weight_kg: Number(b.weight_kg),
          waste_type_id: b.waste_type_id,
          manual: b.manual,
        })),
        extra_charge_ids: [],
        notes,
        latitude: gps.latitude, longitude: gps.longitude,
        gps_accuracy: gps.accuracy || null, gps_address: gps.address || null,
      });
      setResult(r.data);
      toast.success(`Invoice ${r.data.invoice_no} created`);
    } catch (e) { toast.error(formatStaffErr(e)); }
    setSubmitting(false);
  }, [bags, customer, pkg, notes]);

  const totalKg = bags.reduce((a, b) => a + Number(b.weight_kg || 0), 0);

  // Success screen
  if (result) {
    return (
      <div className="space-y-5" data-testid="staff-pos-success">
        <div className="rounded-xl bg-[#2D5A27] text-white p-6 text-center">
          <CheckCircle size={44} weight="fill" className="inline-block mb-2" />
          <div className="font-heading text-2xl">Invoice created</div>
          <div className="text-xs opacity-80 mt-1 uppercase tracking-[0.16em]">
            {result.status === "draft" ? "Draft · pending office verification" : "Issued"}
          </div>
          <div className="font-mono text-lg mt-4">{result.invoice_no}</div>
          <div className="font-heading text-4xl mt-2">₹{Number(result.total).toFixed(2)}</div>
          <div className="text-xs opacity-80 mt-1">
            {result.bag_codes.length} bag{result.bag_codes.length > 1 ? "s" : ""} · {result.customer?.name}
          </div>
        </div>
        <ThermalPrintButton
          label="Print receipt (Bluetooth)"
          variant="primary"
          dataTestId="pos-thermal-print"
          className="w-full h-12"
          build={() => buildPosReceipt(result, { staff_name: result.staff_name })}
        />
        <button onClick={() => { setResult(null); setBags([]); setCustomer(null); setPkg(null); setNotes(""); }}
                data-testid="pos-new-session"
                className="w-full h-12 bg-[#0F1F0C] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
          <Plus size={14} weight="bold" />Start a new POS session
        </button>
        <button onClick={() => nav("/staff-app")}
                className="w-full h-11 border border-[#E5E2D9] rounded-md text-sm text-[#5C5A55]">
          Back to duty
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-5" data-testid="staff-pos">
      <div>
        <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">
          Field POS · walk-up billing
        </div>
        <h1 className="font-heading text-xl text-[#1A1A1A]">Scan bags, bill on the spot</h1>
      </div>

      {/* Customer / package summary */}
      {customer ? (
        <div className="bg-white border border-[#E5E2D9] rounded-lg p-4" data-testid="pos-customer">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-md bg-[#D4E0D1] flex items-center justify-center">
              <User size={18} color="#2D5A27" weight="fill" />
            </div>
            <div className="flex-1 min-w-0">
              <div className="font-heading text-base truncate">{customer.name}</div>
              {customer.phone && <div className="text-xs text-[#5C5A55] font-mono">{customer.phone}</div>}
              {pkg && (
                <div className="text-[11px] text-[#2D5A27] mt-1">
                  Package: <strong>{pkg.name}</strong>
                  {pkg.price ? <span className="text-[#8A8780]"> · ₹{pkg.price}</span> : null}
                </div>
              )}
              {!pkg && (
                <div className="text-[11px] text-[#C25D38] mt-1">
                  <Warning size={10} className="inline -mt-0.5"/> No package assigned — billing will fail without one.
                </div>
              )}
            </div>
            <button onClick={() => { setCustomer(null); setPkg(null); }}
                    data-testid="pos-clear-customer"
                    className="p-2 text-[#C25D38] hover:bg-[#F9EDE7] rounded-md">
              <X size={14} />
            </button>
          </div>
        </div>
      ) : (
        <button onClick={() => setPickerOpen(true)} data-testid="pos-pick-customer"
                className="w-full bg-[#F9E4B7]/40 border border-dashed border-[#F9E4B7] rounded-lg p-4 text-sm text-[#7A5A11] flex items-center gap-2 hover:bg-[#F9E4B7]/60">
          <MagnifyingGlass size={16} />
          <span>Pick a customer, or scan the first bag to auto-detect.</span>
        </button>
      )}

      {/* Bag list */}
      <div className="space-y-2" data-testid="pos-bags">
        {bags.map((b, i) => (
          <div key={b.qr_code} className="bg-white border border-[#E5E2D9] rounded-lg p-3 flex items-center gap-3" data-testid={`pos-bag-${b.qr_code}`}>
            <div className="w-8 h-8 rounded-md bg-[#D4E0D1] flex items-center justify-center text-xs font-heading text-[#2D5A27]">
              {i + 1}
            </div>
            <div className="flex-1 min-w-0">
              <div className="font-mono text-sm truncate">{b.qr_code}</div>
              <div className="text-[11px] text-[#5C5A55]">
                {b.category || "—"} · {b.name || "—"} · <span className="font-mono">{b.weight_kg} kg</span>
                {b.manual && <span className="ml-1 text-[#C25D38]">· manual</span>}
              </div>
            </div>
            <button onClick={() => removeBag(b.qr_code)} data-testid={`pos-bag-remove-${b.qr_code}`}
                    className="p-2 text-[#C25D38] hover:bg-[#F9EDE7] rounded-md">
              <Trash size={14} />
            </button>
          </div>
        ))}
        {bags.length === 0 && (
          <div className="bg-white border border-dashed border-[#E5E2D9] rounded-lg p-8 text-center text-sm text-[#8A8780]">
            No bags scanned yet
          </div>
        )}
      </div>

      {/* Add bag button */}
      <button onClick={() => setScanOpen(true)} data-testid="pos-scan-btn"
              className="w-full h-14 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
        <QrCode size={18} weight="bold" />
        {bags.length === 0 ? "Scan first bag" : "Add another bag"}
      </button>

      {/* Notes */}
      {bags.length > 0 && (
        <div>
          <label className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] block mb-1.5">Notes (optional)</label>
          <textarea data-testid="pos-notes" value={notes} onChange={e => setNotes(e.target.value)}
                     placeholder="Any remark for office…" rows={2}
                     className="w-full px-3 py-2 border border-[#E5E2D9] rounded-md text-sm"/>
        </div>
      )}

      {/* Totals + submit */}
      {bags.length > 0 && (
        <div className="bg-[#0F1F0C] text-white rounded-lg p-4 space-y-3" data-testid="pos-summary">
          <div className="flex justify-between items-baseline">
            <div className="text-[10px] uppercase tracking-[0.18em] opacity-70">Bags · total weight</div>
            <div className="font-heading text-xl"><Scales size={14} className="inline -mt-0.5"/> {bags.length} · {totalKg.toFixed(2)} kg</div>
          </div>
          <button onClick={submit} disabled={submitting || bags.length === 0 || !customer}
                  data-testid="pos-submit"
                  className="w-full h-12 bg-[#C89E3E] hover:bg-[#B38A2F] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
            <Receipt size={16} weight="fill" />
            {submitting ? "Creating invoice…" : "Create invoice"}
            <ArrowRight size={12} weight="bold" />
          </button>
        </div>
      )}

      {/* Scan modal */}
      {scanOpen && (
        <ScanModal
          scanCode={scanCode} setScanCode={setScanCode}
          scanWeight={scanWeight} setScanWeight={setScanWeight}
          scanManual={scanManual} setScanManual={setScanManual}
          cameraMode={cameraMode} setCameraMode={setCameraMode}
          onCancel={() => { resetScan(); }}
          onSubmit={doScan}
          busy={busy}
        />
      )}
      {pickerOpen && (
        <CustomerPicker
          onCancel={() => setPickerOpen(false)}
          onPick={(c, p) => { setCustomer(c); setPkg(p); setPickerOpen(false); }}
        />
      )}
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════
// Scan modal with camera + manual entry
// ═════════════════════════════════════════════════════════════════════
function ScanModal({
  scanCode, setScanCode, scanWeight, setScanWeight, scanManual, setScanManual,
  cameraMode, setCameraMode, onCancel, onSubmit, busy,
}) {
  const readerRef = useRef(null);
  const scannerRef = useRef(null);
  const [cameraErr, setCameraErr] = useState("");
  const [scaleOpen, setScaleOpen] = useState(false);

  useEffect(() => {
    if (!cameraMode) return;
    let active = true;
    const id = "html5-qr-reader";
    const start = async () => {
      try {
        const el = document.getElementById(id);
        if (!el) return;
        const scanner = new Html5Qrcode(id, { verbose: false });
        scannerRef.current = scanner;
        await scanner.start(
          { facingMode: "environment" },
          { fps: 10, qrbox: { width: 220, height: 220 } },
          (decoded) => {
            if (!active) return;
            const cleaned = String(decoded || "").trim().toUpperCase();
            if (cleaned) {
              setScanCode(cleaned);
              setCameraMode(false);
              toast.success(`Scanned ${cleaned}`);
            }
          },
          () => {},
        );
      } catch (e) {
        setCameraErr(String(e?.message || e));
      }
    };
    start();
    return () => {
      active = false;
      const s = scannerRef.current;
      if (s) {
        s.stop().catch(() => {}).finally(() => { s.clear?.(); });
      }
    };
  }, [cameraMode, setScanCode, setCameraMode]);

  return (
    <div className="fixed inset-0 z-40 bg-black/60 flex items-end sm:items-center justify-center" onClick={onCancel} data-testid="pos-scan-modal">
      <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5 max-h-[92vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-3">
          <div className="font-heading text-lg inline-flex items-center gap-1.5">
            <QrCode size={16} />Scan bag
          </div>
          <button onClick={onCancel} className="p-1.5 rounded hover:bg-[#F7F6F2]">
            <X size={16} />
          </button>
        </div>

        {/* Camera scanner */}
        {cameraMode ? (
          <div className="space-y-2" data-testid="pos-camera-container">
            <div id="html5-qr-reader" ref={readerRef} className="w-full aspect-square bg-black rounded-md overflow-hidden"/>
            {cameraErr && (
              <div className="text-xs text-[#C25D38] bg-[#F9EDE7] rounded p-2">
                Camera error: {cameraErr}
              </div>
            )}
            <button onClick={() => setCameraMode(false)} data-testid="pos-camera-cancel"
                    className="w-full h-10 border border-[#E5E2D9] rounded-md text-sm">
              Type it instead
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            <div>
              <label className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] block mb-1.5">QR code</label>
              <div className="flex gap-2">
                <input data-testid="pos-scan-code" value={scanCode}
                        onChange={e => setScanCode(e.target.value.toUpperCase())}
                        placeholder="RSG-Q1-000001" autoFocus
                        className="flex-1 h-11 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono uppercase"/>
                <button onClick={() => { setCameraErr(""); setCameraMode(true); }} data-testid="pos-camera-open"
                        className="h-11 px-3 bg-[#2D5A27] text-white rounded-md text-sm font-medium inline-flex items-center gap-1.5">
                  <Camera size={16} weight="fill" />
                </button>
              </div>
            </div>
            <div>
              <label className="text-[10px] uppercase tracking-[0.2em] text-[#8A8780] block mb-1.5">
                <Scales size={10} className="inline -mt-0.5 mr-0.5"/> Weight (kg)
              </label>
              <div className="flex gap-2">
                <input data-testid="pos-scan-weight" value={scanWeight} onChange={e => setScanWeight(e.target.value)}
                        placeholder="1.5" inputMode="decimal"
                        className="flex-1 h-11 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono"/>
                <button onClick={() => setScaleOpen(true)}
                        type="button"
                        data-testid="pos-scan-read-scale"
                        title="Read weight from paired scale (Bluetooth / USB-Serial)"
                        className="h-11 px-3 bg-[#1F3A57] hover:bg-[#15283B] text-white rounded-md text-xs font-medium inline-flex items-center gap-1.5">
                  <Scales size={14} weight="fill" />
                  Read scale
                </button>
              </div>
              <div className="text-[10px] text-[#8A8780] mt-1">
                Tap "Read scale" to auto-fill from your Bluetooth/USB weight scale.
              </div>
            </div>
            <label className="flex items-center gap-2 text-xs text-[#5C5A55]">
              <input type="checkbox" checked={scanManual} onChange={e => setScanManual(e.target.checked)}
                      data-testid="pos-scan-manual"
                      className="accent-[#C25D38] w-4 h-4"/>
              <Keyboard size={12} />Manual entry (typed, not scanned)
            </label>
            <div className="flex gap-2 pt-1">
              <button onClick={onCancel} className="flex-1 h-11 border border-[#E5E2D9] rounded-md text-sm">Cancel</button>
              <button onClick={onSubmit} disabled={busy} data-testid="pos-scan-add"
                      className="flex-1 h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
                <Plus size={14} weight="bold" />{busy ? "…" : "Add bag"}
              </button>
            </div>
          </div>
        )}
      </div>
      <LiveScaleModal
        open={scaleOpen}
        onClose={() => setScaleOpen(false)}
        onUse={(kg) => { setScanWeight(String(kg)); setScaleOpen(false); toast.success(`Weight: ${kg} kg`); }}
      />
    </div>
  );
}

// ═════════════════════════════════════════════════════════════════════
// Customer picker (search)
// ═════════════════════════════════════════════════════════════════════
function CustomerPicker({ onCancel, onPick }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return; }
    setLoading(true);
    const t = setTimeout(() => {
      staffApi.get(`/staff-app/customers/search?q=${encodeURIComponent(q.trim())}`)
        .then(r => setRows(r.data || []))
        .catch(() => setRows([]))
        .finally(() => setLoading(false));
    }, 220);
    return () => clearTimeout(t);
  }, [q]);

  return (
    <div className="fixed inset-0 z-40 bg-black/60 flex items-end sm:items-center justify-center" onClick={onCancel} data-testid="pos-picker-modal">
      <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5 max-h-[85vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-3">
          <div className="font-heading text-lg inline-flex items-center gap-1.5">
            <MagnifyingGlass size={16} />Pick a customer
          </div>
          <button onClick={onCancel} className="p-1.5 rounded hover:bg-[#F7F6F2]">
            <X size={16} />
          </button>
        </div>
        <input data-testid="pos-picker-q" value={q} onChange={e => setQ(e.target.value)}
                placeholder="Name, phone, code, address…" autoFocus
                className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md text-sm mb-3"/>
        {loading && <div className="text-xs text-[#8A8780]">Searching…</div>}
        {!loading && q.trim().length < 2 && (
          <div className="text-xs text-[#8A8780]">Type at least 2 characters</div>
        )}
        {!loading && q.trim().length >= 2 && rows.length === 0 && (
          <div className="text-xs text-[#C25D38]">No customer matched.</div>
        )}
        <div className="space-y-2">
          {rows.map(c => (
            <button key={c.id} onClick={() => onPick(c, c.package)}
                    data-testid={`pos-picker-row-${c.id}`}
                    className="w-full text-left bg-white border border-[#E5E2D9] rounded-md p-3 hover:border-[#2D5A27]">
              <div className="font-heading text-sm truncate">{c.name}</div>
              <div className="text-[11px] text-[#5C5A55] font-mono">
                {c.customer_code || "—"} · {c.phone || "—"}
              </div>
              {c.address && (
                <div className="text-[11px] text-[#5C5A55] truncate mt-0.5">{c.address}</div>
              )}
              {c.package && (
                <div className="text-[10px] text-[#2D5A27] mt-1">
                  Package: <strong>{c.package.name}</strong>
                  {c.package.price ? ` · ₹${c.package.price}` : ""}
                </div>
              )}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
