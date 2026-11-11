import { clsx } from "clsx";
import { twMerge } from "tailwind-merge"

export function cn(...inputs) {
  return twMerge(clsx(inputs));
}

// GST rate label from an invoice's stored per-line breakdown ("5%", "5% + 18%").
export function gstRates(inv) {
  const rates = [...new Set((inv?.gst_breakdown || []).map(b => Number(b.gst_percent) || 0).filter(r => r > 0))].sort((a, b) => a - b);
  return rates.length ? rates : (inv?.gst_breakdown?.length ? [] : [Number(inv?.gst_rate) || 0]);
}

export function gstLabel(inv) {
  const r = gstRates(inv);
  return r.length ? r.map(x => `${x}%`).join(" + ") : "0%";
}
