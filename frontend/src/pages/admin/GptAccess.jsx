import React, { useCallback, useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { Key, Copy, Trash, Robot, ShieldCheck, Plus } from "@phosphor-icons/react";

const when = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—");
const copy = (t, label) => navigator.clipboard.writeText(t).then(() => toast.success(`${label} copied`), () => toast.error("Copy blocked"));
const SCHEMA_URL = `${process.env.REACT_APP_BACKEND_URL}/api/gpt/v1/openapi.json`;
const INSTRUCTIONS = `You are the Rescigo Health operations assistant for the owner.
Use the Rescigo Data actions to answer questions with live numbers. All data is read-only.
- "Today" means India time (IST). Dates you send must be YYYY-MM-DD.
- Daily totals: getDailySummary. Customer lookup: searchCustomers, then getCustomerHistory.
- Unpaid balances: listOutstandingDues. SR status: listServiceRequests (status NEW, SCHEDULED, COMPLETED, CANCELLED).
- Staff performance uses invoice service date: getStaffPerformance. Open tickets: listOpenTickets.
- Always state which date field a total uses (invoice date, service date or payment date).
- Show results as short tables, then a 2-3 line explanation. Never invent numbers; say when data is missing.
- Customer phone numbers and addresses are private: only show them when asked.`;

function Step({ n, title, children }) {
  return (
    <li className="flex gap-3">
      <span className="h-6 w-6 shrink-0 rounded-full bg-[#2D5A27] text-white text-xs font-semibold inline-flex items-center justify-center">{n}</span>
      <div className="text-sm text-[#3D3B37] space-y-1.5"><div className="font-semibold text-[#1A1A1A]">{title}</div>{children}</div>
    </li>
  );
}

function CopyRow({ label, value, testid }) {
  return (
    <div className="flex items-center gap-2 p-2 rounded-md bg-[#F7F6F2]">
      <code className="flex-1 text-xs break-all">{value}</code>
      <button onClick={() => copy(value, label)} data-testid={testid}
              className="h-8 px-2 rounded border border-[#E5E2D9] bg-white text-xs inline-flex items-center gap-1 hover:bg-[#F0F7EE]">
        <Copy size={13}/>Copy
      </button>
    </div>
  );
}

function SetupGuide() {
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md p-5 space-y-4" data-testid="gpt-setup-guide">
      <div className="flex items-center gap-2 text-sm font-semibold"><Robot size={18} className="text-[#2D5A27]"/>Build your private Custom GPT</div>
      <ol className="space-y-4">
        <Step n={1} title="Create an access key below">Copy it right away — it is shown only once.</Step>
        <Step n={2} title="In ChatGPT: Explore GPTs → Create → Configure">Name it "Rescigo Assistant". Paste these instructions:
          <div className="relative">
            <pre className="text-xs whitespace-pre-wrap p-3 rounded-md bg-[#F7F6F2] max-h-48 overflow-auto">{INSTRUCTIONS}</pre>
            <button onClick={() => copy(INSTRUCTIONS, "Instructions")} data-testid="gpt-copy-instructions"
                    className="absolute top-2 right-2 h-7 px-2 rounded border border-[#E5E2D9] bg-white text-xs inline-flex items-center gap-1"><Copy size={12}/>Copy</button>
          </div>
        </Step>
        <Step n={3} title="Actions → Create new action → Import from URL">
          <CopyRow label="Schema URL" value={SCHEMA_URL} testid="gpt-copy-schema-url"/>
        </Step>
        <Step n={4} title="Authentication → API Key → Auth type: Bearer">Paste the access key from step 1 and save.</Step>
        <Step n={5} title="Keep it private">Under Share, choose <b>Only me</b> (or invite named people only). Then test with "What are today's numbers?"</Step>
      </ol>
      <div className="text-xs text-[#5C5A55] flex items-start gap-2 p-3 rounded-md bg-[#F0F7EE]">
        <ShieldCheck size={15} className="text-[#2D5A27] shrink-0 mt-0.5"/>
        Read-only: the GPT can never create, change or delete anything. Every lookup is recorded in Audit Logs. Revoke a key here to cut access instantly. Custom GPTs with actions need ChatGPT Plus, Team or Enterprise.
      </div>
    </div>
  );
}

function NewKey({ onCreated }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState(null);
  const create = async () => {
    setBusy(true);
    try {
      const r = await api.post("/admin/gpt-keys", { name: name.trim() || "Rescigo Assistant" });
      setMade(r.data); setName(""); onCreated();
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Key name, e.g. Owner's GPT" maxLength={60}
               className="flex-1 h-10 px-3 border border-[#E5E2D9] rounded-md text-sm" data-testid="gpt-key-name"/>
        <button onClick={create} disabled={busy} data-testid="gpt-key-create"
                className="h-10 px-4 rounded-md bg-[#2D5A27] text-white text-sm font-semibold inline-flex items-center gap-1.5 disabled:opacity-50 hover:bg-[#244a20] transition-colors">
          <Plus size={14}/>Create key
        </button>
      </div>
      {made && (
        <div className="p-3 rounded-md border border-[#E9C46A] bg-[#FEF6E7] space-y-2" data-testid="gpt-key-created">
          <div className="text-xs font-semibold text-[#7A4B00]">Copy this key now — it will not be shown again.</div>
          <CopyRow label="Access key" value={made.key} testid="gpt-key-copy"/>
          <button onClick={() => setMade(null)} className="text-xs text-[#5C5A55] underline" data-testid="gpt-key-dismiss">I've saved it</button>
        </div>
      )}
    </div>
  );
}

export default function GptAccess() {
  const [keys, setKeys] = useState(null);
  const load = useCallback(() => api.get("/admin/gpt-keys").then((r) => setKeys(r.data))
    .catch((e) => toast.error(formatApiError(e))), []);
  useEffect(() => { load(); }, [load]);
  const revoke = async (k) => {
    if (!window.confirm(`Revoke "${k.name}"? The GPT using it stops working immediately.`)) return;
    try { await api.delete(`/admin/gpt-keys/${k.id}`); toast.success("Key revoked"); load(); }
    catch (e) { toast.error(formatApiError(e)); }
  };
  return (
    <AppShell title="ChatGPT Live Access" subtitle="Admin · private Custom GPT, read-only">
      <div className="grid lg:grid-cols-2 gap-6">
        <div className="bg-white border border-[#E5E2D9] rounded-md p-5 space-y-4 h-fit" data-testid="gpt-keys-card">
          <div className="flex items-center gap-2 text-sm font-semibold"><Key size={18} className="text-[#2D5A27]"/>Access keys</div>
          <NewKey onCreated={load}/>
          <table className="w-full text-sm" data-testid="gpt-keys-table">
            <thead>
              <tr className="text-left text-[10px] uppercase tracking-[0.18em] text-[#5C5A55] border-b border-[#E5E2D9]">
                <th className="py-2">Name</th><th className="py-2">Last used</th><th className="py-2 text-right">Uses</th><th/>
              </tr>
            </thead>
            <tbody>
              {keys === null && <tr><td colSpan={4} className="py-4 text-[#8A8780]">Loading…</td></tr>}
              {keys?.length === 0 && <tr><td colSpan={4} className="py-4 text-[#8A8780]">No keys yet</td></tr>}
              {keys?.map((k) => (
                <tr key={k.id} className="border-b border-[#EFEDE6]" data-testid={`gpt-key-row-${k.id}`}>
                  <td className="py-2">
                    <div className="font-medium">{k.name}</div>
                    <div className="text-[11px] text-[#8A8780] font-mono">{k.prefix}… · {when(k.created_at)}</div>
                  </td>
                  <td className="py-2 text-xs">{when(k.last_used_at)}</td>
                  <td className="py-2 text-right font-mono text-xs">{k.use_count || 0}</td>
                  <td className="py-2 text-right">
                    {k.revoked_at
                      ? <span className="text-[11px] text-[#B42318]" data-testid={`gpt-key-revoked-${k.id}`}>Revoked</span>
                      : <button onClick={() => revoke(k)} data-testid={`gpt-key-revoke-${k.id}`}
                                className="h-8 px-2 rounded text-[#B42318] hover:bg-[#FEF3F2] text-xs inline-flex items-center gap-1"><Trash size={13}/>Revoke</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <SetupGuide/>
      </div>
    </AppShell>
  );
}
