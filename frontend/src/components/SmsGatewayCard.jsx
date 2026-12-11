import React, { useEffect, useState } from "react";
import { toast } from "sonner";
import { ChatCircleText, PaperPlaneTilt, CheckCircle, WarningCircle } from "@phosphor-icons/react";
import { api } from "../lib/api";

const PROVIDERS = [
  { key: "twofactor", label: "2Factor", note: "India · OTP SMS, template name optional",
    secret: "API key", fields: [], optional: [["template_name", "OTP template name (optional)"]] },
  { key: "msg91", label: "MSG91", note: "India · needs an approved DLT OTP template",
    secret: "Auth key", fields: [["template_id", "OTP template ID"]] },
  { key: "fast2sms", label: "Fast2SMS", note: "India · DLT route with your approved sender",
    secret: "API key", fields: [["sender_id", "Approved sender ID"], ["message_id", "DLT message ID"]] },
  { key: "twilio", label: "Twilio", note: "Worldwide · needs a Twilio phone number",
    secret: "Auth token", fields: [["account_sid", "Account SID"], ["from_number", "From number (e.g. +1415…)"]] },
];

const errMsg = (e) => {
  const d = e?.response?.data?.detail;
  return typeof d === "string" ? d : "Something went wrong";
};

function Switch({ on, onChange, disabled, testid }) {
  return (
    <button onClick={onChange} disabled={disabled} aria-pressed={on} data-testid={testid}
            className={`relative inline-flex h-7 w-12 rounded-full transition-colors flex-none disabled:opacity-50 ${on ? "bg-[#2D5A27]" : "bg-[#E5E2D9]"}`}>
      <span className={`absolute top-0.5 h-6 w-6 rounded-full bg-white shadow transition-transform ${on ? "translate-x-[22px]" : "translate-x-0.5"}`}/>
    </button>
  );
}

/** Superadmin: connect an SMS service so login codes are sent privately instead of shown on screen. */
export function SmsGatewayCard() {
  const [g, setG] = useState(null);
  const [prov, setProv] = useState("twofactor");
  const [form, setForm] = useState({});
  const [busy, setBusy] = useState(false);
  const [testPhone, setTestPhone] = useState("");
  const [logs, setLogs] = useState([]);

  const apply = (d) => {
    setG(d);
    const p = d.provider || "twofactor";
    setProv(p);
    setForm({ ...(d.providers?.[p] || {}), secret: "" });
  };
  const loadLogs = () => api.get("/admin/sms-gateway/logs").then((r) => setLogs(r.data.logs || [])).catch(() => {});
  useEffect(() => {
    api.get("/admin/sms-gateway").then((r) => apply(r.data)).catch((e) => toast.error(errMsg(e)));
    loadLogs();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async (patch, ok = "Saved") => {
    setBusy(true);
    try {
      const r = await api.put("/admin/sms-gateway", patch);
      apply(r.data);
      loadLogs();
      toast.success(ok);
    } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };

  const pickProvider = (p) => { setProv(p); setForm({ ...(g?.providers?.[p] || {}), secret: "" }); };
  const spec = PROVIDERS.find((p) => p.key === prov);
  const saved = g?.providers?.[prov] || {};

  const saveDetails = () => {
    const patch = { provider: prov };
    [...spec.fields, ...(spec.optional || [])].forEach(([f]) => { patch[f] = form[f] || ""; });
    if (form.secret) patch.secret = form.secret;
    save(patch, "SMS details saved");
  };

  const sendTest = async () => {
    if (!/^\+?\d[\d\s-]{8,}$/.test(testPhone.trim())) return toast.error("Enter a mobile number");
    setBusy(true);
    try {
      const r = await api.post("/admin/sms-gateway/test", { phone: testPhone.trim() });
      r.data.ok ? toast.success(r.data.message) : toast.error(r.data.message);
      setG((x) => ({ ...x, last_test: r.data }));
      loadLogs();
    } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };

  if (!g) return <div className="text-sm text-[#8A8780] mt-6" data-testid="sms-gateway-loading">Loading SMS settings…</div>;
  const live = g.enabled && g.provider;

  return (
    <div className="mt-6 bg-white border border-[#E5E2D9] rounded-md p-5" data-testid="sms-gateway-card">
      <div className="flex items-center gap-2">
        <ChatCircleText size={18} weight="duotone" color="#2D5A27"/>
        <h2 className="font-heading text-lg">SMS service for login codes</h2>
        <span className={`ml-auto text-[10px] uppercase tracking-[0.2em] px-2 py-0.5 rounded ${live ? "bg-[#E8F1E6] text-[#2D5A27]" : "bg-[#FDECE6] text-[#C25D38]"}`}
              data-testid="sms-gateway-status">{live ? `On · ${PROVIDERS.find((p) => p.key === g.provider)?.label}` : "Not connected"}</span>
      </div>
      <p className="text-xs text-[#5C5A55] mt-2 leading-relaxed">
        Customer, field staff and partner login codes are sent by SMS (or by email when SMS isn't available) and are never shown on screen.
        Only superadmins can see this section.
      </p>

      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-2 mt-4">
        {PROVIDERS.map((p) => (
          <button key={p.key} onClick={() => pickProvider(p.key)} data-testid={`sms-provider-${p.key}`}
                  className={`text-left border rounded-md p-3 transition-colors ${prov === p.key ? "border-[#2D5A27] bg-[#F4F8F2]" : "border-[#E5E2D9] hover:bg-[#F7F6F2]"}`}>
            <div className="font-medium text-sm flex items-center gap-1.5">{p.label}
              {g.providers?.[p.key]?.secret_set && <CheckCircle size={13} weight="fill" className="text-[#2D5A27]"/>}</div>
            <div className="text-[11px] text-[#8A8780] mt-0.5">{p.note}</div>
          </button>
        ))}
      </div>

      <div className="grid sm:grid-cols-2 gap-3 mt-4">
        <label className="text-xs text-[#5C5A55]">{spec.secret}
          <input type="password" autoComplete="new-password" value={form.secret || ""} data-testid="sms-secret-input"
                 placeholder={saved.secret_set ? `Saved ${saved.secret_hint || ""} — type to replace` : `Paste ${spec.secret.toLowerCase()}`}
                 onChange={(e) => setForm({ ...form, secret: e.target.value })}
                 className="mt-1 w-full border border-[#E5E2D9] rounded px-3 py-2 text-sm"/>
        </label>
        {[...spec.fields, ...(spec.optional || [])].map(([f, label]) => (
          <label key={f} className="text-xs text-[#5C5A55]">{label}
            <input value={form[f] || ""} onChange={(e) => setForm({ ...form, [f]: e.target.value })} data-testid={`sms-field-${f}`}
                   className="mt-1 w-full border border-[#E5E2D9] rounded px-3 py-2 text-sm"/>
          </label>
        ))}
      </div>
      <button onClick={saveDetails} disabled={busy} data-testid="sms-save-btn"
              className="mt-3 px-4 py-2 rounded bg-[#1A1A1A] text-white text-sm disabled:opacity-50">Save {spec.label} details</button>

      <div className="mt-5 border-t border-[#F0ECE3] pt-4 space-y-3">
        <div className="flex items-start gap-3">
          <div className="flex-1">
            <div className="text-sm font-medium">Send login codes by SMS</div>
            <div className="text-[11px] text-[#8A8780]">Uses the saved {PROVIDERS.find((p) => p.key === (g.provider || prov))?.label} details.</div>
          </div>
          <Switch on={!!g.enabled} disabled={busy} testid="sms-enabled-switch"
                  onChange={() => save({ provider: g.provider || prov, enabled: !g.enabled }, g.enabled ? "SMS turned off" : "SMS turned on")}/>
        </div>
        <div className="flex items-start gap-3">
          <div className="flex-1">
            <div className="text-sm font-medium">Show the code on screen if it can't be sent</div>
            <div className="text-[11px] text-[#8A8780]">Only for testing. Keep this off once SMS works so nobody can read another person's code.</div>
          </div>
          <Switch on={!!g.show_code_when_undelivered} disabled={busy} testid="sms-fallback-switch"
                  onChange={() => save({ show_code_when_undelivered: !g.show_code_when_undelivered })}/>
        </div>
        {g.show_code_when_undelivered && (
          <div className="flex items-start gap-2 text-[11px] text-[#7A5A11] bg-[#FEF3C7] rounded p-2" data-testid="sms-fallback-warning">
            <WarningCircle size={14} weight="fill"/> Codes that can't be sent by SMS or email are still shown on the login screen.
          </div>
        )}
      </div>

      <div className="mt-5 border-t border-[#F0ECE3] pt-4">
        <div className="text-sm font-medium mb-2">Send a test code</div>
        <div className="flex gap-2">
          <input value={testPhone} onChange={(e) => setTestPhone(e.target.value)} placeholder="Your mobile number" data-testid="sms-test-phone"
                 className="flex-1 border border-[#E5E2D9] rounded px-3 py-2 text-sm"/>
          <button onClick={sendTest} disabled={busy} data-testid="sms-test-btn"
                  className="px-4 py-2 rounded border border-[#2D5A27] text-[#2D5A27] text-sm inline-flex items-center gap-1.5 disabled:opacity-50">
            <PaperPlaneTilt size={14}/> Send test</button>
        </div>
        {g.last_test && (
          <div className={`mt-2 text-[11px] ${g.last_test.ok ? "text-[#2D5A27]" : "text-[#C25D38]"}`} data-testid="sms-last-test">
            Last test: {g.last_test.message} · {new Date(g.last_test.at).toLocaleString()}</div>
        )}
      </div>

      {logs.length > 0 && (
        <div className="mt-5 border-t border-[#F0ECE3] pt-4" data-testid="sms-logs">
          <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780] mb-2">Recent login codes</div>
          {logs.slice(0, 8).map((l, i) => (
            <div key={i} className="flex items-center gap-2 text-[11px] py-1 border-b border-[#F7F6F2] last:border-0">
              <span className="text-[#8A8780] w-32">{new Date(l.created_at).toLocaleString()}</span>
              <span className="w-24">{l.phone}</span>
              <span className="w-28 text-[#5C5A55]">{l.purpose.replace(/_/g, " ")}</span>
              <span className={l.sent_via?.length ? "text-[#2D5A27]" : "text-[#C25D38]"}>
                {l.sent_via?.length ? `Sent by ${l.sent_via.join(" + ")}` : "Not delivered"}{l.error ? ` · ${l.error}` : ""}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
