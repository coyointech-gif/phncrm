import React, { useEffect, useState, useCallback } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import {
  QrCode, Package, Scales, Play, CheckCircle, XCircle, MapPin, Phone, User,
  Keyboard, Plus, Warning,
} from "@phosphor-icons/react";
import { staffApi, getGps, formatStaffErr } from "../../lib/staffApi";

const STATUS_STYLE = {
  pending: "bg-[#F9E4B7] text-[#7A5A11]",
  in_progress: "bg-[#D4E0D1] text-[#1A3317]",
  completed: "bg-[#2D5A27] text-white",
  missed: "bg-[#F4C7B9] text-[#7A2E18]",
};

export default function StaffTaskDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [scanOpen, setScanOpen] = useState(false);
  const [manualCode, setManualCode] = useState("");
  const [weightKg, setWeightKg] = useState("");
  const [busy, setBusy] = useState(false);
  const [isManual, setIsManual] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await staffApi.get(`/staff-app/tasks/${id}`);
      setData(r.data);
    } catch (e) { setErr(e?.response?.data?.detail || "Unable to load"); }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  const startTask = async () => {
    setBusy(true);
    try {
      await staffApi.post(`/staff-app/tasks/${id}/start`);
      toast.success("Task started");
      load();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  const collect = async () => {
    if (!manualCode.trim() || !weightKg) {
      toast.error("QR code and weight required"); return;
    }
    const w = parseFloat(weightKg);
    if (isNaN(w) || w < 0) { toast.error("Invalid weight"); return; }
    setBusy(true);
    try {
      const gps = await getGps().catch(() => null);
      await staffApi.post(`/staff-app/tasks/${id}/collect`, {
        qr_code: manualCode.trim().toUpperCase(),
        weight_kg: w,
        manual: isManual,
        latitude: gps?.latitude ?? null,
        longitude: gps?.longitude ?? null,
      });
      toast.success(isManual ? "Manual entry recorded" : "Bag collected");
      setScanOpen(false);
      setManualCode(""); setWeightKg(""); setIsManual(false);
      load();
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  const complete = async () => {
    if (!data?.bags?.length) {
      if (!window.confirm("No bags collected yet. Complete anyway?")) return;
    }
    setBusy(true);
    try {
      await staffApi.post(`/staff-app/tasks/${id}/complete`);
      toast.success("Pickup completed");
      nav("/staff-app/tasks");
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  const miss = async () => {
    if (!window.confirm("Mark as missed? This records a customer-not-available event.")) return;
    setBusy(true);
    try {
      await staffApi.post(`/staff-app/tasks/${id}/miss`);
      toast.success("Marked as missed");
      nav("/staff-app/tasks");
    } catch (e) { toast.error(formatStaffErr(e)); }
    setBusy(false);
  };

  if (err) return <div className="text-sm text-[#C25D38]">{err}</div>;
  if (!data) return <div className="text-sm text-[#8A8780]">Loading…</div>;

  const { task, customer, bags } = data;
  const totalKg = bags.reduce((s, b) => s + (b.collected_weight_kg || 0), 0);
  const isDone = task.status === "completed" || task.status === "missed";

  return (
    <div className="space-y-5" data-testid="staff-task-detail">
      {/* Header card */}
      <div className="bg-white border border-[#E5E2D9] rounded-lg p-5">
        <div className="flex items-center gap-2">
          <span className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.2em] rounded ${STATUS_STYLE[task.status]}`}>
            {task.status.replace("_", " ")}
          </span>
          <span className="text-[10px] text-[#8A8780] font-mono">#{task.sequence || "—"}</span>
        </div>
        <div className="mt-3 flex items-start gap-3">
          <div className="w-11 h-11 rounded-full bg-[#F7F6F2] border border-[#E5E2D9] flex items-center justify-center shrink-0">
            <User size={18} color="#2D5A27" weight="duotone" />
          </div>
          <div className="flex-1 min-w-0">
            <div className="font-heading text-xl leading-tight" data-testid="task-customer-name">{customer?.name}</div>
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
        {customer?.latitude && customer?.longitude && (
          <a
            href={`https://www.google.com/maps/dir/?api=1&destination=${customer.latitude},${customer.longitude}`}
            target="_blank" rel="noreferrer"
            data-testid="task-directions"
            className="mt-4 w-full inline-flex items-center justify-center gap-2 h-10 border border-[#E5E2D9] rounded-md text-xs text-[#2D5A27] font-medium hover:bg-[#F7F6F2]"
          ><MapPin size={13} weight="fill" />Get directions</a>
        )}
      </div>

      {/* Actions based on status */}
      {task.status === "pending" && (
        <button onClick={startTask} disabled={busy} data-testid="btn-start-task"
                className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
          <Play size={14} weight="fill" />{busy ? "Starting…" : "Start pickup"}
        </button>
      )}

      {task.status === "in_progress" && (
        <>
          <button onClick={() => setScanOpen(true)} data-testid="btn-scan-qr"
                  className="w-full h-14 bg-[#2D5A27] hover:bg-[#3A7033] text-white rounded-md text-base font-medium inline-flex items-center justify-center gap-2 shadow-sm">
            <QrCode size={20} weight="fill" />Scan / Add bag
          </button>
          <div className="grid grid-cols-2 gap-2">
            <button onClick={miss} disabled={busy}
                    className="h-11 border border-[#F4C7B9] text-[#7A2E18] rounded-md text-xs font-medium inline-flex items-center justify-center gap-1.5">
              <XCircle size={12} weight="bold" />Mark missed
            </button>
            <button onClick={complete} disabled={busy} data-testid="btn-complete-task"
                    className="h-11 bg-[#D4E0D1] text-[#1A3317] border border-[#D4E0D1] rounded-md text-xs font-medium inline-flex items-center justify-center gap-1.5">
              <CheckCircle size={12} weight="bold" />Complete pickup
            </button>
          </div>
        </>
      )}

      {/* Bags list */}
      <section>
        <div className="flex items-center justify-between mb-2">
          <div className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">Bags collected</div>
          <div className="text-[11px] text-[#1A1A1A] font-semibold" data-testid="task-total-kg">
            {bags.length} bag{bags.length === 1 ? "" : "s"} · {totalKg.toFixed(2)} kg
          </div>
        </div>
        <div className="space-y-2" data-testid="task-bag-list">
          {bags.length === 0 && (
            <div className="bg-white border border-[#E5E2D9] rounded-lg p-5 text-center text-xs text-[#8A8780]">
              No bags yet. Tap "Scan / Add bag" to start.
            </div>
          )}
          {bags.map((b) => (
            <div key={b.qr_code} className="bg-white border border-[#E5E2D9] rounded-lg p-3 flex items-center gap-3">
              <div className="w-9 h-9 rounded-md bg-[#D4E0D1] flex items-center justify-center">
                <Package size={14} color="#2D5A27" weight="fill" />
              </div>
              <div className="flex-1 min-w-0">
                <div className="font-mono text-sm font-medium">{b.qr_code}</div>
                <div className="text-[11px] text-[#5C5A55]">
                  {b.collected_weight_kg} kg
                  {b.manual_flag && <span className="ml-2 text-[10px] bg-[#F9E4B7] text-[#7A5A11] px-1.5 py-0.5 rounded">MANUAL</span>}
                </div>
              </div>
              <div className="text-[10px] font-mono text-[#8A8780]">
                {b.collected_at ? new Date(b.collected_at).toLocaleTimeString() : ""}
              </div>
            </div>
          ))}
        </div>
      </section>

      {isDone && (
        <div className="bg-[#D4E0D1]/50 border border-[#D4E0D1] rounded-lg p-4 text-center text-sm text-[#1A3317]">
          This pickup is already {task.status}. Head back to your task list.
        </div>
      )}

      {/* Scan / Manual entry sheet */}
      {scanOpen && (
        <div className="fixed inset-0 z-40 bg-black/60 flex items-end sm:items-center justify-center" onClick={() => setScanOpen(false)}>
          <div className="bg-white w-full sm:max-w-md sm:rounded-lg rounded-t-2xl p-5" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <div>
                <div className="text-[10px] uppercase tracking-[0.22em] text-[#8A8780]">Add bag</div>
                <div className="font-heading text-lg">{isManual ? "Manual entry" : "Scan QR"}</div>
              </div>
              <button onClick={() => setScanOpen(false)} className="p-1.5 hover:bg-[#F7F6F2] rounded">
                <XCircle size={18} weight="bold" />
              </button>
            </div>

            {!isManual ? (
              <div className="bg-[#F7F6F2] border border-dashed border-[#E5E2D9] rounded-lg p-8 text-center mb-4" data-testid="scan-area">
                <QrCode size={48} color="#2D5A27" weight="duotone" className="inline-block mb-2" />
                <div className="text-sm font-medium text-[#1A1A1A]">Use the QR code field below</div>
                <div className="text-[11px] text-[#8A8780] mt-1">
                  Point the on-device scanner app at the bag QR, or type the code below.
                </div>
              </div>
            ) : (
              <div className="bg-[#F9E4B7]/40 border border-[#F9E4B7] rounded-lg p-3 mb-4 flex items-start gap-2 text-xs text-[#7A5A11]">
                <Warning size={14} className="mt-0.5 shrink-0" />
                <div>Manual entry will be flagged in fraud dashboard. Use only when QR is damaged.</div>
              </div>
            )}

            <div className="space-y-3">
              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-2">QR code</label>
                <input
                  data-testid="scan-code"
                  value={manualCode}
                  onChange={(e) => setManualCode(e.target.value)}
                  placeholder="e.g. BAG-000123"
                  autoFocus
                  className="w-full h-11 px-3 border border-[#E5E2D9] rounded-md text-sm font-mono uppercase"
                />
              </div>
              <div>
                <label className="text-[11px] uppercase tracking-[0.18em] text-[#5C5A55] block mb-2">Weight (kg)</label>
                <div className="relative">
                  <Scales size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#8A8780]" />
                  <input
                    data-testid="scan-weight"
                    type="number"
                    step="0.01"
                    min="0"
                    value={weightKg}
                    onChange={(e) => setWeightKg(e.target.value)}
                    placeholder="0.00"
                    inputMode="decimal"
                    className="w-full h-11 pl-9 pr-3 border border-[#E5E2D9] rounded-md text-sm font-mono"
                  />
                </div>
              </div>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={isManual}
                  onChange={(e) => setIsManual(e.target.checked)}
                  className="accent-[#2D5A27]"
                  data-testid="scan-manual"
                />
                <Keyboard size={14} weight="duotone" />
                Manual entry (damaged QR)
              </label>
              <button onClick={collect} disabled={busy} data-testid="btn-collect"
                      className="w-full h-12 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
                <Plus size={14} weight="bold" />{busy ? "Saving…" : "Add bag"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
