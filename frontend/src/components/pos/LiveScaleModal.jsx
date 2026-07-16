/**
 * LiveScaleModal — pops on top of the Staff POS scan modal, streams
 * live weight from the paired scale and lets the user "capture" it
 * into the bag weight input. (Iter 82)
 *
 * Props:
 *  - open: boolean
 *  - onClose(): void
 *  - onUse(kg: number): void      // called with the captured weight
 */
import React, { useEffect, useRef, useState } from "react";
import { Scales, X, CheckCircle, ArrowsClockwise, Warning } from "@phosphor-icons/react";
import { toast } from "sonner";
import {
  startScaleStream, disconnectScale, whyScaleUnavailable, lastDeviceLabel,
} from "../../lib/scaleReader";

export default function LiveScaleModal({ open, onClose, onUse }) {
  const [reading, setReading] = useState(null);
  const [status, setStatus] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [err, setErr] = useState(null);
  const stopRef = useRef(null);
  const why = open ? whyScaleUnavailable() : null;

  const stop = async () => {
    if (stopRef.current) {
      try { await stopRef.current(); } catch (_) { /* noop */ }
      stopRef.current = null;
    }
    setStreaming(false);
  };
  const start = async () => {
    setErr(null);
    setStreaming(true);
    try {
      const s = await startScaleStream({
        transport: "auto",
        onReading: (r) => setReading(r),
        onStatus:  (m) => setStatus(m),
      });
      stopRef.current = s;
    } catch (e) {
      setErr(e?.message || "Could not connect");
      setStreaming(false);
    }
  };

  useEffect(() => {
    if (open && !why) start();
    return () => { stop(); disconnectScale(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const kg = reading ? Number(reading.kg) : 0;
  const canUse = reading && kg > 0;

  const use = async () => {
    if (!canUse) { toast.error("Waiting for a valid reading"); return; }
    await stop();
    await disconnectScale();
    onUse(Number(kg.toFixed(3)));
  };

  const cancel = async () => { await stop(); await disconnectScale(); onClose(); };

  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-end sm:items-center justify-center p-3"
         onClick={cancel} data-testid="pos-live-scale">
      <div className="bg-white rounded-t-lg sm:rounded-lg w-full max-w-md" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between p-4 border-b border-[#E5E2D9]">
          <div className="font-heading text-base inline-flex items-center gap-1.5">
            <Scales size={16} weight="fill" color="#1F3A57" />
            Read weight
          </div>
          <button onClick={cancel} className="p-1.5 hover:bg-[#F7F6F2] rounded" aria-label="Close">
            <X size={16} />
          </button>
        </div>

        {why && (
          <div className="p-4 text-sm text-[#7A2E18] bg-[#F9EDE7] border-b border-[#F4C7B9] flex items-start gap-2">
            <Warning size={16} weight="fill" className="mt-0.5 shrink-0" />
            <div>{why}</div>
          </div>
        )}

        {err && !why && (
          <div className="p-4 text-sm text-[#7A2E18] bg-[#F9EDE7] border-b border-[#F4C7B9] flex items-start gap-2"
               data-testid="pos-live-scale-error">
            <Warning size={16} weight="fill" className="mt-0.5 shrink-0" />
            <div>
              {err}
              <button onClick={start}
                      className="ml-2 underline text-[#0D47A1]"
                      data-testid="pos-live-scale-retry">
                Retry
              </button>
              <div className="mt-2 text-[11px] leading-snug text-[#7A2E18]/85">
                Can't see your scale? <strong>HC-05 / HC-06</strong> are Classic-Bluetooth and browsers can't read them —
                use an <strong>HM-10 / HC-08</strong> BLE module or plug the scale into a USB-serial adapter.
                See Scale settings for the full list.
              </div>
            </div>
          </div>
        )}

        <div className="p-5">
          <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">
            {lastDeviceLabel() || "Scale"}
          </div>
          <div className={`mt-2 rounded-md border-2 p-6 flex items-baseline gap-3 ${
              reading?.stable ? "border-[#2D5A27] bg-[#F0F7EE]" : "border-[#E5E2D9] bg-[#F7F6F2]"
            }`}>
            <div className="font-heading tabular-nums text-5xl" data-testid="pos-live-scale-value">
              {reading ? kg.toFixed(3) : "0.000"}
            </div>
            <div className="text-lg text-[#5C5A55]">kg</div>
            {reading?.stable && (
              <span className="ml-auto text-[10px] uppercase tracking-[0.18em] font-semibold text-[#2D5A27] bg-[#D4E0D1] px-1.5 py-0.5 rounded"
                    data-testid="pos-live-scale-stable">
                stable
              </span>
            )}
            {reading && !reading.stable && (
              <span className="ml-auto text-[10px] uppercase tracking-[0.18em] font-semibold text-[#7A5A11] bg-[#F9E4B7] px-1.5 py-0.5 rounded">
                moving
              </span>
            )}
          </div>
          <div className="mt-2 text-[11px] text-[#5C5A55] flex items-center gap-2 min-h-[14px]">
            {streaming && !reading && (
              <>
                <ArrowsClockwise size={11} className="animate-spin"/>
                <span>{status || "Waiting for first reading…"}</span>
              </>
            )}
            {reading && !reading.stable && (
              <span>Place the bag flat and wait for "stable"…</span>
            )}
          </div>

          <div className="mt-4 flex gap-2">
            <button onClick={cancel}
                    data-testid="pos-live-scale-cancel"
                    className="flex-1 h-11 border border-[#E5E2D9] rounded-md text-sm">
              Cancel
            </button>
            <button onClick={use} disabled={!canUse}
                    data-testid="pos-live-scale-use"
                    className="flex-1 h-11 bg-[#2D5A27] hover:bg-[#3A7033] disabled:opacity-60 text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2">
              <CheckCircle size={14} weight="fill"/>
              Use {reading ? `${kg.toFixed(3)} kg` : "reading"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
