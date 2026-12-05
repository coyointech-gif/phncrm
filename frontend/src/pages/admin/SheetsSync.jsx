import React, { useCallback, useEffect, useState } from "react";
import AppShell from "../../components/layout/AppShell";
import { api, formatApiError } from "../../lib/api";
import { toast } from "sonner";
import { GoogleLogo, ArrowClockwise, CheckCircle, Warning, ArrowSquareOut, Copy, Robot } from "@phosphor-icons/react";
import { Switch } from "../../components/ui/switch";

const when = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—");
const BADGE = {
  ok: "bg-[#E7F0E4] text-[#2D5A27]",
  partial: "bg-[#FEF6E7] text-[#B45309]",
  failed: "bg-[#FEF3F2] text-[#B42318]",
};

const PROMPTS = [
  "Using the Invoices tab, compare collections this month vs last month by field staff (use Service date).",
  "Using Customers, list customers with outstanding dues over ₹1,000 with ward, phone and package.",
  "Using Service Requests, which wards had the most HIGH priority SRs in the last 30 days?",
  "Using Tickets, list tickets open for more than 3 days with the assigned staff.",
  "Using Daily Summary, show a weekly bar chart of billed vs collected for the last 8 weeks.",
  "Every Monday: last week's SRs, collections, overdue tickets, best and worst performing staff.",
];

function StatusCard({ s, onRun, onToggle, busy }) {
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md p-5 space-y-4" data-testid="sheets-status-card">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-sm font-semibold text-[#1A1A1A]">
            <GoogleLogo size={18} weight="bold" className="text-[#2D5A27]"/> Rescigo Daily Operations
          </div>
          <div className="text-xs text-[#5C5A55]" data-testid="sheets-connection">
            {s.connected ? "Google Sheets connected · one-way copy from the app" : "Google Sheets not connected — connect it in the chat"}
          </div>
          <div className="text-xs text-[#5C5A55]">Schedule: {s.schedule}</div>
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-[#5C5A55]">
            <Switch checked={s.enabled} onCheckedChange={onToggle} data-testid="sheets-enabled-switch"/>
            Nightly sync {s.enabled ? "on" : "off"}
          </label>
          <button onClick={onRun} disabled={busy || s.running || !s.connected} data-testid="sheets-sync-now"
                  className="h-10 px-4 rounded-md bg-[#2D5A27] text-white text-sm font-semibold inline-flex items-center gap-2 disabled:opacity-50 hover:bg-[#244a20] transition-colors">
            <ArrowClockwise size={15} className={s.running ? "animate-spin" : ""}/>{s.running ? "Syncing…" : "Sync now"}
          </button>
        </div>
      </div>
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 text-sm">
        <div className="p-3 rounded-md bg-[#F7F6F2]">
          <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Last sync</div>
          <div className="font-semibold mt-1" data-testid="sheets-last-finished">{when(s.last_finished_at)}</div>
          <div className="text-[11px] text-[#5C5A55]">{s.last_trigger || ""}</div>
        </div>
        <div className="p-3 rounded-md bg-[#F7F6F2]">
          <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Result</div>
          {s.last_result ? (
            <span className={`inline-block mt-1 px-2 py-0.5 rounded text-xs font-semibold ${BADGE[s.last_result]}`}
                  data-testid="sheets-last-result">{s.last_result.toUpperCase()}</span>
          ) : <div className="mt-1">—</div>}
        </div>
        <div className="p-3 rounded-md bg-[#F7F6F2]">
          <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Missed payments recovered</div>
          <div className="font-semibold mt-1" data-testid="sheets-payments-recovered">{s.last_payments_recovered ?? 0}</div>
          <div className="text-[11px] text-[#5C5A55]">Razorpay checked before each sync</div>
        </div>
        <div className="p-3 rounded-md bg-[#F7F6F2]">
          <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Spreadsheet</div>
          {s.spreadsheet_url ? (
            <a href={s.spreadsheet_url} target="_blank" rel="noreferrer" data-testid="sheets-open-link"
               className="mt-1 inline-flex items-center gap-1 text-[#2D5A27] font-semibold hover:underline">
              Open sheet <ArrowSquareOut size={13}/>
            </a>
          ) : <div className="mt-1 text-xs text-[#5C5A55]">Created on first sync</div>}
        </div>
      </div>
      {s.last_error && (
        <div className="text-xs text-[#B42318] bg-[#FEF3F2] rounded-md p-3" data-testid="sheets-last-error">
          <Warning size={13} className="inline mr-1"/>{s.last_error}
        </div>
      )}
    </div>
  );
}

function TabsTable({ tabs }) {
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md overflow-hidden" data-testid="sheets-tabs-table">
      <div className="px-4 py-3 text-sm font-semibold border-b border-[#E5E2D9]">Tabs in the last sync</div>
      <table className="w-full text-sm">
        <thead>
          <tr className="bg-[#F7F6F2] text-left text-[10px] uppercase tracking-[0.18em] text-[#5C5A55]">
            <th className="px-4 py-2">Tab</th><th className="px-4 py-2 text-right">Rows</th><th className="px-4 py-2">Status</th>
          </tr>
        </thead>
        <tbody>
          {tabs.length === 0 && <tr><td colSpan={3} className="px-4 py-6 text-center text-[#8A8780]">No sync yet</td></tr>}
          {tabs.map((t) => (
            <tr key={t.tab} className="border-t border-[#EFEDE6]" data-testid={`sheets-tab-row-${t.tab.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`}>
              <td className="px-4 py-2">{t.tab}</td>
              <td className="px-4 py-2 text-right font-mono">{t.ok ? t.rows.toLocaleString("en-IN") : "—"}</td>
              <td className="px-4 py-2">
                {t.ok
                  ? <span className="text-[#2D5A27] text-xs font-semibold"><CheckCircle size={13} weight="fill" className="inline mr-1"/>Synced</span>
                  : <span className="text-[#B42318] text-xs">{t.error}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ChatGptGuide() {
  const copy = (p) => navigator.clipboard.writeText(p).then(() => toast.success("Prompt copied"), () => toast.error("Copy blocked"));
  return (
    <div className="bg-white border border-[#E5E2D9] rounded-md p-5 space-y-4" data-testid="sheets-chatgpt-guide">
      <div className="flex items-center gap-2 text-sm font-semibold"><Robot size={18} className="text-[#2D5A27]"/>Use the sheet in ChatGPT</div>
      <ol className="list-decimal pl-5 text-sm text-[#3D3B37] space-y-1">
        <li>In ChatGPT, open Settings → Apps / Connectors and connect <b>Google Drive</b> with the same Google account.</li>
        <li>Start a chat, attach from Google Drive and pick <b>Rescigo Daily Operations</b>.</li>
        <li>Ask about one tab at a time, then combine tabs. Name the date you mean: invoice date, service date or payment date.</li>
        <li>Ask for a table or chart plus a short explanation. Check surprising numbers against the app's reports — the sheet is a nightly copy.</li>
        <li>Never paste this data into public or shared GPTs: it has full customer contact details.</li>
      </ol>
      <div className="space-y-2">
        <div className="text-[10px] uppercase tracking-[0.18em] text-[#8A8780]">Ready-made prompts</div>
        {PROMPTS.map((p, i) => (
          <div key={i} className="flex items-start justify-between gap-3 p-2.5 rounded-md bg-[#F7F6F2] text-sm" data-testid={`sheets-prompt-${i}`}>
            <span>{p}</span>
            <button onClick={() => copy(p)} className="shrink-0 h-8 w-8 rounded hover:bg-white inline-flex items-center justify-center"
                    data-testid={`sheets-prompt-copy-${i}`} aria-label="Copy prompt"><Copy size={14}/></button>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function SheetsSync() {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.get("/admin/sheets-sync").then((r) => setS(r.data))
    .catch((e) => toast.error(formatApiError(e))), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!s?.running) return undefined;
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [s?.running, load]);

  const run = async () => {
    setBusy(true);
    try {
      const r = await api.post("/admin/sheets-sync/run");
      toast[r.data.started ? "success" : "info"](r.data.started ? "Sync started" : r.data.message);
      setS((p) => ({ ...p, running: true }));
    } catch (e) { toast.error(formatApiError(e)); } finally { setBusy(false); }
  };
  const toggle = async (on) => {
    try { await api.put("/admin/sheets-sync/enabled", { enabled: on }); setS((p) => ({ ...p, enabled: on })); }
    catch (e) { toast.error(formatApiError(e)); }
  };

  return (
    <AppShell title="Google Sheets Sync" subtitle="Admin · nightly copy for analysis & ChatGPT">
      {!s ? <div className="text-sm text-[#8A8780]" data-testid="sheets-loading">Loading…</div> : (
        <div className="space-y-6 max-w-5xl">
          <StatusCard s={s} onRun={run} onToggle={toggle} busy={busy}/>
          <TabsTable tabs={s.last_tabs}/>
          <ChatGptGuide/>
        </div>
      )}
    </AppShell>
  );
}
