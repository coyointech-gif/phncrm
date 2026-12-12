import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { WhatsappLogo, PaperPlaneTilt } from "@phosphor-icons/react";
import { api } from "../../lib/api";

const err = (e) => (typeof e?.response?.data?.detail === "string" ? e.response.data.detail : "Something went wrong");

/** Superadmin: send important customer alerts on WhatsApp through your 2Factor account. */
export default function WhatsAppGatewayCard() {
  const [g, setG] = useState(null);
  const [form, setForm] = useState({ secret: "", sender: "", template_name: "", scope: "important", use_sms_key: false, endpoint: "" });
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const apply = (d) => { setG(d); setForm({ secret: "", sender: d.sender, template_name: d.template_name, scope: d.scope, use_sms_key: d.use_sms_key, endpoint: d.endpoint }); };
  useEffect(() => { api.get("/admin/whatsapp-gateway").then((r) => apply(r.data)).catch(() => {}); }, []);
  if (!g) return null;
  const save = async (only) => {
    setBusy(true);
    try {
      const body = only || { ...form };
      if (!body.secret) delete body.secret;
      const r = await api.put("/admin/whatsapp-gateway", body);
      apply(r.data); toast.success("WhatsApp settings saved");
    } catch (e) { toast.error(err(e)); }
    setBusy(false);
  };
  const test = async () => {
    setBusy(true);
    try { const r = await api.post("/admin/whatsapp-gateway/test", { phone }); (r.data.ok ? toast.success : toast.error)(r.data.message); setG((x) => ({ ...x, last_test: r.data })); }
    catch (e) { toast.error(err(e)); }
    setBusy(false);
  };
  const inp = "w-full h-9 px-3 border border-[#E5E2D9] rounded-md text-sm";
  return (
    <section className="mt-6 bg-white border border-[#E5E2D9] rounded-md p-5" data-testid="wa-gateway-card">
      <div className="flex items-center gap-3">
        <WhatsappLogo size={22} weight="fill" className="text-[#25D366]"/>
        <div className="flex-1">
          <div className="font-heading text-base">WhatsApp alerts (2Factor)</div>
          <div className="text-xs text-[#8A8780]">Sends customer notifications on WhatsApp too, so customers without phone alerts still see them.</div>
        </div>
        <span className="text-xs font-semibold" data-testid="wa-state">{g.enabled ? "On" : "Off"}</span>
        <button type="button" role="switch" aria-checked={g.enabled} disabled={busy} onClick={() => save({ enabled: !g.enabled })} title="Turns WhatsApp on or off using the saved settings" data-testid="wa-toggle"
                className={`relative w-12 h-7 rounded-full transition-colors disabled:opacity-50 ${g.enabled ? "bg-[#2D5A27]" : "bg-[#E5E2D9]"}`}>
          <span className={`absolute left-0 top-0.5 w-6 h-6 rounded-full bg-white shadow transition-transform ${g.enabled ? "translate-x-[22px]" : "translate-x-0.5"}`}/>
        </button>
      </div>
      <div className="grid sm:grid-cols-2 gap-3 mt-4 text-sm">
        <label className="space-y-1 sm:col-span-2">
          <span className="text-xs text-[#5C5A55]">2Factor API key</span>
          {g.sms_key_available && (
            <span className="flex items-center gap-2 text-xs">
              <input type="checkbox" checked={form.use_sms_key} onChange={(e) => setForm((f) => ({ ...f, use_sms_key: e.target.checked }))} data-testid="wa-use-sms-key"/>
              Use the same 2Factor key as SMS login codes
            </span>
          )}
          {!form.use_sms_key && (
            <input type="password" autoComplete="new-password" className={inp} value={form.secret} data-testid="wa-secret"
                   placeholder={g.secret_set ? `Saved ${g.secret_hint} — type to replace` : "Paste your 2Factor API key"}
                   onChange={(e) => setForm((f) => ({ ...f, secret: e.target.value }))}/>
          )}
        </label>
        {g.secret_set && !form.use_sms_key && (
          <button type="button" onClick={() => save({ clear_secret: true, enabled: false })} data-testid="wa-clear-key" className="sm:col-span-2 justify-self-start text-xs text-[#B42318] underline">Remove saved key</button>
        )}
        <label className="space-y-1">
          <span className="text-xs text-[#5C5A55]">WhatsApp sender number (with 91)</span>
          <input className={inp} value={form.sender} placeholder="919876543210" data-testid="wa-sender" onChange={(e) => setForm((f) => ({ ...f, sender: e.target.value }))}/>
        </label>
        <label className="space-y-1">
          <span className="text-xs text-[#5C5A55]">Approved template name</span>
          <input className={inp} value={form.template_name} placeholder="rescigo_update" data-testid="wa-template" onChange={(e) => setForm((f) => ({ ...f, template_name: e.target.value }))}/>
        </label>
        <label className="space-y-1 sm:col-span-2">
          <span className="text-xs text-[#5C5A55]">WhatsApp API address from 2Factor (keep {"{key}"} where the key goes)</span>
          <input className={inp} value={form.endpoint} data-testid="wa-endpoint" onChange={(e) => setForm((f) => ({ ...f, endpoint: e.target.value }))}/>
        </label>
        <div className="sm:col-span-2 text-[11px] text-[#8A8780] bg-[#F7F6F2] rounded p-2 leading-snug">
          Template variables: <b>{"{{1}}"}</b> customer first name · <b>{"{{2}}"}</b> alert title · <b>{"{{3}}"}</b> message and next step.
          Example template: “Hi {"{{1}}"}, {"{{2}}"}: {"{{3}}"} — Rescigo Health”.
        </div>
        <div className="sm:col-span-2 flex gap-2" data-testid="wa-scope">
          {[["important", "Important alerts only", "Partner on the way, schedule changes, failed or due payments, action needed"], ["all", "Every alert", "Each booking, payment and wallet update"]].map(([v, l, n]) => (
            <button key={v} type="button" onClick={() => setForm((f) => ({ ...f, scope: v }))} data-testid={`wa-scope-${v}`}
                    className={`flex-1 text-left rounded-md border px-3 py-2 ${form.scope === v ? "border-[#DC2626] bg-[#FEF2F2]" : "border-[#E5E2D9]"}`}>
              <div className="font-semibold text-sm">{l}</div><div className="text-[11px] text-[#8A8780]">{n}</div>
            </button>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 mt-4">
        <button type="button" onClick={() => save()} disabled={busy} data-testid="wa-save" className="h-9 px-4 rounded-md bg-[#DC2626] text-white text-sm font-semibold disabled:opacity-50">Save</button>
        <input className="h-9 px-3 border border-[#E5E2D9] rounded-md text-sm w-44" placeholder="Test phone number" value={phone} onChange={(e) => setPhone(e.target.value)} data-testid="wa-test-phone"/>
        <button type="button" onClick={test} disabled={busy || phone.length < 10} data-testid="wa-test" title="Uses the saved settings — save first" className="h-9 px-3 rounded-md border border-[#E5E2D9] text-sm inline-flex items-center gap-1.5 disabled:opacity-50"><PaperPlaneTilt size={14}/>Send test</button>
        {g.last_test && <span className={`text-xs ${g.last_test.ok ? "text-[#2D5A27]" : "text-[#B42318]"}`} data-testid="wa-last-test">{g.last_test.message}</span>}
      </div>
    </section>
  );
}
