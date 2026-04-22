import React, { useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Gear, Shield, Key, Plus, Trash, Database, Toggle } from "@phosphor-icons/react";

const TABS = ["tenant", "features", "security", "api-keys", "roles", "backup"];

export default function SystemSettings() {
  const [tab, setTab] = useState("tenant");
  return (
    <AppShell title="System Settings" subtitle="Module 15">
      <div className="flex gap-1 mb-6 border-b border-[#E5E2D9] overflow-x-auto">
        {TABS.map(t => (
          <button key={t} onClick={() => setTab(t)} data-testid={`sys-tab-${t}`}
                  className={`px-5 py-2.5 text-sm capitalize whitespace-nowrap border-b-2 transition-colors ${tab === t ? "border-[#2D5A27] text-[#1A1A1A] font-medium" : "border-transparent text-[#5C5A55]"}`}>
            {t.replace("-", " ")}
          </button>
        ))}
      </div>
      {tab === "tenant" && <TenantTab/>}
      {tab === "features" && <FeaturesTab/>}
      {tab === "security" && <SecurityTab/>}
      {tab === "api-keys" && <ApiKeysTab/>}
      {tab === "roles" && <RolesTab/>}
      {tab === "backup" && <BackupTab/>}
    </AppShell>
  );
}

function TenantTab() {
  const [form, setForm] = useState(null);
  useEffect(() => { api.get("/settings/tenant").then(r => setForm(r.data)); }, []);
  const save = async (e) => {
    e.preventDefault();
    try { await api.put("/settings/tenant", form); toast.success("Saved"); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  if (!form) return <div className="p-6">Loading…</div>;
  return (
    <form onSubmit={save} className="max-w-xl bg-white border border-[#E5E2D9] rounded-md p-6 space-y-4" data-testid="tenant-form">
      {[
        ["name", "Tenant name"], ["display_name", "Display name"],
        ["support_email", "Support email"], ["support_phone", "Support phone"],
        ["logo_url", "Logo URL"], ["timezone", "Timezone"], ["currency", "Currency"],
        ["default_daily_hours", "Default Daily Duty Hours"],
      ].map(([k, lbl]) => (
        <div key={k}>
          <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{lbl}</label>
          <input data-testid={`tenant-${k}`} value={form[k] || ""} onChange={e => setForm(f => ({ ...f, [k]: e.target.value }))}
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
        </div>
      ))}
      <button data-testid="tenant-save" type="submit" className="w-full h-10 bg-[#2D5A27] text-white rounded-md text-sm font-medium">Save</button>
    </form>
  );
}

function FeaturesTab() {
  const [flags, setFlags] = useState(null);
  useEffect(() => { api.get("/settings/features").then(r => setFlags(r.data)); }, []);
  const toggle = async (key) => {
    const next = { ...flags, [key]: !flags[key] };
    setFlags(next);
    try { await api.put("/settings/features", { features: { [key]: !flags[key] } }); toast.success(`${key} ${!flags[key] ? "enabled" : "disabled"}`); }
    catch (e) { toast.error(formatApiError(e)); setFlags(flags); }
  };
  if (!flags) return <div className="p-6">Loading…</div>;
  return (
    <div className="max-w-2xl bg-white border border-[#E5E2D9] rounded-md p-6 space-y-2" data-testid="features-list">
      {Object.entries(flags).map(([k, v]) => (
        <div key={k} className="flex items-center justify-between p-3 border border-[#E5E2D9] rounded-md">
          <div>
            <div className="font-medium capitalize">{k.replace("_", " ")}</div>
            <div className="text-xs text-[#8A8780]">{v ? "Enabled" : "Disabled"}</div>
          </div>
          <button onClick={() => toggle(k)} data-testid={`feat-${k}`}
                  className={`w-11 h-6 rounded-full relative transition-colors ${v ? "bg-[#2D5A27]" : "bg-[#E5E2D9]"}`}>
            <span className={`absolute top-0.5 ${v ? "right-0.5" : "left-0.5"} w-5 h-5 bg-white rounded-full transition-all`}/>
          </button>
        </div>
      ))}
    </div>
  );
}

function SecurityTab() {
  const [form, setForm] = useState(null);
  useEffect(() => { api.get("/settings/security").then(r => setForm(r.data)); }, []);
  const save = async (e) => {
    e.preventDefault();
    try { await api.put("/settings/security", { ...form,
      password_min_length: +form.password_min_length, session_hours: +form.session_hours,
      max_failed_attempts: +form.max_failed_attempts, lockout_minutes: +form.lockout_minutes });
      toast.success("Saved"); } catch (e) { toast.error(formatApiError(e)); }
  };
  if (!form) return <div className="p-6">Loading…</div>;
  return (
    <form onSubmit={save} className="max-w-xl bg-white border border-[#E5E2D9] rounded-md p-6 space-y-4" data-testid="security-form">
      {[
        ["password_min_length", "Min password length"],
        ["session_hours", "Session duration (hours)"],
        ["max_failed_attempts", "Max failed login attempts"],
        ["lockout_minutes", "Lockout duration (minutes)"],
      ].map(([k, lbl]) => (
        <div key={k}>
          <label className="text-[11px] uppercase tracking-[0.2em] text-[#5C5A55] block mb-2">{lbl}</label>
          <input data-testid={`sec-${k}`} type="number" value={form[k]} onChange={e => setForm(f => ({ ...f, [k]: e.target.value }))}
                 className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
        </div>
      ))}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={form.enforce_device_binding}
               onChange={e => setForm(f => ({ ...f, enforce_device_binding: e.target.checked }))}
               className="accent-[#2D5A27]"/>
        <span className="text-sm">Enforce one-device-per-staff</span>
      </label>
      <button type="submit" className="w-full h-10 bg-[#2D5A27] text-white rounded-md text-sm font-medium">Save</button>
    </form>
  );
}

function ApiKeysTab() {
  const [items, setItems] = useState([]);
  const [form, setForm] = useState({ provider: "twilio", key_name: "api_key", value: "" });
  const load = async () => { const r = await api.get("/settings/api-keys"); setItems(r.data); };
  useEffect(() => { load(); }, []);
  const submit = async (e) => {
    e.preventDefault();
    try { await api.post("/settings/api-keys", form); toast.success("Saved"); setForm({ ...form, value: "" }); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  const del = async (id) => { await api.delete(`/settings/api-keys/${id}`); load(); };
  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <div className="lg:col-span-2 bg-white border border-[#E5E2D9] rounded-md">
        <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-2"><Key size={16} color="#2D5A27" weight="fill"/><div className="font-heading">Stored API keys</div></div>
        <table className="w-full text-sm" data-testid="api-keys-table">
          <thead><tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
            <th className="px-6 py-3">Provider</th><th className="px-6 py-3">Key name</th><th className="px-6 py-3">Value</th><th className="px-6 py-3 text-right"></th>
          </tr></thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={4} className="px-6 py-10 text-center text-[#8A8780]">No keys stored.</td></tr>}
            {items.map(k => (
              <tr key={k.id}>
                <td className="px-6 py-3 font-medium">{k.provider}</td>
                <td className="px-6 py-3 font-mono text-xs">{k.key_name}</td>
                <td className="px-6 py-3 font-mono text-xs text-[#5C5A55]">{k.masked}</td>
                <td className="px-6 py-3 text-right"><button onClick={() => del(k.id)} className="text-[#C25D38] text-xs inline-flex items-center gap-1"><Trash size={12}/>Delete</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form onSubmit={submit} className="bg-white border border-[#E5E2D9] rounded-md p-6 space-y-3" data-testid="api-key-form">
        <div className="font-heading text-lg mb-2">Add key</div>
        <select value={form.provider} onChange={e => setForm(f => ({ ...f, provider: e.target.value }))}
                className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md bg-white">
          {["twilio", "google_maps", "razorpay", "phonepe", "zoho", "whatsapp", "sendgrid"].map(p => <option key={p}>{p}</option>)}
        </select>
        <input data-testid="key-name" required value={form.key_name} onChange={e => setForm(f => ({ ...f, key_name: e.target.value }))}
               placeholder="Key name (e.g. api_key, secret)" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md"/>
        <input data-testid="key-value" required value={form.value} onChange={e => setForm(f => ({ ...f, value: e.target.value }))}
               placeholder="Value" type="password" className="w-full h-10 px-3 border border-[#E5E2D9] rounded-md font-mono"/>
        <button data-testid="key-save" type="submit" className="w-full h-10 bg-[#2D5A27] text-white rounded-md text-sm font-medium inline-flex items-center justify-center gap-2"><Plus size={12}/>Store</button>
        <div className="text-xs text-[#8A8780]">Keys are stored per tenant. Only admins can view the masked list.</div>
      </form>
    </div>
  );
}

function RolesTab() {
  const [data, setData] = useState(null);
  useEffect(() => { api.get("/settings/roles").then(r => setData(r.data)); }, []);
  if (!data) return <div className="p-6">Loading…</div>;
  return (
    <div className="space-y-6">
      <div className="bg-white border border-[#E5E2D9] rounded-md p-6">
        <div className="font-heading text-lg mb-4">Roles</div>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {data.roles.map(r => (
            <div key={r.key} className="border border-[#E5E2D9] rounded-md p-4">
              <div className="text-[11px] uppercase tracking-[0.2em] text-[#8A8780]">{r.key}</div>
              <div className="font-heading text-lg">{r.label}</div>
              <div className="text-xs text-[#5C5A55] mt-1">{r.description}</div>
            </div>
          ))}
        </div>
      </div>
      <div className="bg-white border border-[#E5E2D9] rounded-md">
        <div className="px-6 py-4 border-b border-[#E5E2D9] font-heading">Permission matrix</div>
        <table className="w-full text-sm">
          <thead><tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
            <th className="px-6 py-3">Module</th><th className="px-6 py-3">View</th><th className="px-6 py-3">Edit</th><th className="px-6 py-3">Delete</th>
          </tr></thead>
          <tbody>
            {data.permissions.map(p => (
              <tr key={p.module}>
                <td className="px-6 py-3 font-medium">{p.module}</td>
                <td className="px-6 py-3 text-xs text-[#5C5A55]">{p.view.join(", ")}</td>
                <td className="px-6 py-3 text-xs text-[#5C5A55]">{p.edit.join(", ") || "—"}</td>
                <td className="px-6 py-3 text-xs text-[#5C5A55]">{p.delete.join(", ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function BackupTab() {
  const [items, setItems] = useState([]);
  const load = async () => { const r = await api.get("/settings/backup/snapshots"); setItems(r.data); };
  useEffect(() => { load(); }, []);
  const snap = async () => {
    try { await api.post("/settings/backup/snapshot"); toast.success("Snapshot created"); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md">
      <div className="px-6 py-4 border-b border-[#E5E2D9] flex items-center gap-2">
        <Database size={16} color="#2D5A27" weight="fill"/><div className="font-heading">Backup snapshots</div><div className="flex-1"/>
        <button onClick={snap} data-testid="btn-snapshot" className="h-9 px-4 bg-[#2D5A27] text-white rounded-md text-sm">Create snapshot</button>
      </div>
      <table className="w-full text-sm" data-testid="snapshots-table">
        <thead><tr className="bg-[#F7F6F2] text-left text-[11px] uppercase tracking-[0.2em] text-[#5C5A55]">
          <th className="px-6 py-3">Date</th><th className="px-6 py-3">Total records</th><th className="px-6 py-3">Collections</th>
        </tr></thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={3} className="px-6 py-10 text-center text-[#8A8780]">No snapshots yet.</td></tr>}
          {items.map(s => (
            <tr key={s.id}>
              <td className="px-6 py-3 font-mono text-xs">{new Date(s.created_at).toLocaleString()}</td>
              <td className="px-6 py-3 font-mono font-medium">{s.total_records.toLocaleString()}</td>
              <td className="px-6 py-3 text-xs text-[#5C5A55]">{Object.keys(s.counts).length} collections</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
