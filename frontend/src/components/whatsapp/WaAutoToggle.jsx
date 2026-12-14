import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { WhatsappLogo } from "@phosphor-icons/react";
import { api, formatApiError } from "../../lib/api";
import { Switch } from "../ui/switch";

export const WaAutoToggle = ({ customerId }) => {
  const [off, setOff] = useState(null);
  useEffect(() => { api.get(`/crm/whatsapp/customers/${customerId}/auto-optout`).then(r => setOff(r.data.off)).catch(() => {}); }, [customerId]);
  if (off === null) return null;
  const set = async (on) => {
    try { const r = await api.put(`/crm/whatsapp/customers/${customerId}/auto-optout`, { off: !on }); setOff(r.data.off); toast.success(on ? "Automatic WhatsApp resumed" : "Automatic WhatsApp stopped for this customer"); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <label className="h-10 px-3 border border-[#E5E2D9] rounded-md text-xs inline-flex items-center gap-2" title="Automatic WhatsApp messages for this customer" data-testid="customer-wa-auto">
      <WhatsappLogo size={14} className="text-[#2D5A27]"/>Auto WhatsApp
      <Switch checked={!off} onCheckedChange={set} data-testid="customer-wa-auto-switch"/>
    </label>
  );
};
